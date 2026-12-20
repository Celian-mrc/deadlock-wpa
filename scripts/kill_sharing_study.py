"""Étude : partager le gain d'un kill selon la contribution de chacun au combat fatal.

Le WPA du projet partage le gain d'un kill entre le tueur et ses assistants probables, estimés à l'échelle de
l'intervalle entre deux instantanés (3 à 5 min). Les métadonnées complètes de chaque partie (match_metadata.py)
permettent de reconstituer, à la seconde près, les dégâts, soins et contrôles de chaque joueur pendant le combat
fatal (kill_contribution.py). On compare six règles de partage :

- tueur et assistants à égalité (règle du projet), tueur compté double, tueur seul (étude des joueurs) ;
- selon les dégâts du combat fatal ; dégâts + soins ; dégâts + soins + contrôles.

Échantillon : des joueurs réguliers tirés au hasard (au moins 25 parties sur la période) et toutes leurs parties,
jusqu'à 2 000 parties, dans la base de l'étude des joueurs :

    WPA_DATA_DIR=data/joueurs python scripts/kill_sharing_study.py

Les métadonnées sont téléchargées une fois (environ 180 Ko par partie, 1,5 s entre deux requêtes). Si des extraits
de démos sont présents (demo_extract.py), le rapport y ajoute la validation de la reconstruction coup par coup.
Sortie : docs/etude-partage-kills.md et docs/img/etude-partage-kills.png, sans aucun identifiant de joueur.
"""

import argparse
import collections
import csv
import math
import random
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import duckdb
import matplotlib
import numpy as np
import pandas as pd

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker  # noqa: E402

from compute_wpa import load_wpa_model, run_wpa  # noqa: E402
from kill_contribution import CONTRIBUTION_SCORE, RANGE, matrix_windows, reconstruct_match  # noqa: E402
from lake import PROJECT_ROOT, REFERENCE_DIR, data_dir, utf8_output  # noqa: E402
from match_metadata import fetch, load_raw, metadata_dir  # noqa: E402
from player_study import (AXIS, GRID, INK, INK_2, MATCHES_SQL, PLAYER_MATCH_SQL, SERIES,  # noqa: E402
                          SURFACE, fisher_ci, games_for, split_half, variance_components)
from train_model import md_table  # noqa: E402

REPORT_PATH = PROJECT_ROOT / "docs" / "etude-partage-kills.md"
FIGURE_PATH = PROJECT_ROOT / "docs" / "img" / "etude-partage-kills.png"
SAMPLE_SIZE, MIN_GAMES, SEED = 2000, 25, 20261220
BOOTSTRAP = 2000  # rééchantillonnages des joueurs pour l'intervalle de confiance de la fiabilité
COPIED_TABLES = ["matches", "objectives", "mid_boss", "players", "snapshots", "deaths", "items", "match_context"]
MIN_HERO_GAMES = 150
REFERENCE_COLOR = "#a3a3a3"  # règle du projet, en retrait derrière la nouvelle règle (SERIES)

RULES = {
    "wpa_partage": "Tueur et assistants à égalité (règle du projet)",
    "wpa_tueur_x2": "Le tueur compte double",
    "wpa_tueur": "Tueur seul",
    "wpa_degats": "Selon les dégâts du combat fatal",
    "wpa_degats_soins": "Dégâts + soins",
    "wpa_contribution": "Dégâts + soins + contrôles",
    "wpa_contribution_cc2": "Idem, contrôles comptés double (sensibilité)",
}
# Score de chaque coéquipier du tueur. dps : dégâts de l'équipe sur la victime par seconde de combat, pour
# convertir une seconde de contrôle (pondérée, voir kill_contribution.CC_WEIGHTS) en dégâts.
SCORES = {"wpa_degats": "damage", "wpa_degats_soins": "damage + heal", "wpa_contribution": CONTRIBUTION_SCORE,
          "wpa_contribution_cc2": "damage + heal + 2 * cc * dps"}


def study_dir() -> Path:
    return data_dir() / "partage"


def demo_dir() -> Path:
    return data_dir() / "demos"


# --- 1. Échantillon et WPA -------------------------------------------------------------------------

def select_sample(src: Path, since: str, until: str, size: int = SAMPLE_SIZE) -> tuple[list[int], list[int]]:
    """Joueurs réguliers tirés au hasard et toutes leurs parties de la période, jusqu'à `size` parties."""
    with duckdb.connect(str(src), read_only=True) as con:
        players = con.execute(f"""
            SELECT p.account_id, list(p.match_id ORDER BY p.match_id) AS ids
            FROM players p JOIN matches m USING (match_id)
            WHERE m.start_time >= TIMESTAMP '{since}' AND m.start_time < TIMESTAMP '{until}' AND p.account_id > 0
            GROUP BY 1 HAVING count(*) >= {MIN_GAMES} ORDER BY 1""").fetchall()
    random.Random(SEED).shuffle(players)
    cohort, matches = [], set()
    for account, ids in players:
        if len(matches | set(ids)) > size:
            break
        cohort.append(account)
        matches.update(ids)
    return sorted(matches), cohort


def build_sample_db(db: Path, src: Path, ids: list[int], since: str, until: str) -> None:
    """Copie les parties de l'échantillon et calcule leur WPA avec le calcul du projet (règles de l'étude des
    joueurs comprises). Sauté si la base contient déjà exactement ces parties."""
    if db.exists():
        with duckdb.connect(str(db), read_only=True) as con:
            tables = {r[0] for r in con.execute("SHOW TABLES").fetchall()}
            if {"sample_ids", "etude_parties"} <= tables and \
                    sorted(r[0] for r in con.execute("SELECT match_id FROM sample_ids").fetchall()) == ids:
                return
        db.unlink()
    db.parent.mkdir(parents=True, exist_ok=True)
    with duckdb.connect(str(db)) as con:
        con.execute(f"ATTACH '{src.as_posix()}' AS src (READ_ONLY)")
        con.execute("CREATE TABLE sample_ids AS SELECT unnest(?::BIGINT[]) AS match_id", [ids])
        for table in COPIED_TABLES:
            con.execute(f"CREATE TABLE {table} AS SELECT * FROM src.{table} WHERE match_id IN (SELECT match_id FROM sample_ids)")
        con.execute("DETACH src")
        first, last = datetime.fromisoformat(since), datetime.fromisoformat(until)
        days = [(first + timedelta(days=d)).date().isoformat() for d in range((last - first).days)]
        run_wpa(con, load_wpa_model(), days, verbose=False)
        con.execute(f"CREATE TABLE etude_parties AS {PLAYER_MATCH_SQL}")
        con.execute(f"CREATE TABLE etude_matchs AS {MATCHES_SQL}")


def compute_contributions(db: Path, ids: list[int]) -> None:
    """Table contributions : une ligne par (kill, coéquipier du tueur). Les parties déjà traitées sont sautées."""
    with duckdb.connect(str(db)) as con:
        con.execute("""CREATE TABLE IF NOT EXISTS contributions (match_id BIGINT, victim_slot INTEGER, t INTEGER,
            killer_slot INTEGER, mate_slot INTEGER, damage DOUBLE, heal DOUBLE, cc DOUBLE, fight_len INTEGER,
            deaths_in_window INTEGER, uncertain_s INTEGER)""")
        done = {r[0] for r in con.execute("SELECT DISTINCT match_id FROM contributions").fetchall()}
        todo = [m for m in ids if m not in done]
        start, batch = time.monotonic(), []
        for k, m in enumerate(todo, 1):
            for (b, t), kill in reconstruct_match(load_raw(metadata_dir() / f"{m}.meta.raw")).items():
                for a in kill["damage"]:
                    batch.append((m, b, t, kill["killer"], a, kill["damage"][a], kill["heal"][a], kill["cc"][a],
                                  kill["fight_len"], kill["deaths_in_window"], kill["uncertain"][a]))
            if k % 250 == 0 or k == len(todo):
                frame = pd.DataFrame(batch, columns=["match_id", "victim_slot", "t", "killer_slot", "mate_slot", "damage",
                                                     "heal", "cc", "fight_len", "deaths_in_window", "uncertain_s"])
                con.register("batch_df", frame)
                con.execute("INSERT INTO contributions SELECT * FROM batch_df")
                con.unregister("batch_df")
                batch = []
                print(f"  contributions : {k}/{len(todo)} parties ({time.monotonic() - start:.0f} s)", flush=True)


# --- 2. Règles de partage ----------------------------------------------------------------------------

def compare_rules(db: Path) -> tuple[pd.DataFrame, dict]:
    """WPA individuel de chaque joueur-partie selon chaque règle, et part du crédit des kills qui va aux
    coéquipiers du tueur. Un kill sans contribution reconstituée garde la règle du projet."""
    con = duckdb.connect(str(db), read_only=True)
    con.execute("""
        CREATE TEMP TABLE kill_team AS
        SELECT ev.event_id, ev.match_id, ev.gain, ks.player_slot, ks.is_killer, ks.share AS share_partage,
               c.damage, c.heal, c.cc,
               coalesce(sum(c.damage) OVER (PARTITION BY ev.event_id) / nullif(c.fight_len, 0), 0) AS dps
        FROM wpa_event_values ev
        JOIN wpa_kill_shares ks USING (event_id)
        LEFT JOIN contributions c ON c.match_id = ev.match_id AND c.victim_slot = ev.loser_slot AND c.t = ev.t
                                  AND c.mate_slot = ks.player_slot
        WHERE ev.kind = 'kill' AND ev.actor_slot IS NOT NULL""")
    df = con.execute("SELECT e.*, m.start_time FROM etude_parties e JOIN etude_matchs m USING (match_id)").df()
    kills = con.execute("SELECT event_id, gain, share_partage FROM kill_team WHERE is_killer").df()
    s = kills["share_partage"]
    info = {"n_kills": len(kills), "team_share": {
        "wpa_partage": float((kills["gain"] * (1 - s)).sum() / kills["gain"].sum()),
        "wpa_tueur_x2": float((kills["gain"] * (1 - s) / (1 + s)).sum() / kills["gain"].sum()),  # tueur : 2s/(1+s)
        "wpa_tueur": 0.0}}
    for rule, score in SCORES.items():
        shares = con.execute(f"""
            WITH sc AS (SELECT *, coalesce({score}, 0) AS score FROM kill_team),
            sh AS (SELECT *, score / nullif(sum(score) OVER (PARTITION BY event_id), 0) AS share_rule FROM sc)
            SELECT event_id, match_id, gain, player_slot, is_killer, coalesce(share_rule, share_partage) AS share,
                   share_rule IS NOT NULL AS reconstructed FROM sh""").df()
        killer = shares[shares["is_killer"]]
        info["team_share"][rule] = float((killer["gain"] * (1 - killer["share"])).sum() / killer["gain"].sum())
        info.setdefault("reconstructed", float(killer["reconstructed"].mean()))
        credit = (shares.assign(credit=shares["gain"] * shares["share"])
                  .groupby(["match_id", "player_slot"])["credit"].sum().rename(rule + "_credit").reset_index())
        df = df.merge(credit, on=["match_id", "player_slot"], how="left").fillna({rule + "_credit": 0.0})
        df[rule] = df["wpa_partage"] - df["wpa_kills"] - df["wpa_assists"] + df[rule + "_credit"]
        totals = df.groupby(["match_id", "team"])[[rule, "wpa_partage"]].sum()
        if not np.allclose(totals[rule], totals["wpa_partage"]):
            raise SystemExit(f"{rule} : le partage doit garder le total de chaque équipe.")
    con.close()
    return df, info


def stability(df: pd.DataFrame, cohort: set[int]) -> dict:
    """Fiabilité d'une partie (joueurs d'au moins 2 parties) et corrélation pair/impair (joueurs de la cohorte),
    mesures corrigées du héros sur l'échantillon."""
    df = df.sort_values(["account_id", "start_time", "match_id"])
    games = df.groupby("account_id").size()
    multi = df["account_id"].map(games) >= 2
    n_players = int(df.loc[multi, "account_id"].nunique())
    counts = np.random.default_rng(SEED).multinomial(n_players, np.full(n_players, 1 / n_players), size=BOOTSTRAP)
    out, boot = {}, {}
    for rule in RULES:
        adj = df[rule] - df.groupby("hero_id")[rule].transform("mean")
        vb, vw = variance_components(adj[multi], df.loc[multi, "account_id"])
        r, n = split_half(df.assign(x=adj)[df["account_id"].isin(cohort)], "x")
        boot[rule] = bootstrap_reliability(adj[multi], df.loc[multi, "account_id"], counts)
        out[rule] = (vb / (vb + vw), games_for(0.8, vb, vw), r, fisher_ci(r, n), n,
                     tuple(np.percentile(boot[rule], [2.5, 97.5])),
                     tuple(np.percentile(boot[rule] - boot["wpa_partage"], [2.5, 97.5])))
    out["n_players"] = n_players
    return out


def bootstrap_reliability(values: pd.Series, groups: pd.Series, counts: np.ndarray) -> np.ndarray:
    """Fiabilité d'une partie pour chaque rééchantillonnage des joueurs (une ligne de `counts` : nombre de tirages
    de chaque joueur, dans l'ordre de tri des identifiants). Même estimateur que variance_components : un joueur tiré
    deux fois compte comme deux joueurs."""
    x = values.to_numpy()
    by = pd.DataFrame({"x": x, "x2": x ** 2, "g": groups.to_numpy()}).groupby("g")
    n, s, q = by.size().to_numpy(float), by["x"].sum().to_numpy(), by["x2"].sum().to_numpy()
    k = counts.sum(1)
    total = counts @ n
    ms_within = (counts @ (q - s ** 2 / n)) / (total - k)
    ms_between = (counts @ (s ** 2 / n) - (counts @ s) ** 2 / total) / (k - 1)
    n0 = (total - (counts @ n ** 2) / total) / (k - 1)
    vb = np.maximum((ms_between - ms_within) / n0, 0.0)
    return vb / (vb + ms_within)


def hero_means(df: pd.DataFrame) -> pd.DataFrame:
    with open(REFERENCE_DIR / "heroes.csv", encoding="utf-8") as f:
        names = {int(r["hero_id"]): r["name"] for r in csv.DictReader(f)}
    by_hero = df.groupby("hero_id")[list(RULES)].mean().mul(100)
    by_hero["parties"] = df.groupby("hero_id").size()
    by_hero = by_hero[by_hero["parties"] >= MIN_HERO_GAMES]
    by_hero.index = [names.get(h, str(h)) for h in by_hero.index]
    return by_hero.assign(ecart=by_hero["wpa_contribution"] - by_hero["wpa_partage"])


# --- 3. Validation sur des démos ---------------------------------------------------------------------

def _shares(d: dict, keys: list[int]) -> dict | None:
    total = sum(d.get(a, 0.0) for a in keys)
    return {a: d.get(a, 0.0) / total for a in keys} if total > 0 else None


def demo_validation() -> dict | None:
    """Compare la reconstruction aux dégâts coup par coup des démos extraites (demo_extract.py)."""
    matches = sorted(int(p.name.split("_")[0]) for p in demo_dir().glob("*_damage.parquet")) if demo_dir().exists() else []
    matches = [m for m in matches if (metadata_dir() / f"{m}.meta.raw").exists()]
    if not matches:
        return None
    res, assists, distances = collections.defaultdict(list), collections.Counter(), collections.defaultdict(list)
    con = duckdb.connect()
    for m in matches:
        mi = load_raw(metadata_dir() / f"{m}.meta.raw")
        team = {p["player_slot"]: p["team"] for p in mi["players"]}
        slot = {p["hero_id"]: p["player_slot"] for p in mi["players"]}
        hits = collections.defaultdict(list)  # victime -> [(instant, tireur, dégâts)]
        for sec, dmg, v, a in con.execute(f"SELECT seconds, damage, victim_hero_id, attacker_hero_id FROM "
                                           f"'{(demo_dir() / f'{m}_damage.parquet').as_posix()}'").fetchall():
            if slot.get(v) is not None and slot.get(a) is not None and team[slot[a]] != team[slot[v]]:
                hits[slot[v]].append((sec, slot[a], dmg))
        kills = con.execute(f"SELECT seconds, tick, victim_hero_id, attacker_hero_id, assister_hero_ids FROM "
                            f"'{(demo_dir() / f'{m}_kills.parquet').as_posix()}'").fetchall()
        positions = con.execute(f"SELECT tick, hero_id, x, y, health FROM "
                                f"'{(demo_dir() / f'{m}_positions_kills.parquet').as_posix()}'").df()

        def truth(v, t0, t1):
            out = collections.Counter()
            for s, a, x in hits[v]:
                if t0 < s <= t1:
                    out[a] += x
            return out

        samples, window = matrix_windows(mi, "damage")
        for (b, t), kill in reconstruct_match(mi).items():
            exact = [k for k in kills if slot.get(k[2]) == b and abs(k[0] - t) <= 2]
            if not exact:
                continue
            mates = list(kill["damage"])
            j = next(i for i, st in enumerate(samples) if t <= st)
            d_window = {a: window[(a, b)][j] - (window[(a, b)][j - 1] if j else 0) if (a, b) in window else 0.0
                        for a in mates}
            p_true = _shares(truth(b, t - kill["fight_len"], exact[0][0]), mates)
            p_rec, p_win = _shares(kill["damage"], mates), _shares(d_window, mates)
            if not (p_true and p_rec and p_win):
                continue
            top = lambda p: max(p, key=p.get)  # noqa: E731
            tvd = lambda p, q: sum(abs(p[a] - q[a]) for a in p) / 2  # noqa: E731
            group = "single" if kill["deaths_in_window"] == 1 else "multi"
            for g in ("all", group):
                res[g, "killer_top"].append(top(p_true) == kill["killer"])
                res[g, "top_rec"].append(top(p_rec) == top(p_true))
                res[g, "top_win"].append(top(p_win) == top(p_true))
                res[g, "tvd_rec"].append(tvd(p_rec, p_true))
                res[g, "tvd_win"].append(tvd(p_win, p_true))
                res[g, "scale"].append(sum(kill["damage"].values()) / max(sum(truth(b, t - kill["fight_len"], exact[0][0]).values()), 1))
        for sec, tick, v, a, assisters in kills:
            if slot.get(v) is None or slot.get(a) is None:
                continue
            last10 = truth(slot[v], sec - 10, sec)
            snap = positions[positions["tick"] == tick].set_index("hero_id")
            for h in assisters:
                if slot.get(h) is None:
                    continue
                assists["total"] += 1
                assists["sans dégâts"] += last10.get(slot[h], 0) <= 0
            if v not in snap.index:
                continue
            for h, row in snap.iterrows():
                if h in (v, a) or slot.get(h) is None or team[slot[h]] != team[slot[a]] or row["health"] <= 0:
                    continue
                dist = math.hypot(row["x"] - snap.loc[v, "x"], row["y"] - snap.loc[v, "y"])
                key = ("assistant sans dégâts" if last10.get(slot[h], 0) <= 0 else "assistant avec dégâts") \
                    if h in assisters else "non crédité"
                distances[key].append(dist)
    return {"matches": len(matches), "res": res, "assists": assists, "distances": distances}


# --- Figure et rapport -------------------------------------------------------------------------------

def plot_heroes(by_hero: pd.DataFrame) -> None:
    """Pour chaque héros, WPA moyen par partie : règle du projet (gris) -> dégâts + soins + contrôles (bleu)."""
    h = by_hero.sort_values("wpa_contribution")
    y = np.arange(len(h))
    height = 0.24 * len(h) + 1.7
    fig, ax = plt.subplots(figsize=(8.6, height))
    fig.subplots_adjust(left=0.2, right=0.97, top=1 - 1.2 / height, bottom=0.5 / height)
    ax.hlines(y, h["wpa_partage"], h["wpa_contribution"], color=AXIS, linewidth=1.2, zorder=1)
    ref = ax.scatter(h["wpa_partage"], y, s=34, color=REFERENCE_COLOR, zorder=2, edgecolors=SURFACE, linewidths=1.5)
    new = ax.scatter(h["wpa_contribution"], y, s=40, color=SERIES, zorder=3, edgecolors=SURFACE, linewidths=1.5)
    ax.axvline(0, color=AXIS, linewidth=0.8)
    ax.set_ylim(-0.6, len(h) - 0.4)
    ax.set_yticks(y, h.index)
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:+g}".replace(".", ",").replace("+0", "0")))
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=8.5, length=0)
    ax.tick_params(axis="y", colors=INK)
    ax.set_xlabel("WPA individuel moyen par partie (points de pourcentage)", color=INK_2, fontsize=8.5)
    fig.text(0.012, 1 - 0.25 / height, "Qui gagne au partage selon la contribution ?", fontsize=12.5, color=INK,
             fontweight="bold", va="top")
    fig.text(0.012, 1 - 0.58 / height, f"Héros d'au moins {MIN_HERO_GAMES} parties de l'échantillon, triés selon la "
             "nouvelle règle", fontsize=8.5, color=INK_2, va="top")
    fig.legend([ref, new], ["Tueur et assistants à égalité (règle du projet)",
                            "Selon la contribution : dégâts + soins + contrôles"],
               loc="upper left", bbox_to_anchor=(0.005, 1 - 0.78 / height), ncol=2, frameon=False, fontsize=8.5,
               labelcolor=INK, handletextpad=0.3, columnspacing=1.6)
    FIGURE_PATH.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(FIGURE_PATH, dpi=150, facecolor=SURFACE)
    plt.close(fig)


def write_report(n_matches, cohort, df, info, stab, by_hero, demos, args, elapsed) -> None:
    fr = lambda v, d=1: f"{v:.{d}f}".replace(".", ",")  # noqa: E731
    pct = lambda v: f"{100 * sum(v) / len(v):.0f} %"  # noqa: E731
    lines = [
        "# Partager un kill selon la contribution au combat fatal", "",
        f"*Généré par `scripts/kill_sharing_study.py` le {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        "Ne pas modifier à la main : relancer le script.*", "",
        "## Données", "",
        f"- **{n_matches:,} parties classées** du {args.since} au {args.until} (exclu) : toutes les parties de "
        f"{len(cohort)} joueurs tirés au hasard parmi ceux qui ont joué au moins {MIN_GAMES} parties sur la période. "
        "Le modèle n'a vu aucune de ces journées à l'entraînement.",
        f"- Pour chacune, les métadonnées complètes de Valve : matrice de dégâts, soins et contrôles par tranche de "
        f"180 s, et trajectoires à la seconde. **{info['n_kills']:,} kills de joueurs**, dont "
        f"{fr(100 * info['reconstructed'])} % avec une contribution reconstituée ; les autres gardent la règle du projet.",
        "", "## Méthode", "",
        "Pour chaque kill, la contribution de chaque coéquipier du tueur pendant le combat fatal (les `time_to_kill_s` "
        "+ 1 secondes avant la mort) est reconstituée à la seconde (`scripts/kill_contribution.py`) :", "",
        f"- **dégâts** : ses dégâts sur la victime dans la tranche de 180 s, répartis sur les secondes où il est à moins "
        f"de {RANGE:,.0f} unités de la victime pendant qu'elle perd des points de vie ;",
        "- **soins** : ses soins aux alliés qui combattent près de la victime, répartis sur les secondes où ils "
        "regagnent des points de vie à sa portée (les soins sur soi ne comptent pas) ;",
        "- **contrôles** : ses contrôles sur la victime, pondérés (étourdissement, sommeil, peur : 1 ; enracinement, "
        "silence, désarmement, attache : 0,5 ; ralentissement : 0,2) ; une seconde de contrôle vaut une seconde des "
        "dégâts de l'équipe sur la victime pendant le combat.", "",
        "Le gain du kill est partagé au prorata. La somme des WPA de chaque équipe ne change pas.", "",
    ]
    if demos:
        r, a, dist = demos["res"], demos["assists"], demos["distances"]
        rows = []
        for g, label in [("all", "Tous"), ("single", "Une seule mort dans la tranche"), ("multi", "Plusieurs morts dans la tranche")]:
            if r[g, "tvd_rec"]:
                rows.append([label, len(r[g, "tvd_rec"]), f"{pct(r[g, 'top_rec'])} / {pct(r[g, 'top_win'])}",
                             f"{np.mean(r[g, 'tvd_rec']):.2f} / {np.mean(r[g, 'tvd_win']):.2f}",
                             f"{np.median(r[g, 'scale']):.2f}"])
        q = lambda v, p: float(np.quantile(v, p)) if v else float("nan")  # noqa: E731
        lines += [
            "## 1. Validation sur des démos", "",
            f"Les démos enregistrent chaque coup : qui frappe qui, combien, à quel instant. Sur {demos['matches']} parties "
            "(démos extraites avec `scripts/demo_extract.py`), on compare la part de chaque coéquipier dans les dégâts du "
            "combat fatal : vérité, reconstruction à la seconde et simple tranche de 180 s.", "",
            md_table(["Kills", "Nombre", "Premier contributeur retrouvé (seconde / tranche)",
                      "Écart moyen des parts (seconde / tranche)", "Dégâts reconstitués / réels"], rows), "",
            "- L'écart des parts est la moitié de la somme des écarts absolus : 0 = parts identiques, 1 = opposées.",
            f"- Dans la vérité, le tueur n'est le premier contributeur aux dégâts que dans {pct(r['all', 'killer_top'])} "
            "des kills.", "",
            "## 2. Comment le jeu attribue une assistance", "",
            f"- {fr(100 * a['sans dégâts'] / max(a['total'], 1), 0)} % des {a['total']} assistances des démos vont à des "
            "joueurs qui n'ont pas touché la victime dans ses 10 dernières secondes.",
            f"- Distance à la victime au moment du kill : les assistants sans dégâts sont à {q(dist['assistant sans dégâts'], 0.5):,.0f} "
            f"unités en médiane et {q(dist['assistant sans dégâts'], 0.95):,.0f} au 95e centile ; les coéquipiers vivants "
            f"non crédités, à {q(dist['non crédité'], 0.05):,.0f} unités au 5e centile. Le jeu crédite tout coéquipier "
            "proche de la victime, comme l'annonce le wiki.", "",
        ]
    n = 3 if demos else 1
    rows, clear = [], []
    for rule, label in RULES.items():
        icc, need, rr, (lo, hi), _, (blo, bhi), (dlo, dhi) = stab[rule]
        gap = "—" if rule == "wpa_partage" else f"{dlo:+.3f} à {dhi:+.3f}"
        rows.append([label, f"{100 * info['team_share'][rule]:.0f} %", f"{icc:.3f} ({blo:.3f} à {bhi:.3f})", gap,
                     f"{need:.0f}", f"{rr:.2f} ({lo:.2f} à {hi:.2f})"])
        if rule != "wpa_partage" and (dlo > 0 or dhi < 0):
            clear.append(f"{label.lower()} ({'plus' if dlo > 0 else 'moins'} fiable)")
    n_split = stab["wpa_partage"][4]
    verdict = ("Aucune règle ne se distingue nettement de la règle du projet : tous les intervalles de l'écart "
               "contiennent 0. Cet échantillon ne permet pas de les départager sur la stabilité." if not clear else
               "Seules ces règles se distinguent nettement de la règle du projet (intervalle de l'écart sans 0) : "
               + ", ".join(clear) + ".")
    lines += [
        f"## {n}. Les règles comparées", "",
        f"La fiabilité d'une partie est mesurée sur les {stab['n_players']:,} joueurs d'au moins 2 parties de "
        f"l'échantillon, la corrélation pair/impair sur les {n_split} joueurs tirés au hasard (mesures corrigées du "
        "héros). Comme dans l'étude des joueurs, plus la fiabilité est haute, moins il faut de parties pour juger un "
        f"joueur. Les intervalles de la fiabilité viennent de {BOOTSTRAP:,} rééchantillonnages des joueurs ; l'écart "
        "avec la règle du projet est calculé sur les mêmes rééchantillonnages.", "",
        md_table(["Règle", "Part du crédit des kills pour les coéquipiers du tueur", "Fiabilité d'une partie (IC 95 %)",
                  "Écart avec la règle du projet (IC 95 %)", "Parties pour 0,8", "Pair / impair (IC 95 %)"], rows), "",
        verdict, "",
        "La valeur prédictive, critère principal de l'étude des joueurs, demanderait les métadonnées de presque toutes "
        "les parties de la période : elle n'est pas mesurée ici.", "",
        f"## {n + 1}. Par héros", "",
        "![WPA moyen par héros selon la règle du projet et selon la contribution](img/etude-partage-kills.png)", "",
    ]
    cols = ["wpa_partage", "wpa_tueur", "wpa_degats", "wpa_degats_soins", "wpa_contribution", "parties"]
    fmt = lambda h: [h.name, *(f"{h[c]:+.1f}" for c in cols[:-1]), f"{h['parties']:,.0f}"]  # noqa: E731
    head = ["Héros", "À égalité", "Tueur seul", "Dégâts", "+ soins", "+ contrôles", "Parties"]
    lines += [
        "WPA individuel moyen par partie, en points de pourcentage. Héros qui gagnent le plus à la contribution :", "",
        md_table(head, [fmt(h) for _, h in by_hero.sort_values("ecart", ascending=False).head(6).iterrows()]), "",
        "Héros qui perdent le plus :", "",
        md_table(head, [fmt(h) for _, h in by_hero.sort_values("ecart").head(6).iterrows()]), "",
        "## Limites", "",
        "- Les boucliers donnés aux alliés ne sont pas dans la matrice de Valve : les héros qui protègent par des "
        "boucliers restent sous-évalués.",
        "- Les poids des contrôles et leur conversion en dégâts sont des choix ; les compter double change peu les "
        "résultats (dernière ligne du tableau).",
        "- Le recalage des trajectoires reste incertain de plus de 2 s pour une partie des joueurs, et la répartition "
        "à la seconde suppose que les dégâts suivent la perte de points de vie de la victime.",
        "- Les sauvetages (alliés soustraits à une mort probable) ne passent pas par les kills : voir "
        "docs/etude-sauvetages.md.", "",
        f"*Calcul : {elapsed:.0f} s.*", "",
    ]
    REPORT_PATH.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default="2026-12-07", help="premier jour (AAAA-MM-JJ)")
    parser.add_argument("--until", default="2026-12-16", help="jour de fin, exclu")
    parser.add_argument("--size", type=int, default=SAMPLE_SIZE, help="nombre de parties visé")
    args = parser.parse_args()
    start = time.monotonic()
    src = data_dir() / "wpa.duckdb"
    ids, cohort = select_sample(src, args.since, args.until, args.size)
    print(f"échantillon : {len(ids)} parties de {len(cohort)} joueurs")
    failed = fetch(ids)
    ids = [m for m in ids if m not in set(failed)]
    db = study_dir() / "partage.duckdb"
    build_sample_db(db, src, ids, args.since, args.until)
    print(f"WPA de l'échantillon calculé ({time.monotonic() - start:.0f} s)")
    compute_contributions(db, ids)
    df, info = compare_rules(db)
    stab = stability(df, set(cohort))
    by_hero = hero_means(df)
    demos = demo_validation()
    plot_heroes(by_hero)
    write_report(len(ids), cohort, df, info, stab, by_hero, demos, args, time.monotonic() - start)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - start:.0f} s)")


if __name__ == "__main__":
    main()
