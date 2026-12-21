"""Moments de la revue (review_moments.py) : combats, multi-kills, ultis, morts isolées, données de la démo.

Partie fictive : 12 joueurs (emplacements 1 à 6 dans l'équipe 0, 7 à 12 dans l'équipe 1), héros 100 + emplacement.
"""

import review_moments as rm

PLAYERS = [{"slot": s, "team": 0 if s <= 6 else 1, "hero_id": 100 + s} for s in range(1, 13)]
TEAM = {p["slot"]: p["team"] for p in PLAYERS}
HERO_SLOT = {p["hero_id"]: p["slot"] for p in PLAYERS}
LANES = [{"name": "jaune", "points": [(-7000.0, y) for y in range(-6000, 6001, 500)]},
         {"name": "verte", "points": [(7000.0, y) for y in range(-6000, 6001, 500)]}]


def still_paths(positions: dict[int, tuple[float, float]], seconds: int = 400) -> dict:
    """Chaque joueur immobile à sa position, vivant, pendant `seconds` secondes."""
    return {s: {"x": [x] * seconds, "y": [y] * seconds, "hp": [100] * seconds} for s, (x, y) in positions.items()}


def kill(t, victim, killer, d0=0.01, x=0.0, y=0.0, assisters=None):
    return {"t": t, "victim": victim, "killer": killer, "duration": 20, "assisters": assisters, "source": None,
            "event_id": None, "d0": d0, "x": x, "y": y}


def test_zone():
    assert rm.zone(0, -8000, LANES) == "base:0"
    assert rm.zone(0, 8000, LANES) == "base:1"
    assert rm.zone(300, -200, LANES) == "midboss"
    assert rm.zone(-6900, 1200, LANES) == "lane:jaune"
    assert rm.zone(3500, 3000, LANES) == "jungle"


def test_fights_group_kills_close_in_time_and_space():
    kills = [kill(100, 7, 1, 0.02, -7000, 0), kill(108, 8, 2, 0.03, -6800, 300), kill(120, 1, 9, -0.01, -7100, 100),
             kill(130, 9, 3, 0.02, 7000, 0),       # 10 s plus tard, mais à l'autre bout de la carte
             kill(300, 10, 4, 0.04, -7000, 0)]     # 170 s plus tard
    fights = rm.fights(kills, TEAM, {}, None, LANES)
    assert [f["kills"] for f in fights] == [[0, 1, 2], [3], [4]]
    first = fights[0]
    assert first["deaths"] == [1, 2]                    # 1 mort dans l'équipe 0, 2 dans l'équipe 1
    assert abs(first["d0"] - 0.04) < 1e-9
    assert first["zone"] == "lane:jaune" and first["end"] == 120 and first["start"] == 95  # sans démo : 5 s avant
    assert kills[1]["fight"] == 1 and kills[3]["fight"] == 2


def test_fight_start_follows_demo_damage():
    # Échanges de dégâts de 88 à 100 s (avec une pause de 3 s), rien avant 84 s : le combat commence à 88 s.
    dealt = {"101": [[s, 50] for s in list(range(88, 93)) + list(range(96, 101))]}
    demo = {"damage": {"dealt": dealt, "taken": {"107": [[95, 400]]}}, "_hero_slot": HERO_SLOT}
    kills = [kill(100, 7, 1, x=-7000, y=0), kill(104, 8, 1, x=-7000, y=0)]
    fights = rm.fights(kills, TEAM, still_paths({1: (-7000, 0), 7: (-7000, 0), 8: (-7000, 0)}), demo, LANES)
    assert fights[0]["start"] == 88
    assert fights[0]["damage"]["1"] == [500, 0] and fights[0]["damage"]["7"] == [0, 400]


def test_multi_kills():
    kills = [kill(100, 7, 1), kill(106, 8, 1), kill(115, 9, 1), kill(200, 10, 1), kill(102, 11, 2)]
    multi = rm.multi_kills(kills)
    assert [(m["slot"], m["count"], m["t"], m["end"]) for m in multi] == [(1, 3, 100, 115)]


def test_ult_follow_up_kills():
    demo = {"abilities": [{"t": 200.0, "end": 203.0, "hero": 101, "ability": 55, "ult": True, "enemies": [107, 108],
                           "allies": [], "damage": {"107": 300, "108": 200}}]}
    kills = [kill(205, 7, 2, d0=0.03),       # cible de l'ulti, tuée par un allié du lanceur : comptée
             kill(212, 8, 1, d0=0.02),       # trop tard (plus de 6 s après la fin de l'ulti)
             kill(206, 9, 3, d0=0.05),       # pas une cible
             kill(204, 1, 8, d0=-0.04)]      # le lanceur meurt : pas un kill de son équipe
    hl = rm.ability_highlights(demo, kills, HERO_SLOT, TEAM)
    assert hl[0]["slot"] == 1 and hl[0]["enemies"] == [7, 8] and hl[0]["damage"] == 500
    assert hl[0]["kills"] == [0] and abs(hl[0]["d0"] - 0.03) < 1e-9


def test_death_context():
    kills = [kill(100, 1, 7)]
    paths = still_paths({1: (0, 0), 2: (4000, 0), 3: (0, 3500), 7: (1000, 0), 8: (0, 2500), 9: (6000, 0)})
    paths[3]["hp"] = [0] * 400  # mort : ne compte pas
    rm.death_context(kills, TEAM, paths)
    assert kills[0]["ally_distance"] == 4000 and kills[0]["allies_near"] == 0 and kills[0]["enemies_near"] == 2


def test_demo_kill_matching():
    demo = {"kills": [{"t": 101.4, "victim": 107, "killer": 101, "assisters": [101, 102, 103], "ability": 77}]}
    kills = rm.match_kills([(100, 7, 1, 20), (100, 8, 1, 20)], {(7, 100): (5, 0.02)}, demo, HERO_SLOT, {})
    assert kills[0]["source"] == 77 and kills[0]["assisters"] == [2, 3]   # le tueur n'est pas son propre assistant
    assert kills[0]["event_id"] == 5 and kills[0]["d0"] == 0.02
    assert kills[1]["source"] is None and kills[1]["assisters"] is None  # pas de kill de la démo pour cette victime


def test_demo_objectives():
    demo = {"rifts": [{"active": 700, "capture": 720.5, "expire": None, "team": 1, "x": -7648, "y": 0},
                      {"active": 1100, "capture": None, "expire": 1180, "team": None, "x": 7648, "y": 0}],
            "urn": [{"t": 600, "hero": 104, "team": 0, "end": 640, "delivered": True}],
            "mid_boss": [{"t": 1500.2, "crystals": [[1507.1, 0], [1507.4, 1], [1508.0, 0]]}]}
    out = rm.demo_objectives(demo, HERO_SLOT)
    assert out["rifts"] == [{"t": 720, "active": 700, "captured": True, "team": 1, "lane": "jaune"},
                            {"t": 1180, "active": 1100, "captured": False, "team": None, "lane": "verte"}]
    assert out["urn"] == [{"t": 640, "pickup": 600, "slot": 4, "team": 0, "delivered": True}]
    assert out["crystals"] == [{"t": 1500, "crystals": [[1507, 0], [1507, 1], [1508, 0]]}]
    assert rm.demo_objectives(None, HERO_SLOT) == {"rifts": [], "urn": [], "crystals": []}


def test_urn_delivery_is_read_from_the_position(monkeypatch):
    import importlib
    import sys
    import types
    # demo_events importe boon et polars (environnement des démos) : des modules vides suffisent ici, retirés
    # après le test.
    boon, extract = types.ModuleType("boon"), types.ModuleType("demo_extract")
    boon.Demo = object
    extract.download_demo = extract.get_json = None
    monkeypatch.setitem(sys.modules, "boon", boon)
    monkeypatch.setitem(sys.modules, "demo_extract", extract)
    if "polars" not in sys.modules:
        try:
            importlib.import_module("polars")
        except ImportError:
            monkeypatch.setitem(sys.modules, "polars", types.ModuleType("polars"))
    monkeypatch.delitem(sys.modules, "demo_events", raising=False)
    urn_carries = importlib.import_module("demo_events").urn_carries
    pad = (6304.0, -96.0)
    rows = [(100, "picked_up", 31, 0, -6612.0, -54.0), (100, "delivery_active", 0, 2, *pad),
            (130, "returned", 31, 0, 6227.0, -184.0),             # livrée, notée « returned »
            (200, "picked_up", 63, 0, 5988.0, 545.0), (200, "delivery_active", 0, 2, -6592.0, -8.0),
            (220, "dropped", 63, 0, -6524.0, -30.0),              # livrée, notée « dropped »
            (300, "picked_up", 60, 0, -1086.0, -121.0), (300, "delivery_active", 0, 3, *pad),
            (310, "dropped", 60, 0, 2919.0, 1321.0)]              # porteur tué en route
    carries = urn_carries(rows, float, {31: 0, 63: 0, 60: 1})
    assert [(u["hero"], u["team"], u["end"], u["delivered"]) for u in carries] == [
        (31, 0, 130.0, True), (63, 0, 220.0, True), (60, 1, 310.0, False)]
