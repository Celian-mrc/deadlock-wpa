"""Contrôles des tables construites par build_tables.py : qualité, absence de fuite, vraisemblance.

Le script s'arrête avec le code 1 si un contrôle bloquant échoue.

Usage :
    python scripts/check_tables.py
"""

import sys

import duckdb

from build_tables import DB_PATH, build_states
from lake import utf8_output

failures: list[str] = []


def check(name: str, ok: bool, detail: str) -> None:
    print(f"  [{'OK' if ok else 'ÉCHEC'}] {name} : {detail}")
    if not ok:
        failures.append(name)


def info(name: str, detail: str) -> None:
    print(f"  [info] {name} : {detail}")


def main() -> None:
    utf8_output()
    con = duckdb.connect(str(DB_PATH), read_only=False)
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
    one = lambda sql: con.execute(sql).fetchone()  # noqa: E731

    print("Qualité des tables silver")
    n_all, n_valid = one("SELECT (SELECT count(*) FROM match_checks), (SELECT count(*) FROM matches)")
    reasons = q("""
        SELECT CASE WHEN n_rows <> 12 THEN 'lignes <> 12' WHEN n_team0 <> 6 THEN 'équipes déséquilibrées'
                    WHEN n_winners <> 1 THEN 'vainqueurs incohérents' ELSE 'autre' END, count(*)
        FROM match_checks WHERE match_id NOT IN (SELECT match_id FROM matches) GROUP BY 1 ORDER BY 2 DESC""")
    check("matchs valides", n_valid / n_all > 0.99, f"{n_valid:,} / {n_all:,} ; exclus : {reasons}")

    dup = one("SELECT count(*) - count(DISTINCT (match_id, player_slot)) FROM players")[0]
    check("unicité (match, joueur)", dup == 0, f"{dup} doublon(s)")

    rate = one("""
        SELECT avg((coalesce(d.n, 0) = p.final_deaths)::INT) FROM players p
        LEFT JOIN (SELECT match_id, victim_slot, count(*) n FROM deaths GROUP BY ALL) d
               ON d.match_id = p.match_id AND d.victim_slot = p.player_slot""")[0]
    check("liste des morts = total final", rate == 1, f"{rate:.4%} des joueurs")

    bad_ts = one("""
        SELECT count(*) FROM (
            SELECT t <= lag(t) OVER (PARTITION BY match_id, player_slot ORDER BY t) AS bad FROM snapshots
        ) WHERE bad""")[0]
    check("instantanés strictement croissants", bad_ts == 0, f"{bad_ts} inversion(s)")

    killer_other_team = one("SELECT avg((killer_team <> victim_team)::INT) FROM deaths WHERE killer_team IS NOT NULL")[0]
    no_killer = one("SELECT avg((killer_team IS NULL)::INT) FROM deaths")[0]
    info("tueurs", f"{killer_other_team:.2%} dans l'équipe adverse ; {no_killer:.2%} sans tueur joueur")

    steals = one("SELECT avg((team_killed <> team_claimed)::INT), count(*) FROM mid_boss")
    info("Mid-Boss volé (tueur ≠ bénéficiaire)", f"{steals[0]:.2%} sur {steals[1]:,} Mid-Boss")

    # Morts réelles cumulées à chaque instantané : une somme cumulée sur la frise des morts et des
    # instantanés (les morts passent avant l'instantané de la même seconde), en un seul passage.
    excess = q("""
        WITH ev AS (
            SELECT match_id, victim_slot AS player_slot, t, 1 AS is_death, NULL AS stats_deaths FROM deaths
            UNION ALL
            SELECT match_id, player_slot, t, 0, deaths FROM snapshots
        ),
        c AS (
            SELECT *, sum(is_death) OVER (PARTITION BY match_id, player_slot ORDER BY t, is_death DESC
                                          ROWS UNBOUNDED PRECEDING) AS event_deaths
            FROM ev
        ),
        s AS (
            SELECT c.t, c.stats_deaths, c.event_deaths
            FROM c JOIN matches m USING (match_id) WHERE c.is_death = 0 AND c.t < m.duration_s
        )
        SELECT CASE WHEN t <= 900 THEN '0-15 min' WHEN t <= 1800 THEN '15-30 min' ELSE '30 min +' END AS phase,
               round(avg((stats_deaths > event_deaths)::INT), 4), round(avg(stats_deaths - event_deaths), 3)
        FROM s GROUP BY 1 ORDER BY 1""")
    info("stats.deaths au-dessus des morts réelles (part, écart moyen)", str(excess))

    print("\nQualité de la table d'états")
    n_states, n_grid, n_keys = one("""
        SELECT (SELECT count(*) FROM states), (SELECT count(*) FROM query_grid),
               (SELECT count(DISTINCT (match_id, t)) FROM states)""")
    check("une ligne par instant demandé", n_states == n_grid == n_keys, f"{n_states:,} états, {n_grid:,} demandés, {n_keys:,} distincts")

    late = one("SELECT count(*) FROM states s JOIN matches m USING (match_id) WHERE s.t >= m.duration_s")[0]
    check("aucun état à la fin du match ou après", late == 0, f"{late} état(s)")

    partial = one("SELECT avg((snap_players <> 12)::INT) FROM states WHERE snap_players IS NOT NULL")[0]
    check("instantanés complets (12 joueurs)", partial == 0, f"{partial:.4%} incomplets")

    # respawn_wait_s : 6 joueurs × 90 s de plafond, plus les pénalités (+10 s mort par PNJ, +22 s max de comeback).
    bounds = {"dead": 6, "deaths": 10_000, "lost_tier1": 4, "lost_tier2": 4, "lost_barracks": 4,
              "lost_shield_gen": 2, "lost_titan": 1, "abandons": 6, "rejuv_active": 1, "respawn_wait_s": 6 * 122,
              "deaths_since_snap": 10_000, "lost_since_snap": 15, "midboss_since_snap": 3,
              "item_value": 6 * 16 * 6400, "items_t4": 6 * 16}
    for f, hi in bounds.items():
        lo_v, hi_v = one(f"SELECT least(min(t0_{f}), min(t1_{f})), greatest(max(t0_{f}), max(t1_{f})) FROM states")
        check(f"bornes de {f}", 0 <= lo_v and hi_v <= hi, f"min {lo_v}, max {hi_v} (attendu 0..{hi})")

    zero_wait = one("""SELECT count(*) FILTER (WHERE (t0_dead > 0) <> (t0_respawn_wait_s > 0)
                                              OR (t1_dead > 0) <> (t1_respawn_wait_s > 0)) FROM states""")[0]
    check("temps de mort restant > 0 si et seulement si un joueur est mort", zero_wait == 0, f"{zero_wait} incohérence(s)")

    # Après la règle du Last Stand, aucun joueur ne doit remourir avant l'heure de réapparition calculée.
    early = one("""
        WITH d AS (SELECT match_id, victim_slot, victim_team, t::BIGINT t, (t + death_duration_s)::BIGINT r0,
                          lead(t) OVER (PARTITION BY match_id, victim_slot ORDER BY t)::BIGINT next_t FROM deaths)
        SELECT count(*) FILTER (WHERE d.next_t < d.r0),
               count(*) FILTER (WHERE d.next_t < coalesce(o.destroyed_time_s + CASE
                   WHEN d.r0 - o.destroyed_time_s >= 30 THEN d.r0 - o.destroyed_time_s - 20
                   WHEN d.r0 - o.destroyed_time_s > 10 THEN 10 ELSE d.r0 - o.destroyed_time_s END, d.r0))
        FROM d LEFT JOIN objectives o ON o.match_id = d.match_id AND o.category = 'titan'
             AND o.owner_team = d.victim_team AND o.destroyed_time_s >= d.t AND o.destroyed_time_s < d.r0""")
    check("réapparitions anticipées expliquées par le Last Stand", early[1] == 0,
          f"{early[0]:,} remorts avant le temps affiché, {early[1]} avant l'heure recalculée")

    print("\nTest anti-fuite (recalcul sur données tronquées)")
    for cutoff in (600, 1200, 1800, 2400):  # 40 min : là où tombe le Titan (Last Stand)
        con.execute(f"""
            -- USING SAMPLE s'applique avant le WHERE de la même requête : on filtre d'abord.
            CREATE OR REPLACE TEMP TABLE tr_matches AS
                SELECT * FROM (SELECT * FROM matches WHERE duration_s > {cutoff} + 120) USING SAMPLE 2000 ROWS;
            CREATE OR REPLACE TEMP TABLE tr_queries AS
                SELECT * FROM query_grid WHERE t <= {cutoff} AND match_id IN (SELECT match_id FROM tr_matches);
            -- L'état d'un match ne dépend que de ses propres événements : on se limite aux matchs testés.
            CREATE OR REPLACE TEMP TABLE tr_deaths AS
                SELECT * FROM deaths WHERE t <= {cutoff} AND match_id IN (SELECT match_id FROM tr_matches);
            CREATE OR REPLACE TEMP TABLE tr_objectives AS
                SELECT * REPLACE (CASE WHEN destroyed_time_s <= {cutoff} THEN destroyed_time_s END AS destroyed_time_s)
                FROM objectives WHERE match_id IN (SELECT match_id FROM tr_matches);
            CREATE OR REPLACE TEMP TABLE tr_mid_boss AS
                SELECT * FROM mid_boss WHERE t <= {cutoff} AND match_id IN (SELECT match_id FROM tr_matches);
            CREATE OR REPLACE TEMP TABLE tr_players AS
                SELECT * REPLACE (CASE WHEN abandon_time_s <= {cutoff} THEN abandon_time_s END AS abandon_time_s)
                FROM players WHERE match_id IN (SELECT match_id FROM tr_matches);
            CREATE OR REPLACE TEMP TABLE tr_snapshots AS
                SELECT * FROM snapshots WHERE t <= {cutoff} AND match_id IN (SELECT match_id FROM tr_matches);
            CREATE OR REPLACE TEMP TABLE tr_items AS
                SELECT * REPLACE (CASE WHEN sold_time_s <= {cutoff} THEN sold_time_s END AS sold_time_s)
                FROM items WHERE t <= {cutoff} AND match_id IN (SELECT match_id FROM tr_matches);
        """)
        build_states(con, "tr_states", queries="tr_queries", deaths="tr_deaths", objectives="tr_objectives",
                     mid_boss="tr_mid_boss", players="tr_players", snapshots="tr_snapshots", matches="tr_matches",
                     items="tr_items")
        diff = one("""
            SELECT (SELECT count(*) FROM (
                        SELECT * FROM states WHERE (match_id, t) IN (SELECT (match_id, t) FROM tr_queries)
                        EXCEPT ALL SELECT * FROM tr_states)),
                   (SELECT count(*) FROM (
                        SELECT * FROM tr_states
                        EXCEPT ALL SELECT * FROM states WHERE (match_id, t) IN (SELECT (match_id, t) FROM tr_queries))),
                   (SELECT count(*) FROM tr_states)""")
        check(f"coupure à {cutoff} s", diff[0] == 0 and diff[1] == 0 and diff[2] > 0,
              f"{diff[2]:,} états comparés, {diff[0] + diff[1]} différence(s)")

    print("\nVraisemblance")
    info("victoires de Team0", f"{one('SELECT avg(team0_won::INT) FROM matches')[0]:.2%} sur {n_valid:,} matchs")
    for t in (900, 1800):
        acc, n = one(f"""
            SELECT avg(((t0_net_worth > t1_net_worth) = team0_won)::INT), count(*)
            FROM states WHERE t = {t} AND t0_net_worth <> t1_net_worth""")
        info(f"« l'équipe la plus riche gagne » à {t // 60} min", f"{acc:.1%} juste sur {n:,} matchs")
    rows = q("""
        SELECT CASE WHEN d < -5000 THEN '< -5k' WHEN d < -1000 THEN '-5k..-1k' WHEN d <= 1000 THEN '-1k..1k'
                    WHEN d <= 5000 THEN '1k..5k' ELSE '> 5k' END AS bucket,
               round(avg(team0_won::INT), 3), count(*)
        FROM (SELECT team0_won, t0_net_worth::BIGINT - t1_net_worth::BIGINT AS d FROM states WHERE t = 900)
        GROUP BY 1 ORDER BY min(d)""")
    info("taux de victoire de Team0 selon l'écart de net worth à 15 min", str(rows))

    print()
    if failures:
        print(f"{len(failures)} contrôle(s) en échec : {failures}")
        sys.exit(1)
    print("Tous les contrôles bloquants passent.")


if __name__ == "__main__":
    main()
