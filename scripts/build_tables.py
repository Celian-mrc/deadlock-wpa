"""Étapes 2 et 3 : tables silver (une ligne par entité) puis table d'états gold (une ligne par match et instant t).

Entrée : data/raw/match_player/*.parquet (voir ingest_sample.py).
Sortie : data/wpa.duckdb, avec les tables
    matches, players, snapshots, deaths, objectives, mid_boss, items  (silver)
    query_grid, states                                                (gold)

Règle anti-fuite : l'état à l'instant t n'utilise que des informations connues à t, c'est-à-dire
les événements d'instant <= t et le dernier instantané de stats d'instant <= t. On ne reporte que la
dernière valeur connue, sans interpoler. Les colonnes finales (durée, totaux) ne servent jamais de
variables. scripts/check_tables.py vérifie cette règle en tronquant les données.

Le dossier data/ peut être remplacé par un autre avec la variable d'environnement WPA_DATA_DIR
(voir lake.data_dir), par exemple pour l'étude des joueurs (player_study.py).

Usage :
    python scripts/build_tables.py --step 60
    python scripts/build_tables.py --no-grid   # tables silver seulement, sans la grille d'entraînement
"""

import argparse
import time

import duckdb

from lake import REFERENCE_DIR, data_dir, sql_string, utf8_output

RAW_GLOB = (data_dir() / "raw" / "match_player" / "*.parquet").as_posix()
DB_PATH = data_dir() / "wpa.duckdb"
ITEMS_CSV = (REFERENCE_DIR / "items.csv").as_posix()  # voir fetch_reference.py

# Catégories de structures, du plus extérieur au plus intérieur. Le Core marque la fin du match.
OBJECTIVE_CATEGORIES = {
    "tier1": "objective LIKE 'Tier1%'",
    "tier2": "objective LIKE 'Tier2%'",
    "barracks": "objective LIKE 'BarrackBoss%'",
    "shield_gen": "objective LIKE 'TitanShieldGenerator%'",
    "titan": "objective = 'Titan'",
}

# Variables d'événements, cumulées dans le temps pour chaque équipe (préfixes t0_ et t1_).
#   midboss_kills : Mid-Boss tués (1 500 souls et des buffs permanents pour l'équipe qui tue)
#   midboss       : bonus Rejuvenator récupérés (les cristaux peuvent être volés par l'autre équipe)
#   rejuv_active  : crédits Rejuvenator actifs, valables 3 min après la récupération. Un porteur qui
#                   meurt ressuscite sur place, et ces morts annulées n'apparaissent pas dans les données.
#   item_value    : souls investies dans les objets du magasin possédés (prix d'achat, retiré à la revente).
#                   Horodatée à la seconde, contrairement au net worth.
#   items_t4      : objets de palier 4 (6 400 souls) possédés.
EVENT_FEATURES = ["deaths", "dead", *[f"lost_{c}" for c in OBJECTIVE_CATEGORIES],
                  "midboss_kills", "midboss", "rejuv_active", "abandons", "item_value", "items_t4"]
# Cumul interne : somme des heures de réapparition connues des joueurs morts (sert à respawn_wait_s).
INTERNAL_EVENT_FEATURES = ["dead_until"]

# Délai estimé entre la mort du Mid-Boss et la récupération du bonus : chute des cristaux (ils ne
# peuvent être frappés qu'au sol) + environ 1 s pour l'attaque lourde. Le vrai instant (« RejuvTaken »)
# n'existe que dans les démos. Source : https://deadlock.wiki/Rejuvenator/Update_history
# (date d'entrée en vigueur, délai de chute en secondes).
REJUV_FALL_DELAYS = [("2026-03-06", 6.0), ("2026-10-30", 7.5), ("2026-11-30", 6.5)]
REJUV_PICKUP_S = 1.0
REJUV_CREDIT_DURATION_S = 180

# Variables issues des instantanés, sommées sur les 6 joueurs de chaque équipe.
SNAPSHOT_FEATURES = ["net_worth", "level", "ability_points", "assists"]


# Les lignes brutes (une par joueur et par match, colonnes du data lake). match_review.py remplace cette vue par une
# table construite depuis les métadonnées d'une seule partie, puis exécute le même SILVER_SQL.
RAW_VIEW_SQL = f"CREATE OR REPLACE VIEW raw AS SELECT * FROM read_parquet({sql_string(RAW_GLOB)})"

SILVER_SQL = f"""
-- Contrôles par match : 12 joueurs distincts, 6 par équipe, un seul vainqueur, une seule durée.
CREATE OR REPLACE TABLE match_checks AS
SELECT match_id,
       count(*)                                  AS n_rows,
       count(DISTINCT player_slot)               AS n_slots,
       count(*) FILTER (WHERE team = 'Team0')    AS n_team0,
       count(*) FILTER (WHERE team = 'Team1')    AS n_team1,
       count(DISTINCT winning_team)              AS n_winners,
       count(DISTINCT duration_s)                AS n_durations
FROM raw
GROUP BY match_id;

-- Une ligne par match valide : les colonnes de niveau match sont identiques sur les 12 lignes,
-- on garde la première.
CREATE OR REPLACE TABLE match_level AS
SELECT r.*
FROM raw r
JOIN match_checks c USING (match_id)
WHERE c.n_rows = 12 AND c.n_slots = 12 AND c.n_team0 = 6 AND c.n_team1 = 6
  AND c.n_winners = 1 AND c.n_durations = 1
QUALIFY row_number() OVER (PARTITION BY r.match_id ORDER BY r.player_slot) = 1;

CREATE OR REPLACE TABLE matches AS
SELECT match_id,
       start_time,
       duration_s,                              -- contrôle uniquement : jamais une variable
       winning_team = 'Team0' AS team0_won,     -- label
       average_badge,
       game_mode_version
FROM match_level;

CREATE OR REPLACE VIEW valid_raw AS
SELECT * FROM raw WHERE match_id IN (SELECT match_id FROM matches);

CREATE OR REPLACE TABLE players AS
SELECT match_id, player_slot, team, hero_id, account_id, assigned_lane,
       nullif(abandon_match_time_s, 0) AS abandon_time_s,
       player_rank_initial_display_rank AS rank_display,  -- rang avant le match (dizaine = palier, unité = sous-rang)
       kills     AS final_kills,      -- contrôle uniquement
       deaths    AS final_deaths,     -- contrôle uniquement
       assists   AS final_assists,    -- contrôle uniquement
       net_worth AS final_net_worth   -- contrôle uniquement
FROM valid_raw;

-- Instantanés de stats cumulées (180..900 s puis toutes les 300 s, plus la fin du match).
-- Plusieurs unnest dans un même SELECT déplient les listes en parallèle.
CREATE OR REPLACE TABLE snapshots AS
SELECT match_id, player_slot, team,
       unnest("stats.time_stamp_s")           AS t,
       unnest("stats.net_worth")              AS net_worth,
       unnest("stats.level")                  AS level,
       unnest("stats.ability_points")         AS ability_points,
       unnest("stats.kills")                  AS kills,
       unnest("stats.deaths")                 AS deaths,
       unnest("stats.assists")                AS assists,
       unnest("stats.gold_player")            AS gold_player,
       unnest("stats.gold_player_orbs")       AS gold_player_orbs,
       unnest("stats.gold_source_assists_gold") AS gold_assists,
       unnest("stats.gold_death_loss")        AS gold_death_loss,
       unnest("stats.gold_boss")              AS gold_boss,
       unnest("stats.gold_boss_orb")          AS gold_boss_orb,
       unnest("stats.boss_damage")            AS boss_damage
FROM valid_raw;

-- Morts : source de vérité (concorde avec le total final, contrairement à stats.deaths).
CREATE OR REPLACE TABLE deaths AS
SELECT d.match_id, d.victim_slot, d.victim_team, d.t, d.killer_slot, k.team AS killer_team, d.death_duration_s
FROM (
    SELECT match_id, player_slot AS victim_slot, team AS victim_team,
           unnest("death_details.game_time_s")        AS t,
           unnest("death_details.killer_player_slot") AS killer_slot,
           unnest("death_details.death_duration_s")   AS death_duration_s
    FROM valid_raw
) d
LEFT JOIN players k ON k.match_id = d.match_id AND k.player_slot = d.killer_slot;

-- Structures. owner_team = l'équipe propriétaire (celle qui perd la structure). NULL = jamais détruite.
CREATE OR REPLACE TABLE objectives AS
SELECT match_id, objective,
       CASE {" ".join(f"WHEN {cond} THEN '{name}'" for name, cond in OBJECTIVE_CATEGORIES.items())}
            WHEN objective = 'Core' THEN 'core' ELSE 'other' END AS category,
       owner_team,
       nullif(destroyed_time_s, 0) AS destroyed_time_s
FROM (
    SELECT match_id,
           unnest("objectives.team_objective")::VARCHAR AS objective,
           unnest("objectives.team")                    AS owner_team,
           unnest("objectives.destroyed_time_s")        AS destroyed_time_s
    FROM match_level
);

-- Mid-Boss. t = mort du boss. claim_t = récupération estimée du bonus (voir REJUV_FALL_DELAYS) :
-- une approximation, car le vrai instant n'est pas dans les métadonnées.
CREATE OR REPLACE TABLE mid_boss AS
SELECT b.*,
       b.t + ceil(CASE {" ".join(f"WHEN m.start_time::DATE >= DATE '{d}' THEN {s + REJUV_PICKUP_S}" for d, s in reversed(REJUV_FALL_DELAYS))}
                       ELSE {REJUV_FALL_DELAYS[0][1] + REJUV_PICKUP_S} END)::BIGINT AS claim_t
FROM (
    SELECT match_id,
           unnest("mid_boss.destroyed_time_s") AS t,
           unnest("mid_boss.team_killed")      AS team_killed,
           unnest("mid_boss.team_claimed")     AS team_claimed
    FROM match_level
) b
JOIN matches m USING (match_id);

-- Achats. item_type = 'upgrade' pour les objets du magasin, 'ability' pour les améliorations de capacités.
CREATE OR REPLACE TABLE items AS
SELECT i.match_id, i.player_slot, i.team, i.t, i.item_id, nullif(i.sold_time_s, 0) AS sold_time_s,
       r.item_type, r.tier, r.cost
FROM (
    SELECT match_id, player_slot, team,
           unnest("items.game_time_s") AS t,
           unnest("items.item_id")     AS item_id,
           unnest("items.sold_time_s") AS sold_time_s
    FROM valid_raw
) i
LEFT JOIN read_csv({sql_string(ITEMS_CSV)}) r ON r.item_id = i.item_id;

-- Contexte connu avant la partie : draft et rangs individuels, une ligne par match.
-- Le rang affiché vaut 10 × palier + sous-rang (palier 0 à 11, sous-rang 1 à 6) ; on le convertit
-- en échelle continue palier × 6 + sous-rang. 0 = rang inconnu, exclu des moyennes.
CREATE OR REPLACE TABLE match_context AS
SELECT match_id,
       list(hero_id ORDER BY player_slot) FILTER (WHERE team = 'Team0') AS t0_heroes,
       list(hero_id ORDER BY player_slot) FILTER (WHERE team = 'Team1') AS t1_heroes,
       {", ".join(f"{agg}(rank_scale) FILTER (WHERE team = 'Team{k}') AS t{k}_rank_{agg}" for k in (0, 1) for agg in ("avg", "max", "min"))},
       count(rank_scale) AS n_ranked_players
FROM (SELECT *, CASE WHEN rank_display > 0 THEN (rank_display // 10) * 6 + rank_display % 10 END AS rank_scale FROM players)
GROUP BY match_id;
"""


def build_states(con, out, queries="query_grid", deaths="deaths", objectives="objectives",
                 mid_boss="mid_boss", players="players", snapshots="snapshots", matches="matches", items="items"):
    """État de chaque match aux instants demandés dans `queries` (colonnes match_id, t).

    Les événements sont transformés en variations (+1 à la mort, -1 à la réapparition…) puis cumulés
    dans l'ordre du temps. Les lignes de requête sont placées après les événements du même instant :
    l'état à t inclut donc les événements d'instant <= t. Les stats viennent du dernier instantané
    d'instant <= t (ASOF JOIN), et info_age_s dit depuis combien de secondes elles datent.

    Les noms de tables sont paramétrables pour que le test anti-fuite puisse rejouer le calcul
    sur des données tronquées.
    """
    lost = ",\n               ".join(
        f"(owner_team = 'Team{k}' AND category = '{c}')::INT AS t{k}_lost_{c}"
        for c in OBJECTIVE_CATEGORIES for k in (0, 1)
    )
    running = ",\n           ".join(
        f"coalesce(sum(t{k}_{f}) OVER w, 0)::BIGINT AS t{k}_{f}"
        for f in [*EVENT_FEATURES, *INTERNAL_EVENT_FEATURES] for k in (0, 1)
    )
    # Temps de mort restant cumulé sur l'équipe = somme des heures de réapparition connues - morts × t.
    respawn_wait = ", ".join(f"r.t{k}_dead_until - r.t{k}_dead * r.t AS t{k}_respawn_wait_s" for k in (0, 1))
    team_case = lambda k, value: f"CASE WHEN victim_team = 'Team{k}' THEN {value} ELSE 0 END"  # noqa: E731
    snap_cols = ",\n               ".join(
        f"sum({f}) FILTER (WHERE team = 'Team{k}') AS t{k}_{f}" for f in SNAPSHOT_FEATURES for k in (0, 1)
    )
    snap_cols += "".join(f",\n               max(net_worth) FILTER (WHERE team = 'Team{k}') AS t{k}_max_net_worth" for k in (0, 1))
    snap_select = ", ".join(f"s.t{k}_{f}" for f in [*SNAPSHOT_FEATURES, "max_net_worth"] for k in (0, 1))
    event_select = ", ".join(f"r.t{k}_{f}" for f in EVENT_FEATURES for k in (0, 1))
    lost_sum = lambda alias, k: " + ".join(f"{alias}.t{k}_lost_{c}" for c in OBJECTIVE_CATEGORIES)  # noqa: E731
    at_snap = ",\n               ".join(
        f"e.t{k}_deaths AS t{k}_deaths_at_snap, e.t{k}_midboss AS t{k}_midboss_at_snap, "
        f"e.t{k}_item_value AS t{k}_item_value_at_snap, "
        f"{lost_sum('e', k)} AS t{k}_lost_at_snap"
        for k in (0, 1)
    )
    # Événements survenus depuis le dernier instantané : ils ne sont pas encore reflétés dans le net worth.
    since_snap = ",\n           ".join(
        f"r.t{k}_deaths - coalesce(s.t{k}_deaths_at_snap, 0) AS t{k}_deaths_since_snap, "
        f"r.t{k}_midboss - coalesce(s.t{k}_midboss_at_snap, 0) AS t{k}_midboss_since_snap, "
        f"r.t{k}_item_value - coalesce(s.t{k}_item_value_at_snap, 0) AS t{k}_item_value_since_snap, "
        f"{lost_sum('r', k)} - coalesce(s.t{k}_lost_at_snap, 0) AS t{k}_lost_since_snap"
        for k in (0, 1)
    )

    con.execute(f"""
    CREATE OR REPLACE TABLE {out} AS
    WITH death_spans AS (
        -- Heure de réapparition de chaque mort. Le temps affiché à la mort (r0) est raccourci par le
        -- « Last Stand » : quand le Titan (Patron, phase 1) d'une équipe tombe, ses joueurs morts voient
        -- un temps restant >= 30 s réduit de 20 s, et un temps restant entre 10 et 30 s ramené à 10 s.
        -- Vérifié sur les données : c'est la seule cause des réapparitions anticipées, et aucun joueur
        -- ne remeurt avant l'heure ainsi calculée. Pas de fuite : le raccourcissement est appliqué à
        -- l'instant de la chute du Titan.
        SELECT d.match_id, d.victim_team, d.t::BIGINT AS t,
               (d.t + d.death_duration_s)::BIGINT AS r0,
               ti.destroyed_time_s::BIGINT AS titan_t
        FROM {deaths} d
        LEFT JOIN {objectives} ti
               ON ti.match_id = d.match_id AND ti.category = 'titan' AND ti.owner_team = d.victim_team
              AND ti.destroyed_time_s >= d.t AND ti.destroyed_time_s < d.t + d.death_duration_s
    ),
    respawns AS (
        SELECT *, coalesce(r_ls, r0) AS respawn_t
        FROM (
            SELECT *, titan_t + CASE WHEN r0 - titan_t >= 30 THEN r0 - titan_t - 20
                                     WHEN r0 - titan_t > 10 THEN 10
                                     ELSE r0 - titan_t END AS r_ls
            FROM death_spans
        )
    ),
    event_deltas AS (
        -- Mort : +1 mort cumulée, +1 joueur actuellement mort, heure de réapparition affichée.
        SELECT match_id, t,
               (victim_team = 'Team0')::INT AS t0_deaths, (victim_team = 'Team1')::INT AS t1_deaths,
               (victim_team = 'Team0')::INT AS t0_dead,   (victim_team = 'Team1')::INT AS t1_dead,
               {team_case(0, 'r0')} AS t0_dead_until, {team_case(1, 'r0')} AS t1_dead_until
        FROM respawns
        UNION ALL BY NAME
        -- Last Stand : l'heure de réapparition connue avance à la chute du Titan.
        SELECT match_id, titan_t AS t,
               {team_case(0, 'r_ls - r0')} AS t0_dead_until, {team_case(1, 'r_ls - r0')} AS t1_dead_until
        FROM respawns
        WHERE r_ls IS NOT NULL
        UNION ALL BY NAME
        -- Réapparition.
        SELECT match_id, respawn_t AS t,
               -(victim_team = 'Team0')::INT AS t0_dead, -(victim_team = 'Team1')::INT AS t1_dead,
               {team_case(0, '-respawn_t')} AS t0_dead_until, {team_case(1, '-respawn_t')} AS t1_dead_until
        FROM respawns
        UNION ALL BY NAME
        SELECT match_id, destroyed_time_s AS t,
               {lost}
        FROM {objectives}
        WHERE destroyed_time_s IS NOT NULL
        UNION ALL BY NAME
        -- Mort du Mid-Boss : connue immédiatement, avec l'équipe qui l'a tué.
        SELECT match_id, t,
               (team_killed = 'Team0')::INT AS t0_midboss_kills, (team_killed = 'Team1')::INT AS t1_midboss_kills
        FROM {mid_boss}
        UNION ALL BY NAME
        -- Récupération du bonus (instant estimé) et ouverture de la fenêtre de crédits.
        SELECT match_id, claim_t AS t,
               (team_claimed = 'Team0')::INT AS t0_midboss, (team_claimed = 'Team1')::INT AS t1_midboss,
               (team_claimed = 'Team0')::INT AS t0_rejuv_active, (team_claimed = 'Team1')::INT AS t1_rejuv_active
        FROM {mid_boss}
        UNION ALL BY NAME
        -- Expiration des crédits.
        SELECT match_id, claim_t + {REJUV_CREDIT_DURATION_S} AS t,
               -(team_claimed = 'Team0')::INT AS t0_rejuv_active, -(team_claimed = 'Team1')::INT AS t1_rejuv_active
        FROM {mid_boss}
        UNION ALL BY NAME
        -- Achat d'un objet du magasin : sa valeur s'ajoute à l'équipe…
        SELECT match_id, t,
               CASE WHEN team = 'Team0' THEN cost ELSE 0 END AS t0_item_value,
               CASE WHEN team = 'Team1' THEN cost ELSE 0 END AS t1_item_value,
               (team = 'Team0' AND tier = 4)::INT AS t0_items_t4, (team = 'Team1' AND tier = 4)::INT AS t1_items_t4
        FROM {items}
        WHERE item_type = 'upgrade'
        UNION ALL BY NAME
        -- … et s'en retire à la revente.
        SELECT match_id, sold_time_s AS t,
               CASE WHEN team = 'Team0' THEN -cost ELSE 0 END AS t0_item_value,
               CASE WHEN team = 'Team1' THEN -cost ELSE 0 END AS t1_item_value,
               -(team = 'Team0' AND tier = 4)::INT AS t0_items_t4, -(team = 'Team1' AND tier = 4)::INT AS t1_items_t4
        FROM {items}
        WHERE item_type = 'upgrade' AND sold_time_s IS NOT NULL
        UNION ALL BY NAME
        SELECT match_id, abandon_time_s AS t,
               (team = 'Team0')::INT AS t0_abandons, (team = 'Team1')::INT AS t1_abandons
        FROM {players}
        WHERE abandon_time_s IS NOT NULL
    ),
    -- kind : 0 = événement, 1 = instant demandé, 2 = instant d'un instantané de stats. À instant égal,
    -- les événements passent en premier : les cumuls aux lignes 1 et 2 incluent les événements <= t.
    timeline AS (
        SELECT *, 0 AS kind FROM event_deltas
        UNION ALL BY NAME
        SELECT match_id, t, 1 AS kind FROM {queries}
        UNION ALL BY NAME
        SELECT DISTINCT match_id, t, 2 AS kind FROM {snapshots}
    ),
    running AS (
        SELECT match_id, t, kind,
           {running}
        FROM timeline
        WINDOW w AS (PARTITION BY match_id ORDER BY t, kind
                     ROWS BETWEEN UNBOUNDED PRECEDING AND CURRENT ROW)
        QUALIFY kind > 0
    ),
    team_snapshots AS (
        SELECT s.*,
               {at_snap}
        FROM (
            SELECT match_id, t AS snap_t, count(*) AS snap_players,
                   {snap_cols}
            FROM {snapshots}
            GROUP BY match_id, t
        ) s
        JOIN running e ON e.match_id = s.match_id AND e.t = s.snap_t AND e.kind = 2
    )
    SELECT r.match_id, r.t,
           m.team0_won,
           m.start_time, m.average_badge, m.game_mode_version,
           coalesce(s.snap_t, 0)       AS snap_t,      -- 0 : aucun instantané avant t (t < 180 s)
           r.t - coalesce(s.snap_t, 0) AS info_age_s,
           s.snap_players,
           {snap_select},
           {event_select},
           {respawn_wait},
           {since_snap}
    FROM (SELECT * FROM running WHERE kind = 1) r
    JOIN {matches} m ON m.match_id = r.match_id
    ASOF LEFT JOIN team_snapshots s ON s.match_id = r.match_id AND r.t >= s.snap_t
    """)


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--step", type=int, default=60, help="pas de la grille d'états, en secondes")
    parser.add_argument("--no-grid", action="store_true",
                        help="ne pas construire la grille d'entraînement (states) : le WPA calcule ses propres états")
    args = parser.parse_args()

    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(DB_PATH))

    start = time.monotonic()
    con.execute(RAW_VIEW_SQL)
    con.execute(SILVER_SQL)
    print(f"Silver construit en {time.monotonic() - start:.0f} s")

    tables = ["match_checks", "matches", "players", "snapshots", "deaths", "objectives", "mid_boss", "items"]
    if args.no_grid:
        for table in tables:
            print(f"  {table:13s} {con.execute(f'SELECT count(*) FROM {table}').fetchone()[0]:>12,} lignes")
        return

    # Grille d'entraînement : toutes les `step` secondes, strictement avant la fin du match.
    con.execute(f"""
        CREATE OR REPLACE TABLE query_grid AS
        SELECT match_id, unnest(generate_series({args.step}, duration_s::BIGINT - 1, {args.step})) AS t
        FROM matches
    """)
    start = time.monotonic()
    build_states(con, "states")
    print(f"States construit en {time.monotonic() - start:.0f} s")

    for table in tables + ["query_grid", "states"]:
        print(f"  {table:13s} {con.execute(f'SELECT count(*) FROM {table}').fetchone()[0]:>12,} lignes")


if __name__ == "__main__":
    main()
