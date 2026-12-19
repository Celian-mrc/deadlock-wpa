"""Match fictif construit à la main, avec les mêmes tables que la couche silver.

Les tests n'utilisent ni le data lake ni data/wpa.duckdb : ils tournent partout, y compris en
intégration continue. Le match est choisi pour exercer les règles délicates :

    Team0 = joueurs 1 à 6, Team1 = joueurs 7 à 12. Team0 gagne, Core de Team1 détruit à 1 600 s.
    -  50 s : le joueur 1 achète un objet de palier 1 (800), revendu à 300 s
    - 100 s : le joueur 7 (Team1) meurt, tué par le joueur 1, pour 20 s
    - 200 s : le joueur 2 (Team0) meurt, tué par le joueur 8, pour 30 s ; Guardian de Team1 détruit
    - 400 s : le joueur 1 achète un objet de palier 4 (6 400)
    - 1 000 s : Team0 tue le Mid-Boss, Team1 récupère le bonus (estimé à 1 008 s)
    - 1 500 s : le joueur 8 (Team1) meurt pour 60 s ; le Titan de Team1 tombe à 1 520 s :
                Last Stand, il restait 40 s, réapparition avancée à 1 540 s
    Instantanés de stats à 180 et 360 s.
"""

import sys
from datetime import datetime
from pathlib import Path

import duckdb
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

MATCH = 1
DAY = "2026-12-10"


def team(slot: int) -> str:
    return "Team0" if slot <= 6 else "Team1"


@pytest.fixture
def con():
    db = duckdb.connect()
    db.execute(f"""
        CREATE TABLE matches AS SELECT {MATCH}::BIGINT AS match_id, TIMESTAMP '{DAY} 12:00:00' AS start_time,
               1600 AS duration_s, true AS team0_won, 50 AS average_badge, 2 AS game_mode_version;
    """)
    db.execute("""CREATE TABLE players (match_id BIGINT, player_slot INTEGER, team VARCHAR, hero_id INTEGER,
                  account_id INTEGER, assigned_lane INTEGER, abandon_time_s INTEGER, rank_display INTEGER,
                  final_kills INTEGER, final_deaths INTEGER, final_assists INTEGER, final_net_worth INTEGER)""")
    for slot in range(1, 13):
        db.execute("INSERT INTO players VALUES (?, ?, ?, ?, ?, 1, NULL, 55, 0, 0, 0, 0)",
                   [MATCH, slot, team(slot), slot, 1000 + slot])
    db.execute("""CREATE TABLE deaths AS SELECT * FROM (VALUES
        (1::BIGINT, 7, 'Team1', 100, 1, 'Team0', 20),
        (1, 2, 'Team0', 200, 8, 'Team1', 30),
        (1, 8, 'Team1', 1500, 3, 'Team0', 60)
    ) d(match_id, victim_slot, victim_team, t, killer_slot, killer_team, death_duration_s)""")
    db.execute("""CREATE TABLE objectives AS SELECT * FROM (VALUES
        (1::BIGINT, 'Tier1Lane1', 'tier1', 'Team1', 200),
        (1, 'Titan', 'titan', 'Team1', 1520),
        (1, 'Core', 'core', 'Team1', 1600),
        (1, 'Tier1Lane3', 'tier1', 'Team0', NULL)
    ) o(match_id, objective, category, owner_team, destroyed_time_s)""")
    db.execute("""CREATE TABLE mid_boss AS SELECT 1::BIGINT AS match_id, 1000 AS t, 'Team0' AS team_killed,
                  'Team1' AS team_claimed, 1008::BIGINT AS claim_t""")
    db.execute("""CREATE TABLE snapshots (match_id BIGINT, player_slot INTEGER, team VARCHAR, t INTEGER,
                  net_worth INTEGER, level INTEGER, ability_points INTEGER, kills INTEGER, deaths INTEGER,
                  assists INTEGER, gold_player INTEGER, gold_player_orbs INTEGER, gold_assists INTEGER,
                  gold_death_loss INTEGER, gold_boss INTEGER, gold_boss_orb INTEGER, boss_damage INTEGER)""")
    for slot in range(1, 13):
        for t, nw in ((180, 1000), (360, 2500)):
            # Team0 un peu plus riche ; le joueur 4 de Team0 fait tous les dégâts aux objectifs.
            bonus = 100 if team(slot) == "Team0" else 0
            dmg = (5000 if t == 360 else 1000) if slot == 4 else 0
            db.execute("INSERT INTO snapshots VALUES (?, ?, ?, ?, ?, 5, 3, 0, 0, 0, 0, 0, 0, 0, 0, 0, ?)",
                       [MATCH, slot, team(slot), t, nw + bonus, dmg])
    db.execute("""CREATE TABLE items AS SELECT * FROM (VALUES
        (1::BIGINT, 1, 'Team0', 50, 111, 300, 'upgrade', 1, 800),
        (1, 1, 'Team0', 400, 222, NULL, 'upgrade', 4, 6400),
        (1, 1, 'Team0', 60, 333, NULL, 'ability', NULL, NULL)
    ) i(match_id, player_slot, team, t, item_id, sold_time_s, item_type, tier, cost)""")
    db.execute("""CREATE TABLE match_context AS SELECT 1::BIGINT AS match_id, [1, 2, 3, 4, 5, 6] AS t0_heroes,
                  [7, 8, 9, 10, 11, 12] AS t1_heroes, 55.0 AS t0_rank_avg, 55.0 AS t0_rank_max, 55.0 AS t0_rank_min,
                  55.0 AS t1_rank_avg, 55.0 AS t1_rank_max, 55.0 AS t1_rank_min, 12 AS n_ranked_players""")
    yield db
    db.close()


@pytest.fixture
def state_at(con):
    """Calcule l'état aux instants demandés et renvoie {t: ligne sous forme de dict}."""
    from build_tables import build_states

    def compute(times, **tables):
        con.execute("CREATE OR REPLACE TABLE q AS SELECT * FROM (SELECT ?::BIGINT AS match_id, unnest(?::BIGINT[]) AS t)",
                    [MATCH, list(times)])
        build_states(con, "s", queries="q", **tables)
        cur = con.execute("SELECT * FROM s ORDER BY t")
        cols = [d[0] for d in cur.description]
        return {row[cols.index("t")]: dict(zip(cols, row)) for row in cur.fetchall()}

    return compute


__all__ = ["DAY", "MATCH", "datetime"]
