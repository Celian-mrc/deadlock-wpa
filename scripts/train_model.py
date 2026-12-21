"""Étape 4 : modèle de probabilité de victoire entraîné sur la table d'états.

Découpage dans le temps, par journée de jeu : entraînement, validation (arrêt anticipé),
calibration, puis test sur les journées les plus récentes, jamais vues pendant l'entraînement.

Symétrie : chaque état est aussi présenté vu de l'autre équipe (écarts et label inversés), et les
prédictions sont moyennées entre les deux points de vue. On garantit ainsi P(Team0) + P(Team1) = 1.
Toutes les variables sont soit symétriques (identiques vues des deux équipes : temps, rang moyen du
match), soit antisymétriques (elles changent de signe : écarts Team0 - Team1, draft codé +1/-1).

Étude d'ablation : LightGBM est entraîné sur l'état de jeu seul, puis en ajoutant chaque famille de
variables (objets, rang, draft, souls par héros, objets possédés), pour mesurer ce que chacune apporte.

Deux modèles servent ensuite :
    - LightGBM calibré, avec toutes les variables : le meilleur pronostic ;
    - une régression logistique calibrée sans les objets, pour le WPA. Un achat dépense des souls déjà
      gagnées : il révèle l'économie mais n'est pas une action de jeu. La valeur des choix d'achat est
      mesurée à part (item_study.py). Les souls par héros, elles, décrivent l'état du jeu : le même
      nombre de souls ne vaut pas autant sur tous les héros, ni à tous les moments.

Sorties : models/ (modèle LightGBM complet, calibrateur, métadonnées) et docs/rapport-modele.md.

Usage :
    python scripts/train_model.py            # avec l'étude d'ablation
    python scripts/train_model.py --quick    # modèle complet seulement
"""

import argparse
import json
import time
from datetime import datetime, timezone

import duckdb
import joblib
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.isotonic import IsotonicRegression
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import brier_score_loss, log_loss
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from build_tables import DB_PATH
from lake import PROJECT_ROOT, REFERENCE_DIR, utf8_output

MODELS_DIR = PROJECT_ROOT / "models"
WPA_MODEL_PATH = MODELS_DIR / "wp_wpa.joblib"  # modèle utilisé par compute_wpa.py
REPORT_PATH = PROJECT_ROOT / "docs" / "rapport-modele.md"
HEROES_CSV = REFERENCE_DIR / "heroes.csv"
ITEMS_CSV = REFERENCE_DIR / "items.csv"
TOP_FEATURES = 25

# Écarts Team0 - Team1, avec la contrainte de monotonie imposée au gradient boosting
# (+1 : un écart plus grand ne peut qu'aider Team0, -1 : ne peut que lui nuire, 0 : libre).
GAME_DIFFS = {
    "net_worth": 1, "level": 0, "ability_points": 0, "assists": 0, "deaths": 0, "dead": -1,
    "lost_tier1": -1, "lost_tier2": -1, "lost_barracks": -1, "lost_shield_gen": -1, "lost_titan": -1,
    "midboss": 1, "abandons": -1,
    # Joueur le plus riche (effet « carry ») et événements pas encore reflétés dans le net worth.
    "max_net_worth": 0, "deaths_since_snap": 0, "lost_since_snap": 0, "midboss_since_snap": 0,
    # Mécaniques documentées (docs/mecaniques-du-jeu.md) : mort du Mid-Boss, crédits Rejuvenator
    # actifs, temps de mort restant cumulé (Last Stand compris).
    "midboss_kills": 1, "rejuv_active": 1, "respawn_wait_s": -1,
}
# Objets du magasin possédés, horodatés à la seconde : une économie toujours à jour.
ITEM_DIFFS = {"item_value": 1, "items_t4": 0, "item_value_since_snap": 0}
# Rang individuel avant le match, agrégé par équipe.
RANK_DIFFS = {"rank_avg": 0, "rank_max": 0, "rank_min": 0}
# Objets possédés, objet par objet (écart de nombre entre équipes), à partir de ce palier : les paliers 3
# et 4 font le build ; les objets des paliers 1 et 2 sont bon marché et souvent revendus.
OWNED_MIN_TIER = 3
SYMMETRIC = ["t_min", "info_age_s", "average_badge"]
# Le jeu change chaque semaine : le poids d'un état d'entraînement est divisé par deux tous les
# HALF_LIFE_DAYS jours d'ancienneté. LightGBM s'arrête sur une part des matchs d'entraînement.
HALF_LIFE_DAYS = 7
EARLY_STOP_SHARE = 0.10
# Bornes de la probabilité calibrée. La calibration isotonique donne 0 % ou 100 % aux états les plus
# tranchés de la période de calibration, mais des remontées existent (0,065 % de ces états en test) :
# le modèle n'annonce donc jamais moins de 0,1 % ni plus de 99,9 %.
PROB_FLOOR = 0.001
BANDS = [0, 5, 10, 15, 20, 25, 30, 40, np.inf]
PHASES = [(0, 10, "0–10 min"), (10, 20, "10–20 min"), (20, np.inf, "20 min et +")]
LGB_PARAMS = dict(n_estimators=3000, learning_rate=0.05, num_leaves=31, min_child_samples=500,
                  subsample=0.8, subsample_freq=1, colsample_bytree=0.8, verbose=-1)


def load(table: str = "states", con=None) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """États de `table`, contexte d'avant-partie de leurs matchs et souls de chaque héros (hero_souls)."""
    con = con or duckdb.connect(str(DB_PATH), read_only=True)
    # Conversion en DOUBLE : les sommes d'entiers non signés débordent si on les soustrait en pandas.
    states = con.execute(f"""
        SELECT match_id, t, team0_won, start_time::DATE AS day,
               info_age_s::DOUBLE AS info_age_s, average_badge::DOUBLE AS average_badge,
               COLUMNS('^t[01]_')::DOUBLE
        FROM {table}
    """).df()
    # Seulement les matchs de la table : le contexte de toute la base est lourd (listes de héros).
    context = con.execute(f"SELECT * FROM match_context WHERE match_id IN (SELECT match_id FROM {table})").df()
    return states, context, hero_souls(con, table)


def hero_souls(con, table: str) -> pd.DataFrame:
    """Net worth de chaque héros à chaque instantané de stats : + chez Team0, - chez Team1.

    Une ligne par (match_id, snap_t), une colonne par héros (0 s'il n'est pas dans le match). Les souls de
    l'équipe sont déjà dans le modèle (net_worth_diff) ; ces colonnes disent en plus qui les détient.
    """
    long = con.execute(f"""
        SELECT s.match_id, s.t::BIGINT AS snap_t, p.hero_id,
               (CASE WHEN s.team = 'Team0' THEN 1 ELSE -1 END * s.net_worth)::DOUBLE AS v
        FROM snapshots s JOIN players p USING (match_id, player_slot)
        WHERE s.match_id IN (SELECT match_id FROM {table})""").df()
    if long.empty:  # aucun instantané (parties de moins de 3 minutes)
        return pd.DataFrame(index=pd.MultiIndex.from_arrays([[], []], names=["match_id", "snap_t"]))
    return long.pivot_table(index=["match_id", "snap_t"], columns="hero_id", values="v", aggfunc="sum", fill_value=0)


def owned_item_ids(con) -> list[int]:
    return [int(r[0]) for r in con.execute(
        f"SELECT DISTINCT item_id FROM items WHERE item_type = 'upgrade' AND tier >= {OWNED_MIN_TIER} ORDER BY 1").fetchall()]


def owned_items(con, table: str, item_ids: list[int]) -> pd.DataFrame:
    """Objets possédés à chaque état de `table` : nombre chez Team0 moins nombre chez Team1, par objet.

    Même règle que la table d'états : un objet compte à partir de la seconde de l'achat, plus à partir de
    celle de la revente. Une ligne par (match_id, t) où au moins un de ces objets est possédé.
    """
    cols = ", ".join(f"sum(v) FILTER (WHERE item_id = {i})::FLOAT AS own_{i}" for i in item_ids)
    ids = ", ".join(str(i) for i in item_ids)
    return con.execute(f"""
        SELECT g.match_id, g.t, {cols}
        FROM (SELECT DISTINCT match_id, t FROM {table}) g
        JOIN (SELECT match_id, item_id, t AS buy_t, sold_time_s, CASE WHEN team = 'Team0' THEN 1 ELSE -1 END AS v
              FROM items WHERE item_type = 'upgrade' AND item_id IN ({ids})) i
          ON i.match_id = g.match_id AND i.buy_t <= g.t AND (i.sold_time_s IS NULL OR i.sold_time_s > g.t)
        GROUP BY ALL""").df().set_index(["match_id", "t"])


def build_features(df: pd.DataFrame, context: pd.DataFrame, heroes: list[int], souls: pd.DataFrame | None = None,
                   owned: pd.DataFrame | None = None, owned_ids: list[int] | None = None) -> pd.DataFrame:
    """Toutes les variables, vues de Team0. Les colonnes antisymétriques sont listées par odd_columns().

    `souls` (hero_souls) ajoute une colonne souls_<héros> par héros, à l'instantané de l'état ; `owned`
    (owned_items) une colonne own_<objet> par objet de `owned_ids`.
    """
    cols = {"t_min": df["t"] / 60, "info_age_s": df["info_age_s"], "average_badge": df["average_badge"]}
    for f in [*GAME_DIFFS, *ITEM_DIFFS]:
        cols[f"{f}_diff"] = (df[f"t0_{f}"] - df[f"t1_{f}"]).fillna(0)
    total = df["t0_net_worth"] + df["t1_net_worth"]
    cols["net_worth_share"] = ((df["t0_net_worth"] - df["t1_net_worth"]) / total).fillna(0)

    ctx = context.set_index("match_id").reindex(df["match_id"])
    for f in RANK_DIFFS:
        cols[f"{f}_diff"] = (ctx[f"t0_{f}"] - ctx[f"t1_{f}"]).fillna(0).to_numpy()

    # Draft : +1 si le héros joue chez Team0, -1 chez Team1, 0 s'il n'est pas dans le match.
    index = {h: i for i, h in enumerate(heroes)}
    per_match = np.zeros((len(context), len(heroes)), dtype=np.float32)
    for r, (a, b) in enumerate(zip(context["t0_heroes"], context["t1_heroes"])):
        for h in a:
            per_match[r, index[h]] += 1
        for h in b:
            per_match[r, index[h]] -= 1
    row_of_match = pd.Series(np.arange(len(context)), index=context["match_id"]).reindex(df["match_id"]).to_numpy()
    draft = pd.DataFrame(per_match[row_of_match], columns=[f"hero_{h}" for h in heroes])

    X = pd.DataFrame({k: np.asarray(v, dtype=np.float32) for k, v in cols.items()})
    parts = [X, draft]
    if souls is not None:
        key = pd.MultiIndex.from_arrays([df["match_id"].to_numpy(), (df["t"] - df["info_age_s"]).to_numpy().astype(np.int64)])
        wide = souls.reindex(columns=heroes, fill_value=0).reindex(key).fillna(0)
        parts.append(pd.DataFrame(wide.to_numpy(np.float32), columns=[f"souls_{h}" for h in heroes]))
    if owned is not None:
        key = pd.MultiIndex.from_arrays([df["match_id"].to_numpy(), df["t"].to_numpy().astype(np.int64)])
        wide = owned.reindex(columns=[f"own_{i}" for i in owned_ids], fill_value=0).reindex(key).fillna(0)
        parts.append(pd.DataFrame(wide.to_numpy(np.float32), columns=wide.columns))
    return pd.concat(parts, axis=1)


def odd_columns(columns) -> list[str]:
    return [c for c in columns if c not in SYMMETRIC]


def swapped(X: pd.DataFrame) -> pd.DataFrame:
    Xs = X.copy()
    odd = odd_columns(X.columns)
    Xs[odd] = -Xs[odd]
    return Xs


def augmented(X: pd.DataFrame, y: np.ndarray) -> tuple[pd.DataFrame, np.ndarray]:
    return pd.concat([X, swapped(X)], ignore_index=True), np.concatenate([y, 1 - y])


def predict_symmetric(predict, X: pd.DataFrame) -> np.ndarray:
    return (predict(X) + 1 - predict(swapped(X))) / 2


def with_time_interactions(X: pd.DataFrame) -> pd.DataFrame:
    """Variables de la régression logistique : les colonnes antisymétriques et leur produit par le temps."""
    odd = X[odd_columns(X.columns)]
    return pd.concat([odd, odd.mul(X["t_min"], axis=0).add_suffix("_x_t")], axis=1)


def ece(y: np.ndarray, p: np.ndarray, bins: int = 10) -> float:
    idx = np.minimum((p * bins).astype(int), bins - 1)
    return sum(abs(p[idx == b].mean() - y[idx == b].mean()) * (idx == b).sum()
               for b in range(bins) if (idx == b).any()) / len(y)


def metrics(y, p) -> dict:
    y = np.asarray(y)
    p = np.clip(np.asarray(p), 1e-6, 1 - 1e-6)
    return {"log_loss": log_loss(y, p, labels=[0, 1]), "brier": brier_score_loss(y, p),
            "accuracy": float(((p > 0.5) == (y == 1)).mean()), "ece": ece(y, p), "n": len(y)}


def split_days(df: pd.DataFrame) -> dict[str, list]:
    """Entraînement, calibration et test, dans l'ordre du temps.

    Le test couvre le dernier quart des journées, la calibration le dixième qui le précède juste, et
    l'entraînement tout le reste : le modèle voit ainsi les patchs les plus récents avant le test.
    """
    days = sorted(df["day"].unique())
    n = len(days)
    n_test, n_cal = max(1, round(0.25 * n)), max(1, round(0.10 * n))
    n_train = n - n_test - n_cal
    if n_train < 2:
        raise SystemExit(f"Seulement {n} journées dans l'échantillon : il en faut au moins 4.")
    return {"train": days[:n_train], "calib": days[n_train:n_train + n_cal], "test": days[n - n_test:]}


def day_str(d) -> str:
    return pd.Timestamp(d).date().isoformat()


def md_table(header: list[str], rows: list[list]) -> str:
    lines = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    lines += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(lines)


# Paires de l'étude d'ablation comparées partie par partie : (avec la famille, sans elle).
PAIRED_VARIANTS = [("+ draft + souls par héros", "+ draft"), ("+ objets + objets possédés", "+ objets"),
                   ("Complet", "Complet sans souls par héros"), ("Complet", "Complet sans objets possédés")]
SOULS_STEP = 1000           # souls ajoutées à un héros pour mesurer leur valeur
SOULS_MINUTES = (10, 20, 30)
MIN_SOULS_STATES = 300      # états de test minimum (héros chez Team0 à cette minute)


def paired_gain(y: np.ndarray, p_without: np.ndarray, p_with: np.ndarray, match_ids: np.ndarray) -> tuple[float, float]:
    """Baisse moyenne du log loss par partie quand on ajoute une famille, et demi-largeur de l'IC à 95 %.

    Les états d'une même partie sont liés : on moyenne d'abord par partie, puis entre parties.
    """
    def log_loss_each(p):
        p = np.clip(p, 1e-6, 1 - 1e-6)
        return -(y * np.log(p) + (1 - y) * np.log(1 - p))
    per_match = pd.Series(log_loss_each(p_without) - log_loss_each(p_with)).groupby(match_ids).mean()
    return float(per_match.mean()), float(1.96 * per_match.std() / np.sqrt(len(per_match)))


def hero_souls_value(predict, X: pd.DataFrame, states: pd.DataFrame, heroes: list[int]) -> pd.DataFrame:
    """Gain de probabilité de victoire quand un héros de Team0 a SOULS_STEP souls de plus, par minute.

    Moyenne sur les états de test où le héros joue chez Team0. Les variables qui dépendent de ses souls
    suivent : écart et part de net worth, net worth du joueur le plus riche. La prédiction est symétrique :
    le même gain vaut pour un héros de Team1.
    """
    S = X[[f"souls_{h}" for h in heroes]].to_numpy()
    D = X[[f"hero_{h}" for h in heroes]].to_numpy()
    t0_max = np.where(D == 1, S, -np.inf).max(axis=1)
    total = (states["t0_net_worth"] + states["t1_net_worth"]).fillna(0).to_numpy()
    minute = states["t"].to_numpy() / 60
    rows = []
    for m in SOULS_MINUTES:
        at = minute == m
        for k, h in enumerate(heroes):
            sel = np.flatnonzero(at & (D[:, k] == 1))
            if len(sel) < MIN_SOULS_STATES:
                continue
            Z = X.iloc[sel].reset_index(drop=True)
            Z2 = Z.copy()
            mine = S[sel, k] + SOULS_STEP
            Z2[f"souls_{h}"] = mine
            Z2["net_worth_diff"] += SOULS_STEP
            Z2["net_worth_share"] = Z2["net_worth_diff"] / np.maximum(total[sel] + SOULS_STEP, 1)
            Z2["max_net_worth_diff"] += np.maximum(mine, t0_max[sel]) - t0_max[sel]
            rows.append({"hero_id": h, "minute": m, "gain": float((predict(Z2) - predict(Z)).mean()), "n": len(sel)})
    return pd.DataFrame(rows)


def souls_and_items_section(gains: dict, wpa_souls_gain: tuple[float, float]) -> list[str]:
    """Rapport : ce que les souls par héros et les objets possédés apportent, partie par partie."""
    labels = {("+ draft + souls par héros", "+ draft"): "Souls par héros, ajoutées à l'état de jeu et au draft",
              ("+ objets + objets possédés", "+ objets"): "Objets possédés, ajoutés à l'état de jeu et à la valeur des objets",
              ("Complet", "Complet sans souls par héros"): "Souls par héros, dans le modèle complet",
              ("Complet", "Complet sans objets possédés"): "Objets possédés, dans le modèle complet"}
    fmt = lambda g: f"{g[0] * 1000:+.2f} (± {g[1] * 1000:.2f})".replace(".", ",")  # noqa: E731
    rows = [[labels[pair], "LightGBM", fmt(g)] for pair, g in gains.items()]
    rows.append(["Souls par héros, dans le modèle du WPA", "Régression logistique calibrée", fmt(wpa_souls_gain)])
    return [
        "## Souls par héros et objets possédés : ce qu'ils apportent",
        "",
        md_table(["Famille ajoutée", "Modèle", "Baisse du log loss par partie (×1 000, IC 95 %)"], rows),
        "",
        "Écart apparié sur les parties de test : chaque partie est prédite avec et sans la famille, et "
        "l'intervalle tient compte de la variabilité entre parties. Une baisse positive dont l'intervalle "
        "exclut 0 est une amélioration réelle. Les objets possédés restent hors du modèle du WPA : un achat "
        "dépense des souls déjà gagnées. La valeur de chaque choix d'achat est mesurée à part "
        "([étude des objets](etude-objets.md)).",
        "",
    ]


def souls_value_section(values: pd.DataFrame, hero_names: dict) -> list[str]:
    """Rapport : ce que valent SOULS_STEP souls de plus selon le héros qui les détient (modèle du WPA)."""
    if values.empty:
        return []
    table = values.pivot(index="hero_id", columns="minute", values="gain") * 100
    table = table.sort_values(SOULS_MINUTES[-1], ascending=False).dropna()
    mean = table.mean()
    rows = [[hero_names.get(int(h), h), *(f"{v:.2f}".replace(".", ",") for v in r),
             f"{r[SOULS_MINUTES[-1]] / mean[SOULS_MINUTES[-1]]:.2f}".replace(".", ",")] for h, r in table.iterrows()]
    step = f"{SOULS_STEP:,}".replace(",", "\u202f")
    return [
        f"## Ce que valent {step} souls selon le héros qui les détient (modèle du WPA)",
        "",
        f"Gain de probabilité de victoire, en points, quand un héros a {step} souls de plus, toutes choses "
        "égales par ailleurs. Moyenne sur les états de test où le héros joue, à la minute indiquée.",
        "",
        md_table(["Héros", *(f"{m} min" for m in SOULS_MINUTES), f"Rapport à la moyenne, {SOULS_MINUTES[-1]} min"], rows),
        "",
        "Les mêmes souls valent moins à mesure que la partie avance, car elles pèsent moins dans le total. "
        "L'écart entre héros dit à qui le modèle prête le plus de valeur par soul, pas pourquoi : un build qui "
        "se renforce avec les souls, mais aussi l'information que portent ces souls (un soutien riche signale "
        "souvent une équipe qui domine). C'est une association, pas un effet causal.",
        "",
    ]


def readable(column: str, hero_names: dict, item_names: dict) -> str:
    if column.startswith("souls_"):
        return f"souls de {hero_names.get(int(column.removeprefix('souls_')), column)}"
    if column.startswith("own_"):
        return f"objet {item_names.get(int(column.removeprefix('own_')), column)}"
    return column


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--quick", action="store_true", help="sauter l'étude d'ablation")
    args = parser.parse_args()
    t_start = time.monotonic()

    con = duckdb.connect(str(DB_PATH), read_only=True)
    states, context, souls = load(con=con)
    owned_ids = owned_item_ids(con)
    owned = owned_items(con, "states", owned_ids)
    con.close()
    heroes = sorted({int(h) for col in ("t0_heroes", "t1_heroes") for lst in context[col] for h in lst})
    hero_names = pd.read_csv(HEROES_CSV).set_index("hero_id")["name"].to_dict() if HEROES_CSV.exists() else {}
    groups = {
        "état de jeu": SYMMETRIC + [f"{f}_diff" for f in GAME_DIFFS] + ["net_worth_share"],
        "objets": [f"{f}_diff" for f in ITEM_DIFFS],
        "rang": [f"{f}_diff" for f in RANK_DIFFS],
        "draft": [f"hero_{h}" for h in heroes],
        "souls par héros": [f"souls_{h}" for h in heroes],
        "objets possédés": [f"own_{i}" for i in owned_ids],
    }
    monotone_of = {f"{f}_diff": m for f, m in {**GAME_DIFFS, **ITEM_DIFFS, **RANK_DIFFS}.items()}
    monotone_of["net_worth_share"] = 1

    splits = split_days(states)
    parts, X, y = {}, {}, {}
    for name, days in splits.items():
        parts[name] = states[states["day"].isin(days)].reset_index(drop=True)
        X[name] = build_features(parts[name], context, heroes, souls, owned, owned_ids)
        y[name] = parts[name]["team0_won"].astype(int).to_numpy()
        print(f"{name:6s} {len(days)} journées ({day_str(days[0])} → {day_str(days[-1])}) : "
              f"{parts[name]['match_id'].nunique():,} matchs, {len(parts[name]):,} états")
    del states, owned
    # Poids selon l'ancienneté, par rapport à la dernière journée d'entraînement.
    age = (pd.Timestamp(splits["train"][-1]) - pd.to_datetime(parts["train"]["day"])).dt.days.to_numpy()
    w_train = 0.5 ** (age / HALF_LIFE_DAYS)
    # Arrêt anticipé de LightGBM : des matchs d'entraînement tirés au hasard (graine fixe), jamais coupés.
    match_ids = parts["train"]["match_id"].unique()
    es_matches = np.random.default_rng(0).choice(match_ids, size=int(len(match_ids) * EARLY_STOP_SHARE), replace=False)
    es = parts["train"]["match_id"].isin(es_matches).to_numpy()
    Xtr, ytr = augmented(X["train"][~es].reset_index(drop=True), y["train"][~es])
    Xva, yva = augmented(X["train"][es].reset_index(drop=True), y["train"][es])
    wtr, wva = np.tile(w_train[~es], 2), np.tile(w_train[es], 2)

    def fit_gbm(columns: list[str]) -> lgb.LGBMClassifier:
        model = lgb.LGBMClassifier(monotone_constraints=[monotone_of.get(c, 0) for c in columns], **LGB_PARAMS)
        model.fit(Xtr[columns], ytr, sample_weight=wtr, eval_set=[(Xva[columns], yva)], eval_sample_weight=[wva],
                  callbacks=[lgb.early_stopping(100, verbose=False)])
        return model

    test_t = parts["test"]["t"].to_numpy() / 60
    phase_masks = [(label, (test_t >= lo) & (test_t < hi)) for lo, hi, label in PHASES]

    # Étude d'ablation.
    all_columns = [c for g in groups.values() for c in g]
    ablation = []
    variants = [("État de jeu seul", ["état de jeu"]), ("+ objets", ["état de jeu", "objets"]),
                ("+ rang", ["état de jeu", "rang"]), ("+ draft", ["état de jeu", "draft"]),
                ("+ draft + souls par héros", ["état de jeu", "draft", "souls par héros"]),
                ("+ objets + objets possédés", ["état de jeu", "objets", "objets possédés"]),
                ("Complet sans souls par héros", [g for g in groups if g != "souls par héros"]),
                ("Complet sans objets possédés", [g for g in groups if g != "objets possédés"]),
                ("Complet", list(groups))]
    gbm, test_preds = None, {}
    for label, names in (variants[-1:] if args.quick else variants):
        columns = [c for n in names for c in groups[n]]
        start = time.monotonic()
        model = fit_gbm(columns)
        p = predict_symmetric(lambda Z, m=model, c=columns: m.predict_proba(Z[c])[:, 1], X["test"])
        row = {"label": label, "overall": metrics(y["test"], p), "trees": model.best_iteration_,
               "phases": {ph: metrics(y["test"][mask], p[mask]) for ph, mask in phase_masks}}
        ablation.append(row)
        test_preds[label] = p
        print(f"  {label:28s} log loss {row['overall']['log_loss']:.4f}  précision {row['overall']['accuracy']:.1%}  "
              f"({model.best_iteration_} arbres, {time.monotonic() - start:.0f} s)")
        if label == "Complet":
            gbm = model
    predict_gbm = lambda Z: gbm.predict_proba(Z[all_columns])[:, 1]  # noqa: E731
    test_matches = parts["test"]["match_id"].to_numpy()
    # Ce qu'apporte chaque nouvelle famille, partie par partie : écart de log loss apparié et son intervalle.
    paired = [(with_, without) for with_, without in PAIRED_VARIANTS if with_ in test_preds and without in test_preds]
    gains = {pair: paired_gain(y["test"], test_preds[pair[1]], test_preds[pair[0]], test_matches) for pair in paired}

    # Régressions logistiques, sur un état toutes les 3 minutes (mémoire) : une sur toutes les variables sauf
    # les objets possédés (trop nombreux pour elle), une sans les objets pour le WPA. Un achat dépense des
    # souls déjà gagnées : il révèle l'économie mais ne crée pas de valeur, et ne doit pas apparaître comme
    # une action dans le WPA. Une troisième, sans les souls par héros, mesure ce qu'elles apportent au WPA.
    sub = (parts["train"]["t"] % 180 == 0).to_numpy()
    Xlr, ylr = augmented(X["train"][sub].reset_index(drop=True), y["train"][sub])
    wlr = np.tile(w_train[sub], 2)

    def fit_logit(columns):
        pipe = make_pipeline(StandardScaler(), LogisticRegression(C=1.0, max_iter=5000, fit_intercept=False))
        pipe.fit(with_time_interactions(Xlr[columns]), ylr, logisticregression__sample_weight=wlr)
        return pipe, lambda Z: pipe.predict_proba(with_time_interactions(Z[columns]))[:, 1]

    logit_columns = [c for c in all_columns if c not in groups["objets possédés"]]
    logit, predict_logit = fit_logit(logit_columns)
    wpa_columns = [c for c in logit_columns if c not in groups["objets"]]
    logit_wpa, predict_logit_wpa = fit_logit(wpa_columns)
    wpa_columns_without_souls = [c for c in wpa_columns if c not in groups["souls par héros"]]
    _, predict_logit_wpa_without_souls = fit_logit(wpa_columns_without_souls)

    # Calibration isotonique sur une période à part, symétrisée.
    def fit_calibrator(predict):
        iso = IsotonicRegression(out_of_bounds="clip", y_min=PROB_FLOOR, y_max=1 - PROB_FLOOR)
        iso.fit(predict_symmetric(predict, X["calib"]), y["calib"])
        return iso, lambda p: (iso.predict(p) + 1 - iso.predict(1 - p)) / 2

    iso, calibrate = fit_calibrator(predict_gbm)
    iso_lr, calibrate_lr = fit_calibrator(predict_logit)
    iso_wpa, calibrate_wpa = fit_calibrator(predict_logit_wpa)
    _, calibrate_wpa_without_souls = fit_calibrator(predict_logit_wpa_without_souls)

    # Évaluation du modèle complet.
    test, yt = parts["test"], y["test"]
    preds = {"Constante 0,5": np.full(len(test), 0.5),
             "Régression logistique": predict_symmetric(predict_logit, X["test"]),
             "LightGBM": predict_symmetric(predict_gbm, X["test"])}
    preds["Régression logistique calibrée"] = calibrate_lr(preds["Régression logistique"])
    preds["LightGBM calibré"] = calibrate(preds["LightGBM"])
    preds["Logistique du WPA sans souls par héros, calibrée"] = calibrate_wpa_without_souls(
        predict_symmetric(predict_logit_wpa_without_souls, X["test"]))
    preds["Logistique sans objets, calibrée (WPA)"] = calibrate_wpa(predict_symmetric(predict_logit_wpa, X["test"]))
    wpa_souls_gain = paired_gain(yt, preds["Logistique du WPA sans souls par héros, calibrée"],
                                 preds["Logistique sans objets, calibrée (WPA)"], test_matches)
    souls_value = hero_souls_value(lambda Z: calibrate_wpa(predict_symmetric(predict_logit_wpa, Z)), X["test"], test,
                                   heroes)
    nw_gap = (test["t0_net_worth"] - test["t1_net_worth"]).fillna(0).to_numpy()
    rule = np.where(nw_gap > 0, 1.0, np.where(nw_gap < 0, 0.0, 0.5))  # « l'équipe la plus riche gagne »
    rule_hit = np.where(rule == 0.5, 0.5, (rule == yt).astype(float))  # égalité = pile ou face

    overall = {name: metrics(yt, p) for name, p in preds.items()}
    band = pd.cut(test["t"] / 60, BANDS, right=False)
    by_band = []
    for interval, idx in test.groupby(band, observed=True).groups.items():
        idx = np.asarray(idx)
        right = "+" if np.isinf(interval.right) else int(interval.right)
        by_band.append([f"{int(interval.left)}–{right} min", f"{len(idx):,}", f"{rule_hit[idx].mean():.1%}",
                        *(f"{metrics(yt[idx], preds[n][idx])[k]:{fmt}}"
                          for n in ("Régression logistique", "LightGBM calibré")
                          for k, fmt in (("log_loss", ".4f"), ("accuracy", ".1%")))])
    at_minute = []
    for minute in (5, 10, 15, 20, 30):
        mask = (test["t"] == minute * 60).to_numpy()
        at_minute.append([minute, f"{mask.sum():,}", f"{rule_hit[mask].mean():.1%}",
                          f"{metrics(yt[mask], preds['Régression logistique'][mask])['accuracy']:.1%}",
                          f"{metrics(yt[mask], preds['LightGBM calibré'][mask])['accuracy']:.1%}"])

    final = preds["LightGBM calibré"]
    reliability = pd.DataFrame({"p": final, "y": yt}).groupby(pd.qcut(final, 10, duplicates="drop"), observed=True).agg(
        pred=("p", "mean"), obs=("y", "mean"), n=("y", "size"))

    gain = pd.Series(gbm.booster_.feature_importance(importance_type="gain"), index=all_columns)
    gain = gain / gain.sum()
    by_group = {g: gain[cols].sum() for g, cols in groups.items()}
    top = gain.drop(groups["draft"]).sort_values(ascending=False).head(TOP_FEATURES)
    item_names = pd.read_csv(ITEMS_CSV).set_index("item_id")["name"].to_dict() if ITEMS_CSV.exists() else {}
    hero_gain = gain[groups["draft"]].sort_values(ascending=False).head(8)

    # Sauvegarde.
    MODELS_DIR.mkdir(exist_ok=True)
    gbm.booster_.save_model(str(MODELS_DIR / "wp_lightgbm.txt"))
    joblib.dump(iso, MODELS_DIR / "wp_isotonic.joblib")
    joblib.dump({"pipeline": logit, "isotonic": iso_lr}, MODELS_DIR / "wp_logistic.joblib")
    joblib.dump({"pipeline": logit_wpa, "isotonic": iso_wpa, "columns": wpa_columns, "heroes": heroes,
                 "splits": {k: [day_str(d) for d in v] for k, v in splits.items()}}, WPA_MODEL_PATH)
    (MODELS_DIR / "wp_meta.json").write_text(json.dumps({
        "trained_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "features": all_columns, "odd_features": odd_columns(all_columns), "heroes": heroes, "owned_items": owned_ids,
        "best_iteration": gbm.best_iteration_, "splits": {k: [day_str(d) for d in v] for k, v in splits.items()},
        "test_metrics": overall,
    }, indent=2, ensure_ascii=False), encoding="utf-8")

    # Rapport.
    f4 = lambda v: f"{v:.4f}"  # noqa: E731
    report = [
        "# Rapport du modèle de probabilité de victoire",
        "",
        f"*Généré par `scripts/train_model.py` le {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        "Ne pas modifier à la main : relancer le script.*",
        "",
        "## Données",
        "",
        md_table(["Rôle", "Période", "Journées", "Matchs", "États"],
                 [[name, f"{day_str(splits[name][0])} → {day_str(splits[name][-1])}", len(splits[name]),
                   f"{parts[name]['match_id'].nunique():,}", f"{len(parts[name]):,}"]
                  for name in ("train", "calib", "test")]),
        "",
        f"L'entraînement est pondéré : le poids d'un état est divisé par deux tous les {HALF_LIFE_DAYS} jours "
        f"d'ancienneté, car le jeu change chaque semaine. LightGBM s'arrête sur {EARLY_STOP_SHARE:.0%} des matchs "
        "d'entraînement, tirés au hasard.",
        "",
        "Un état par minute de jeu, de la minute 1 jusqu'à la fin du match (exclue). Les journées de test "
        "sont postérieures à toutes les autres : le modèle n'a jamais vu ces parties ni leurs patchs.",
        "",
        "## Ce qu'apporte chaque famille de variables (LightGBM non calibré, test)",
        "",
        md_table(["Variables", "Log loss", "Précision", *[f"Log loss {ph}" for _, _, ph in PHASES]],
                 [[r["label"], f4(r["overall"]["log_loss"]), f"{r['overall']['accuracy']:.1%}",
                   *(f4(r["phases"][ph]["log_loss"]) for _, _, ph in PHASES)] for r in ablation]),
        "",
        "État de jeu : économie, morts, structures, Mid-Boss, abandons. Objets : valeur des objets du "
        "magasin possédés, à la seconde. Rang : rang individuel avant le match, moyenne, maximum et minimum "
        f"par équipe. Draft : les {len(heroes)} héros, codés +1 chez Team0 et -1 chez Team1. Souls par héros : "
        "net worth de chaque héros au dernier instantané (+ chez Team0, - chez Team1) ; l'équipe a déjà ses "
        "souls dans l'état de jeu, ces variables disent qui les détient. Objets possédés : pour chacun des "
        f"{len(owned_ids)} objets de palier {OWNED_MIN_TIER} et plus, le nombre d'exemplaires chez Team0 moins chez Team1.",
        "",
        *souls_and_items_section(gains, wpa_souls_gain),
        *souls_value_section(souls_value, hero_names),
        "## Résultats du modèle complet sur le test",
        "",
        md_table(["Modèle", "Log loss", "Brier", "Précision", "ECE"],
                 [[name, f4(m["log_loss"]), f4(m["brier"]), f"{m['accuracy']:.1%}", f4(m["ece"])]
                  for name, m in overall.items()]),
        "",
        "Plus bas vaut mieux pour le log loss, le Brier et l'ECE (erreur de calibration). La régression "
        "logistique est entraînée sur un état toutes les 3 minutes, avec les interactions avec le temps.",
        "",
        "## Par phase de jeu",
        "",
        md_table(["Phase", "États", "Règle « plus riche »", "Logistique : log loss", "Logistique : précision",
                  "LightGBM calibré : log loss", "LightGBM calibré : précision"], by_band),
        "",
        "## Précision à minute fixe",
        "",
        md_table(["Minute", "Matchs", "Règle « plus riche »", "Logistique", "LightGBM calibré"], at_minute),
        "",
        "La règle « plus riche » compte une égalité de net worth (aucun instantané avant 3 min) comme un demi-point. "
        "À titre indicatif, Deadlock Power Curves annonce 72 % à 15 min et 82 % à 30 min. Ce chiffre n'est pas "
        "directement comparable : autres données, autre période, autres modes de jeu, chiffres auto-déclarés.",
        "",
        "## Calibration (LightGBM calibré, déciles de probabilité prédite)",
        "",
        md_table(["Probabilité prédite moyenne", "Taux de victoire observé", "États"],
                 [[f"{r.pred:.3f}", f"{r.obs:.3f}", f"{r.n:,}"] for r in reliability.itertuples()]),
        "",
        "## Importance des variables (LightGBM complet, part du gain)",
        "",
        md_table(["Famille", "Part du gain"], [[g, f"{v:.1%}"] for g, v in by_group.items()]),
        "",
        md_table([f"Variable (hors draft, les {TOP_FEATURES} premières)", "Part du gain"],
                 [[readable(k, hero_names, item_names), f"{v:.1%}"] for k, v in top.items()]),
        "",
        md_table(["Héros les plus utilisés par le modèle", "Part du gain"],
                 [[hero_names.get(int(k.removeprefix("hero_")), k), f"{v:.2%}"] for k, v in hero_gain.items()]),
        "",
    ]
    REPORT_PATH.write_text("\n".join(report), encoding="utf-8")
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - t_start:.0f} s)")
    for name, m in overall.items():
        print(f"  {name:22s} log loss {m['log_loss']:.4f}  Brier {m['brier']:.4f}  précision {m['accuracy']:.1%}  ECE {m['ece']:.4f}")


if __name__ == "__main__":
    main()
