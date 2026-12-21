"""Références de farm et de pics de puissance, par héros et par rang, pour la revue.

Sur les parties classées de la base (WPA_DATA_DIR=data/joueurs : 362 098 parties du 7 au 15 décembre), pour
chaque héros et chaque palier de rang moyen de la partie (Initiate = 1 … Eternus = 11, et 0 pour tous rangs) :

- net worth à 10, 20 et 30 minutes (interpolé entre les deux relevés de Valve qui encadrent l'instant), médiane
  et quartiles, sur les parties qui durent au moins jusque-là ;
- instant du premier objet de palier 3 et de palier 4 terminé (médiane, parmi les joueurs qui en terminent un ;
  un objet revendu dans les 15 secondes ne compte pas : annulé ou fondu dans un objet supérieur).

Sortie (agrégats, sans identifiant) : docs/donnees/farm-heros.csv.

    WPA_DATA_DIR=data/joueurs python scripts/farm_reference.py
"""

import csv
import time

import duckdb

from item_study import MIN_HOLD_S
from lake import PROJECT_ROOT, REFERENCE_DIR, data_dir, utf8_output

OUT = PROJECT_ROOT / "docs" / "donnees" / "farm-heros.csv"
MINUTES = (10, 20, 30)
MIN_PLAYERS = 50  # en dessous, la ligne héros × rang n'est pas écrite (la revue prend alors la ligne tous rangs)


def main() -> None:
    utf8_output()
    db = data_dir() / "wpa.duckdb"
    if not db.exists():
        raise SystemExit(f"Base absente : {db}")
    start = time.monotonic()
    con = duckdb.connect(str(db), read_only=True)
    con.execute("SET enable_progress_bar = false")
    worth = []
    for m in MINUTES:
        t = 60 * m
        worth.append(f"""
            nw{m} AS (
              SELECT s.match_id, s.player_slot,
                     arg_max(s.net_worth::DOUBLE, s.t) FILTER (WHERE s.t <= {t}) AS a,
                     max(s.t::DOUBLE) FILTER (WHERE s.t <= {t}) AS ta,
                     arg_min(s.net_worth::DOUBLE, s.t) FILTER (WHERE s.t >= {t}) AS b,
                     min(s.t::DOUBLE) FILTER (WHERE s.t >= {t}) AS tb
              FROM snapshots s JOIN matches m USING (match_id)
              WHERE m.duration_s >= {t + 60}
              GROUP BY 1, 2),
            v{m} AS (
              SELECT match_id, player_slot,
                     CASE WHEN tb = ta THEN a ELSE a + (b - a) * ({t} - ta) / (tb - ta) END AS souls_{m}
              FROM nw{m} WHERE a IS NOT NULL AND b IS NOT NULL)""")
    con.execute(f"""
        CREATE TEMP TABLE per_player AS
        WITH {", ".join(worth)},
        firsts AS (
          SELECT match_id, player_slot,
                 min(t::DOUBLE) FILTER (WHERE tier = 3) AS first_t3, min(t::DOUBLE) FILTER (WHERE tier = 4) AS first_t4
          FROM items
          WHERE item_type = 'upgrade' AND (sold_time_s IS NULL OR sold_time_s::BIGINT - t::BIGINT >= {MIN_HOLD_S})
          GROUP BY 1, 2)
        SELECT p.hero_id, m.average_badge // 10 AS rank_tier, v10.souls_10, v20.souls_20, v30.souls_30,
               f.first_t3, f.first_t4
        FROM players p JOIN matches m USING (match_id)
        LEFT JOIN v10 USING (match_id, player_slot) LEFT JOIN v20 USING (match_id, player_slot)
        LEFT JOIN v30 USING (match_id, player_slot) LEFT JOIN firsts f USING (match_id, player_slot)
        WHERE m.average_badge IS NOT NULL""")
    stats = ", ".join(
        f"quantile_cont(souls_{m}, 0.5) AS s{m}, quantile_cont(souls_{m}, 0.25) AS s{m}q1, "
        f"quantile_cont(souls_{m}, 0.75) AS s{m}q3" for m in MINUTES)
    rows = con.execute(f"""
        SELECT hero_id, rank_tier, count(*) AS n, {stats},
               quantile_cont(first_t3, 0.5) AS t3, quantile_cont(first_t4, 0.5) AS t4,
               avg((first_t4 IS NOT NULL)::INT) AS share_t4
        FROM (SELECT * FROM per_player UNION ALL SELECT hero_id, 0, souls_10, souls_20, souls_30, first_t3, first_t4
              FROM per_player)
        GROUP BY 1, 2 HAVING count(*) >= {MIN_PLAYERS} ORDER BY 1, 2""").fetchall()
    names = {}
    with open(REFERENCE_DIR / "heroes.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            names[int(r["hero_id"])] = r["name"]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["hero_id", "hero", "rang", "joueurs"]
                   + [f"souls_{m}{q}" for m in MINUTES for q in ("_mediane", "_q1", "_q3")]
                   + ["premier_t3_mediane_s", "premier_t4_mediane_s", "part_avec_t4"])
        for r in rows:
            hero, tier, n = r[0], r[1], r[2]
            vals = [None if v is None else round(v) for v in r[3:3 + 3 * len(MINUTES)]]
            t3, t4, share = r[3 + 3 * len(MINUTES):]
            w.writerow([hero, names.get(hero, hero), tier, n] + vals
                       + [None if t3 is None else round(t3), None if t4 is None else round(t4), round(share, 3)])
    print(f"{len(rows)} lignes héros × rang en {time.monotonic() - start:.0f} s -> {OUT}")


if __name__ == "__main__":
    main()
