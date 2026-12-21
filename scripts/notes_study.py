"""Étude : les notes de coach de la revue mesurent-elles quelque chose ?

La revue d'une partie (match_review.py) donne à chaque joueur au plus trois points à garder et trois à travailler,
selon des seuils fixés à la main (review_macro.py). On éprouve ici les 17 notes qui ne demandent pas la démo de la
partie, sur les parties de l'étude du partage des kills (kill_sharing_study.py : des joueurs réguliers tirés au
hasard et toutes leurs parties), dont les métadonnées sont déjà téléchargées. La revue de chaque partie est refaite
sans démo, avec le code de la page. Pour chaque note :

1. Fréquence : part des joueurs pour qui elle se déclenche. Une note qui sort pour un joueur sur trois ne
   distingue personne.
2. Constance : la mesure derrière la note, corrigée du héros, est-elle propre au joueur ? Fiabilité d'une partie
   (part de la variance due au joueur), parties nécessaires pour une moyenne fiable à 0,8, et corrélation entre les
   parties paires et impaires des joueurs réguliers.
3. Lien avec la victoire : quand la note se déclenche, l'équipe du joueur gagne-t-elle plus ou moins souvent que ne
   le prévoit le modèle au début de la partie (composition et rangs) ? Pour les notes connues à 10 ou 20 minutes,
   aussi par rapport à la prévision du modèle à cet instant. Une note mesurée sur toute la partie (temps mort, souls
   perdues…) suit en partie le résultat : son écart mêle cause et conséquence.

    WPA_DATA_DIR=data/joueurs python scripts/notes_study.py [--recalculer]

Sorties : data/joueurs/notes/mesures.parquet (local : identifiants de compte) et docs/etude-notes.md (agrégats, sans
identifiant de partie ni de joueur). Les seuils viennent de review_macro.py : après un changement, relancer le
script sans --recalculer suffit.
"""

import argparse
import math
import multiprocessing
import os
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from datetime import datetime, timezone

import duckdb
import numpy as np
import pandas as pd

import review_macro as rx
from lake import PROJECT_ROOT, data_dir, utf8_output
from player_study import MIN_GAMES_SPLIT, fisher_ci, games_for, split_half, variance_components
from train_model import md_table

REPORT_PATH = PROJECT_ROOT / "docs" / "etude-notes.md"
WORKERS = max(1, (os.cpu_count() or 2) - 2)
CHUNK = 20
BOOTSTRAP = 1000
MIN_FLAGGED = 50       # écart à la prévision calculé sur au moins 50 joueurs signalés
SEED = 20261221

# Notes sans démo : code, mesure, intitulé, instant où la note est connue (None : toute la partie).
NOTES = [
    ("lane_won", "lane_gap", "Voie gagnée à 10 min", 600),
    ("lane_lost", "lane_gap", "Voie perdue à 10 min", 600),
    ("farm_high", "farm_ratio", "Farm au-dessus du héros", 1200),
    ("farm_low", "farm_ratio", "Farm en dessous du héros", 1200),
    ("spike_early", "t4_gap", "Premier objet de palier 4 en avance", None),
    ("spike_late", "t4_gap", "Premier objet de palier 4 en retard", None),
    ("aim_high", "aim_gap", "Précision au tir au-dessus du héros", None),
    ("aim_low", "aim_gap", "Précision au tir en dessous du héros", None),
    ("multikill", "multikill", "Multi-kill", None),
    ("isolated_deaths", "isolated", "Morts isolées", None),
    ("objective_while_dead", "lost_soon", "Morts suivies d'un objectif perdu", None),
    ("souls_lost", "lost_share", "Souls perdues à la mort", None),
    ("dead_time", "dead_share", "Temps mort", None),
    ("absent_fights", "away_share", "Absent des combats d'équipe", None),
    ("present_fights", "present_share", "Présent aux combats d'équipe", None),
    ("ganks_won", "ganks_won", "Ganks gagnés", None),
    ("ganks_lost", "ganks_lost", "Ganks perdus", None),
]
MEASURES = {
    "lane_gap": "Écart de souls de sa voie à 10 min", "farm_ratio": "Farm : écart relatif à la médiane du héros",
    "t4_gap": "Premier objet de palier 4 : écart à la médiane (s)", "aim_gap": "Précision : écart à la médiane du héros",
    "multikill": "Plus long multi-kill", "isolated": "Morts isolées", "lost_soon": "Morts suivies d'un objectif perdu",
    "lost_share": "Souls perdues / net worth final", "dead_share": "Part de la partie passée mort",
    "away_share": "Part des combats d'équipe manqués", "present_share": "Part des combats d'équipe joués",
    "ganks_won": "Ganks gagnés avant 10 min", "ganks_lost": "Ganks perdus avant 10 min",
}


REMOVED = {"absent_fights": "les équipes des joueurs signalés ne gagnent pas moins que prévu",
           "ganks_lost": "rare, et ne revient pas d'une moitié des parties d'un joueur à l'autre"}


def fires_before(row: pd.DataFrame) -> pd.DataFrame:
    """Les notes avec les seuils d'avant l'étude (fixés à la main)."""
    away = row["away_share"] >= 0.4
    return pd.DataFrame({
        "lane_won": row["lane_gap"] >= 1000, "lane_lost": row["lane_gap"] <= -1000,
        "farm_high": row["farm_pos"] >= 1, "farm_low": row["farm_pos"] <= 0,
        "spike_early": row["t4_gap"] <= -120, "spike_late": row["t4_gap"] >= 180,
        "aim_high": row["aim_gap"] >= 0.05, "aim_low": row["aim_gap"] <= -0.05,
        "multikill": row["multikill"] >= 2, "isolated_deaths": row["isolated"] >= 2,
        "objective_while_dead": row["lost_soon"] >= 2,
        "souls_lost": (row["lost_share"] >= 0.08) & (row["lost_share"] > 0), "dead_time": row["dead_share"] >= 0.15,
        "absent_fights": away, "present_fights": ~away & (row["present_share"] >= 0.8),
        "ganks_won": row["ganks_won"] >= 2, "ganks_lost": row["ganks_lost"] >= 2,
    }, index=row.index).fillna(False).astype(bool)


def fires(row: pd.DataFrame) -> pd.DataFrame:
    """Les notes avec les seuils de review_macro.py (mêmes règles que review_macro.notes, sans la limite de trois
    notes par colonne). Les notes retirées ne se déclenchent plus."""
    no = pd.Series(False, index=row.index)
    return pd.DataFrame({
        "lane_won": row["lane_gap"] >= rx.LANE_GAP, "lane_lost": row["lane_gap"] <= -rx.LANE_GAP,
        "farm_high": row["farm_ratio"] >= rx.FARM_HIGH, "farm_low": row["farm_ratio"] <= rx.FARM_LOW,
        "spike_early": row["t4_gap"] <= -rx.SPIKE_EARLY_S, "spike_late": row["t4_gap"] >= rx.SPIKE_LATE_S,
        "aim_high": row["aim_gap"] >= rx.AIM_GAP, "aim_low": row["aim_gap"] <= -rx.AIM_GAP,
        "multikill": row["multikill"] >= rx.MULTIKILL_MIN,
        "isolated_deaths": (row["isolated"] >= rx.ISOLATED_MIN) & (row["isolated"] >= rx.ISOLATED_SHARE * row["deaths"]),
        "objective_while_dead": row["lost_soon"] >= rx.OBJECTIVE_DEATHS_MIN,
        "souls_lost": (row["lost_share"] >= rx.LOST_SHARE) & (row["lost_share"] > 0),
        "dead_time": row["dead_share"] >= rx.DEAD_SHARE,
        "absent_fights": no, "present_fights": row["present_share"] >= rx.PRESENT_SHARE,
        "ganks_won": row["ganks_won"] >= rx.MIN_GANKS_NOTE, "ganks_lost": no,
    }, index=row.index).fillna(False).astype(bool)


def thresholds() -> dict[str, str]:
    """Seuil de chaque note, tel que le rapport l'écrit."""
    pc = lambda v: f"{round(100 * v)} %"  # noqa: E731
    return {
        "lane_won": f"+{rx.LANE_GAP:,} souls".replace(",", " "), "lane_lost": f"−{rx.LANE_GAP:,} souls".replace(",", " "),
        "farm_high": f"+{pc(rx.FARM_HIGH)} sur la médiane", "farm_low": f"−{pc(-rx.FARM_LOW)} sous la médiane",
        "spike_early": f"{rx.SPIKE_EARLY_S // 60} min d'avance", "spike_late": f"{rx.SPIKE_LATE_S // 60} min de retard",
        "aim_high": f"+{round(100 * rx.AIM_GAP)} points", "aim_low": f"−{round(100 * rx.AIM_GAP)} points",
        "multikill": "triple kill ou plus" if rx.MULTIKILL_MIN == 3 else f"{rx.MULTIKILL_MIN} kills enchaînés",
        "isolated_deaths": f"{rx.ISOLATED_MIN} morts et {pc(rx.ISOLATED_SHARE)} des morts",
        "objective_while_dead": f"{rx.OBJECTIVE_DEATHS_MIN} morts", "souls_lost": f"{pc(rx.LOST_SHARE)} du net worth",
        "dead_time": f"{pc(rx.DEAD_SHARE)} de la partie", "present_fights": f"{pc(rx.PRESENT_SHARE)} des combats",
        "ganks_won": f"{rx.MIN_GANKS_NOTE} ganks", "absent_fights": "retirée", "ganks_lost": "retirée",
    }


# --- 1. Mesures --------------------------------------------------------------------------------------------

def _wp_at(wp: list, t: int) -> float:
    best = wp[0][1]
    for tt, w in wp:
        if tt > t:
            break
        best = w
    return best


def measure_chunk(ids: list[int]) -> tuple[list[dict], int]:
    """Revue sans démo de chaque partie, puis une ligne par joueur : mesures, notes déclenchées, résultat."""
    import match_review as mr
    from match_metadata import load_raw, metadata_dir

    model = mr.load_wpa_model()
    rows, failed = [], 0
    for match_id in ids:
        try:
            mi = load_raw(metadata_dir() / f"{match_id}.meta.raw")
            con = mr.silver_from_metadata(mi)
            mr.compute_review_tables(con, mi, model)
            data = mr.page_data(con, mi, True, None)
            con.close()
        except (SystemExit, Exception):  # partie rejetée par les contrôles ou fichier illisible
            failed += 1
            continue
        lanes = {q["player_slot"]: q.get("assigned_lane") for q in mi["players"]}
        accounts = {q["player_slot"]: q.get("account_id") or 0 for q in mi["players"]}
        players = [{"slot": p["slot"], "team": p["team"], "hero_id": p["hero_id"], "lane": lanes.get(p["slot"])}
                   for p in data["players"]]
        x, end_t = data["macro"], data["match"]["end_t"]
        args = (players, data["moments"], x["economy"], x["attendance"], x["lanes10"], data["precision"], end_t,
                x["ganks"])
        measured = rx.player_measures(*args)
        fired = rx.notes(*args, limit=None)
        wp = data["wp"]
        team0 = {"wp0": data["match"]["draft_wp"], "wp600": _wp_at(wp, 600), "wp1200": _wp_at(wp, 1200)}
        for p in players:
            key, team = str(p["slot"]), p["team"]
            codes = {n[0] for n in fired[key]["good"] + fired[key]["bad"]}
            rows.append({
                "match_id": match_id, "start_time": mi["start_time"], "account_id": accounts[p["slot"]],
                "slot": p["slot"], "team": team, "hero_id": p["hero_id"], "end_t": end_t,
                "won": data["match"]["team0_won"] == (team == 0),
                **{k: v if team == 0 else 1 - v for k, v in team0.items()},
                **measured[key], **{f"page_{code}": code in codes for code, *_ in NOTES}})
    return rows, failed


def measure(ids: list[int]) -> pd.DataFrame:
    chunks = [ids[i:i + CHUNK] for i in range(0, len(ids), CHUNK)]
    rows, failed, start = [], 0, time.monotonic()
    with ProcessPoolExecutor(max_workers=WORKERS, mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(measure_chunk, c) for c in chunks]
        for k, f in enumerate(as_completed(futures), 1):
            r, n = f.result()
            rows.extend(r)
            failed += n
            if k % 10 == 0 or k == len(chunks):
                print(f"{k}/{len(chunks)} lots, {time.monotonic() - start:.0f} s", flush=True)
    print(f"{len(rows) // 12:,} parties mesurées, {failed} rejetées")
    return pd.DataFrame(rows)


# --- 2. Analyse ----------------------------------------------------------------------------------------------

def gap_to_model(df: pd.DataFrame, flag: pd.Series, ref: str, rng) -> tuple[float, float, float] | None:
    """Victoires moins prévision du modèle (en points) chez les joueurs signalés, et son IC à 95 % par bootstrap
    des parties (deux coéquipiers signalés dans la même partie ne sont pas indépendants)."""
    sub = df[flag]
    if len(sub) < MIN_FLAGGED:
        return None
    resid = sub["won"].astype(float).to_numpy() - sub[ref].to_numpy()
    _, inv = np.unique(sub["match_id"].to_numpy(), return_inverse=True)
    sums, counts = np.bincount(inv, weights=resid), np.bincount(inv)
    k = len(sums)
    weights = rng.multinomial(k, np.full(k, 1 / k), size=BOOTSTRAP)
    boot = (weights @ sums) / (weights @ counts)
    lo, hi = np.percentile(boot, [2.5, 97.5])
    return 100 * resid.mean(), 100 * lo, 100 * hi


def consistency(df: pd.DataFrame, col: pd.Series) -> tuple | None:
    """Fiabilité d'une partie, parties pour 0,8 et corrélation paires/impaires d'une mesure corrigée du héros."""
    d = df.assign(x=col)[col.notna() & (df["account_id"] > 0)].sort_values(["account_id", "start_time", "match_id"])
    if d.empty:
        return None
    d["x"] = d["x"].astype(float) - d.groupby("hero_id")["x"].transform("mean")
    games = d.groupby("account_id")["match_id"].transform("size")
    multi = games >= 2
    vb, vw = variance_components(d.loc[multi, "x"], d.loc[multi, "account_id"])
    r, n = split_half(d, "x")
    return vb / (vb + vw) if vb + vw else 0.0, games_for(0.8, vb, vw), r, fisher_ci(r, n) if n > 3 else (math.nan, math.nan), n


def analyse(df: pd.DataFrame) -> dict:
    rng = np.random.default_rng(SEED)
    before, after = fires_before(df), fires(df)
    stored = df[[f"page_{code}" for code, *_ in NOTES]].set_axis([code for code, *_ in NOTES], axis=1)
    if not (stored.equals(after) or stored.equals(before)):  # mesures calculées avec les seuils actuels ou d'avant
        mismatch = {c: int((stored[c] != after[c]).sum()) for c in stored}
        raise SystemExit(f"Les règles de fires() divergent de review_macro.notes : {mismatch}")
    out = {"notes": {}, "measures": {}, "n": len(df), "matches": df["match_id"].nunique(),
           "players": int((df.groupby("account_id").size()[lambda s: s.index > 0] >= MIN_GAMES_SPLIT).sum())}
    for code, col, label, known in NOTES:
        f = before[code] if code in REMOVED else after[code]
        out["notes"][code] = {
            "before": before[code].mean(), "after": after[code].mean(),
            "vs_draft": gap_to_model(df, f, "wp0", rng),
            "vs_time": gap_to_model(df, f, f"wp{known}", rng) if known else None,
            "flag_consistency": consistency(df, f.astype(float).where(df[col].notna())),
        }
    for col in MEASURES:
        q = df[col].dropna()
        out["measures"][col] = {"quantiles": q.quantile([0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95]).to_dict(),
                                "consistency": consistency(df, df[col])}
    return out


# --- 3. Rapport ----------------------------------------------------------------------------------------------

def fr(v: float, d: int = 1) -> str:
    return f"{v:.{d}f}".replace(".", ",").replace("-", "−")


def pts(g) -> str:
    if g is None:
        return "—"
    m, lo, hi = g
    return f"{'+' if m >= 0 else ''}{fr(m)} [{fr(lo)} ; {fr(hi)}]".replace("+−", "−")


def write_report(res: dict, elapsed: float) -> None:
    note_rows, limits = [], thresholds()
    for code, col, label, known in NOTES:
        r = res["notes"][code]
        c = r["flag_consistency"]
        note_rows.append([label, limits[code], f"{fr(100 * r['before'])} %",
                          "—" if code in REMOVED else f"{fr(100 * r['after'])} %", pts(r["vs_draft"]),
                          pts(r["vs_time"]) + (f" (à {known // 60} min)" if known else ""),
                          "—" if c is None else fr(c[2], 2)])
    measure_rows = []
    for col, label in MEASURES.items():
        m = res["measures"][col]
        c = m["consistency"]
        q = m["quantiles"]
        dec = 3 if col in ("aim_gap", "lost_share", "dead_share", "away_share", "present_share") else 1
        measure_rows.append([label, " / ".join(fr(q[k], dec) for k in (0.1, 0.5, 0.9)),
                             "—" if c is None else fr(c[0], 3),
                             "—" if c is None else ("∞" if math.isinf(c[1]) else f"{c[1]:.0f}"),
                             "—" if c is None else f"{fr(c[2], 2)} [{fr(c[3][0], 2)} ; {fr(c[3][1], 2)}]"])
    lines = [
        "# Les notes de coach mesurent-elles quelque chose ?", "",
        f"*Généré par `scripts/notes_study.py` le {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        "Ne pas modifier à la main : relancer le script.*", "",
        f"La revue de chacune des {res['matches']:,} parties de l'étude du partage des kills est refaite sans démo, "
        f"avec le code de la page : {res['n']:,} joueurs-parties, dont {res['players']} joueurs réguliers (au moins "
        f"{MIN_GAMES_SPLIT} parties dans l'échantillon). Seuils : ceux de `scripts/review_macro.py` au moment du calcul.", "",
        "## Les notes", "",
        "- **Seuil** : celui de la revue après cette étude, choisi pour que chaque note se déclenche pour un joueur sur "
        "dix environ. **Fréquence** : part des joueurs-parties pour qui la note se déclenche, avec les seuils fixés à la "
        "main avant l'étude, puis avec ceux d'aujourd'hui. Les colonnes suivantes portent sur les seuils d'aujourd'hui "
        "(sur ceux d'avant pour une note retirée).",
        "- **Écart au modèle** : victoires de l'équipe du joueur signalé moins la prévision du modèle, en points de "
        "pourcentage, avec un intervalle de confiance à 95 % (bootstrap des parties). Au début de la partie, la "
        "prévision ne connaît que la composition et les rangs. Pour une note mesurée sur toute la partie, l'écart mêle "
        "cause et conséquence : une équipe qui perd meurt davantage.",
        "- **Constance** : corrélation, entre les joueurs réguliers, de la fréquence de la note sur leurs parties paires "
        "et impaires (corrigée du héros). Proche de 0 : la note tombe au hasard des parties.", "",
        md_table(["Note", "Seuil", "Fréquence avant", "Fréquence", "Écart au modèle du début", "Écart au modèle à l'instant",
                  "Constance"], note_rows), "",
        "Notes retirées : " + " ; ".join(f"{next(lab for c, _, lab, _ in NOTES if c == code).lower()}, {why}"
                                         for code, why in REMOVED.items()) + ".", "",
        "## Les mesures derrière les notes", "",
        "Corrigées du héros. La fiabilité d'une partie est la part de la variance due au joueur ; les parties "
        "nécessaires sont celles qu'il faut pour que la moyenne d'un joueur soit fiable à 0,8.", "",
        md_table(["Mesure", "10e centile / médiane / 90e", "Fiabilité d'une partie", "Parties pour 0,8",
                  "Corrélation paires/impaires"], measure_rows), "",
        f"*Calcul : {elapsed / 60:.0f} min.*", "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser(description="Étude des seuils des notes de coach de la revue.")
    parser.add_argument("--recalculer", action="store_true", help="refaire les revues même si les mesures existent")
    args = parser.parse_args()
    start = time.monotonic()
    db = data_dir() / "partage" / "partage.duckdb"
    if not db.exists():
        raise SystemExit(f"{db} manquant : lancer d'abord scripts/kill_sharing_study.py.")
    with duckdb.connect(str(db), read_only=True) as con:
        ids = [r[0] for r in con.execute("SELECT match_id FROM sample_ids ORDER BY 1").fetchall()]
    cache = data_dir() / "notes" / "mesures.parquet"
    if cache.exists() and not args.recalculer:
        df = pd.read_parquet(cache)
    else:
        df = measure(ids)
        cache.parent.mkdir(parents=True, exist_ok=True)
        df.to_parquet(cache, index=False)
    res = analyse(df)
    write_report(res, time.monotonic() - start)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - start:.0f} s)")


if __name__ == "__main__":
    main()
