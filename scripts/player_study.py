"""Étude : le WPA d'un joueur reflète-t-il son niveau ?

Les données sont toutes les parties classées d'une période que le modèle n'a pas vue à l'entraînement,
dans une base à part pour ne pas toucher à l'échantillon principal :

    $env:WPA_DATA_DIR = "data/joueurs"      # PowerShell ; en bash : export WPA_DATA_DIR=data/joueurs
    python scripts/ingest_sample.py --since 2026-12-07 --until 2026-12-16 --all
    python scripts/build_tables.py --no-grid
    python scripts/player_study.py

1. WPA de chaque partie, jour par jour, par le même calcul que compute_wpa.py. Le gain d'un kill est
   partagé selon trois règles : tueur et assistants à égalité (règle du projet), tueur compté double,
   tueur seul. Chaque jour est calculé dans un processus neuf (environ 6 min) et gardé dans la base :
   un jour déjà calculé n'est pas refait.
2. Stabilité : la variance d'une mesure se partage entre joueurs (ce qui les distingue durablement) et
   d'une partie à l'autre chez un même joueur (le bruit). On en tire la fiabilité d'une seule partie et
   le nombre de parties nécessaires pour une fiabilité de 0,8. La corrélation entre les parties paires
   et impaires de chaque joueur le vérifie sans modèle.
3. Valeur prédictive : pour chaque partie des derniers jours, chaque joueur est résumé par sa moyenne
   sur ses parties précédentes, rapprochée de la moyenne générale quand il en a peu. On somme par
   équipe et on mesure si l'écart entre équipes améliore la prédiction du vainqueur au-delà de la
   probabilité de départ du modèle, qui connaît déjà le draft et les rangs.

Toutes les mesures sont corrigées du héros joué (écart à la moyenne du héros) : on cherche le niveau du
joueur, pas la force de ses héros.

Sortie : docs/etude-joueurs.md, qui ne contient que des agrégats (aucun identifiant de joueur).
"""

import argparse
import math
import multiprocessing
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import duckdb
import matplotlib
import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter  # noqa: E402

from build_tables import DB_PATH
from compute_wpa import load_wpa_model, run_wpa
from lake import PROJECT_ROOT, utf8_output
from train_model import md_table

REPORT_PATH = PROJECT_ROOT / "docs" / "etude-joueurs.md"
FIGURE_PATH = PROJECT_ROOT / "docs" / "img" / "etude-joueurs.png"
MIN_GAMES_SPLIT = 20  # parties minimum pour la corrélation entre parties paires et impaires
TARGET_RELIABILITY = 0.8

# Mesures comparées : colonne de etude_parties -> libellé.
METRICS = {
    "wpa_partage": "WPA, tueur et assistants à égalité (règle du projet)",
    "wpa_tueur_x2": "WPA, le tueur compte double",
    "wpa_tueur": "WPA, tueur seul",
    "kad": "Kills + assistances − morts",
    "part_souls": "Part des souls de l'équipe",
    "victoire": "Victoires",
}
SHORT_LABELS = {
    "wpa_partage": "WPA, à égalité (projet)",
    "wpa_tueur_x2": "WPA, tueur compté double",
    "wpa_tueur": "WPA, tueur seul",
    "kad": "Kills + assistances − morts",
    "part_souls": "Part des souls de l'équipe",
    "victoire": "Victoires",
}
# Palette de référence (fond clair), comme plot_wpa_example.py.
SERIES, SURFACE, INK, INK_2, GRID, AXIS = "#257de0", "#ffffff", "#191919", "#666666", "#e7e7e7", "#c2c2c2"
# Composantes du WPA (règle du projet) : laquelle porte le signal ? Un joueur qui abandonne souvent
# recommence sans doute : cela prédit ses défaites sans rien dire de son niveau de jeu.
COMPONENTS = {
    "wpa_offense": "Kills et assistances",
    "wpa_deaths": "Morts",
    "wpa_structures": "Structures détruites",
    "wpa_abandon": "Abandons",
    "wpa_sans_abandon": "WPA hors abandons",
}
# Combinaisons testées en plus de chaque mesure seule : le WPA apporte-t-il quelque chose aux victoires ?
COMBINATIONS = {
    "Victoires + WPA (règle du projet)": ["victoire", "wpa_partage"],
    "Victoires + WPA (tueur seul)": ["victoire", "wpa_tueur"],
}

# Une ligne par joueur et par partie, à partir des tables wpa_* d'un calcul. Le gain d'un kill est
# repartagé selon deux autres règles. wpa_kill_shares donne la part s du tueur (poids 1) : la somme des
# poids des assistants vaut W = (1 - s) / s. Avec un poids K pour le tueur, il reçoit K / (K + W), et un
# assistant de part a reçoit a / (s (K + W)).
PLAYER_MATCH_SQL = """
WITH ks AS (
    SELECT event_id, player_slot, is_killer, share,
           max(CASE WHEN is_killer THEN share END) OVER (PARTITION BY event_id) AS s
    FROM wpa_kill_shares
),
offense AS (
    SELECT ev.match_id, ks.player_slot,
           sum(ev.gain * ks.share) AS off_1,
           sum(ev.gain * CASE WHEN ks.is_killer THEN 2 / (2 + (1 - ks.s) / ks.s)
                              ELSE ks.share / (ks.s * (2 + (1 - ks.s) / ks.s)) END) AS off_2,
           sum(ev.gain * ks.is_killer::INT) AS off_killer
    FROM wpa_event_values ev JOIN ks ON ks.event_id = ev.event_id
    GROUP BY ALL
)
SELECT wp.match_id, wp.player_slot, wp.team, wp.hero_id, p.account_id, wp.won,
       wp.kills, wp.deaths, wp.assists,
       p.final_net_worth::DOUBLE / nullif(sum(p.final_net_worth) OVER (PARTITION BY wp.match_id, wp.team), 0) AS part_souls,
       wp.wpa_kills, wp.wpa_assists, wp.wpa_deaths, wp.wpa_structures, wp.wpa_abandon,
       wp.wpa_individual AS wpa_partage,
       wp.wpa_individual - coalesce(o.off_1, 0) + coalesce(o.off_2, 0) AS wpa_tueur_x2,
       wp.wpa_individual - coalesce(o.off_1, 0) + coalesce(o.off_killer, 0) AS wpa_tueur
FROM wpa_players wp
JOIN players p ON p.match_id = wp.match_id AND p.player_slot = wp.player_slot
LEFT JOIN offense o ON o.match_id = wp.match_id AND o.player_slot = wp.player_slot
"""

MATCHES_SQL = """
SELECT s.match_id, m.start_time, s.team0_won, w.wp AS wp0
FROM wpa_scope s
JOIN matches m USING (match_id)
JOIN wpa_wp w ON w.match_id = s.match_id AND w.t = 0
"""


# --- 1. WPA jour par jour -------------------------------------------------------------------------

def collect_day(db_path: str, day: str) -> tuple[int, int]:
    """Calcule le WPA d'un jour et l'ajoute aux tables de l'étude. Renvoie (matchs, états)."""
    model = load_wpa_model()
    with duckdb.connect(db_path) as con:
        # Hors d'un terminal interactif, DuckDB écrirait ses barres de progression dans le journal. Réglé après
        # l'ouverture : passé en option de connexion, DuckDB 1.5 le refuse parfois (« global option »).
        con.execute("SET enable_progress_bar = false")
        n_states = run_wpa(con, model, [day], verbose=False)
        # Les tables prennent le schéma des requêtes, qui lisent les tables wpa_* du calcul.
        con.execute(f"CREATE TABLE IF NOT EXISTS etude_parties AS {PLAYER_MATCH_SQL} LIMIT 0")
        con.execute(f"CREATE TABLE IF NOT EXISTS etude_matchs AS {MATCHES_SQL} LIMIT 0")
        con.execute("BEGIN TRANSACTION")
        con.execute(f"INSERT INTO etude_parties {PLAYER_MATCH_SQL}")
        con.execute(f"INSERT INTO etude_matchs {MATCHES_SQL}")
        con.execute("INSERT INTO etude_jours VALUES (?)", [day])
        con.execute("COMMIT")
        n = con.execute("SELECT count(*) FROM wpa_scope").fetchone()[0]
    return n, n_states


def collect(db_path: Path, days: list[str]) -> None:
    """Remplit etude_parties et etude_matchs, un jour à la fois. Un jour déjà collecté est sauté.

    Chaque jour est calculé dans un processus neuf. Dans un même processus, le deuxième jour prend
    près de trois fois plus de temps que le premier (912 s contre 327 s), et le troisième plus de
    25 min, même en rouvrant la connexion à chaque jour.
    """
    with duckdb.connect(str(db_path)) as con:
        con.execute("CREATE TABLE IF NOT EXISTS etude_jours (day DATE PRIMARY KEY)")
        done = {str(r[0]) for r in con.execute("SELECT day FROM etude_jours").fetchall()}
    for day in days:
        if day in done:
            print(f"{day} : déjà calculé")
            continue
        start = time.monotonic()
        with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
            n, n_states = pool.submit(collect_day, str(db_path), day).result()
        print(f"{day} : {n:,} matchs, {n_states:,} états, {time.monotonic() - start:.0f} s")


# --- 2. Stabilité ---------------------------------------------------------------------------------

def variance_components(values: pd.Series, groups: pd.Series) -> tuple[float, float]:
    """(variance entre joueurs, variance d'une partie à l'autre) d'une mesure.

    Méthode des moments de l'analyse de variance à un facteur, valable pour des groupes de tailles
    inégales. La variance entre joueurs est ramenée à 0 si l'estimation est négative.
    """
    df = pd.DataFrame({"x": values.to_numpy(), "g": groups.to_numpy()})
    by = df.groupby("g")["x"]
    n = by.size()
    total, k = len(df), len(n)
    ms_within = ((df["x"] - by.transform("mean")) ** 2).sum() / (total - k)
    ms_between = (n * (by.mean() - df["x"].mean()) ** 2).sum() / (k - 1)
    n0 = (total - (n ** 2).sum() / total) / (k - 1)
    return max((ms_between - ms_within) / n0, 0.0), ms_within


def games_for(reliability: float, var_between: float, var_within: float) -> float:
    """Parties nécessaires pour que la moyenne d'un joueur atteigne la fiabilité visée (Spearman-Brown)."""
    if var_between <= 0:
        return math.inf
    return reliability / (1 - reliability) * var_within / var_between


def split_half(df: pd.DataFrame, metric: str) -> tuple[float, int]:
    """Corrélation, entre joueurs, de la moyenne sur les parties paires et sur les parties impaires.

    `df` doit être trié par joueur puis par date ; seuls les joueurs d'au moins MIN_GAMES_SPLIT parties
    comptent.
    """
    rank = df.groupby("account_id").cumcount()
    counts = df.groupby("account_id")["match_id"].transform("size")
    sub = df.assign(half=rank % 2)[counts >= MIN_GAMES_SPLIT]
    halves = sub.pivot_table(index="account_id", columns="half", values=metric, aggfunc="mean")
    return float(halves[0].corr(halves[1])), len(halves)


def fisher_ci(r: float, n: int) -> tuple[float, float]:
    z, se = math.atanh(r), 1 / math.sqrt(n - 3)
    return math.tanh(z - 1.96 * se), math.tanh(z + 1.96 * se)


# --- 3. Valeur prédictive -------------------------------------------------------------------------

def prior_skill(df: pd.DataFrame, metric: str, m: float) -> pd.Series:
    """Niveau estimé de chaque joueur avant chaque partie, d'après ses seules parties précédentes.

    `df` doit être trié par joueur puis par date, et la mesure centrée sur 0 (moyenne générale). La
    moyenne des parties précédentes est rapprochée de 0 d'autant plus que le joueur en a peu :
    somme / (n + m), avec m = variance d'une partie à l'autre / variance entre joueurs. La première
    partie d'un joueur vaut donc 0.
    """
    by = df.groupby("account_id")[metric]
    previous_sum = by.cumsum() - df[metric]
    previous_n = by.cumcount()
    return previous_sum / (previous_n + m)


def team_difference(df: pd.DataFrame, values: pd.Series) -> pd.Series:
    """Somme des valeurs des joueurs de Team0 moins celle des joueurs de Team1, par match."""
    sign = np.where(df["team"] == "Team0", 1.0, -1.0)
    return (values * sign).groupby(df["match_id"]).sum()


def cross_validated(features: pd.DataFrame, y: pd.Series, folds: pd.Series) -> np.ndarray:
    """Probabilités hors échantillon d'une régression logistique, un pli par jour."""
    out = np.empty(len(y))
    for fold in folds.unique():
        train, test = (folds != fold).to_numpy(), (folds == fold).to_numpy()
        clf = make_pipeline(StandardScaler(), LogisticRegression(C=1e6, max_iter=1000)).fit(features[train], y[train])
        out[test] = clf.predict_proba(features[test])[:, 1]
    return out


def mean_ci(values: np.ndarray) -> float:
    """Demi-largeur de l'intervalle de confiance à 95 % d'une moyenne."""
    return 1.96 * values.std(ddof=1) / math.sqrt(len(values))


def per_match_log_loss(y: np.ndarray, p: np.ndarray) -> np.ndarray:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return -(y * np.log(p) + (1 - y) * np.log(1 - p))


# --- Figure ----------------------------------------------------------------------------------------

def plot_summary(stability: dict, prediction: dict, n_eval: int) -> None:
    """Deux panneaux par mesure : parties nécessaires pour la fiabilité visée, gain de prédiction."""
    keys = list(METRICS)[::-1]  # matplotlib place la première barre en bas
    labels = [SHORT_LABELS[k] for k in keys]
    games = [stability[k][2] for k in keys]
    gains = [prediction[k][0] * 1000 for k in keys]
    errors = [prediction[k][1] * 1000 for k in keys]
    target = f"{TARGET_RELIABILITY:.1f}".replace(".", ",")

    fig, (left, right) = plt.subplots(1, 2, figsize=(10.5, 4.6), sharey=True)
    fig.subplots_adjust(left=0.205, right=0.975, top=0.72, bottom=0.08, wspace=0.12)
    y = np.arange(len(keys))
    finite = [g if math.isfinite(g) else 0 for g in games]
    left.barh(y, finite, height=0.56, color=SERIES)
    for yi, g in zip(y, games):
        left.text((g if math.isfinite(g) else 0) + max(finite) * 0.015, yi,
                  f"{g:,.0f}".replace(",", " ") if math.isfinite(g) else "jamais",
                  va="center", ha="left", fontsize=9, color=INK)
    left.set_xlim(0, max(finite) * 1.15)
    left.set_title(f"Parties nécessaires pour juger un joueur\n(fiabilité {target} ; moins = mieux)",
                   loc="left", fontsize=9.5, color=INK, pad=10)

    right.barh(y, gains, height=0.56, color=SERIES)
    right.errorbar(gains, y, xerr=errors, fmt="none", ecolor=INK_2, elinewidth=1, capsize=3)
    for yi, g, e in zip(y, gains, errors):
        right.text(max(g + e, 0) + max(gains) * 0.03, yi, f"{g:+.1f}".replace(".", ","), va="center", ha="left",
                   fontsize=9, color=INK)
    right.axvline(0, color=AXIS, linewidth=0.8)
    right.set_xlim(min(0, min(g - e for g, e in zip(gains, errors))) * 1.2, max(g + e for g, e in zip(gains, errors)) * 1.2)
    right.xaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:g}".replace(".", ",")))
    right.set_title("Gain de prédiction du vainqueur grâce au passé des joueurs\n"
                    "(log loss × 1 000, IC 95 % ; plus = mieux)", loc="left", fontsize=9.5, color=INK, pad=10)

    left.set_yticks(y, labels)
    for ax in (left, right):
        ax.grid(axis="x", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(AXIS)
        ax.tick_params(colors=INK_2, labelsize=9, length=0)
    left.tick_params(axis="y", colors=INK)
    fig.text(0.012, 0.955, "Le WPA d'un joueur : ce qu'il dit de son niveau", fontsize=13, color=INK,
             fontweight="bold", va="top")
    n_text = f"{n_eval:,}".replace(",", " ")
    fig.text(0.012, 0.885, f"Mesures corrigées du héros joué · prédiction de {n_text} parties classées, au-delà "
             "du draft et des rangs", fontsize=9, color=INK_2, va="top")
    FIGURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURE_PATH, dpi=150, facecolor=SURFACE)
    plt.close(fig)


# --- Rapport --------------------------------------------------------------------------------------

def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="2026-12-07", help="premier jour étudié (AAAA-MM-JJ)")
    parser.add_argument("--until", default="2026-12-16", help="jour de fin, exclu")
    parser.add_argument("--eval-from", default="2026-12-11",
                        help="premier jour où l'on prédit le vainqueur ; les jours d'avant servent d'historique")
    args = parser.parse_args()
    t_start = time.monotonic()

    model = load_wpa_model()
    first, last = date.fromisoformat(args.since), date.fromisoformat(args.until)
    days = [str(first + timedelta(d)) for d in range((last - first).days)]
    test_days = set(model["splits"]["test"])
    if min(days) < min(test_days):
        raise SystemExit(f"La période commence avant les journées de test du modèle ({min(test_days)}) : "
                         "le modèle aurait vu ces parties à l'entraînement.")

    with duckdb.connect(str(DB_PATH)) as con:
        present = {str(r[0]) for r in con.execute("SELECT DISTINCT start_time::DATE FROM matches").fetchall()}
    missing = [d for d in days if d not in present]
    if missing:
        raise SystemExit(f"Jours absents de {DB_PATH} : {missing}. Voir le mode d'emploi en tête du script.")
    collect(DB_PATH, days)
    print(f"WPA calculé ({time.monotonic() - t_start:.0f} s)")

    con = duckdb.connect(str(DB_PATH), read_only=True)

    df = con.execute(f"""
        SELECT e.*, m.start_time, m.start_time::DATE AS day
        FROM etude_parties e JOIN etude_matchs m USING (match_id)
        WHERE m.start_time::DATE BETWEEN DATE '{days[0]}' AND DATE '{days[-1]}'
        ORDER BY e.account_id, m.start_time, e.match_id""").df()
    matches = con.execute(f"""
        SELECT match_id, start_time::DATE AS day, team0_won::INT AS y, wp0 FROM etude_matchs
        WHERE start_time::DATE BETWEEN DATE '{days[0]}' AND DATE '{days[-1]}'""").df().set_index("match_id")
    df["day"], matches["day"] = pd.to_datetime(df["day"]), pd.to_datetime(matches["day"])
    # Les compteurs sont des entiers non signés : convertir avant de soustraire, sinon la différence déborde.
    df["kad"] = df["kills"].astype(float) + df["assists"].astype(float) - df["deaths"].astype(float)
    df["victoire"] = df["won"].astype(float)
    df["part_souls"] = df["part_souls"].fillna(1 / 6)
    df["wpa_offense"] = df["wpa_kills"] + df["wpa_assists"]
    df["wpa_sans_abandon"] = df["wpa_partage"] - df["wpa_abandon"]
    measures = {**METRICS, **COMPONENTS}

    # Correction du héros : écart à la moyenne de tous les joueurs du même héros sur la période.
    for k in measures:
        df[f"{k}_adj"] = df[k] - df.groupby("hero_id")[k].transform("mean")

    games = df.groupby("account_id").size()
    stability, shrink = {}, {}
    multi = df[df["account_id"].map(games) >= 2]
    for k in measures:
        vb, vw = variance_components(multi[f"{k}_adj"], multi["account_id"])
        vb_raw, vw_raw = variance_components(multi[k], multi["account_id"])
        r, n_players = split_half(df, f"{k}_adj")
        shrink[k] = vw / vb if vb > 0 else math.inf
        stability[k] = (vb / (vb + vw), vb_raw / (vb_raw + vw_raw), games_for(TARGET_RELIABILITY, vb, vw),
                        r, fisher_ci(r, n_players))
    n_split = split_half(df, "victoire_adj")[1]
    print(f"Stabilité calculée ({time.monotonic() - t_start:.0f} s)")

    # Valeur prédictive, sur les parties à partir de --eval-from.
    evaluated = matches[matches["day"] >= pd.Timestamp(args.eval_from)].copy()
    y, folds = evaluated["y"], evaluated["day"].dt.strftime("%Y-%m-%d")
    if folds.nunique() < 2:
        raise SystemExit("Il faut au moins deux jours à prédire (validation croisée par jour) : avancer --eval-from.")
    base = pd.DataFrame({"logit_wp0": np.log(evaluated["wp0"] / (1 - evaluated["wp0"]))}, index=evaluated.index)
    p_base = cross_validated(base, y, folds)
    ll_base = per_match_log_loss(y.to_numpy(), p_base)
    diffs = {}
    for k in measures:
        skill = prior_skill(df, f"{k}_adj", shrink[k]) if math.isfinite(shrink[k]) else df[f"{k}_adj"] * 0
        diffs[k] = team_difference(df, skill).reindex(evaluated.index)
    history = df.assign(n_prev=df.groupby("account_id").cumcount())
    history = history[history["match_id"].isin(evaluated.index)]

    prediction, gains = {}, {}
    for name, keys in [*((k, [k]) for k in measures), *COMBINATIONS.items()]:
        features = base.assign(**{k: diffs[k] for k in keys})
        p = cross_validated(features, y, folds)
        gains[name] = ll_base - per_match_log_loss(y.to_numpy(), p)
        prediction[name] = (gains[name].mean(), mean_ci(gains[name]),
                            ((p > 0.5) == y).mean() - ((p_base > 0.5) == y).mean())
    print(f"Prédiction évaluée ({time.monotonic() - t_start:.0f} s)")

    # Les joueurs qui gagnent le plus par leurs kills perdent-ils aussi le plus en mourant ?
    regulars = df[df["account_id"].map(games) >= MIN_GAMES_SPLIT].groupby("account_id")
    style_corr = regulars["wpa_offense_adj"].mean().corr(regulars["wpa_deaths_adj"].mean())

    plot_summary(stability, prediction, len(evaluated))
    write_report(df, matches, evaluated, history, stability, n_split, prediction, gains, style_corr, ll_base,
                 p_base, y, args, time.monotonic() - t_start)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - t_start:.0f} s)")


# Paires comparées partie par partie : (mesure, référence).
PAIRED = [("wpa_tueur", "wpa_partage"), ("wpa_tueur_x2", "wpa_partage"), ("wpa_tueur", "kad"),
          ("wpa_tueur", "part_souls"), ("wpa_partage", "kad")]


def write_report(df, matches, evaluated, history, stability, n_split, prediction, gains, style_corr, ll_base,
                 p_base, y, args, elapsed: float) -> None:
    games = df.groupby("account_id").size()
    fmt_games = lambda v: "jamais" if not math.isfinite(v) else f"{v:,.0f}"  # noqa: E731
    fr = lambda v, d=1: f"{v:.{d}f}".replace(".", ",")  # noqa: E731  nombre dans une phrase
    target = fr(TARGET_RELIABILITY)
    pred_row = lambda label, g, ci, acc: [label, f"{g * 1000:+.2f}", f"± {ci * 1000:.2f}",  # noqa: E731
                                          f"{acc:+.2%}".replace("%", " pt")]
    paired_rows = [[f"{SHORT_LABELS[a]} − {SHORT_LABELS[b]}", f"{(gains[a] - gains[b]).mean() * 1000:+.2f}",
                    f"± {mean_ci(gains[a] - gains[b]) * 1000:.2f}"] for a, b in PAIRED]
    report = [
        "# Le WPA d'un joueur reflète-t-il son niveau ?",
        "",
        f"*Généré par `scripts/player_study.py` le {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        "Ne pas modifier à la main : relancer le script.*",
        "",
        "## Données",
        "",
        f"- **{len(matches):,} parties classées**, soit toutes celles du lac de données du "
        f"{matches['day'].min():%Y-%m-%d} au {matches['day'].max():%Y-%m-%d}. Le modèle n'a vu aucune de ces "
        "journées à l'entraînement.",
        f"- **{len(games):,} joueurs** : {(games >= 10).sum():,} ont au moins 10 parties, "
        f"{(games >= MIN_GAMES_SPLIT).sum():,} au moins {MIN_GAMES_SPLIT}, {(games >= 50).sum():,} au moins 50 "
        f"(médiane : {games.median():.0f} partie{'s' if games.median() > 1 else ''}).",
        "- Chaque mesure est corrigée du héros joué : on retire la moyenne de tous les joueurs de ce héros "
        "sur la période.",
        "",
        "## 1. Stabilité : un joueur garde-t-il le même score d'une partie à l'autre ?",
        "",
        "La **fiabilité d'une partie** est la part de la variance d'une mesure qui distingue durablement les "
        "joueurs ; le reste est le bruit d'une partie à l'autre. Elle donne le nombre de parties nécessaires "
        f"pour que la moyenne d'un joueur atteigne une fiabilité de {target}. La dernière "
        f"colonne le vérifie sans modèle sur les {n_split:,} joueurs d'au moins {MIN_GAMES_SPLIT} parties : "
        "corrélation entre leur moyenne sur les parties paires et sur les parties impaires.",
        "",
        md_table(["Mesure", "Fiabilité d'une partie", "Sans correction du héros", f"Parties pour {target}",
                  "Paires / impaires (IC 95 %)"],
                 [[METRICS[k], f"{icc:.3f}", f"{icc_raw:.3f}", fmt_games(n), f"{r:.2f} ({lo:.2f} à {hi:.2f})"]
                  for k, (icc, icc_raw, n, r, (lo, hi)) in stability.items() if k in METRICS]),
        "",
        "## 2. Valeur prédictive : le passé des 12 joueurs aide-t-il à prédire le vainqueur ?",
        "",
        f"On prédit le vainqueur des **{len(evaluated):,} parties** jouées à partir du {args.eval_from}. "
        "Chaque joueur est résumé par sa moyenne sur ses parties précédentes de la période, rapprochée de la "
        "moyenne générale quand il en a peu ; on somme par équipe. La référence est la probabilité de départ "
        "du modèle, qui connaît déjà le draft et les rangs : le gain mesure ce que l'historique apprend en "
        "plus. Validation croisée par jour.",
        "",
        f"- Les joueurs de ces parties avaient en moyenne {fr(history['n_prev'].mean())} parties antérieures "
        f"dans la période ; {(history['n_prev'] == 0).mean():.0%} n'en avaient aucune.",
        f"- Référence : log loss {ll_base.mean():.4f}, précision {((p_base > 0.5) == y).mean():.1%}.",
        "",
        md_table(["Historique des joueurs", "Gain de log loss (× 1 000)", "IC 95 %", "Gain de précision"],
                 [pred_row(METRICS.get(name, name), *prediction[name]) for name in [*METRICS, *COMBINATIONS]]),
        "",
        "Les intervalles ci-dessus portent sur l'écart à la référence. Pour comparer deux mesures entre elles, "
        "l'écart est calculé partie par partie :",
        "",
        md_table(["Écart de gain", "Log loss (× 1 000)", "IC 95 %"], paired_rows),
        "",
        "## 3. Quelle composante du WPA porte le signal ?",
        "",
        "Mêmes calculs pour chaque composante du WPA individuel (règle du projet), corrigée du héros.",
        "",
        f"Les moyennes par joueur de la composante kills et assistances et de la composante morts sont corrélées "
        f"à {fr(style_corr, 2)} (joueurs d'au moins {MIN_GAMES_SPLIT} parties)"
        + (" : ceux qui gagnent le plus par leurs kills perdent aussi le plus en mourant." if style_corr < -0.2
           else "."),
        "",
        md_table(["Composante", "Fiabilité d'une partie", "Gain de log loss (× 1 000)", "IC 95 %", "Gain de précision"],
                 [[*pred_row(label, *prediction[k])[:1], f"{stability[k][0]:.3f}", *pred_row(label, *prediction[k])[1:]]
                  for k, label in COMPONENTS.items()]),
        "",
        f"*Calcul : {elapsed:.0f} s.*",
        "",
    ]
    REPORT_PATH.write_text("\n".join(report), encoding="utf-8")


if __name__ == "__main__":
    main()
