"""Étude : ce que valent les sauvetages de Quantum Entanglement (Dynamo).

Le sort rend Dynamo et les alliés proches invulnérables 1,4 s (effet `modifier_void_sphere`, étiqueté
MODIFIER_STATE_INVULNERABLE dans les fichiers du jeu) et les téléporte. Un allié soustrait à une mort probable ne
produit aucun événement : son apport ne passe ni par les kills ni par les dégâts. On l'estime en trois temps :

1. Risque de mort. Un modèle (LightGBM) apprend, sur toutes les situations (joueur, seconde) de l'échantillon de
   kill_sharing_study.py, la probabilité de mourir dans les 10 s selon la santé, sa baisse sur 3 s, les adversaires
   et alliés proches et la minute de jeu. Validation sur des parties tenues à l'écart.
2. Lancers. Les démos extraites par demo_extract.py donnent chaque lancer et l'état de chaque joueur protégé juste
   avant ; le modèle donne son risque de mourir sans le sort.
3. Valeur. Morts évitées = risque sans le sort moins morts réelles dans les 10 s ; chacune vaut le gain moyen d'un
   kill à ce moment de la partie, selon le WPA du projet.

    WPA_DATA_DIR=data/joueurs python scripts/saves_study.py

Sorties : docs/etude-sauvetages.md, sans identifiant de partie ni de joueur ; le modèle de risque
(models/risque_mort.txt, local) et le gain moyen d'un kill par tranche de 5 minutes (docs/donnees/valeur-kill.csv),
que la page de revue (match_review.py) utilise pour repérer les sauvetages de chaque partie.
"""

import time
from datetime import datetime, timezone

import duckdb
import lightgbm as lgb
import numpy as np
import pandas as pd
from sklearn.metrics import log_loss, roc_auc_score

from kill_contribution import anchors, indexer
from lake import PROJECT_ROOT, data_dir, utf8_output
from match_metadata import load_raw, metadata_dir
from train_model import md_table

REPORT_PATH = PROJECT_ROOT / "docs" / "etude-sauvetages.md"
RISK_MODEL_PATH = PROJECT_ROOT / "models" / "risque_mort.txt"
KILL_VALUE_PATH = PROJECT_ROOT / "docs" / "donnees" / "valeur-kill.csv"
FEATURES = ["hp", "drop3", "enemies_near", "enemies_close", "allies_near", "minute"]
NEAR, CLOSE, HORIZON_S, DROP_S, STEP_S = 2300.0, 1000.0, 10, 3, 5  # mêmes définitions que demo_extract.py
SEED = 20261220


def situations(mi: dict) -> pd.DataFrame:
    """Une ligne par joueur vivant toutes les STEP_S secondes : variables du risque et mort dans les 10 s."""
    players = [p for p in mi["players"] if p["player_slot"] in {q["player_slot"] for q in mi["match_paths"]["paths"]}]
    paths = {q["player_slot"]: q for q in mi["match_paths"]["paths"]}
    res, duration = mi["match_paths"]["x_resolution"], mi["duration_s"]
    team = np.array([p["team"] for p in players])
    x = np.zeros((len(players), duration))
    y, hp, dies = np.zeros_like(x), np.zeros_like(x), np.zeros_like(x, dtype=bool)
    for k, p in enumerate(players):
        q = paths[p["player_slot"]]
        idx = indexer(anchors(p, q["health"], duration), len(q["health"]))
        ii = np.array([idx(t)[0] for t in range(duration)])
        x[k] = q["x_min"] + np.array(q["x_pos"])[ii] / res * (q["x_max"] - q["x_min"])
        y[k] = q["y_min"] + np.array(q["y_pos"])[ii] / res * (q["y_max"] - q["y_min"])
        hp[k] = np.array(q["health"])[ii]
        for d in p["death_details"]:
            dies[k, max(0, d["game_time_s"] - HORIZON_S):d["game_time_s"]] = True  # mort dans (t, t + 10]
    ts = np.arange(30, duration - HORIZON_S, STEP_S)
    dist = np.hypot(x[:, None, ts] - x[None, :, ts], y[:, None, ts] - y[None, :, ts])
    alive = hp[:, ts] > 0
    enemy = team[:, None] != team[None, :]
    ally = ~enemy & ~np.eye(len(players), dtype=bool)
    near = lambda mask, r: ((dist <= r) & mask[:, :, None] & alive[None, :, :]).sum(1)  # noqa: E731
    keep = alive & (hp[:, ts - DROP_S] > 0)
    _, t_idx = np.nonzero(keep)
    return pd.DataFrame({
        "match_id": mi["match_id"], "hp": hp[:, ts][keep], "drop3": (hp[:, ts - DROP_S] - hp[:, ts])[keep],
        "enemies_near": near(enemy, NEAR)[keep], "enemies_close": near(enemy, CLOSE)[keep],
        "allies_near": near(ally, NEAR)[keep], "minute": ts[t_idx] / 60.0, "dies_10s": dies[:, ts][keep]})


def kill_value_by_bin(con) -> pd.Series:
    """Gain moyen d'un kill par tranche de 5 minutes (la dernière regroupe 45 min et plus)."""
    return con.execute("""SELECT least(floor(t / 300), 9)::INT AS bin, avg(gain) AS v FROM wpa_event_values
                          WHERE kind = 'kill' GROUP BY 1 ORDER BY 1""").df().set_index("bin")["v"]


def main() -> None:
    utf8_output()
    start = time.monotonic()
    db = data_dir() / "partage" / "partage.duckdb"
    if not db.exists():
        raise SystemExit(f"{db} manquant : lancer d'abord scripts/kill_sharing_study.py.")
    con = duckdb.connect(str(db))
    if "risk_situations" not in {r[0] for r in con.execute("SHOW TABLES").fetchall()}:
        ids = [r[0] for r in con.execute("SELECT match_id FROM sample_ids ORDER BY 1").fetchall()]
        frames = [situations(load_raw(metadata_dir() / f"{m}.meta.raw")) for m in ids]
        con.register("risk_df", pd.concat(frames, ignore_index=True))
        con.execute("CREATE TABLE risk_situations AS SELECT * FROM risk_df")
        con.unregister("risk_df")
    df = con.execute("SELECT * FROM risk_situations").df()
    print(f"{len(df):,} situations ({time.monotonic() - start:.0f} s)")

    ids = df["match_id"].unique()
    test_ids = set(np.random.default_rng(SEED).choice(ids, size=len(ids) // 5, replace=False))
    test = df["match_id"].isin(test_ids).to_numpy()
    model = lgb.LGBMClassifier(n_estimators=400, learning_rate=0.05, num_leaves=63, min_child_samples=200,
                               random_state=SEED, verbose=-1)
    model.fit(df.loc[~test, FEATURES], df.loc[~test, "dies_10s"])
    p = model.predict_proba(df.loc[test, FEATURES])[:, 1]
    y = df.loc[test, "dies_10s"].to_numpy()
    quality = (log_loss(y, p), log_loss(y, np.full_like(p, y.mean())), roc_auc_score(y, p))
    held = df.loc[test].assign(p=p)
    danger = held[(held["hp"] < 40) & (held["enemies_near"] >= 1)]
    calib = danger.groupby(pd.cut(danger["p"], [0, .1, .2, .3, .4, .5, .6, .8, 1]), observed=True).agg(
        n=("p", "size"), predicted=("p", "mean"), observed=("dies_10s", "mean"))
    print(f"modèle de risque évalué ({time.monotonic() - start:.0f} s)")
    RISK_MODEL_PATH.parent.mkdir(parents=True, exist_ok=True)
    model.booster_.save_model(str(RISK_MODEL_PATH))
    value = kill_value_by_bin(con)
    KILL_VALUE_PATH.write_text("tranche_5min,debut_s,gain_moyen_kill\n" + "".join(
        f"{b},{300 * b},{v:.5f}\n" for b, v in value.items()), encoding="utf-8")

    demos = sorted((data_dir() / "demos").glob("*_qe.parquet"))
    if not demos:
        raise SystemExit("Aucun extrait de démo avec Quantum Entanglement : lancer scripts/demo_extract.py.")
    qe = pd.concat([duckdb.query(f"SELECT * FROM '{f.as_posix()}'").df().assign(game=k) for k, f in enumerate(demos)])
    qe["p_without"] = model.predict_proba(qe[FEATURES])[:, 1]
    qe["death_value"] = (qe["seconds"] // 300).clip(upper=9).astype(int).map(value)
    qe["avoided"] = qe["p_without"] - qe["dies_10s"].astype(float)
    qe["wpa"] = qe["avoided"] * qe["death_value"]
    casts = qe.groupby(["game", "seconds"]).ngroups
    write_report(len(df), len(ids), quality, calib, qe, len(demos), casts, value, time.monotonic() - start)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - start:.0f} s)")


def write_report(n_situations, n_matches, quality, calib, qe, n_games, casts, value, elapsed) -> None:
    fr = lambda v, d=1: f"{v:.{d}f}".replace(".", ",")  # noqa: E731
    rows = []
    for label, g in [("Alliés emmenés", qe[~qe["self"]]), ("Dynamo lui-même", qe[qe["self"]]), ("Total", qe)]:
        rows.append([label, len(g), f"{g['p_without'].sum():.1f}", f"{g['dies_10s'].sum():.0f}",
                     f"{g['avoided'].sum():+.1f}", f"{100 * g['wpa'].sum():+.1f}"])
    top = qe.sort_values("wpa", ascending=False).head(8)
    top_rows = [[f"{int(r['seconds'] // 60)}:{int(r['seconds'] % 60):02d}", "Dynamo" if r["self"] else "allié",
                 f"{r['hp']:.0f} %", f"{r['drop3']:.0f}", int(r["enemies_near"]), f"{100 * r['p_without']:.0f} %",
                 "oui" if r["dies_10s"] else "non", f"{100 * r['wpa']:+.1f}"] for _, r in top.iterrows()]
    lines = [
        "# Ce que valent les sauvetages de Quantum Entanglement", "",
        f"*Généré par `scripts/saves_study.py` le {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        "Ne pas modifier à la main : relancer le script.*", "",
        "## Le sort", "",
        "Quantum Entanglement téléporte Dynamo jusqu'à 10 m ; en lancement alternatif, il emmène les alliés à moins "
        "de 13 m. Pendant 1,4 s, les joueurs téléportés sont invulnérables et inciblables : l'effet appliqué, "
        "`modifier_void_sphere`, porte l'étiquette `MODIFIER_STATE_INVULNERABLE` dans les fichiers du jeu. Le sort "
        "restaure aussi l'endurance. Un allié soustrait à une mort probable ne produit aucun événement : son apport "
        "échappe au WPA des kills.", "",
        "## 1. Le risque de mort", "",
        f"Un modèle LightGBM estime la probabilité de mourir dans les 10 s à partir de la santé, de sa baisse sur 3 s, "
        f"des adversaires (à moins de 2,300 et 1,000 unités) et alliés (2,300) proches et de la minute de jeu. Il est "
        f"entraîné sur {n_situations:,} situations (une toutes les 5 s pour chaque joueur vivant) de "
        f"{n_matches:,} parties, et évalué sur 20 % des parties tenues à l'écart : log loss {quality[0]:.4f} (constante "
        f"{quality[1]:.4f}), AUC {quality[2]:.3f}.", "",
        "Calibration dans les situations dangereuses (santé sous 40 %, au moins un adversaire proche) :", "",
        md_table(["Risque prédit", "Situations", "Prédit", "Observé"],
                 [[str(b), f"{int(r['n']):,}", f"{r['predicted']:.3f}", f"{r['observed']:.3f}"] for b, r in calib.iterrows()]), "",
        "## 2. Les sauvetages", "",
        f"{casts} lancers dans {n_games} parties de démonstration (démos extraites avec `scripts/demo_extract.py`). Pour "
        "chaque joueur protégé : risque de mourir dans les 10 s sans le sort (modèle, état juste avant le lancer), "
        "morts réelles dans les 10 s, et morts évitées valorisées au gain moyen d'un kill à ce moment de la partie "
        f"(+{fr(100 * value.iloc[0])} point{'s' if 100 * value.iloc[0] >= 2 else ''} de probabilité de victoire "
        f"avant 5 min, +{fr(100 * value.iloc[-1])} points après 45 min).", "",
        md_table(["Joueurs protégés", "Cas", "Morts attendues sans le sort", "Morts réelles", "Morts évitées",
                  "WPA (points de %)"], rows), "",
        f"Soit {fr(100 * qe['wpa'].sum() / n_games)} points de probabilité de victoire par partie. Les cas les plus "
        "décisifs :", "",
        md_table(["Instant", "Protégé", "Santé", "Santé perdue en 3 s (points)", "Adversaires proches", "Risque sans le sort",
                  "Mort dans les 10 s", "WPA"], top_rows), "",
        "## Limites", "",
        "- **Très peu de parties** : le chiffre est une démonstration de la méthode, pas une estimation stable. Les "
        "lancers ne figurent que dans les démos (environ 300 Mo chacune).",
        "- **Le modèle ne voit que l'état observable.** Dynamo lance souvent le sort parce qu'il voit venir un danger "
        "absent des données (une capacité ultime adverse, par exemple) : le risque réel était alors plus élevé, et "
        "l'estimation est prudente. À l'inverse, certains alliés auraient pu fuir seuls ; le modèle en tient compte "
        "en moyenne.",
        "- **Un sauvetage vaut une mort évitée**, au gain moyen d'un kill. Celui qui retourne un combat d'équipe vaut "
        "probablement plus.",
        "- **Le sort sert aussi à engager** : les morts qui suivent un lancer comptent contre lui.", "",
        f"*Calcul : {elapsed:.0f} s.*", "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
