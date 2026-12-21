"""Étude : ce que vaut chaque objet du magasin (WPA des objets).

Acheter un objet ne crée pas de valeur en soi : on dépense des souls déjà gagnées. Le modèle de probabilité de
victoire du WPA ignore donc les objets (voir train_model.py). La question est ailleurs : à souls égales, ce
choix-là fait-il gagner plus souvent que les autres ?

Méthode (proche du WPA des objets de deadlock-api, calculé ici avec notre propre modèle) :

1. Pour chaque achat, la probabilité de victoire de l'équipe de l'acheteur à la seconde de l'achat, par le
   modèle du WPA. Chaque jour est calculé dans un processus neuf, comme l'étude des joueurs.
2. L'écart au modèle : victoire (1 ou 0) moins cette probabilité. Il mesure ce qui arrive ensuite à
   l'équipe, mieux ou moins bien que prévu.
3. Comparaison à situation égale : on compare cet écart à celui des autres objets achetés dans la même
   situation (même héros, même palier, même tranche de 5 minutes, même dixième de probabilité de victoire).
   Le WPA d'un objet est la moyenne de ces différences, en points de pourcentage : +1,5 signifie que les
   équipes de ses acheteurs ont gagné 1,5 point plus souvent qu'avec les autres objets achetés dans les
   mêmes situations.

Ce n'est pas une expérience contrôlée : les joueurs qui choisissent un objet ne sont pas tirés au hasard.
Le rapport mesure donc aussi la reproductibilité (deux moitiés indépendantes des parties) et compare les
résultats à ceux de deadlock-api.

Données : la base de l'étude des joueurs (toutes les parties classées du 7 au 15 décembre 2026), que le
modèle n'a jamais vues :

    WPA_DATA_DIR=data/joueurs python scripts/item_study.py

Sorties : docs/etude-objets.md, docs/img/etude-objets.png et les tables agrégées docs/donnees/wpa-objets.csv
(par objet) et docs/donnees/wpa-objets-heros.csv (par héros et objet, lues par match_review.py). Aucun
identifiant de joueur.
"""

import argparse
import json
import multiprocessing
import time
import urllib.request
from concurrent.futures import ProcessPoolExecutor
from datetime import date, datetime, timedelta, timezone

import duckdb
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402

from build_tables import DB_PATH, ITEMS_CSV, build_states  # noqa: E402
from compute_wpa import SCOPED_TABLES, compute_probabilities, load_wpa_model  # noqa: E402
from lake import PROJECT_ROOT, REFERENCE_DIR, data_dir, sql_string, utf8_output  # noqa: E402
from player_study import AXIS, GRID, INK, INK_2, SERIES, SURFACE  # noqa: E402
from train_model import md_table  # noqa: E402

OBJETS_DB = data_dir() / "objets.duckdb"
# Achats calculés avec le modèle d'avant les souls par héros, s'ils existent : contrôle de robustesse.
OLD_MODEL_DB = data_dir() / "objets_ancien_modele.duckdb"
REPORT_PATH = PROJECT_ROOT / "docs" / "etude-objets.md"
FIGURE_PATH = PROJECT_ROOT / "docs" / "img" / "etude-objets.png"
TABLES_DIR = PROJECT_ROOT / "docs" / "donnees"
ITEM_TABLE = TABLES_DIR / "wpa-objets.csv"
HERO_ITEM_TABLE = TABLES_DIR / "wpa-objets-heros.csv"
META_TABLE = TABLES_DIR / "wpa-objets.json"  # période et volume de l'étude, affichés par la revue
API_CACHE = data_dir() / "objets_deadlock_api.json"
API_URL = "https://api.deadlock-api.com/v1/analytics/item-wpa-stats"

# Un objet revendu moins de MIN_HOLD_S secondes après l'achat n'est pas un choix : annulation (le jeu
# rembourse un achat revendu aussitôt) ou composant absorbé par l'objet qu'on achète dans la foulée.
MIN_HOLD_S = 15
TIME_BIN_S = 300   # tranches de 5 minutes ...
LAST_TIME_BIN = 8  # ... la dernière regroupe 40 minutes et plus
WP_BINS = 10
MIN_PURCHASES = 1000      # achats minimum pour qu'un objet figure dans les tableaux
BINARY_VARIANCE = 0.25    # variance maximale d'un résultat victoire/défaite
MIN_HERO_PURCHASES = 100  # achats minimum d'un objet par un héros, avant rapprochement vers la valeur de l'objet
SHOWN_ITEMS = 12          # objets en tête et en queue du classement (tableau et figure)
EXAMPLE_HEROES = 6        # héros les plus joués, détaillés dans le rapport
HERO_EXAMPLE_MIN = 1000   # achats minimum d'un objet par un héros pour figurer dans ses exemples
SLOT_NAMES = {"weapon": "arme", "vitality": "vitalité", "spirit": "esprit"}

# Une ligne par achat d'un objet du magasin, avec la probabilité de victoire de l'équipe de l'acheteur.
ACHATS_COLUMNS = """
    day DATE, match_id UBIGINT, player_slot UTINYINT, team VARCHAR, hero_id UINTEGER, item_id UINTEGER,
    tier INTEGER, cost INTEGER, slot VARCHAR, t BIGINT, sold_time_s BIGINT, won BOOLEAN, wp DOUBLE,
    average_badge INTEGER
"""


# --- 1. Probabilité de victoire à chaque achat, jour par jour -------------------------------------

def collect_day(src: str, dst: str, day: str, max_matches: int | None = None) -> tuple[int, int]:
    """Ajoute les achats d'un jour à la table `achats` de `dst`. Renvoie (matchs, achats)."""
    model = load_wpa_model()
    with duckdb.connect(dst) as con:
        # Hors d'un terminal interactif, DuckDB écrirait ses barres de progression dans le journal.
        con.execute("SET enable_progress_bar = false")
        con.execute(f"ATTACH {sql_string(src)} AS src (READ_ONLY)")
        limit = f"ORDER BY match_id LIMIT {int(max_matches)}" if max_matches else ""
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE obj_scope AS
            SELECT match_id, team0_won, average_badge FROM src.matches
            WHERE start_time::DATE = DATE {sql_string(day)} {limit}""")
        scoped = {}
        for table in SCOPED_TABLES:
            con.execute(f"CREATE OR REPLACE TEMP TABLE obj_in_{table} AS "
                        f"SELECT * FROM src.{table} WHERE match_id IN (SELECT match_id FROM obj_scope)")
            scoped[table] = f"obj_in_{table}"
        # compute_probabilities lit sous ces noms le contexte d'avant-partie (draft, rangs) et les instantanés.
        con.execute("CREATE OR REPLACE TEMP VIEW match_context AS SELECT * FROM src.match_context "
                    "WHERE match_id IN (SELECT match_id FROM obj_scope)")
        for table in ("snapshots", "players"):
            con.execute(f"CREATE OR REPLACE TEMP VIEW {table} AS SELECT * FROM obj_in_{table}")
        con.execute(f"""
            CREATE OR REPLACE TEMP TABLE obj_buys AS
            SELECT i.match_id, i.player_slot, i.team, p.hero_id, i.item_id, i.tier, i.cost, r.slot,
                   i.t::BIGINT AS t, i.sold_time_s::BIGINT AS sold_time_s
            FROM obj_in_items i
            JOIN obj_in_players p USING (match_id, player_slot)
            JOIN read_csv({sql_string(ITEMS_CSV)}) r USING (item_id)
            WHERE i.item_type = 'upgrade'""")
        con.execute("CREATE OR REPLACE TEMP TABLE obj_queries AS SELECT DISTINCT match_id, t FROM obj_buys")
        # Le modèle ne connaît pas les objets : l'état à la seconde de l'achat ne dépend pas de l'achat.
        build_states(con, "wpa_states", queries="obj_queries", **scoped)
        wp = compute_probabilities(con, model)
        con.register("wp_df", wp)
        con.execute(f"CREATE TABLE IF NOT EXISTS achats ({ACHATS_COLUMNS})")
        con.execute("BEGIN TRANSACTION")
        con.execute(f"""
            INSERT INTO achats
            SELECT DATE {sql_string(day)}, b.match_id, b.player_slot, b.team, b.hero_id, b.item_id, b.tier, b.cost,
                   b.slot, b.t, b.sold_time_s, (b.team = 'Team0') = s.team0_won,
                   CASE WHEN b.team = 'Team0' THEN w.wp ELSE 1 - w.wp END, s.average_badge
            FROM obj_buys b
            JOIN obj_scope s USING (match_id)
            JOIN wp_df w ON w.match_id = b.match_id AND w.t = b.t""")
        if not max_matches:
            con.execute("INSERT INTO achats_jours VALUES (?)", [day])
        con.execute("COMMIT")
        con.execute("DROP TABLE wpa_states")
        n_matches = con.execute("SELECT count(*) FROM obj_scope").fetchone()[0]
        n_buys = con.execute("SELECT count(*) FROM obj_buys").fetchone()[0]
    return n_matches, n_buys


def collect(days: list[str]) -> None:
    """Remplit la table `achats`, un jour à la fois dans un processus neuf. Un jour déjà fait est sauté."""
    with duckdb.connect(str(OBJETS_DB)) as con:
        con.execute("CREATE TABLE IF NOT EXISTS achats_jours (day DATE PRIMARY KEY)")
        done = {str(r[0]) for r in con.execute("SELECT day FROM achats_jours").fetchall()}
    for day in days:
        if day in done:
            print(f"{day} : déjà calculé")
            continue
        start = time.monotonic()
        with ProcessPoolExecutor(max_workers=1, mp_context=multiprocessing.get_context("spawn")) as pool:
            n, n_buys = pool.submit(collect_day, str(DB_PATH), str(OBJETS_DB), day).result()
        print(f"{day} : {n:,} matchs, {n_buys:,} achats, {time.monotonic() - start:.0f} s", flush=True)


# --- 2. Référence externe : le WPA des objets de deadlock-api --------------------------------------

def fetch_api_reference(heroes: list[int], first_day: str, last_day: str) -> dict:
    """WPA des objets par deadlock-api sur la même période, héros par héros, mis en cache dans data/.

    Sans filtre de héros, la requête dépasse le délai du serveur (erreur 504). Avec un héros, elle compare
    les achats de ce héros entre eux : la même comparaison que la nôtre. Pas de pondération par
    l'ancienneté (half_life_days=0), comme ici. L'API compte aussi les parties non classées.
    """
    if API_CACHE.exists():
        cached = json.loads(API_CACHE.read_text(encoding="utf-8"))
        if cached.get("period") == [first_day, last_day] and len(cached.get("heroes", {})) == len(heroes):
            return cached
    stamp = lambda d: int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp())  # noqa: E731
    rows, failed = {}, []
    for hero in heroes:
        url = (f"{API_URL}?hero_ids={hero}&min_unix_timestamp={stamp(first_day)}&max_unix_timestamp={stamp(last_day)}"
               "&half_life_days=0&min_purchases=1")
        for attempt in range(3):
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "deadlock-wpa-research/0.1"})
                with urllib.request.urlopen(req, timeout=120) as resp:
                    rows[str(hero)] = json.load(resp)
                break
            except OSError as exc:  # délai dépassé, 429, 504 : on réessaie un peu plus tard
                print(f"  deadlock-api, héros {hero}, essai {attempt + 1} : {exc}")
                time.sleep(10 * (attempt + 1))
        else:
            failed.append(hero)
        time.sleep(1.5)
    out = {"period": [first_day, last_day], "fetched": datetime.now(timezone.utc).isoformat(timespec="seconds"),
           "heroes": rows, "failed": failed}
    API_CACHE.write_text(json.dumps(out), encoding="utf-8")
    return out


# --- 3. WPA des objets ------------------------------------------------------------------------------

PHASES = [(0, 600, "0–10 min"), (600, 1200, "10–20 min"), (1200, 1800, "20–30 min"), (1800, None, "30 min et +")]


def prepare_purchases(con, first_day: str, last_day: str, source: str = "achats") -> None:
    """Table temporaire `a` : les achats retenus, avec l'écart au modèle et la situation de l'achat."""
    phase = "CASE " + " ".join(f"WHEN t < {hi} THEN {k}" for k, (_, hi, _) in enumerate(PHASES) if hi) + f" ELSE {len(PHASES) - 1} END"
    con.execute(f"""
        CREATE OR REPLACE TEMP TABLE a AS
        SELECT day, match_id, team, hero_id, item_id, tier, slot, t, won::INT AS won, wp, won::INT - wp AS r,
               least(t // {TIME_BIN_S}, {LAST_TIME_BIN}) AS tbin,
               least(floor(wp * {WP_BINS})::INT, {WP_BINS - 1}) AS wbin,
               {phase} AS phase
        FROM {source}
        WHERE (sold_time_s IS NULL OR sold_time_s - t >= {MIN_HOLD_S})
          AND day BETWEEN DATE {sql_string(first_day)} AND DATE {sql_string(last_day)}""")


def item_values(con, by: tuple[str, ...] = (), where: str = "TRUE") -> pd.DataFrame:
    """WPA de chaque objet (en proportion), comparé aux autres objets achetés dans la même situation.

    Situation = héros, palier, tranche de temps et dixième de probabilité de victoire. Pour chaque achat :
    d = (victoire - probabilité) - moyenne de la même quantité pour les autres objets de la situation. Le WPA
    est la moyenne de d sur les achats de l'objet (par groupe `by`). L'erreur type regroupe les achats d'une
    même équipe dans une même partie, qui partagent le même résultat. `where` restreint les achats avant
    toute comparaison (moitié des parties, période).
    """
    keys = ", ".join(["item_id", *by])
    return con.execute(f"""
        WITH sub AS (SELECT * FROM a WHERE {where}),
        s AS (SELECT hero_id, tier, tbin, wbin, count(*) AS n_s, sum(r) AS r_s FROM sub GROUP BY ALL),
        si AS (SELECT hero_id, tier, tbin, wbin, item_id, count(*) AS n_si, sum(r) AS r_si FROM sub GROUP BY ALL),
        c AS (
            SELECT si.hero_id, si.tier, si.tbin, si.wbin, si.item_id, (s.r_s - si.r_si) / (s.n_s - si.n_si) AS c
            FROM si JOIN s USING (hero_id, tier, tbin, wbin)
            WHERE s.n_s > si.n_si
        ),
        adj AS (SELECT sub.*, sub.r - c.c AS d FROM sub JOIN c USING (hero_id, tier, tbin, wbin, item_id)),
        cl AS (SELECT {keys}, match_id, team, count(*) AS n_c, sum(d) AS d_c FROM adj GROUP BY ALL),
        g AS (
            SELECT {keys}, sum(n_c) AS n, sum(d_c) AS sd, sum(d_c * d_c) AS sdd, sum(n_c * d_c) AS snd,
                   sum(n_c * n_c) AS snn
            FROM cl GROUP BY ALL
        ),
        raw AS (SELECT {keys}, avg(won) AS win_rate, avg(wp) AS wp_buy, avg(t) AS t_mean FROM adj GROUP BY ALL)
        SELECT {keys}, g.n, g.sd / g.n AS wpa,
               sqrt(greatest(g.sdd - 2 * (g.sd / g.n) * g.snd + (g.sd / g.n) ^ 2 * g.snn, 0)) / g.n AS se,
               raw.win_rate, raw.wp_buy, raw.t_mean
        FROM g JOIN raw USING ({keys})
    """).df()


def shrink(values: pd.DataFrame, overall: pd.DataFrame, group: str) -> tuple[pd.DataFrame, float]:
    """Rapproche la valeur de chaque objet dans un groupe (héros, moment) de sa valeur globale.

    Bayes empirique : l'écart vrai au global a une variance tau² (estimée sur les paires assez achetées),
    l'écart observé ajoute le bruit d'échantillonnage se². On garde la part tau² / (tau² + se²) de l'écart :
    une paire rare reste près de la valeur de l'objet, une paire fréquente garde la sienne.
    """
    v = values.merge(overall[["item_id", "wpa"]].rename(columns={"wpa": "wpa_item"}), on="item_id")
    # Avec un ou deux achats, l'erreur type estimée peut valoir 0 : on la borne par celle d'un résultat binaire
    # (variance au plus 1/4), sans quoi une paire achetée une fois garderait sa valeur brute.
    se2 = np.maximum(v["se"] ** 2, BINARY_VARIANCE / v["n"])
    sure = v["n"] >= MIN_HERO_PURCHASES
    gap = (v["wpa"] - v["wpa_item"])[sure]
    tau2 = max(float(np.average(gap ** 2, weights=v["n"][sure]) - np.average(se2[sure], weights=v["n"][sure])), 0.0)
    weight = tau2 / (tau2 + se2) if tau2 > 0 else 0.0
    v["wpa_shrunk"] = v["wpa_item"] + weight * (v["wpa"] - v["wpa_item"])
    v["weight"] = weight
    return v.sort_values([group, "item_id"]).reset_index(drop=True), tau2


def reliability(con, split: str) -> tuple[float, int, pd.DataFrame]:
    """Corrélation (pondérée) entre les WPA d'objets mesurés sur deux moitiés disjointes des achats."""
    halves = [item_values(con, where=f"({split}) = {k}").set_index("item_id") for k in (0, 1)]
    both = halves[0].join(halves[1], lsuffix="_0", rsuffix="_1", how="inner")
    both = both[(both["n_0"] >= MIN_PURCHASES / 2) & (both["n_1"] >= MIN_PURCHASES / 2)]
    r = float(np.corrcoef(both["wpa_0"], both["wpa_1"])[0, 1])
    return r, len(both), both


def api_frame(api: dict) -> pd.DataFrame:
    rows = [{"hero_id": int(h), "item_id": int(x["item_id"]), "api_wpa": x["wpa"] / 100, "api_se": x["standard_error"] / 100,
             "api_n": x["purchases"]} for h, items in api["heroes"].items() for x in items]
    return pd.DataFrame(rows)


def weighted_corr(x, y, w) -> float:
    mx, my = np.average(x, weights=w), np.average(y, weights=w)
    return float(np.average((x - mx) * (y - my), weights=w) / np.sqrt(np.average((x - mx) ** 2, weights=w) *
                                                                       np.average((y - my) ** 2, weights=w)))


# --- 4. Figure, tables et rapport ------------------------------------------------------------------

def fr(value: float, digits: int = 1, sign: bool = False) -> str:
    """Nombre à la française : virgule décimale, espace fine pour les milliers."""
    text = f"{value:+,.{digits}f}" if sign else f"{value:,.{digits}f}"
    return text.replace(",", "\u202f").replace(".", ",").replace("-", "\u2212")


def plot_items(shown: pd.DataFrame) -> None:
    """WPA des objets en tête et en queue du classement, avec leur intervalle de confiance à 95 %."""
    h = shown.sort_values("wpa")
    y = np.arange(len(h))
    height = 0.24 * len(h) + 1.5
    fig, ax = plt.subplots(figsize=(8.6, height))
    fig.subplots_adjust(left=0.27, right=0.97, top=1 - 1.0 / height, bottom=0.5 / height)
    lo, hi = (h["wpa"] - 1.96 * h["se"]) * 100, (h["wpa"] + 1.96 * h["se"]) * 100
    ax.hlines(y, lo, hi, color=SERIES, linewidth=2, alpha=0.35, zorder=2)
    ax.scatter(h["wpa"] * 100, y, s=40, color=SERIES, zorder=3, edgecolors=SURFACE, linewidths=1.5)
    ax.axvline(0, color=AXIS, linewidth=0.8)
    # Séparation entre la tête et la queue du classement.
    ax.axhline(SHOWN_ITEMS - 0.5, color=GRID, linewidth=0.8, linestyle=(0, (4, 3)))
    ax.set_ylim(-0.6, len(h) - 0.4)
    ax.set_yticks(y, [f"{n} (palier {int(t)})" for n, t in zip(h["name"], h["tier"])])
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(
        lambda v, _: f"{v:+g}".replace(".", ",").replace("+0", "0").replace("-", "\u2212")))
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=8.5, length=0)
    ax.tick_params(axis="y", colors=INK)
    ax.set_xlabel("WPA à situation égale (points de pourcentage, intervalle de confiance à 95 %)", color=INK_2, fontsize=8.5)
    fig.text(0.012, 1 - 0.25 / height, "Les objets qui font le plus gagner, et le moins", fontsize=12.5, color=INK,
             fontweight="bold", va="top")
    fig.text(0.012, 1 - 0.58 / height, f"Comparés aux autres objets achetés dans la même situation ; objets d'au moins "
             f"{fr(MIN_PURCHASES, 0)} achats", fontsize=8.5, color=INK_2, va="top")
    FIGURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURE_PATH, dpi=150, facecolor=SURFACE)
    plt.close(fig)


def write_tables(overall: pd.DataFrame, by_phase: pd.DataFrame, by_hero: pd.DataFrame, res: dict) -> None:
    """Tables agrégées publiées (aucun identifiant) : par objet, et par héros et objet pour la revue de partie."""
    TABLES_DIR.mkdir(parents=True, exist_ok=True)
    pct = lambda v: (v * 100).round(2)  # noqa: E731
    phases = by_phase.pivot(index="item_id", columns="phase", values="wpa_shrunk").rename(
        columns={k: f"wpa_{label.replace(' ', '_').replace('–', '_').replace('+', 'plus')}" for k, (_, _, label) in enumerate(PHASES)})
    out = overall[overall["n"] >= MIN_PURCHASES].set_index("item_id")
    table = pd.DataFrame({
        "objet": out["name"], "palier": out["tier"].astype(int), "emplacement": out["slot"].map(SLOT_NAMES),
        "achats": out["n"].astype(int), "taux_victoire": pct(out["win_rate"]), "proba_achat": pct(out["wp_buy"]),
        "wpa_brut": pct(out["win_rate"] - out["wp_buy"]), "wpa": pct(out["wpa"]),
        "wpa_bas": pct(out["wpa"] - 1.96 * out["se"]), "wpa_haut": pct(out["wpa"] + 1.96 * out["se"]),
    }).join(pct(phases)).sort_values("wpa", ascending=False)
    table.to_csv(ITEM_TABLE, encoding="utf-8")
    hero = by_hero[by_hero["item_id"].isin(out.index)]
    pd.DataFrame({
        "hero_id": hero["hero_id"], "heros": hero["hero_name"], "item_id": hero["item_id"], "objet": hero["name"],
        "achats": hero["n"].astype(int), "wpa_brut_heros": pct(hero["wpa"]), "erreur_type": pct(hero["se"]),
        "wpa": pct(hero["wpa_shrunk"]),
    }).sort_values(["heros", "wpa"], ascending=[True, False]).to_csv(HERO_ITEM_TABLE, index=False, encoding="utf-8")
    META_TABLE.write_text(json.dumps({
        "premier_jour": res["period"][0], "dernier_jour": res["period"][1], "parties": int(res["n_matches"]),
        "achats": int(res["n_kept"]), "revente_minimum_s": MIN_HOLD_S, "unite": "points de pourcentage",
        "genere": datetime.now(timezone.utc).isoformat(timespec="seconds")}, ensure_ascii=False, indent=2), encoding="utf-8")


def analyse(first_day: str, last_day: str) -> dict:
    """Toutes les mesures du rapport, à partir de la table `achats`."""
    con = duckdb.connect()
    con.execute("SET enable_progress_bar = false")
    con.execute(f"ATTACH {sql_string(str(OBJETS_DB))} AS o (READ_ONLY)")
    items = pd.read_csv(ITEMS_CSV).set_index("item_id")[["name", "tier", "slot"]]
    heroes = pd.read_csv(REFERENCE_DIR / "heroes.csv").set_index("hero_id")["name"]
    out = {"period": (first_day, last_day)}

    # Robustesse au modèle : mêmes jours, achats évalués avec l'ancien modèle et avec le nouveau.
    if OLD_MODEL_DB.exists():
        con.execute(f"ATTACH {sql_string(str(OLD_MODEL_DB))} AS old (READ_ONLY)")
        old_last = str(con.execute("SELECT max(day) FROM old.achats").fetchone()[0])
        prepare_purchases(con, first_day, old_last, "old.achats")
        old = item_values(con).set_index("item_id")
        prepare_purchases(con, first_day, old_last, "o.achats")
        new = item_values(con).set_index("item_id")
        both = old.join(new, lsuffix="_old", how="inner")
        both = both[(both["n_old"] >= MIN_PURCHASES) & (both["n"] >= MIN_PURCHASES)]
        out["old_model"] = (float(np.corrcoef(both["wpa_old"], both["wpa"])[0, 1]),
                            float((both["wpa"] - both["wpa_old"]).abs().max()), len(both), old_last)

    prepare_purchases(con, first_day, last_day, "o.achats")
    out["n_all"], out["n_matches"] = con.execute(
        f"SELECT count(*), count(DISTINCT match_id) FROM o.achats WHERE day BETWEEN DATE '{first_day}' AND DATE '{last_day}'").fetchone()
    out["n_kept"], out["mean_r"], out["win_rate"] = con.execute("SELECT count(*), avg(r), avg(won) FROM a").fetchone()

    overall = item_values(con).join(items, on="item_id")
    out["n_compared"] = int(overall["n"].sum())
    big = overall[overall["n"] >= MIN_PURCHASES]
    out["overall"] = overall
    out["spread"] = float(np.sqrt(max(np.average((big["wpa"] - np.average(big["wpa"], weights=big["n"])) ** 2,
                                                 weights=big["n"]) - np.average(big["se"] ** 2, weights=big["n"]), 0)))
    out["noise"] = float(np.sqrt(np.mean(big["se"] ** 2)))
    out["half"] = reliability(con, "match_id % 2")[:2]
    days = [str(d[0]) for d in con.execute("SELECT DISTINCT day FROM a ORDER BY 1").fetchall()]
    split_day = days[len(days) // 2]
    out["periods"] = (*reliability(con, f"(day >= DATE '{split_day}')::INT")[:2], days[0],
                      days[len(days) // 2 - 1], split_day, days[-1])

    by_hero, out["tau_hero"] = shrink(item_values(con, by=("hero_id",)), overall, "hero_id")
    by_hero = by_hero.join(items, on="item_id")
    by_hero["hero_name"] = by_hero["hero_id"].map(heroes)
    out["by_hero"] = by_hero
    by_phase, out["tau_phase"] = shrink(item_values(con, by=("phase",)), overall, "phase")
    out["by_phase"] = by_phase.join(items, on="item_id")
    out["hero_games"] = con.execute("SELECT hero_id, count(DISTINCT match_id) FROM a GROUP BY 1 ORDER BY 2 DESC").fetchall()

    # Référence externe : deadlock-api, héros par héros.
    hero_ids = sorted(int(h) for h in by_hero["hero_id"].unique())
    api = api_frame(fetch_api_reference(hero_ids, first_day, last_day))
    pairs = by_hero.merge(api, on=["hero_id", "item_id"])
    pairs = pairs[(pairs["n"] >= 500) & (pairs["api_n"] >= 500)]
    api_item = api.assign(w=api["api_wpa"] * api["api_n"]).groupby("item_id")[["w", "api_n"]].sum()
    api_item["api_wpa"] = api_item["w"] / api_item["api_n"]
    items_both = big.join(api_item[["api_wpa", "api_n"]], on="item_id")
    items_both = items_both[items_both["api_n"] >= MIN_PURCHASES]
    out["api"] = {"items": (float(np.corrcoef(items_both["wpa"], items_both["api_wpa"])[0, 1]),
                            float(items_both["wpa"].rank().corr(items_both["api_wpa"].rank())), len(items_both),
                            float(items_both["api_wpa"].std()), float(items_both["wpa"].std())),
                  "pairs": (float(np.corrcoef(pairs["wpa"], pairs["api_wpa"])[0, 1]),
                            weighted_corr(pairs["wpa"], pairs["api_wpa"], pairs["n"]), len(pairs)),
                  "sign_agreement": float((np.sign(items_both["wpa"]) == np.sign(items_both["api_wpa"])).mean()),
                  "api_n": int(api["api_n"].sum())}
    out["items_both"] = items_both
    return out


def write_report(res: dict, elapsed: float) -> None:
    overall, by_hero, by_phase = res["overall"], res["by_hero"], res["by_phase"]
    big = overall[overall["n"] >= MIN_PURCHASES].sort_values("wpa", ascending=False)
    first_day, last_day = res["period"]
    pp = lambda v, d=1: fr(v * 100, d, sign=True)  # noqa: E731  points de pourcentage, signés
    pct = lambda v: fr(v * 100, 1) + " %"  # noqa: E731
    ci = lambda r: f"{pp(r.wpa)} ({pp(r.wpa - 1.96 * r.se)} à {pp(r.wpa + 1.96 * r.se)})"  # noqa: E731
    r_half, n_half = res["half"]
    r_per, n_per, d0, d_before, d_split, d_last = res["periods"]
    tau = np.sqrt(res["tau_hero"])
    tau_vs_items = ("plus encore que d'un objet à l'autre" if tau > 1.2 * res["spread"] else
                    "autant que d'un objet à l'autre" if tau > 0.8 * res["spread"] else "moins que d'un objet à l'autre")
    api = res["api"]

    def item_rows(frame):
        return [[r.name, int(r.tier), SLOT_NAMES.get(r.slot, r.slot), fr(r.n, 0), pct(r.win_rate), pct(r.wp_buy),
                 pp(r.win_rate - r.wp_buy), ci(r)] for r in frame.itertuples()]

    by_tier = overall.groupby("tier").apply(lambda g: pd.Series({
        "n": g["n"].sum(), "win": np.average(g["win_rate"], weights=g["n"]), "wp": np.average(g["wp_buy"], weights=g["n"]),
        "t": np.average(g["t_mean"], weights=g["n"])}), include_groups=False)

    # Exemples par héros : les plus joués, leurs meilleurs et pires objets (valeurs rapprochées de celle de l'objet).
    hero_blocks = []
    for hero_id, games in res["hero_games"][:EXAMPLE_HEROES]:
        h = by_hero[(by_hero["hero_id"] == hero_id) & (by_hero["n"] >= HERO_EXAMPLE_MIN)].sort_values("wpa_shrunk")
        if len(h) < 6:
            continue
        name = h["hero_name"].iloc[0]
        fmt = lambda frame: ", ".join(f"{r.name} ({pp(r.wpa_shrunk)})" for r in frame.itertuples())  # noqa: E731
        hero_blocks.append([name, fr(games, 0), fmt(h.iloc[::-1].head(3)), fmt(h.head(3))])

    # Objets dont la valeur dépend le plus du héros : écart entre le meilleur et le pire héros assez fréquent.
    sure = by_hero[by_hero["n"] >= HERO_EXAMPLE_MIN]
    spread_rows = []
    for item_id, g in sure.groupby("item_id"):
        if len(g) < 5:
            continue
        best, worst = g.loc[g["wpa_shrunk"].idxmax()], g.loc[g["wpa_shrunk"].idxmin()]
        spread_rows.append((best["wpa_shrunk"] - worst["wpa_shrunk"], best["name"], best["hero_name"],
                            best["wpa_shrunk"], worst["hero_name"], worst["wpa_shrunk"], len(g)))
    spread_rows = sorted(spread_rows, reverse=True)[:8]

    # Moment de l'achat : écart entre un achat avant 10 minutes et un achat après 20 minutes.
    ph = by_phase.pivot(index="item_id", columns="phase", values="wpa_shrunk")
    pn = by_phase.pivot(index="item_id", columns="phase", values="n")
    late = ph[[2, 3]].mean(axis=1)
    timing = pd.DataFrame({"early": ph[0], "late": late, "n_early": pn[0], "n_late": pn[[2, 3]].sum(axis=1)})
    timing = timing[(timing["n_early"] >= 5000) & (timing["n_late"] >= 5000)].join(overall.set_index("item_id")[["name", "tier"]])
    timing["gap"] = timing["late"] - timing["early"]
    timing = timing.reindex(timing["gap"].abs().sort_values(ascending=False).index).head(8)

    old = res.get("old_model")
    shown = pd.concat([big.head(SHOWN_ITEMS), big.tail(SHOWN_ITEMS)])
    plot_items(shown)
    lines = [
        "# Étude : ce que vaut chaque objet du magasin",
        "",
        f"*Généré par `scripts/item_study.py` le {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC "
        f"({elapsed / 60:.0f} min). Ne pas modifier à la main : relancer le script.*",
        "",
        "Acheter un objet ne crée pas de valeur en soi : on dépense des souls déjà gagnées. C'est pourquoi le "
        "modèle du WPA ignore les objets. Mais à souls égales, tous les choix ne se valent pas : cette étude "
        "mesure, pour chaque objet du magasin, si ses acheteurs gagnent plus souvent que ceux qui, dans la même "
        "situation, ont acheté autre chose.",
        "",
        "## En bref",
        "",
        f"- **Les objets se distinguent nettement.** D'un objet à l'autre, le WPA varie de {fr(res['spread'] * 100, 2)} "
        f"point (écart type), quand l'incertitude de mesure n'est que de {fr(res['noise'] * 100, 2)} point. "
        f"Mesuré sur deux moitiés disjointes des parties, le classement se reproduit presque à l'identique "
        f"(corrélation {fr(r_half, 2)}).",
        f"- **Les meilleurs** : {', '.join(f'{r.name} ({pp(r.wpa)})' for r in big.head(3).itertuples())}. "
        f"**Les pires** : {', '.join(f'{r.name} ({pp(r.wpa)})' for r in big.tail(3).iloc[::-1].itertuples())}.",
        f"- **La valeur d'un objet dépend du héros** : pour un même objet, elle varie de {fr(tau * 100, 2)} point "
        f"(écart type) d'un héros à l'autre, {tau_vs_items}.",
        f"- **deadlock-api trouve presque la même chose** avec son propre modèle (corrélation {fr(api['items'][0], 2)} "
        f"objet par objet, {fr(api['pairs'][1], 2)} par héros et objet).",
        "- **Ce n'est pas un effet causal** : un objet acheté dans des situations que le modèle ne voit pas (un "
        "adversaire très fort, une composition précise) hérite de leurs résultats. Voir les limites.",
        "",
        "## Données et méthode",
        "",
        f"Toutes les parties classées du {first_day} au {last_day} ({fr(res['n_matches'], 0)} parties), que le "
        f"modèle n'a jamais vues : {fr(res['n_all'], 0)} achats d'objets du magasin. Un objet revendu moins de "
        f"{MIN_HOLD_S} s après l'achat n'est pas un choix (annulation, ou composant absorbé par l'objet acheté dans la "
        f"foulée) : il reste {fr(res['n_kept'], 0)} achats, dont {fr(res['n_compared'], 0)} ont un point de comparaison.",
        "",
        "1. **Probabilité de victoire à l'achat** : celle de l'équipe de l'acheteur, à la seconde de l'achat, "
        "par le modèle du WPA (état de jeu, souls par héros, draft, rangs ; pas d'objets).",
        "2. **Écart au modèle** : victoire (1 ou 0) moins cette probabilité. Il dit si l'équipe a fait mieux "
        f"ou moins bien que prévu ensuite. En moyenne, il vaut {pp(res['mean_r'], 2)} point sur ces achats.",
        "3. **À situation égale** : on compare cet écart à celui des autres objets achetés dans la même "
        f"situation, c'est-à-dire même héros, même palier, même tranche de {TIME_BIN_S // 60} minutes et même "
        "dixième de probabilité de victoire. Le WPA d'un objet est la moyenne de ces différences.",
        "",
        "**+1,0** veut dire que les équipes de ses acheteurs ont gagné 1 point de pourcentage plus souvent "
        "qu'avec les autres objets achetés dans les mêmes situations. L'intervalle de confiance à 95 % regroupe "
        "les achats d'une même équipe dans une même partie, qui partagent le même résultat.",
        "",
        "### Pourquoi pas le taux de victoire ?",
        "",
        "Les gros objets s'achètent quand on a des souls, donc souvent quand on mène :",
        "",
        md_table(["Palier", "Achats", "Taux de victoire des acheteurs", "Probabilité de victoire à l'achat",
                  "Moment moyen de l'achat"],
                 [[int(t), fr(r.n, 0), pct(r.win), pct(r.wp), f"{r.t / 60:.0f} min"] for t, r in by_tier.iterrows()]),
        "",
        "Un objet de palier 4 « gagne » plus de la moitié du temps avant même d'agir. Le WPA retire cet "
        "avantage en comparant l'acheteur à ceux qui, dans la même situation, ont choisi autre chose.",
        "",
        "## Les objets se distinguent-ils vraiment ?",
        "",
        f"- **Reproductibilité.** Les WPA mesurés sur les parties paires et sur les parties impaires "
        f"(deux moitiés sans aucune partie commune) ont une corrélation de {fr(r_half, 2)} sur {n_half} objets.",
        f"- **Stabilité dans le temps.** Du {d0} au {d_before}, puis du {d_split} au {d_last} : "
        f"corrélation {fr(r_per, 2)} sur {n_per} objets. Il n'y a pas eu de grand changement d'équilibrage "
        "pendant la période.",
        f"- **Signal et bruit.** Hors bruit de mesure, les objets s'écartent de {fr(res['spread'] * 100, 2)} "
        f"point en écart type ; l'erreur type moyenne d'un objet est de {fr(res['noise'] * 100, 2)} point.",
    ]
    if old:
        lines.append(f"- **Indépendance du modèle.** Avec le modèle précédent (sans les souls par héros), sur les "
                     f"jours du {first_day} au {old[3]}, les WPA d'objets ont une corrélation de {fr(old[0], 3)} avec "
                     f"ceux d'aujourd'hui ; le plus grand écart est de {fr(old[1] * 100, 2)} point.")
    lines += [
        "",
        "## Le classement",
        "",
        "![WPA des objets en tête et en queue du classement](img/etude-objets.png)",
        "",
        f"Objets d'au moins {fr(MIN_PURCHASES, 0)} achats ; la table complète est dans "
        "[`donnees/wpa-objets.csv`](donnees/wpa-objets.csv).",
        "",
        f"### Les {SHOWN_ITEMS} meilleurs",
        "",
        md_table(["Objet", "Palier", "Emplacement", "Achats", "Victoires des acheteurs", "Probabilité à l'achat",
                  "Écart brut", "WPA à situation égale (IC 95 %)"], item_rows(big.head(SHOWN_ITEMS))),
        "",
        f"### Les {SHOWN_ITEMS} moins bons",
        "",
        md_table(["Objet", "Palier", "Emplacement", "Achats", "Victoires des acheteurs", "Probabilité à l'achat",
                  "Écart brut", "WPA à situation égale (IC 95 %)"], item_rows(big.tail(SHOWN_ITEMS).iloc[::-1])),
        "",
        "L'écart brut (victoires moins probabilité à l'achat) mélange l'objet et le héros, le moment et le "
        "palier ; le WPA compare à situation égale.",
        "",
        "## Selon le héros",
        "",
        f"Le même objet ne vaut pas la même chose sur tous les héros : hors bruit de mesure, sa valeur varie de "
        f"{fr(tau * 100, 2)} point (écart type) d'un héros à l'autre. Pour ne pas prendre le bruit des paires "
        "rares pour un effet, la valeur d'un héros est rapprochée de celle de l'objet d'autant plus qu'il en a "
        "acheté peu (Bayes empirique) : une paire rare garde surtout la valeur de l'objet, une paire fréquente "
        "garde la sienne.",
        "",
        md_table(["Héros (les plus joués)", "Parties", "Meilleurs objets", "Moins bons objets"], hero_blocks),
        "",
        f"Objets d'au moins {fr(HERO_EXAMPLE_MIN, 0)} achats par le héros. Toutes les paires sont dans "
        "[`donnees/wpa-objets-heros.csv`](donnees/wpa-objets-heros.csv), que la revue de partie utilise.",
        "",
        "Les objets dont la valeur change le plus d'un héros à l'autre :",
        "",
        md_table(["Objet", "Meilleur héros", "Moins bon héros", "Héros comparés"],
                 [[n, f"{bh} ({pp(bv)})", f"{wh} ({pp(wv)})", k] for _, n, bh, bv, wh, wv, k in spread_rows]),
        "",
        "## Selon le moment de l'achat",
        "",
        "Chaque achat est comparé aux autres achats de la même tranche de temps : le WPA par phase dit si "
        "l'objet est un meilleur choix tôt ou tard que les autres objets du moment. Les objets où l'écart est "
        "le plus grand :",
        "",
        md_table(["Objet", "Palier", "Acheté avant 10 min", "Acheté après 20 min"],
                 [[r.name, int(r.tier), pp(r.early), pp(r.late)] for r in timing.itertuples()]),
        "",
        "## Comparaison avec deadlock-api",
        "",
        "deadlock-api publie un WPA des objets expérimental (`/v1/analytics/item-wpa-stats`) avec la même idée : "
        "comparer un achat aux autres objets du même palier, achetés par le même héros, au même moment et à la "
        "même probabilité de victoire. Son modèle de probabilité et ses données diffèrent (parties classées et non "
        f"classées, {fr(api['api_n'], 0)} achats). Sans filtre de héros la requête dépasse le délai du serveur : elle "
        "est faite héros par héros, sur la même période et sans pondération par l'ancienneté.",
        "",
        md_table(["Niveau", "Paires comparées", "Corrélation", "Corrélation des rangs"],
                 [["Objet", api["items"][2], fr(api["items"][0], 2), fr(api["items"][1], 2)],
                  ["Héros × objet (500 achats ou plus des deux côtés)", fr(api["pairs"][2], 0), fr(api["pairs"][0], 2),
                   f"pondérée : {fr(api['pairs'][1], 2)}"]]),
        "",
        f"Les deux mesures donnent le même signe pour {pct(api['sign_agreement'])} des objets, et leurs valeurs "
        f"s'étalent autant (écart type des WPA d'objets : {fr(api['items'][4] * 100, 2)} point ici, "
        f"{fr(api['items'][3] * 100, 2)} chez deadlock-api). "
        "Deux modèles de probabilité différents mènent au même classement : le résultat tient à la comparaison à "
        "situation égale plus qu'au modèle.",
        "",
        "## Limites",
        "",
        "- **Observationnel.** Les acheteurs d'un objet ne sont pas tirés au hasard. La comparaison retire le "
        "héros, le palier, le moment et la probabilité de victoire, pas ce que le modèle ignore : la "
        "composition adverse, l'adversaire qui domine sa ligne, la raison de l'achat. Un objet défensif acheté "
        "contre un adversaire très fort peut sembler mauvais parce que la situation l'était.",
        "- **Le niveau des joueurs.** Si les bons joueurs choisissent plus souvent certains objets, une partie "
        "de leur avantage passe dans le WPA de ces objets.",
        "- **Un objet, pas un build.** Chaque achat est mesuré seul ; les combinaisons et l'ordre d'achat ne "
        "sont pas étudiés.",
        "- **Une période.** Les valeurs suivent l'équilibrage du moment et changeront avec les patchs.",
        "",
        "## Dans la revue de partie",
        "",
        "`scripts/match_review.py` lit `donnees/wpa-objets-heros.csv` : chaque achat du joueur suivi y est montré "
        "avec la valeur de l'objet pour son héros.",
        "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="2026-12-07", help="premier jour étudié (AAAA-MM-JJ)")
    parser.add_argument("--until", default="2026-12-16", help="jour de fin, exclu")
    parser.add_argument("--essai", type=int, help="calculer seulement N matchs du premier jour, sans rien garder")
    args = parser.parse_args()
    t_start = time.monotonic()

    first, last = date.fromisoformat(args.since), date.fromisoformat(args.until)
    days = [str(first + timedelta(d)) for d in range((last - first).days)]
    model = load_wpa_model()
    if min(days) < min(model["splits"]["test"]):
        raise SystemExit(f"La période commence avant les journées de test du modèle ({min(model['splits']['test'])}) : "
                         "le modèle aurait vu ces parties à l'entraînement.")
    if args.essai:
        trial = OBJETS_DB.with_name("objets_essai.duckdb")
        trial.unlink(missing_ok=True)
        n, n_buys = collect_day(str(DB_PATH), str(trial), days[0], args.essai)
        print(f"Essai : {n:,} matchs, {n_buys:,} achats ({time.monotonic() - t_start:.0f} s)")
        return
    collect(days)
    print(f"Achats calculés ({time.monotonic() - t_start:.0f} s)")
    res = analyse(days[0], days[-1])
    print(f"Mesures faites ({time.monotonic() - t_start:.0f} s)")
    write_tables(res["overall"], res["by_phase"], res["by_hero"], res)
    write_report(res, time.monotonic() - t_start)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - t_start:.0f} s)")


if __name__ == "__main__":
    main()
