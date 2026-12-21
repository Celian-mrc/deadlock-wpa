"""Conversion des métadonnées d'une partie (JSON de deadlock-api) au format du data lake, puis en tables silver.

La conversion a été vérifiée sur 25 vraies parties : tables silver identiques à celles du data lake, ligne par
ligne. Ces tests en gardent les règles délicates sur une partie fictive, sans réseau ni données locales.
"""

from datetime import datetime, timezone

import pytest

import match_review
from build_tables import ITEMS_CSV, SILVER_SQL

START = int(datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc).timestamp())


def make_match_info() -> dict:
    """12 joueurs ; Team1 gagne. Le joueur 1 n'a pas de données de rang, le joueur 2 un rang à 0."""
    players = []
    for slot in range(1, 13):
        players.append({
            "account_id": 1000 + slot, "player_slot": slot, "team": 0 if slot <= 6 else 1, "hero_id": slot,
            "kills": 0, "deaths": 0, "assists": 0, "net_worth": 9000, "assigned_lane": 1, "abandon_match_time_s": 0,
            "player_rank_data": None if slot == 1 else {"initial_display_rank": 0 if slot == 2 else 52},
            "death_details": [], "items": [],
            "stats": [{"time_stamp_s": 180, "net_worth": 1500, "gold_player": 100, "gold_player_orbs": 0, "gold_boss": 0,
                       "gold_boss_orb": 0, "gold_death_loss": 0, "kills": 0, "deaths": 0, "assists": 0,
                       "boss_damage": 10, "ability_points": 2, "level": 4,
                       "gold_sources": [{"source": 1, "gold": 50}, {"source": 6, "gold": 75}]}],
        })
    players[6]["death_details"] = [{"game_time_s": 100, "killer_player_slot": 1, "death_duration_s": 20}]
    players[0]["items"] = [{"game_time_s": 50, "item_id": 111, "sold_time_s": 300},
                           {"game_time_s": 60, "item_id": 999, "sold_time_s": 0}]
    return {
        "match_id": 42, "start_time": START, "duration_s": 1600, "winning_team": 1, "game_mode_version": 2,
        "objectives": [{"team_objective_id": 1, "team": 0, "destroyed_time_s": 200},
                       {"team_objective_id": 14, "team": 1, "destroyed_time_s": 0},
                       {"team_objective_id": 0, "team": 0, "destroyed_time_s": 1600}],
        "mid_boss": [{"team_killed": 0, "team_claimed": 1, "destroyed_time_s": 1000}],
        "players": players,
    }


@pytest.fixture
def silver(tmp_path, monkeypatch):
    """Tables silver de la partie fictive, avec une table d'objets de référence minimale."""
    items = tmp_path / "items.csv"
    items.write_text("item_id,name,item_type,tier,cost,slot\n111,Test Item,upgrade,1,800,weapon\n", encoding="utf-8")
    monkeypatch.setattr(match_review, "SILVER_SQL", SILVER_SQL.replace(ITEMS_CSV, items.as_posix()))
    return match_review.silver_from_metadata(make_match_info())


def test_average_badge_matches_the_data_lake():
    # Exemples tirés du data lake : moyenne sur l'échelle palier × 6 + sous-rang, arrondie, reconvertie.
    assert match_review.average_badge([52, 52, 52, 53, 46, 52, 52, 52, 52, 52, 52, 52]) == 52
    assert match_review.average_badge([56, 51, 54, 54, 52, 52, 0, 54, 53, 53, 52, 52]) == 53
    assert match_review.average_badge([83, 84, 81, 85, 93, 72, 83, 84, 81, 86, 86, 0]) == 83
    assert match_review.average_badge([31, 41, 36, 36, 36, 36, 36, 36, 33, 36, 36, 35]) == 35
    assert match_review.average_badge([None, 0]) == 0


def test_match_and_players(silver):
    team0_won, badge, start = silver.execute("SELECT team0_won, average_badge, start_time FROM matches").fetchone()
    assert team0_won is False and badge == 52
    assert start.astimezone(timezone.utc) == datetime(2026, 12, 10, 12, 0, tzinfo=timezone.utc)
    ranks = dict(silver.execute("SELECT player_slot, rank_display FROM players WHERE player_slot IN (1, 2, 3)").fetchall())
    assert ranks == {1: None, 2: 0, 3: 52}  # rang absent : NULL ; rang à 0 : 0


def test_events(silver):
    assert silver.execute("SELECT victim_slot, killer_slot, victim_team, killer_team, t FROM deaths").fetchall() == [
        (7, 1, "Team1", "Team0", 100)]
    objectives = silver.execute(
        "SELECT objective, category, owner_team, destroyed_time_s FROM objectives ORDER BY objective").fetchall()
    assert objectives == [("BarrackBossLane3", "barracks", "Team1", None), ("Core", "core", "Team0", 1600),
                          ("Tier1Lane1", "tier1", "Team0", 200)]
    assert silver.execute("SELECT team_killed, team_claimed, t, claim_t FROM mid_boss").fetchone() == (
        "Team0", "Team1", 1000, 1008)  # récupération estimée : chute des cristaux (6,5 s) + 1 s, arrondi


def test_items_and_snapshots(silver):
    items = silver.execute("SELECT item_id, t, sold_time_s, item_type, cost FROM items ORDER BY t").fetchall()
    assert items == [(111, 50, 300, "upgrade", 800), (999, 60, None, None, None)]  # objet inconnu : sans prix
    assert silver.execute("SELECT gold_assists, boss_damage FROM snapshots WHERE player_slot = 1").fetchone() == (75, 10)


def test_demo_problem():
    """Une démo vide ou décalée dans le temps est écartée : ses kills doivent tomber sur les morts des métadonnées."""
    deaths = [89, 108, 132, 139, 148, 400, 900]
    mi = {"players": [{"death_details": [{"game_time_s": t} for t in deaths]}]}
    assert match_review.demo_problem({"kills": [{"t": t + 0.4} for t in deaths]}, mi) is None
    assert "0 kills" in match_review.demo_problem({"kills": []}, mi)
    assert "décalée" in match_review.demo_problem({"kills": [{"t": t - 1398} for t in deaths]}, mi)
    # Peu de morts : une démo sans kill n'est pas suspecte.
    assert match_review.demo_problem({"kills": []}, {"players": [{"death_details": [{"game_time_s": 100}]}]}) is None
