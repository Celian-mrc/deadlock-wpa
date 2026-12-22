"""Revue d'une partie : probabilité de victoire, moments clés d'un joueur, chronologie et minicarte.

Fonctionne pour toute partie dont deadlock-api a les métadonnées, y compris une partie du jour. Le fichier de
métadonnées (`/v1/matches/{id}/metadata`, environ 1 Mo) contient tout ce que le data lake donne pour la partie,
plus les trajectoires à la seconde et la matrice de dégâts. Il est converti au format des lignes du data lake,
puis passe par les mêmes étapes que le reste du projet :

1. tables silver (build_tables.SILVER_SQL, inchangé) ;
2. WPA (compute_wpa.run_wpa, modèle de models/) ;
3. partage de chaque kill selon la contribution au combat fatal (kill_contribution.py : dégâts, soins et contrôles
   reconstitués à la seconde). Un kill sans contribution reconstituée garde la règle du projet ;
4. les moments de la partie (review_moments.py) : combats, objectifs, kills, actions marquantes de chaque héros ;
5. une page HTML autonome, en anglais (templates/review.html), avec les icônes et la carte du jeu
   (review_assets.py) : rien n'est chargé depuis Internet à l'affichage.

Si la démo de la partie est disponible, demo_events.py en extrait les ultis et leurs cibles, la capacité de
chaque coup fatal, les Rifts, l'Urne, les cristaux du Mid-Boss et les parades. Il tourne dans l'environnement
des démos (requirements-demos.txt) : .venv-demos à la racine du projet, ou l'interpréteur que donne
WPA_DEMO_PYTHON. Sans démo, la page se construit avec les seules métadonnées.

La page ne contient aucun identifiant de compte ni nom de joueur : les joueurs y sont désignés par leur héros.

    python scripts/match_review.py 150000093                # data/reviews/150000093.html
    python scripts/match_review.py 150000093 --joueur Haze  # joueur sélectionné à l'ouverture
    python scripts/match_review.py 150000093 --anonyme      # sans numéro de partie ni date
    python scripts/match_review.py 150000093 --sans-demo    # métadonnées seules

`--compte` sélectionne le joueur par son identifiant de compte, qui ne sort pas de la machine.
"""

import argparse
import csv
import gzip
import json
import math
import os
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import duckdb
import numpy as np
import pyarrow as pa

from build_tables import SILVER_SQL, build_states
from compute_wpa import compute_probabilities, load_wpa_model, run_wpa
from farm_reference import OUT as FARM_TABLE
from hero_reference import ABILITY_TABLE, PRECISION_TABLE
from item_study import HERO_ITEM_TABLE, ITEM_TABLE, META_TABLE, MIN_HOLD_S
from kill_contribution import CONTRIBUTION_SCORE, anchors, indexer, reconstruct_match
from lake import PROJECT_ROOT, REFERENCE_DIR, data_dir, utf8_output
from match_metadata import USER_AGENT
import fight_model
import objective_model
import review_macro
import review_moments
from review_assets import item_catalog, page_assets
from review_assets import map_assets as load_map_assets

API_JSON = "https://api.deadlock-api.com/v1/matches/{}/metadata"
TEMPLATE_PATH = PROJECT_ROOT / "templates" / "review.html"
CURVE_STEP_S = 5  # pas de la courbe affichée, en plus des instants de chaque événement
MAP_SIZE = 1000   # positions ramenées à une grille de 0 à MAP_SIZE, dans le cadre de la minicarte du jeu
MAP_RADIUS = 10752.0  # demi-côté de la carte en unités du jeu (API d'assets), si l'API est injoignable
DEMO_VERSION = 5      # version des extractions de démo lues par cette page (demo_events.VERSION)
OFFENSIVE_SHARE = 0.5  # capacité « faite pour toucher » : elle touche un héros adverse dans la moitié des parties
# Part des morts de chaque héros avec l'ulti prêt, dans les démos de l'étude des notes (notes_study.py --demos).
ULT_HERO_TABLE = PROJECT_ROOT / "docs" / "donnees" / "ulti-heros.csv"

# ECitadelTeamObjective (citadel_gcmessages_common.proto) : numéro -> nom utilisé par le data lake.
OBJECTIVE_NAMES = {0: "Core", 1: "Tier1Lane1", 2: "Tier1Lane2", 3: "Tier1Lane3", 4: "Tier1Lane4", 5: "Tier2Lane1",
                   6: "Tier2Lane2", 7: "Tier2Lane3", 8: "Tier2Lane4", 9: "Titan", 10: "TitanShieldGenerator1",
                   11: "TitanShieldGenerator2", 12: "BarrackBossLane1", 13: "BarrackBossLane2",
                   14: "BarrackBossLane3", 15: "BarrackBossLane4"}
STAT_COLUMNS = ["time_stamp_s", "net_worth", "gold_player", "gold_player_orbs", "gold_boss", "gold_boss_orb",
                "gold_death_loss", "kills", "deaths", "assists", "boss_damage", "ability_points", "level"]
ASSIST_GOLD_SOURCE = 6  # source des souls gagnées par les assistances (stats.gold_sources)
API_RANKS = "https://api.deadlock-api.com/v1/players/rank"
RANKS_MIN = 4  # rangs connus par équipe pour se servir de l'écart de rang
RANKED_MODE, NORMAL_GAME = 4, 1  # match_mode et game_mode des parties sur lesquelles le modèle a appris
STRUCTURE_NAMES = {"tier1": "Guardian", "tier2": "Walker", "barracks": "Base Guardian", "shield_gen": "Shrine",
                   "titan": "Patron (phase 1)", "core": "Patron"}


def review_dir() -> Path:
    return data_dir() / "reviews"


def fetch_metadata(match_id: int) -> dict:
    """Le `match_info` de la partie, téléchargé une fois puis gardé compressé dans data/reviews/metadata/."""
    path = review_dir() / "metadata" / f"{match_id}.json.gz"
    if not path.exists():
        req = urllib.request.Request(API_JSON.format(match_id), headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=180) as resp:
                data = resp.read()
        except urllib.error.HTTPError as exc:
            raise SystemExit(f"Métadonnées de la partie {match_id} indisponibles (HTTP {exc.code}).") from exc
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_bytes(gzip.compress(data))
        tmp.replace(path)
    return json.loads(gzip.decompress(path.read_bytes()))["match_info"]


# --- 1. Lignes au format du data lake -------------------------------------------------------------------

def average_badge(ranks: list[int]) -> int:
    """Rang moyen de la partie, comme le data lake : moyenne des rangs connus sur l'échelle continue
    palier × 6 + sous-rang, arrondie, puis reconvertie en rang affiché (vérifié sur 41 055 parties)."""
    scale = [(r // 10) * 6 + r % 10 for r in ranks if r]
    if not scale:
        return 0
    a = math.floor(sum(scale) / len(scale) + 0.5)
    return ((a - 1) // 6) * 10 + (a - 1) % 6 + 1


def _team(value) -> str:
    return "" if value is None else f"Team{int(value)}"


def bronze_table(mi: dict) -> pa.Table:
    """Une ligne par joueur, avec les colonnes du data lake que lit build_tables.SILVER_SQL."""
    u32, ints, strs = pa.uint32(), pa.list_(pa.uint32()), pa.list_(pa.string())
    # Rang absent (pas de player_rank_data) : NULL dans le data lake ; un rang à 0 reste 0.
    ranks = [(p.get("player_rank_data") or {}).get("initial_display_rank") for p in mi["players"]]
    objectives, bosses = mi.get("objectives") or [], mi.get("mid_boss") or []
    match = {
        "match_id": mi["match_id"], "start_time": datetime.fromtimestamp(mi["start_time"], tz=timezone.utc),
        "duration_s": mi["duration_s"], "winning_team": _team(mi["winning_team"]),
        "game_mode_version": mi.get("game_mode_version") or 0, "average_badge": average_badge(ranks),
        "objectives.destroyed_time_s": [o.get("destroyed_time_s") or 0 for o in objectives],
        "objectives.team_objective": [OBJECTIVE_NAMES.get(o["team_objective_id"], str(o["team_objective_id"]))
                                      for o in objectives],
        "objectives.team": [_team(o.get("team")) for o in objectives],
        "mid_boss.destroyed_time_s": [b.get("destroyed_time_s") or 0 for b in bosses],
        "mid_boss.team_killed": [_team(b.get("team_killed")) for b in bosses],
        "mid_boss.team_claimed": [_team(b.get("team_claimed")) for b in bosses],
    }
    rows = []
    for p, rank in zip(mi["players"], ranks):
        stats, deaths, items = p.get("stats") or [], p.get("death_details") or [], p.get("items") or []
        row = dict(match, account_id=p.get("account_id") or 0, player_slot=p["player_slot"], team=_team(p["team"]),
                   kills=p.get("kills") or 0, deaths=p.get("deaths") or 0, assists=p.get("assists") or 0,
                   net_worth=p.get("net_worth") or 0, hero_id=p["hero_id"], assigned_lane=p.get("assigned_lane") or 0,
                   abandon_match_time_s=p.get("abandon_match_time_s") or 0, player_rank_initial_display_rank=rank)
        row.update({f"death_details.{k}": [d.get(k) or 0 for d in deaths]
                    for k in ("game_time_s", "killer_player_slot", "death_duration_s")})
        row.update({f"items.{k}": [i.get(k) or 0 for i in items] for k in ("game_time_s", "item_id", "sold_time_s")})
        row.update({f"stats.{k}": [s.get(k) or 0 for s in stats] for k in STAT_COLUMNS})
        row["stats.gold_source_assists_gold"] = [
            sum((g.get("gold") or 0) for g in s.get("gold_sources") or [] if g.get("source") == ASSIST_GOLD_SOURCE)
            for s in stats]
        rows.append(row)
    scalar = {"match_id": pa.uint64(), "start_time": pa.timestamp("us", tz="UTC"), "winning_team": pa.string(),
              "team": pa.string(), "hero_id": pa.uint8()}
    fields = []
    for name in rows[0]:
        if name in scalar:
            fields.append(pa.field(name, scalar[name]))
        elif name in ("objectives.team_objective", "objectives.team", "mid_boss.team_killed", "mid_boss.team_claimed"):
            fields.append(pa.field(name, strs))
        elif isinstance(rows[0][name], list):
            fields.append(pa.field(name, ints))
        else:
            fields.append(pa.field(name, u32))
    return pa.Table.from_pylist(rows, schema=pa.schema(fields))


def silver_from_metadata(mi: dict) -> duckdb.DuckDBPyConnection:
    """Base en mémoire avec les tables silver de la partie, construites par le SQL du projet."""
    con = duckdb.connect()
    con.register("raw_arrow", bronze_table(mi))
    con.execute("CREATE TABLE raw AS SELECT * FROM raw_arrow")
    con.unregister("raw_arrow")
    con.execute(SILVER_SQL)
    if con.execute("SELECT count(*) FROM matches").fetchone()[0] != 1:
        raise SystemExit("Partie rejetée par les contrôles : il faut 12 joueurs, 6 par équipe, et un vainqueur.")
    return con


# --- 2. WPA et contributions --------------------------------------------------------------------------

def player_ranks(mi: dict) -> dict[int, int]:
    """Rang actuel de chaque joueur (compte -> palier × 6 + sous-rang), gardé dans data/reviews/. Vide si l'API échoue."""
    path = review_dir() / f"{mi['match_id']}_rangs.json"
    if not path.exists():
        query = urllib.parse.urlencode({"account_ids": ",".join(str(p["account_id"]) for p in mi["players"])})
        req = urllib.request.Request(f"{API_RANKS}?{query}", headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                rows = json.load(resp)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:
            print(f"Rangs des joueurs indisponibles ({exc}) : le départ ne tient compte que du draft.")
            return {}
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({r["account_id"]: r["rank"] * 6 + r["subrank"] for r in rows if r.get("rank")}))
    return {int(a): r for a, r in json.loads(path.read_text()).items()}


def rank_gap(mi: dict, ranks: dict[int, int]) -> float | None:
    """Rang moyen de Team0 moins celui de Team1, en rangs entiers. None sous RANKS_MIN rangs connus dans une équipe."""
    known = [[ranks[p["account_id"]] for p in mi["players"] if (p.get("team") or 0) == t and p["account_id"] in ranks]
             for t in (0, 1)]
    if min(map(len, known)) < RANKS_MIN:
        return None
    return (sum(known[0]) / len(known[0]) - sum(known[1]) / len(known[1])) / 6


def compute_review_tables(con, mi: dict, model: dict, gap: float | None = None) -> None:
    """Tables wpa_* (règle du projet), puis review_kill_shares et review_credits (partage selon la contribution),
    et review_wp : la probabilité de Team0 tous les CURVE_STEP_S et à chaque instant d'événement.
    `gap` : écart de rang des équipes d'une partie privée (rank_gap)."""
    day, badge = con.execute("SELECT start_time::DATE::VARCHAR, average_badge FROM matches").fetchone()
    if not badge:  # partie privée ou tournoi : le jeu n'y enregistre pas de rang
        model = {**model, "private_match": True, "rank_gap": gap}
    run_wpa(con, model, [day], verbose=False)

    rows = [(b, t, kill["killer"], a, kill["damage"][a], kill["heal"][a], kill["cc"][a], kill["fight_len"])
            for (b, t), kill in reconstruct_match(mi).items() for a in kill["damage"]]
    con.execute("""CREATE TABLE contributions (victim_slot INTEGER, t INTEGER, killer_slot INTEGER, mate_slot INTEGER,
                   damage DOUBLE, heal DOUBLE, cc DOUBLE, fight_len INTEGER)""")
    if rows:
        con.executemany("INSERT INTO contributions VALUES (?, ?, ?, ?, ?, ?, ?, ?)", rows)
    # Table intermédiaire matérialisée, comme dans kill_sharing_study.compare_rules : enchaîner les deux fenêtres
    # dans une seule requête déclenche une erreur interne de DuckDB 1.5.3 (« invalid unordered_map key »).
    con.execute("""
        CREATE TEMP TABLE review_kill_team AS
        SELECT ev.event_id, ks.player_slot, ks.is_killer, ks.share AS share_partage, c.damage, c.heal, c.cc,
               coalesce(sum(c.damage) OVER (PARTITION BY ev.event_id) / nullif(c.fight_len, 0), 0) AS dps
        FROM wpa_event_values ev
        JOIN wpa_kill_shares ks USING (event_id)
        LEFT JOIN contributions c ON c.victim_slot = ev.loser_slot AND c.t = ev.t AND c.mate_slot = ks.player_slot
        WHERE ev.kind = 'kill' AND ev.actor_slot IS NOT NULL""")
    con.execute(f"""
        CREATE TABLE review_kill_shares AS
        WITH sc AS (SELECT *, coalesce({CONTRIBUTION_SCORE}, 0) AS score FROM review_kill_team),
        sh AS (SELECT *, score / nullif(sum(score) OVER (PARTITION BY event_id), 0) AS share_rule FROM sc)
        SELECT event_id, player_slot, is_killer, coalesce(share_rule, share_partage) AS share,
               share_rule IS NOT NULL AS reconstructed, coalesce(damage, 0) AS damage, coalesce(heal, 0) AS heal,
               coalesce(cc, 0) AS cc
        FROM sh""")
    con.execute("""
        CREATE TABLE review_credits AS
        SELECT t, event_id, team, player_slot, credit, wpa FROM wpa_credits
        WHERE player_slot IS NOT NULL AND credit NOT IN ('kill', 'assistance')
        UNION ALL
        SELECT ev.t, ev.event_id, ev.gain_team, s.player_slot,
               CASE WHEN s.is_killer THEN 'kill' ELSE 'participation' END, ev.gain * s.share
        FROM wpa_event_values ev JOIN review_kill_shares s USING (event_id)
        WHERE s.share > 0""")
    # Le partage selon la contribution ne change pas le total de chaque kill, donc ni celui de chaque équipe.
    gap = con.execute("""
        SELECT max(abs(a.total - b.total)) FROM
          (SELECT team, sum(wpa) AS total FROM wpa_credits WHERE credit IN ('kill', 'assistance') GROUP BY 1) a
        JOIN (SELECT team, sum(wpa) AS total FROM review_credits WHERE credit IN ('kill', 'participation') GROUP BY 1) b
          USING (team)""").fetchone()[0]
    if gap is not None and gap > 1e-9:
        raise SystemExit(f"Partage des kills : total modifié de {gap}.")

    con.execute(f"""
        CREATE TABLE review_queries AS
        SELECT DISTINCT match_id, t FROM (
            SELECT match_id, unnest(generate_series(0, end_t - 1, {CURVE_STEP_S})) AS t FROM wpa_scope
            UNION ALL SELECT match_id, t FROM wpa_queries)""")
    build_states(con, "wpa_states", queries="review_queries")
    wp = compute_probabilities(con, model)
    con.register("wp_df", wp)
    con.execute("CREATE TABLE review_wp AS SELECT t::BIGINT AS t, wp FROM wp_df ORDER BY t")
    con.unregister("wp_df")


# --- 3. Données de la page ----------------------------------------------------------------------------

def _names(path: Path, key: str) -> dict[int, dict]:
    with open(path, encoding="utf-8") as f:
        return {int(r[key]): r for r in csv.DictReader(f)}


def item_values() -> tuple[dict, dict | None]:
    """Valeur de chaque objet pour chaque héros (étude des objets, en proportion) et la période de l'étude.

    Une paire jamais achetée pendant l'étude prend la valeur de l'objet tous héros confondus. Sans les tables
    (étude pas encore lancée), aucune valeur : la page n'affiche pas la section.
    """
    if not (HERO_ITEM_TABLE.exists() and ITEM_TABLE.exists()):
        return {}, None
    values = {}
    with open(ITEM_TABLE, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            values[(None, int(r["item_id"]))] = float(r["wpa"]) / 100
    with open(HERO_ITEM_TABLE, encoding="utf-8") as f:
        for r in csv.DictReader(f):
            values[(int(r["hero_id"]), int(r["item_id"]))] = float(r["wpa"]) / 100
    meta = json.loads(META_TABLE.read_text(encoding="utf-8")) if META_TABLE.exists() else None
    return values, meta


def hero_references() -> tuple[dict, set[int]]:
    """Précision médiane de chaque héros, et capacités faites pour toucher un adversaire (hero_reference.py)."""
    precision, offensive = {}, set()
    if PRECISION_TABLE.exists():
        with open(PRECISION_TABLE, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                precision[r["hero_id"]] = {"players": int(r["joueurs"]), "median": float(r["precision_mediane"]),
                                           "q1": float(r["precision_q1"]), "q3": float(r["precision_q3"]),
                                           "hero_share": float(r["part_tirs_sur_heros_mediane"]),
                                           "headshots": float(r["headshots_mediane"]) if r["headshots_mediane"] else None}
    if ABILITY_TABLE.exists():
        with open(ABILITY_TABLE, encoding="utf-8") as f:
            offensive = {int(r["ability_id"]) for r in csv.DictReader(f)
                         if float(r["part_parties_touche_un_heros"]) >= OFFENSIVE_SHARE}
    return precision, offensive


def demo_references() -> dict:
    """Part des morts de chaque héros survenues avec l'ulti prêt, dans les démos de l'étude des notes. Vide si
    l'étude n'a pas été faite : la note des morts avec l'ulti prêt ne sort alors pas."""
    out = {"ult_deaths": {}}
    if ULT_HERO_TABLE.exists():
        with open(ULT_HERO_TABLE, encoding="utf-8") as f:
            out["ult_deaths"] = {int(r["hero_id"]): {"share": float(r["part_morts_ulti_pret"]), "deaths": int(r["morts"])}
                                 for r in csv.DictReader(f)}
    return out


def farm_references() -> dict:
    """(héros, rang) -> médianes de farm et de premiers objets (farm_reference.py) ; rang 0 = tous rangs."""
    out = {}
    if FARM_TABLE.exists():
        with open(FARM_TABLE, encoding="utf-8") as f:
            for r in csv.DictReader(f):
                out[(int(r["hero_id"]), int(r["rang"]))] = {k: (float(v) if v not in ("", None) else None)
                                                            for k, v in r.items() if k not in ("hero_id", "hero", "rang")}
    return out


def death_risk():
    """Modèle de risque de mort dans les 10 s (saves_study.py, models/risque_mort.txt), pour les sauvetages : une
    fonction qui prend des lignes de variables (review_moments.risk_features) et rend les probabilités. None si le
    modèle n'a pas été entraîné sur cette machine : la page n'affiche alors pas de sauvetage."""
    path = PROJECT_ROOT / "models" / "risque_mort.txt"  # saves_study.RISK_MODEL_PATH
    if not path.exists():
        return None
    import lightgbm as lgb
    booster = lgb.Booster(model_file=str(path))
    return lambda rows: booster.predict(np.asarray(rows, dtype=float)).tolist()


def shot_stats(mi: dict) -> dict[int, list]:
    """Tirs cumulés de chaque joueur à chaque relevé : (instant, touchés, manqués, balles sur héros, headshots)."""
    return {p["player_slot"]: [(s["time_stamp_s"], s.get("shots_hit") or 0, s.get("shots_missed") or 0,
                                s.get("hero_bullets_hit") or 0, s.get("hero_bullets_hit_crit") or 0)
                               for s in p.get("stats") or []]
            for p in mi["players"]}


def world_paths(mi: dict, duration: int) -> dict[int, dict]:
    """Position (unités du jeu) et santé (%) de chaque joueur à chaque seconde de jeu (trajectoires recalées, voir
    kill_contribution)."""
    paths = {q["player_slot"]: q for q in (mi.get("match_paths") or {}).get("paths") or []}
    res = (mi.get("match_paths") or {}).get("x_resolution") or 16383
    out = {}
    for p in mi["players"]:
        q = paths.get(p["player_slot"])
        if not q or not q["health"]:
            continue
        idx = indexer(anchors(p, q["health"], duration), len(q["health"]))
        ii = np.array([idx(t)[0] for t in range(duration)])
        x = q["x_min"] + np.array(q["x_pos"])[ii] / res * (q["x_max"] - q["x_min"])
        y = q["y_min"] + np.array(q["y_pos"])[ii] / res * (q["y_max"] - q["y_min"])
        out[p["player_slot"]] = {"x": x, "y": y, "hp": np.array(q["health"])[ii]}
    return out


def to_map(x, y, radius: float):
    """Unités du jeu -> grille 0..MAP_SIZE de la minicarte (x vers la droite, y vers le bas)."""
    return (np.round((np.asarray(x) + radius) / (2 * radius) * MAP_SIZE).astype(int),
            np.round((0.5 - np.asarray(y) / (2 * radius)) * MAP_SIZE).astype(int))


def page_paths(world: dict[int, dict], radius: float) -> dict[str, dict]:
    out = {}
    for slot, p in world.items():
        px, py = to_map(p["x"], p["y"], radius)
        out[str(slot)] = {"x": px.tolist(), "y": py.tolist(), "hp": p["hp"].astype(int).tolist()}
    return out


# --- Démo (facultative) --------------------------------------------------------------------------------

def demo_python() -> str | None:
    """Interpréteur de l'environnement des démos : WPA_DEMO_PYTHON, .venv-demos, ou celui-ci s'il a boon."""
    if os.environ.get("WPA_DEMO_PYTHON"):
        return os.environ["WPA_DEMO_PYTHON"]
    for rel in (".venv-demos/Scripts/python.exe", ".venv-demos/bin/python"):
        if (PROJECT_ROOT / rel).exists():
            return str(PROJECT_ROOT / rel)
    try:
        import boon  # noqa: F401
        return sys.executable
    except ImportError:
        return None


def demo_events(match_id: int, use_demo: bool) -> dict | None:
    """Événements extraits de la démo (data/reviews/demos/<id>.json.gz), en lançant l'extraction au besoin."""
    path = review_dir() / "demos" / f"{match_id}.json.gz"
    if path.exists() and use_demo and json.loads(gzip.decompress(path.read_bytes())).get("version") != DEMO_VERSION:
        print("Extraction de démo d'une version précédente : elle est refaite.")
        path.unlink()
    if not path.exists() and use_demo:
        python = demo_python()
        if python is None:
            print("Démo ignorée : l'environnement des démos est absent (voir requirements-demos.txt).")
            return None
        proc = subprocess.run([python, "-X", "utf8", str(PROJECT_ROOT / "scripts" / "demo_events.py"), str(match_id)],
                              env=dict(os.environ, PYTHONIOENCODING="utf-8"))
        if proc.returncode != 0:
            print("Démo indisponible : la revue se construit avec les métadonnées seules.")
            return None
    if not path.exists():
        return None
    events = json.loads(gzip.decompress(path.read_bytes()))
    if events.get("version") != DEMO_VERSION:
        print(f"Extraction de démo d'une autre version ({events.get('version')}) : relancer sans --sans-demo pour la refaire.")
        return None
    return events


DEMO_CLOCK_TOLERANCE_S = 10  # écart médian toléré entre les kills de la démo et les morts des métadonnées


def demo_problem(demo: dict, mi: dict) -> str | None:
    """Pourquoi la démo ne peut pas servir à la revue de cette partie (None si elle concorde avec les métadonnées).
    Certaines démos sont vides, ou décalées dans le temps : leur horloge part d'un autre instant que la partie."""
    deaths = [d["game_time_s"] for p in mi["players"] for d in p.get("death_details") or [] if d.get("game_time_s")]
    kills = [k["t"] for k in demo.get("kills") or [] if k.get("t") is not None]
    if len(deaths) >= 5 and len(kills) < len(deaths) / 2:
        return f"elle ne contient que {len(kills)} kills, contre {len(deaths)} morts dans les métadonnées"
    if kills and deaths:
        gaps = sorted(min(abs(k - d) for d in deaths) for k in kills)
        if gaps[len(gaps) // 2] > DEMO_CLOCK_TOLERANCE_S:
            return (f"son horloge est décalée (ses kills tombent à {gaps[len(gaps) // 2]:.0f} s, en médiane, de la mort "
                    "la plus proche dans les métadonnées)")
    return None


def objective_moments(moments: dict, mi: dict, world: dict, map_info: dict | None, bosses: list[tuple], private: bool) -> None:
    """Ajoute à chaque structure tombée et à chaque Mid-Boss tué ce que disait le modèle juste avant (objective_model)."""
    model = objective_model.load_weights()
    places = {}
    for st in (map_info or {}).get("structures") or []:
        radius = map_info["radius"]
        places[st["owner"], st["category"], review_moments.LANE_OF_OBJECTIVE.get(str(st["lane"]))] = (
            (st["rel"][0] - 0.5) * 2 * radius, (0.5 - st["rel"][1]) * 2 * radius)
    for s in moments["structures"]:
        at = places.get((s["owner"], s["category"], s["lane"]))
        s["model"] = objective_model.describe_structure(model, world, mi["players"], *at, s["owner"], s["category"], s["t"],
                                                        private) if model and at else None
    moments["bosses"] = [{"t": t, "team": k, "model": objective_model.describe_boss(model, world, mi["players"], t) if model else None}
                         for t, k in bosses]


def page_data(con, mi: dict, anonymous: bool, demo: dict | None = None) -> dict:
    if demo and (why := demo_problem(demo, mi)):
        print(f"Démo ignorée : {why}.")
        demo = None
    heroes = {k: v["name"] for k, v in _names(REFERENCE_DIR / "heroes.csv", "hero_id").items()}
    items_ref = _names(REFERENCE_DIR / "items.csv", "item_id")
    scope = con.execute("SELECT team0_won, end_t, core_owner FROM wpa_scope").fetchone()
    team0_won, end_t, core_owner = bool(scope[0]), int(scope[1]), scope[2]
    match = con.execute("SELECT match_id, start_time, duration_s, average_badge FROM matches").fetchone()
    ranks = {k: v["name"] for k, v in _names(REFERENCE_DIR / "ranks.csv", "tier").items()}
    badge = int(match[3] or 0)
    rank = f"{ranks.get(badge // 10, badge // 10)} {badge % 10}" if badge else None

    values, study = item_values()

    def value_of(hero_id: int, item_id: int, t: int, sold: int | None) -> float | None:
        if sold is not None and sold - t < MIN_HOLD_S:  # annulé ou absorbé aussitôt : pas un choix
            return None
        return values.get((hero_id, item_id), values.get((None, item_id)))

    players = []
    for slot, team, hero_id, kills, deaths, assists, net_worth, abandon in con.execute("""
            SELECT player_slot, team, hero_id, final_kills, final_deaths, final_assists, final_net_worth, abandon_time_s
            FROM players ORDER BY team, player_slot""").fetchall():
        snaps = con.execute("""SELECT t, net_worth, level, assists FROM snapshots WHERE player_slot = ? ORDER BY t""",
                            [slot]).fetchall()
        bought = con.execute("""SELECT t, item_id, sold_time_s FROM items
                                WHERE player_slot = ? AND item_type = 'upgrade' ORDER BY t""", [slot]).fetchall()
        players.append({
            "slot": slot, "team": int(team[-1]), "hero_id": hero_id, "hero": heroes.get(hero_id, f"Hero {hero_id}"),
            "kills": kills, "deaths": deaths, "assists": assists, "net_worth": net_worth, "abandon_t": abandon,
            "snapshots": [list(s) for s in snaps],
            "items": [[t, item_id, sold, value_of(hero_id, item_id, t, sold)] for t, item_id, sold in bought]})

    # Bilan de fin de partie de chaque joueur : dernier relevé de Valve.
    final = {}
    for q in mi["players"]:
        last = (q.get("stats") or [{}])[-1]
        hits, misses = last.get("shots_hit") or 0, last.get("shots_missed") or 0
        final[q["player_slot"]] = {
            "hero_damage": last.get("player_damage") or 0, "damage_taken": last.get("player_damage_taken") or 0,
            "ally_healing": (last.get("teammate_healing") or 0) + (last.get("teammate_barriering") or 0),
            "objective_damage": last.get("boss_damage") or 0, "last_hits": q.get("last_hits") or 0,
            "denies": q.get("denies") or 0, "accuracy": hits / (hits + misses) if hits + misses else None}
    for pl in players:
        pl["final"] = final.get(pl["slot"])

    deaths = [list(r) for r in con.execute("""
        SELECT t, victim_slot, killer_slot, death_duration_s FROM deaths ORDER BY t""").fetchall()]
    objectives = [[t, c, int(o[-1])] for t, c, o in con.execute("""
        SELECT destroyed_time_s, category, owner_team FROM objectives
        WHERE destroyed_time_s IS NOT NULL AND owner_team IN ('Team0', 'Team1') ORDER BY 1""").fetchall()]
    bosses = [[t, claim, int(k[-1]) if k else None, int(c[-1]) if c else None] for t, claim, k, c in con.execute(
        "SELECT t, claim_t, team_killed, team_claimed FROM mid_boss ORDER BY t").fetchall()]

    events = []
    for event_id, t, kind, gain_team, actor, loser, category, d0 in con.execute("""
            SELECT event_id, t, kind, gain_team, actor_slot, loser_slot, category, d0 FROM wpa_event_values
            ORDER BY t, event_id""").fetchall():
        events.append({"id": event_id, "t": t, "kind": kind, "team": int(gain_team[-1]) if gain_team else None,
                       "actor": actor, "loser": loser, "category": category, "label": STRUCTURE_NAMES.get(category),
                       "d0": d0})
    end = con.execute("SELECT end_t, delta FROM wpa_end").fetchone()
    if end:
        events.append({"id": 0, "t": int(end[0]), "kind": "fin", "team": None if core_owner is None else
                       1 - int(core_owner[-1]), "actor": None, "loser": None, "category": "core",
                       "label": "Patron" if core_owner else None, "d0": end[1]})

    contributions = {}
    for event_id, slot, is_killer, share, reconstructed, damage, heal, cc in con.execute("""
            SELECT event_id, player_slot, is_killer, share, reconstructed, damage, heal, cc FROM review_kill_shares
            WHERE share > 0 ORDER BY event_id, share DESC""").fetchall():
        contributions.setdefault(str(event_id), {"reconstructed": reconstructed, "players": []})["players"].append(
            [slot, share, round(damage), round(heal), round(cc, 1)])
    credits = [list(r) for r in con.execute("""
        SELECT player_slot, t, event_id, credit, wpa FROM review_credits ORDER BY player_slot, t, event_id""").fetchall()]
    draft = con.execute("SELECT wp FROM wpa_wp WHERE t = 0").fetchone()[0]
    wp = [[int(t), float(w)] for t, w in con.execute("SELECT t, wp FROM review_wp").fetchall()]
    wp.append([end_t, 1.0 if team0_won else 0.0])

    # Moments : combats, objectifs, kills et actions marquantes (review_moments.py).
    map_info = load_map_assets()
    radius = map_info["radius"] if map_info else MAP_RADIUS
    world = world_paths(mi, int(match[2]))
    loser_events = con.execute("""
        SELECT event_id, t, kind, d0, loser_slot, category, loser_team FROM wpa_event_values""").fetchall()
    catalog = item_catalog()
    precision, offensive = hero_references()
    moments = review_moments.build(
        [{"slot": p["slot"], "team": p["team"], "hero_id": p["hero_id"]} for p in players],
        [tuple(d) for d in deaths],
        [(e, t, k, d0, ls, c, int(lt[-1]) if lt else None) for e, t, k, d0, ls, c, lt in loser_events],
        [(o, c, int(w[-1]), t) for o, c, w, t in con.execute("""
            SELECT objective, category, owner_team, destroyed_time_s FROM objectives
            WHERE destroyed_time_s IS NOT NULL AND owner_team IN ('Team0', 'Team1')""").fetchall()],
        world, demo, (map_info or {}).get("lanes") or [], shot_stats(mi),
        weapon_ids={i for i, x in catalog.items() if x.get("type") == "weapon"}, offensive=offensive,
        bosses=[(t, k) for t, _, k, _ in bosses if k is not None], risk=death_risk() if demo else None,
        rows=mi["players"], weights=fight_model.load_weights())
    objective_moments(moments, mi, world, map_info, [(t, k) for t, _, k, _ in bosses if k is not None], private=not badge)
    for k in moments["kills"]:  # positions de la page : grille de la minicarte
        if k["x"] is not None:
            px, py = to_map(k["x"], k["y"], radius)
            k["mx"], k["my"] = int(px), int(py)
    for f in moments["fights"]:
        if f["x"] is not None:
            px, py = to_map(f["x"], f["y"], radius)
            f["mx"], f["my"] = int(px), int(py)

    # Macro et synthèse de coach (review_macro.py).
    tiers = {i: int(r["tier"] or 0) for i, r in items_ref.items()}
    firsts = {}
    for pl in players:
        for t, item_id, sold, _ in pl["items"]:
            tier = tiers.get(item_id, 0)
            if tier in (3, 4) and (sold is None or sold - t >= MIN_HOLD_S):
                firsts.setdefault(pl["slot"], {}).setdefault(f"t{tier}", t)
    lanes_of = {q["player_slot"]: q.get("assigned_lane") for q in mi["players"]}
    macro = review_macro.build(
        [{"slot": pl["slot"], "team": pl["team"], "hero_id": pl["hero_id"], "lane": lanes_of.get(pl["slot"])} for pl in players],
        world, (map_info or {}).get("lanes") or [], end_t, moments, demo,
        {q["player_slot"]: [(r["time_stamp_s"], r.get("net_worth") or 0) for r in q.get("stats") or []] for q in mi["players"]},
        {q["player_slot"]: q.get("stats") or [] for q in mi["players"]},
        [tuple(d) for d in deaths], {q["player_slot"]: q.get("power_up_buffs") or [] for q in mi["players"]},
        (map_info or {}).get("rifts") or [], [(t, k) for t, _, k, _ in bosses if k is not None],
        badge // 10 if badge else 0, farm_references(), firsts, precision, demo_references())

    # Icônes : héros, objets achetés, capacités et armes des moments (dont le coup fatal de chaque kill).
    sources = ({k["source"] for k in moments["kills"] if k["source"]}
               | {h["ability"] for h in moments["highlights"] if h.get("ability")}
               | {a["ability"] for e in moments["aim"].values() for a in e["abilities"]}
               | {f["engage"]["ability"] for f in moments["fights"] if f.get("engage")})
    used = {i[1] for p in players for i in p["items"]} | {s for s in sources if (catalog.get(s) or {}).get("type") == "upgrade"}
    assets = page_assets({p["hero_id"] for p in players}, used,
                         {s for s in sources if (catalog.get(s) or {}).get("type") in ("ability", "weapon")})
    items = {}
    for i in used:
        ref = items_ref.get(i)
        if ref:
            items[str(i)] = {"name": ref["name"], "tier": int(ref["tier"] or 0), "slot": ref["slot"],
                             "cost": int(ref["cost"] or 0), "icon": (assets["items"].get(str(i)) or {}).get("icon")}
    minimap = None
    if map_info:
        minimap = {"image": map_info["image"],
                   "structures": [{"owner": st["owner"], "category": st["category"], "lane": st["lane"],
                                   "x": round(st["rel"][0] * MAP_SIZE), "y": round(st["rel"][1] * MAP_SIZE)}
                                  for st in map_info["structures"]],
                   "rifts": [[int(v) for v in to_map(x, y, radius)] for x, y in map_info["rifts"]],
                   "urn_pads": [[int(v) for v in to_map(x, y, radius)] for x, y in map_info["urn_pads"]]}

    return {
        "match": {"id": None if anonymous else match[0],
                  "date": None if anonymous else match[1].astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                  "duration": int(match[2]), "end_t": end_t, "team0_won": team0_won, "rank": rank,
                  "draft_wp": draft},
        "players": players, "items": items, "item_study": study, "deaths": deaths, "objectives": objectives, "bosses": bosses,
        "events": events, "contributions": contributions, "credits": credits, "wp": wp,
        "paths": page_paths(world, radius), "map": minimap,
        "heroes": assets["heroes"], "abilities": assets["abilities"], "moments": moments,
        "precision": {str(p["hero_id"]): precision.get(str(p["hero_id"])) for p in players},
        "macro": macro,
        "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
    }


def write_page(data: dict, out: Path) -> None:
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    html = TEMPLATE_PATH.read_text(encoding="utf-8").replace("/*__REVIEW_DATA__*/null", payload)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html, encoding="utf-8")


def choose_player(con, mi: dict, joueur: str | None, compte: int | None) -> int | None:
    """Emplacement du joueur à sélectionner à l'ouverture : par compte (resté local), héros ou emplacement."""
    if compte is not None:
        slots = [p["player_slot"] for p in mi["players"] if p.get("account_id") == compte]
        if not slots:
            raise SystemExit("Ce compte n'a pas joué cette partie.")
        return slots[0]
    if joueur is None:
        return None
    if joueur.isdigit():
        return int(joueur)
    heroes = {v["name"].lower(): k for k, v in _names(REFERENCE_DIR / "heroes.csv", "hero_id").items()}
    hero_id = heroes.get(joueur.lower())
    slots = [p["player_slot"] for p in mi["players"] if p["hero_id"] == hero_id]
    if not slots:
        raise SystemExit(f"Aucun joueur ne joue {joueur} dans cette partie.")
    return slots[0]


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser(description="Revue d'une partie de Deadlock (page HTML autonome).")
    parser.add_argument("match_id", type=int)
    parser.add_argument("--joueur", help="héros ou emplacement du joueur sélectionné à l'ouverture")
    parser.add_argument("--noms", nargs=2, metavar=("EQUIPE", "ADVERSAIRE"),
                        help="noms des équipes, celle du joueur choisi par --joueur en premier")
    parser.add_argument("--compte", type=int, help="identifiant de compte du joueur (non écrit dans la page)")
    parser.add_argument("--anonyme", action="store_true", help="sans numéro de partie ni date")
    parser.add_argument("--sortie", type=Path, help="fichier HTML (défaut : data/reviews/<match_id>.html)")
    parser.add_argument("--ouvrir", action="store_true", help="ouvrir la page dans le navigateur")
    parser.add_argument("--sans-demo", action="store_true", help="ne pas télécharger la démo (métadonnées seules)")
    args = parser.parse_args()
    if args.noms and args.joueur is None and args.compte is None:
        parser.error("--noms demande --joueur ou --compte, pour savoir quelle équipe porte le premier nom")

    start = time.monotonic()
    mi = fetch_metadata(args.match_id)
    if (mi.get("match_mode"), mi.get("game_mode")) != (RANKED_MODE, NORMAL_GAME):
        print("Attention : le modèle a appris sur des parties classées en mode Normal ; "
              f"celle-ci (match_mode {mi.get('match_mode')}, game_mode {mi.get('game_mode')}) sort de ce cadre.")
    con = silver_from_metadata(mi)
    private = not con.execute("SELECT average_badge FROM matches").fetchone()[0]
    gap = rank_gap(mi, player_ranks(mi)) if private else None
    compute_review_tables(con, mi, load_wpa_model(), gap)
    demo = demo_events(args.match_id, not args.sans_demo)
    data = page_data(con, mi, args.anonyme, demo)
    data["match"]["ranks_used"] = gap is not None
    data["selected"] = choose_player(con, mi, args.joueur, args.compte)
    if args.noms:
        mine = next(p["team"] for p in data["players"] if p["slot"] == data["selected"])
        data["team_names"] = args.noms if mine == 0 else args.noms[::-1]
    out = args.sortie or review_dir() / f"{args.match_id}.html"
    write_page(data, out)
    print(f"Revue : {out} ({time.monotonic() - start:.1f} s)")
    if args.ouvrir:
        webbrowser.open(out.resolve().as_uri())


if __name__ == "__main__":
    main()
