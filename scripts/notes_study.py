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

Les 8 notes qui demandent la démo (capacités, ultis, morts devant sa vague, sauvetages) sont éprouvées de même sur
les parties dont la démo a été lue : --demos N télécharge celles de N parties de l'échantillon (5 parties de joueurs
réguliers tirés au hasard, environ 214 Mo chacune, supprimées après lecture). La constance n'y est pas mesurable :
trop peu de joueurs reviennent dans plusieurs de ces parties. Ces démos donnent aussi la part des morts de chaque
héros avec l'ulti prêt (docs/donnees/ulti-heros.csv), que la note des morts avec l'ulti prêt prend pour référence.

    WPA_DATA_DIR=data/joueurs python scripts/notes_study.py [--recalculer] [--demos 70]

Sorties : data/joueurs/notes/mesures.parquet et mesures_demo.parquet (local : identifiants de compte),
docs/etude-notes.md et docs/donnees/ulti-heros.csv (agrégats, sans identifiant de partie ni de joueur). Les seuils
viennent de review_macro.py : après un changement, relancer le script sans --recalculer suffit (supprimer
mesures_demo.parquet si la règle d'une note de la démo a changé).
"""

import argparse
import gzip
import json
import math
import multiprocessing
import os
import subprocess
import time
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor, as_completed
from datetime import datetime, timezone

import duckdb
import numpy as np
import pandas as pd

import review_macro as rx
from lake import PROJECT_ROOT, REFERENCE_DIR, data_dir, utf8_output
from player_study import MIN_GAMES_SPLIT, fisher_ci, games_for, split_half, variance_components
from train_model import md_table

REPORT_PATH = PROJECT_ROOT / "docs" / "etude-notes.md"
WORKERS = max(1, (os.cpu_count() or 2) - 2)
CHUNK = 20
BOOTSTRAP = 1000
MIN_FLAGGED = 50       # écart à la prévision calculé sur au moins 50 joueurs signalés
SEED = 20261221
DEMO_GAMES_PER_PLAYER = 5  # démos : 5 parties de chaque joueur régulier tiré, pour le comparer à lui-même
DEMO_PARALLEL = 4          # extractions simultanées (environ 2 min 30 de processeur et 2 Go de mémoire chacune)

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


# Notes qui demandent la démo : code, mesure, intitulé.
DEMO_NOTES = [
    ("ability_low", "ability_gap_low", "Capacité qui touche peu"),
    ("ability_high", "ability_gap_high", "Capacité qui touche souvent"),
    ("ult_impact", "ult_decisive", "Ulti décisif"),
    ("ult_wasted", "ult_wasted", "Ulti dans le vide"),
    ("ult_held", "ult_held_teamfights", "Ulti gardé dans un combat perdu"),
    ("died_with_ult", "died_with_ult", "Morts avec l'ulti prêt"),
    ("overextended", "overextended", "Morts devant sa vague"),
    ("saves", "saves", "Sauvetages"),
]
DEMO_MEASURES = {
    "ability_gap_low": "Capacité la moins réussie : écart à la médiane de la capacité",
    "ability_gap_high": "Capacité la mieux réussie : écart à la médiane de la capacité",
    "ults": "Ultis lancés", "ult_decisive": "Ultis décisifs", "ult_wasted": "Ultis sans cible",
    "ult_held_teamfights": "Combats d'équipe perdus avec l'ulti gardé", "died_with_ult": "Morts avec l'ulti prêt",
    "ult_deaths_excess": "Morts avec l'ulti prêt, au-delà de l'attendu pour le héros",
    "overextended": "Morts devant sa vague", "saves": "Sauvetages",
}
DEMO_REMOVED = {
    "ability_low": "la part des lancers qui touchent ne dit rien du résultat, même rapportée à la médiane de chaque "
                   "capacité (voir plus bas)",
    "ability_high": "même raison",
    "ult_wasted": "un ulti qui ne touche aucun héros sert souvent à se déplacer ou à fuir, et les équipes des joueurs "
                  "signalés gagnent plutôt plus que prévu",
}
# Variante essayée pour les capacités : part des lancers qui touchent rapportée à la médiane de la capacité dans ces
# démos (au moins 8 lancers en combat, médiane tirée d'au moins 5 joueurs-parties, capacité qui ne touche pas
# presque toujours), à 15 points d'écart.
ABILITY_MIN_CASTS, ABILITY_REF_GAMES, ABILITY_ALWAYS, ABILITY_GAP = 8, 5, 0.95, 0.15


def ability_gaps(dd: pd.DataFrame) -> tuple[pd.Series, pd.Series]:
    """Écart de la capacité la moins et la mieux réussie de chaque joueur à la médiane de cette capacité."""
    rows = [(i, a, landed / casts) for i, js in dd["abilities"].items() for a, _, casts, landed in json.loads(js)
            if casts >= ABILITY_MIN_CASTS]
    ab = pd.DataFrame(rows, columns=["row", "ability", "rate"])
    ref = ab.groupby("ability")["rate"].agg(["median", "size"])
    ab = ab.join(ref, on="ability")
    ab = ab[(ab["size"] >= ABILITY_REF_GAMES) & (ab["median"] < ABILITY_ALWAYS)]
    gap = (ab["rate"] - ab["median"]).groupby(ab["row"])
    return gap.min().reindex(dd.index), gap.max().reindex(dd.index)


def fires_demo_before(row: pd.DataFrame) -> pd.DataFrame:
    """Les notes de la démo avec les règles d'avant l'étude : part des lancers qui touchent sous 50 % ou dès 75 %
    (6 lancers), ulti à 3 héros ou 2 kills, ulti sans cible, ulti gardé dans un combat perdu, 2 morts avec l'ulti
    prêt, 2 morts devant sa vague, un sauvetage."""
    low = row["ability_worst"] < 0.5
    return pd.DataFrame({
        "ability_low": low, "ability_high": ~low & (row["ability_best"] >= 0.75),
        "ult_impact": row["ult_big"] >= 1, "ult_wasted": row["ult_wasted"] >= 1, "ult_held": row["ult_held"] >= 1,
        "died_with_ult": row["died_with_ult"] >= 2, "overextended": row["overextended"] >= 2, "saves": row["saves"] >= 1,
    }, index=row.index).fillna(False).astype(bool)


def fires_demo(row: pd.DataFrame) -> pd.DataFrame:
    """Les notes de la démo avec les seuils de review_macro.py (mêmes règles que review_macro.notes)."""
    no = pd.Series(False, index=row.index)
    excess = row["died_with_ult"] - row["ult_deaths_expected"]
    return pd.DataFrame({
        "ability_low": no, "ability_high": no, "ult_impact": row["ult_decisive"] >= 1, "ult_wasted": no,
        "ult_held": row["ult_held_teamfights"] >= rx.ULT_HELD_MIN,
        "died_with_ult": (row["died_with_ult"] >= rx.ULT_DEATHS_MIN) & (excess >= rx.ULT_DEATHS_EXCESS),
        "overextended": row["overextended"] >= rx.OVEREXTENDED_MIN, "saves": row["saves"] >= 1,
    }, index=row.index).fillna(False).astype(bool)


def demo_thresholds() -> dict[str, str]:
    return {
        "ability_low": "retirée", "ability_high": "retirée",
        "ult_impact": f"{rx.ULT_DECISIVE_HITS} héros touchés et {rx.ULT_DECISIVE_KILLS} tués ensuite",
        "ult_wasted": "retirée",
        "ult_held": f"{rx.ULT_HELD_MIN} combats d'équipe perdus",
        "died_with_ult": f"{rx.ULT_DEATHS_MIN} morts, {fr(rx.ULT_DEATHS_EXCESS)} de plus qu'attendu pour le héros",
        "overextended": f"{rx.OVEREXTENDED_MIN} morts", "saves": "1 sauvetage",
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


def measure_chunk(ids: list[int], with_demo: bool = False) -> tuple[list[dict], int]:
    """Revue de chaque partie (sans démo, ou avec son extrait de démo), puis une ligne par joueur : mesures, notes
    déclenchées, résultat."""
    import match_review as mr
    from match_metadata import load_raw, metadata_dir

    model = mr.load_wpa_model()
    demo_ref = mr.demo_references() if with_demo else None
    codes_all = [code for code, *_ in NOTES] + ([code for code, *_ in DEMO_NOTES] if with_demo else [])
    rows, failed = [], 0
    for match_id in ids:
        try:
            demo = json.loads(gzip.decompress(demo_path(match_id).read_bytes())) if with_demo else None
            mi = load_raw(metadata_dir() / f"{match_id}.meta.raw")
            con = mr.silver_from_metadata(mi)
            mr.compute_review_tables(con, mi, model)
            data = mr.page_data(con, mi, True, demo)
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
        measured = rx.player_measures(*args, demo_ref=demo_ref)
        fired = rx.notes(*args, limit=None, demo_ref=demo_ref)
        wp = data["wp"]
        team0 = {"wp0": data["match"]["draft_wp"], "wp600": _wp_at(wp, 600), "wp1200": _wp_at(wp, 1200)}
        moments = data["moments"]
        for p in players:
            key, team = str(p["slot"]), p["team"]
            codes = {n[0] for n in fired[key]["good"] + fired[key]["bad"]}
            row = {
                "match_id": match_id, "start_time": mi["start_time"], "account_id": accounts[p["slot"]],
                "slot": p["slot"], "team": team, "hero_id": p["hero_id"], "end_t": end_t,
                "won": data["match"]["team0_won"] == (team == 0),
                **{k: v if team == 0 else 1 - v for k, v in team0.items()},
                **measured[key], **{f"page_{code}": code in codes for code in codes_all}}
            if with_demo:  # démo retenue par la page, détail par capacité et par ulti pour régler les seuils
                row["demo_used"] = bool(moments.get("demo"))
                row["abilities"] = json.dumps([[a["ability"], a["ult"], a["casts"], a["landed"]]
                                               for a in (moments["aim"].get(key) or {}).get("abilities") or []])
                row["ult_list"] = json.dumps([[h["ability"], len(h["enemies"]), len(h["allies"]), len(h["kills"])]
                                              for h in moments["highlights"] if h["slot"] == p["slot"] and h["kind"] == "ulti"])
            rows.append(row)
    return rows, failed


def measure(ids: list[int], with_demo: bool = False) -> pd.DataFrame:
    size = 2 if with_demo else CHUNK
    chunks = [ids[i:i + size] for i in range(0, len(ids), size)]
    rows, failed, start = [], 0, time.monotonic()
    with ProcessPoolExecutor(max_workers=WORKERS, mp_context=multiprocessing.get_context("spawn")) as pool:
        futures = [pool.submit(measure_chunk, c, with_demo) for c in chunks]
        for k, f in enumerate(as_completed(futures), 1):
            r, n = f.result()
            rows.extend(r)
            failed += n
            if k % 10 == 0 or k == len(chunks):
                print(f"{k}/{len(chunks)} lots, {time.monotonic() - start:.0f} s", flush=True)
    print(f"{len(rows) // 12:,} parties mesurées, {failed} rejetées")
    return pd.DataFrame(rows)


def demo_sample(df: pd.DataFrame, n: int) -> list[int]:
    """Les n parties dont on lit la démo : DEMO_GAMES_PER_PLAYER parties de joueurs réguliers tirés au hasard. Le
    tirage est fixe : en demander plus garde les premières."""
    rng = np.random.default_rng(SEED)
    games = df[df["account_id"] > 0].groupby("account_id")["match_id"].unique()
    regular = sorted(a for a, ms in games.items() if len(ms) >= MIN_GAMES_SPLIT)
    picked: list[int] = []
    for a in rng.permutation(regular):
        left = sorted(set(games[a]) - set(picked))
        picked += [int(m) for m in rng.choice(left, size=min(DEMO_GAMES_PER_PLAYER, len(left)), replace=False)]
        if len(picked) >= n:
            break
    return sorted(picked[:n])


def demo_path(match_id: int):
    return data_dir() / "reviews" / "demos" / f"{match_id}.json.gz"  # demo_events.events_path


def write_demo_references(dd: pd.DataFrame) -> bool:
    """Écrit la part des morts de chaque héros survenues avec l'ulti prêt, dans les démos retenues (agrégats, sans
    identifiant). True si la table a changé : les notes de la page en dépendent, elles sont alors à recalculer."""
    from match_review import ULT_HERO_TABLE

    heroes = pd.read_csv(REFERENCE_DIR / "heroes.csv").set_index("hero_id")["name"].to_dict()
    by_hero = dd[dd["demo_used"]].groupby("hero_id")[["died_with_ult", "deaths"]].sum()
    rows = sorted([int(h), heroes.get(h, ""), int(r.deaths), round(r.died_with_ult / r.deaths, 3)]
                  for h, r in by_hero.iterrows() if r.deaths > 0)
    text = pd.DataFrame(rows, columns=["hero_id", "hero", "morts", "part_morts_ulti_pret"]).to_csv(
        index=False, lineterminator="\n")
    if ULT_HERO_TABLE.exists() and ULT_HERO_TABLE.read_text(encoding="utf-8") == text:
        return False
    ULT_HERO_TABLE.write_text(text, encoding="utf-8")
    return True


def demo_current(match_id: int) -> bool:
    """L'extrait de démo de la partie existe-t-il, dans la version que lit la page ?"""
    import match_review as mr

    p = demo_path(match_id)
    return p.exists() and json.loads(gzip.decompress(p.read_bytes())).get("version") == mr.DEMO_VERSION


def extract_demos(ids: list[int]) -> None:
    """Télécharge et lit la démo de chaque partie (demo_events.py, environ 214 Mo chacune, supprimée après lecture).
    Les extraits déjà faits dans la version de la page sont gardés."""
    import match_review as mr

    python = mr.demo_python()
    if not python:
        raise SystemExit("Environnement des démos absent : voir requirements-demos.txt.")
    todo = [m for m in ids if not demo_current(m)]
    print(f"{len(ids) - len(todo)} démos déjà lues, {len(todo)} à télécharger", flush=True)
    script = str(PROJECT_ROOT / "scripts" / "demo_events.py")

    def run(m: int) -> tuple[int, int, list[str]]:
        proc = subprocess.run([python, "-X", "utf8", script, str(m)], capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        return m, proc.returncode, (proc.stderr or proc.stdout).strip().splitlines()[-1:]

    start, failed = time.monotonic(), 0
    with ThreadPoolExecutor(max_workers=DEMO_PARALLEL) as pool:
        for k, f in enumerate(as_completed([pool.submit(run, m) for m in todo]), 1):
            m, code, last = f.result()
            if code:
                failed += 1
                print(f"  démo {m} illisible : {last[0] if last else code}", flush=True)
            print(f"{k}/{len(todo)} démos, {(time.monotonic() - start) / 60:.0f} min", flush=True)
    print(f"Démos : {len(todo) - failed} lues, {failed} illisibles")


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
    r, n = split_half(d, "x") if (games >= MIN_GAMES_SPLIT).any() else (math.nan, 0)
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


def analyse_demo(dd: pd.DataFrame) -> dict:
    """Mêmes questions pour les notes de la démo, sur les parties dont la démo a été lue et retenue par la page
    (match_review.demo_problem écarte les démos vides ou décalées dans le temps)."""
    rejected = int(dd.loc[~dd["demo_used"], "match_id"].nunique())
    rng = np.random.default_rng(SEED)
    dd = dd[dd["demo_used"]]
    low_gap, high_gap = ability_gaps(dd)
    dd = dd.assign(ult_deaths_excess=dd["died_with_ult"] - dd["ult_deaths_expected"], ability_gap_low=low_gap,
                   ability_gap_high=high_gap)
    before, after = fires_demo_before(dd), fires_demo(dd)
    codes = [code for code, *_ in DEMO_NOTES]
    stored = dd[[f"page_{c}" for c in codes]].set_axis(codes, axis=1)
    if not (stored.equals(after) or stored.equals(before)):
        mismatch = {c: int((stored[c] != after[c]).sum()) for c in stored}
        raise SystemExit(f"Les règles de fires_demo() divergent de review_macro.notes : {mismatch}")
    out = {"notes": {}, "measures": {}, "n": len(dd), "matches": dd["match_id"].nunique(), "rejected": rejected,
           "repeat": int((dd.groupby("account_id").size()[lambda s: s.index > 0] >= 2).sum())}
    for code, col, _ in DEMO_NOTES:
        f = before[code] if code in DEMO_REMOVED else after[code]
        out["notes"][code] = {"before": before[code].mean(), "after": f.mean(), "vs_draft": gap_to_model(dd, f, "wp0", rng),
                              "vs_draft_before": gap_to_model(dd, before[code], "wp0", rng)}
    low = dd["ability_gap_low"] <= -ABILITY_GAP
    tested = {"ability_low": low, "ability_high": ~low & (dd["ability_gap_high"] >= ABILITY_GAP)}
    out["ability_tested"] = {code: {"after": f.mean(), "vs_draft": gap_to_model(dd, f, "wp0", rng)}
                             for code, f in tested.items()}
    out["ability_corr"] = {col: float(dd[col].corr(dd["won"].astype(float))) for col in ("ability_gap_low", "ability_gap_high")}
    for col in DEMO_MEASURES:
        q = dd[col].dropna()
        out["measures"][col] = {"quantiles": q.quantile([0.05, 0.1, 0.25, 0.5, 0.75, 0.9, 0.95]).to_dict()}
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
    ]
    if "demo" in res:
        lines += demo_section(res["demo"])
    lines += [f"*Calcul : {elapsed / 60:.0f} min.*", ""]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def demo_section(d: dict) -> list[str]:
    limits, notes = demo_thresholds(), d["notes"]
    rows = [[label, limits[code], f"{fr(100 * notes[code]['before'])} %",
             "—" if code in DEMO_REMOVED else f"{fr(100 * notes[code]['after'])} %",
             pts(notes[code]["vs_draft_before"]), "—" if code in DEMO_REMOVED else pts(notes[code]["vs_draft"])]
            for code, _, label in DEMO_NOTES]
    t, n = d["ability_tested"], notes
    measure_rows = [[label, " / ".join(fr(d["measures"][col]["quantiles"][k], 3 if col.startswith("ability") else 1)
                                       for k in (0.1, 0.5, 0.9))] for col, label in DEMO_MEASURES.items()]
    return [
        "## Les notes qui demandent la démo", "",
        f"La démo de {d['matches']} parties de l'échantillon a été lue : {DEMO_GAMES_PER_PLAYER} parties de joueurs "
        f"réguliers tirés au hasard, et tous les autres joueurs de ces parties ({d['n']:,} joueurs-parties). La page a "
        f"écarté {d['rejected']} autres démos, vides ou décalées dans le temps (leurs kills ne tombent pas sur les morts "
        "des métadonnées). Mêmes colonnes que plus haut, sauf la constance : seuls "
        f"{d['repeat']} joueurs reviennent dans plusieurs de ces parties, trop peu pour la mesurer. Avec si peu de "
        "parties, les intervalles sont larges : ces seuils sont à revoir avec davantage de démos. L'ulti gardé et les "
        "morts sont comptés dans des combats perdus : leur écart au modèle suit en partie le résultat.", "",
        md_table(["Note", "Seuil", "Fréquence avant", "Fréquence", "Écart au modèle, règle d'avant",
                  "Écart au modèle, règle d'aujourd'hui"], rows), "",
        "Ce qui a changé :", "",
        f"- **Ulti décisif** : un ulti qui touche 3 héros *ou* suivi de 2 kills sortait pour "
        f"{fr(100 * n['ult_impact']['before'], 0)} % des joueurs, sans lien avec la victoire ; il récompensait surtout les "
        f"ultis de zone. Il faut désormais {rx.ULT_DECISIVE_HITS} héros touchés *et* {rx.ULT_DECISIVE_KILLS} d'entre eux "
        "tués ensuite par l'équipe.",
        f"- **Ulti gardé** : la plupart des « combats » sont un seul kill. La note ne compte plus que les combats d'équipe "
        f"(au moins {rx.TEAMFIGHT_DEATHS} morts) perdus, où l'ulti était prêt dès le début, et en demande "
        f"{rx.ULT_HELD_MIN}.",
        f"- **Morts avec l'ulti prêt** : certains ultis rechargent vite (celui de Vindicta est prêt à la plupart de ses "
        "morts). La note compare au héros : part de ses morts avec l'ulti prêt dans ces démos "
        f"(`docs/donnees/ulti-heros.csv`, au moins {rx.ULT_REF_DEATHS} morts), et demande "
        f"{rx.ULT_DEATHS_MIN} morts et {fr(rx.ULT_DEATHS_EXCESS)} de plus qu'attendu.",
        "- **Morts devant sa vague** et **sauvetages** : inchangés, leur fréquence convient.",
        "- Notes retirées : " + " ; ".join(f"{next(lab for c, _, lab in DEMO_NOTES if c == code).lower()}, {why}"
                                           for code, why in DEMO_REMOVED.items()) + ".", "",
        f"Capacités : rapportée à la médiane de chaque capacité dans ces démos (au moins {ABILITY_MIN_CASTS} lancers en "
        f"combat, référence d'au moins {ABILITY_REF_GAMES} joueurs-parties, {round(100 * ABILITY_GAP)} points d'écart), "
        f"« touche peu » sort pour {fr(100 * t['ability_low']['after'])} % des joueurs, écart au modèle "
        f"{pts(t['ability_low']['vs_draft'])} ; « touche souvent » pour {fr(100 * t['ability_high']['after'])} %, "
        f"{pts(t['ability_high']['vs_draft'])}. Aucune des deux ne va dans le sens de la note, et l'écart de la capacité "
        f"la moins réussie n'est pas corrélé à la victoire (r = {fr(d['ability_corr']['ability_gap_low'], 2)}).", "",
        md_table(["Mesure", "10e centile / médiane / 90e"], measure_rows), "",
    ]


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser(description="Étude des seuils des notes de coach de la revue.")
    parser.add_argument("--recalculer", action="store_true", help="refaire les revues même si les mesures existent")
    parser.add_argument("--demos", type=int, metavar="N",
                        help="télécharger et lire d'abord les démos de N parties de l'échantillon (environ 214 Mo chacune)")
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
    if args.demos:
        extract_demos(demo_sample(df, args.demos))
    demo_ids = [m for m in ids if demo_current(m)]
    if demo_ids:
        dcache = data_dir() / "notes" / "mesures_demo.parquet"
        newest = max(demo_path(m).stat().st_mtime for m in demo_ids)
        if dcache.exists() and not args.recalculer and dcache.stat().st_mtime > newest:
            dd = pd.read_parquet(dcache)
        else:
            dd = measure(demo_ids, with_demo=True)
            dd.to_parquet(dcache, index=False)
        if write_demo_references(dd):  # références nouvelles : les notes de la page en dépendent
            print("Références des démos mises à jour : nouvelle mesure.")
            dd = measure(demo_ids, with_demo=True)
            dd.to_parquet(dcache, index=False)
        res["demo"] = analyse_demo(dd)
    write_report(res, time.monotonic() - start)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - start:.0f} s)")


if __name__ == "__main__":
    main()
