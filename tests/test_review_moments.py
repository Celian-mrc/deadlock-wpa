"""Moments de la revue (review_moments.py) : combats, multi-kills, ultis, morts isolées, données de la démo.

Partie fictive : 12 joueurs (emplacements 1 à 6 dans l'équipe 0, 7 à 12 dans l'équipe 1), héros 100 + emplacement.
"""

import fight_model as fm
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
    assert rm.zone(-5800, 0, LANES) == "jungle"      # à 1 200 unités de la ligne de la voie : hors de la bande
    assert rm.zone(-6100, 0, LANES) == "lane:jaune"  # à 900 unités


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
    demo = {"hero_damage": [[s, 101, 107, 9, 50, 1] for s in list(range(88, 93)) + list(range(96, 101))]
            + [[95, 109, 101, 9, 400, 1]]}
    replay = rm.Replay(demo, HERO_SLOT, TEAM)
    kills = [kill(100, 7, 1, x=-7000, y=0), kill(104, 8, 1, x=-7000, y=0)]
    paths = still_paths({1: (-7000, 0), 7: (-7000, 0), 8: (-7000, 0), 9: (-7000, 0)})
    fights = rm.fights(kills, TEAM, paths, replay, LANES)
    assert fights[0]["start"] == 88
    assert fights[0]["damage"]["1"] == [500, 400] and fights[0]["damage"]["7"] == [0, 500]


def test_ult_ready_and_shots():
    demo = {"ultimates": {"101": {"trained": 300, "down": [[400, 600]]}},
            "shots": {"101": [[100, 0.5], [150, 0.5], [250, 1.0], [700, 2.0]]}}
    # Relevés de Valve : 40 tirs avant 200 s (un chargeur), 200 de plus avant 800 s (3 chargeurs).
    replay = rm.Replay(demo, HERO_SLOT, TEAM, shot_counts={1: [(200, 40), (800, 240)]})
    assert [replay.ult_ready(1, t) for t in (200, 350, 500, 650)] == [False, True, False, True]
    assert replay.ult_ready(2, 500) is None                      # pas de données pour ce héros
    assert replay.shots_fired(1, 0, 199) == 40                   # 1 chargeur × 40 balles
    assert abs(replay.shots_fired(1, 200, 800) - 200) < 1e-9     # 3 chargeurs × 66,7 balles


def test_aimed_abilities():
    demo = {"ability_profile": {"101": {"50": [20, 3], "51": [20, 18], "52": [3, 0]}}}
    replay = rm.Replay(demo, HERO_SLOT, TEAM, offensive={50, 51, 52})
    cast = lambda ability, ult=False: {"slot": 1, "ability": ability, "ult": ult}  # noqa: E731
    assert not replay.counts_as_aimed(cast(50))    # effets surtout loin du lancer : piège ou invocation
    assert replay.counts_as_aimed(cast(51))
    assert replay.counts_as_aimed(cast(52))        # trop peu de salves pour juger
    assert not replay.counts_as_aimed(cast(60))    # ne fait pas de dégâts aux héros (soin, déplacement)
    assert replay.counts_as_aimed(cast(60, ult=True))


def test_fight_report():
    demo = {"hero_damage": [[98, 101, 107, 900, 300, 3], [99, 102, 107, 9, 200, 1], [99, 107, 101, 9, 100, 1],
                            [101, 101, 108, 900, 250, 2]],
            "ultimates": {"101": {"trained": 50, "down": []}, "102": {"trained": 50, "down": [[90, 300]]},
                          "107": {"trained": 50, "down": []}},
            "economy": {str(100 + s): [[95, 1000 * s]] for s in range(1, 13)},
            "abilities": [{"t": 99, "end": 99, "hero": 101, "ability": 55, "ult": True, "enemies": [107], "allies": [],
                           "damage": {"107": 300}},
                          {"t": 100, "end": 100, "hero": 102, "ability": 56, "ult": False, "enemies": [], "allies": [],
                           "damage": {}}]}
    replay = rm.Replay(demo, HERO_SLOT, TEAM, weapon_ids={900}, offensive={56})
    paths = still_paths({1: (-7000, 0), 2: (-7000, 0), 3: (5000, 0), 7: (-7000, 0), 8: (-7000, 0), 9: (-7000, 0)})
    paths[4] = {"x": [0] * 400, "y": [0] * 400, "hp": [0] * 400}  # mort pendant tout le combat
    kills = [kill(100, 7, 1, x=-7000, y=0), kill(102, 8, 2, x=-7000, y=0)]
    fights = rm.fights(kills, TEAM, paths, replay, LANES)
    f = fights[0]
    assert f["start"] == 98
    assert 1 in f["setup"]["present"][0] and 4 in f["setup"]["dead"][0] and 3 in f["setup"]["away"][0]
    assert f["setup"]["ults_ready"][0] == [1]                       # l'ulti du joueur 2 est en recharge
    assert f["setup"]["networth"] == [21000, 57000]
    assert f["engage"] == {"t": 98, "slot": 1, "victim": 7, "ability": 900}
    assert f["focus"][0] == {"7": 500, "8": 250}
    assert f["stats"]["1"]["bullets"] == 5 and f["stats"]["1"]["ult"] == "used" and f["stats"]["1"]["ult_hits"] == 1
    assert f["stats"]["2"]["casts"] == 1 and f["stats"]["2"]["landed"] == 0
    assert f["stats"]["7"]["ult"] == "held"                         # prêt pendant le combat, pas lancé
    assert f["stats"]["1"]["ult_at"] == 99 and f["stats"]["1"]["ult_ready_from"] is None
    rm.conversion(fights, [(130, "tier2", 0), (200, "rift", 0), (110, "urn", None)])
    assert f["conversion"] == [[130, "tier2", 0]]


def test_aim():
    shot_stats = {1: [(180, 50, 50, 10, 2), (360, 130, 70, 30, 6)]}
    demo = {"hero_damage": [[100, 101, 107, 9, 50, 1]],
            "abilities": [{"t": 101, "end": 101, "hero": 101, "ability": 51, "ult": False, "enemies": [], "allies": [],
                           "damage": {}},                                       # en combat, raté
                          {"t": 300, "end": 300, "hero": 101, "ability": 51, "ult": False, "enemies": [], "allies": [],
                           "damage": {}},                                       # hors combat : ne compte pas
                          {"t": 310, "end": 310, "hero": 101, "ability": 51, "ult": False, "enemies": [107],
                           "allies": [], "damage": {"107": 80}}]}
    replay = rm.Replay(demo, HERO_SLOT, TEAM, offensive={51})
    a = rm.aim(replay, shot_stats, TEAM)["1"]
    assert (a["shots"], a["hit"], a["hero_hits"], a["crits"]) == (200, 130, 30, 6)
    assert a["phases"] == [[0, 180, 0.5, 100], [180, 360, 0.8, 100]]
    assert a["abilities"] == [{"ability": 51, "ult": False, "casts": 2, "landed": 1, "heroes": 1}]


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


def test_death_flags_wave_and_objectives():
    kills = [kill(300, 1, 7, x=-7000, y=2000),    # Team0, 2 000 unités devant sa vague, dans la moitié adverse
             kill(300, 7, 1, x=-7000, y=500),     # Team1, 500 unités devant sa vague (qui descend) : pas trop avancé
             kill(300, 2, 8, x=3500, y=3000),     # jungle : pas de vague
             kill(500, 3, 9, x=-7000, y=2000)]    # ligne de front relevée il y a plus de 10 s : inconnue
    demo = {"fronts": [[295, 1, 0, 0, 3], [295, 1, 1, 1000, 3], [480, 1, 0, 0, 3]]}
    gains = [(310, "tier1", 1), (318, "core", 1), (330, "rift", 1), (305, "urn", 0)]
    rm.death_flags(kills, TEAM, LANES, rm.wave_fronts(demo), gains)
    assert kills[0]["wave_gap"] == 2000 and kills[0]["overextended"] is True
    assert kills[0]["lost_while_dead"] == [[310, "tier1"]] and kills[0]["lost_soon"]  # mort 20 s : le Rift à 330 s, après
    assert kills[1]["wave_gap"] == 500 and kills[1]["overextended"] is False
    assert kills[1]["lost_while_dead"] == [[305, "urn"]]
    assert kills[2]["wave_gap"] is None and kills[2]["overextended"] is None
    assert kills[3]["wave_gap"] is None and kills[3]["lost_while_dead"] == []


def test_saves_need_risk_and_survival():
    use = lambda t, hero, allies: {"t": t, "end": t, "hero": hero, "ability": 55, "ult": False,  # noqa: E731
                                   "damage": {}, "enemies": [], "allies": allies}
    demo = {"abilities": [use(100.0, 101, [102]), use(104.0, 101, [102]),   # même lanceur, même allié : un seul
                          use(200.0, 101, [103]),                           # l'allié meurt 5 s plus tard
                          use(300.0, 104, [105])]}                          # risque trop faible
    replay = rm.Replay(demo, HERO_SLOT, TEAM)
    paths = still_paths({1: (0, 0), 2: (0, 0), 3: (5000, 0), 4: (-5000, 0), 5: (-5000, 0), 7: (500, 0), 8: (2000, 0)})
    paths[2]["hp"] = [50] * 97 + [20] * 303   # 50 % jusqu'à 96 s, puis 20 % : 30 points perdus entre 96 et 99 s
    risks = {(100.0, 2): 0.30, (104.0, 2): 0.42, (200.0, 3): 0.6, (300.0, 5): 0.1}
    seen = []

    def risk(rows):
        seen.extend(rows)
        return [risks[(c["t"], a)] for c in replay.casts for a in c["allies"]]

    out = rm.saves(replay, [kill(205, 3, 7)], paths, TEAM, risk)
    assert [(s["t"], s["slot"], s["target"], s["risk"]) for s in out] == [(104, 1, 2, 0.42)]
    assert seen[0] == [20, 30, 2, 1, 1, 100 / 60]  # santé, perdue en 3 s, adversaires à 2 300 et 1 000, alliés, minute
    assert rm.saves(replay, [], paths, TEAM, None) == []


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
    # Rift sans aucun instant (démo mal lue) : ignoré.
    empty = {"active": None, "capture": None, "expire": None, "team": 1, "x": -7648, "y": 0}
    assert rm.demo_objectives({"rifts": [empty]}, HERO_SLOT)["rifts"] == []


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


def test_ult_back_during_fight():
    # En recharge au début du combat (98 s), de nouveau prête à 100 s, lancée à 101 s : « prête à 100 s, lancée ».
    demo = {"hero_damage": [[98, 101, 107, 9, 100, 1], [101, 101, 107, 9, 100, 1]],
            "ultimates": {"101": {"trained": 50, "down": [[60, 100]]}, "107": {"trained": 50, "down": [[60, 200]]}},
            "abilities": [{"t": 101, "end": 101, "hero": 101, "ability": 55, "ult": True, "enemies": [107], "allies": [],
                           "damage": {"107": 100}}]}
    replay = rm.Replay(demo, HERO_SLOT, TEAM)
    assert replay.ult_ready_from(1, 98, 102) == 100 and replay.ult_ready_from(7, 98, 102) is None
    paths = still_paths({1: (-7000, 0), 7: (-7000, 0), 8: (-7000, 0)})
    f = rm.fights([kill(102, 7, 1, x=-7000, y=0), kill(103, 8, 1, x=-7000, y=0)], TEAM, paths, replay, LANES)[0]
    assert f["setup"]["ults_ready"][0] == [] and f["setup"]["ults_later"][0] == [[1, 100]]
    st = f["stats"]["1"]
    assert (st["ult"], st["ult_at"], st["ult_ready_from"], st["ult_hits"]) == ("used", 101, 100, 1)
    assert f["stats"]["7"]["ult"] == "down"


def test_ult_seen_only_through_its_cooldown():
    # Prêt au début du combat ; aucun lancer d'ulti dans la démo, mais une recharge commence à 101 s (l'ulti de Grey
    # Talon n'apparaît pas parmi les lancers) : l'ulti a servi, cibles inconnues.
    demo = {"hero_damage": [[98, 101, 107, 9, 100, 1], [101, 101, 107, 9, 100, 1]],
            "ultimates": {"101": {"trained": 50, "down": [[101, 200]]}, "107": {"trained": 50, "down": []}},
            "abilities": []}
    replay = rm.Replay(demo, HERO_SLOT, TEAM)
    paths = still_paths({1: (-7000, 0), 7: (-7000, 0), 8: (-7000, 0)})
    f = rm.fights([kill(102, 7, 1, x=-7000, y=0), kill(103, 8, 1, x=-7000, y=0)], TEAM, paths, replay, LANES)[0]
    st = f["stats"]["1"]
    assert (st["ult"], st["ult_at"], st["ult_seen"], st["ult_hits"]) == ("used", 101, False, None)
    assert f["stats"]["7"]["ult"] == "held"


# --- Modèle de combat (fight_model.py) ---

def _still(x, y=0.0, hp=100, n=200):
    return {"x": [x] * n, "y": [y] * n, "hp": [hp] * n}


def _arena():
    """Joueurs 1 à 3 (Team0) contre 4 à 6 (Team1) : 1 et 2 face à 4, 5 et 6 ; le 3 est loin puis arrive à 105 s."""
    paths = {1: _still(0), 2: _still(200), 3: _still(9000), 4: _still(400), 5: _still(600), 6: _still(3000)}
    paths[1]["hp"] = [100] * 100 + [0] * 100
    paths[3]["x"] = [9000] * 105 + [300] * 95
    team_of = {s: int(s > 3) for s in paths}
    souls = {s: [(60, 1000), (100, 99999)] for s in paths}  # le relevé de 100 s tombe pendant le combat
    return paths, team_of, souls


def test_fight_situation():
    paths, team_of, souls = _arena()
    now = fm.situation(paths, team_of, souls, victim=1, killer=4, first=100, t=90)
    assert now["close"] == [[1, 2], [4, 5]] and now["near"] == [[], [6]]
    assert now["souls"] == [3000, 3000]  # dernier relevé avant la première mort
    after = fm.situation(paths, team_of, souls, victim=1, killer=4, first=100, t=100)
    assert after["close"] == [[2], [4, 5]] and after["x"]["alive"] == -1 and after["x"]["first"] == -1


def test_fight_model_is_symmetric_and_shares_add_up():
    paths, team_of, souls = _arena()
    weights = {"close": 0.4, "near": 0.3, "health": 1.5, "souls": 4.0, "souls_minute": 5.0, "ults": 0.2}
    x = {**fm.situation(paths, team_of, souls, 1, 4, 100, 90)["x"], "ults": 2}
    p = fm.score(weights, x)
    assert abs(p + fm.score(weights, {k: -v for k, v in x.items()}) - 1) < 1e-9
    assert abs(sum(fm.shares(weights, x).values()) - (p - 0.5)) < 1e-3


def test_late_arrival():
    paths, team_of, souls = _arena()
    kills = [{"t": t, "victim": v, "killer": k, "x": 0, "y": 0, "d0": 0.0, "assisters": None} for t, v, k in ((100, 1, 4), (110, 2, 5))]
    weights = {"before": {"close": 0.4}, "after": {"close": 0.4}}
    fight = rm.fights(kills, team_of, paths, None, [], souls, weights)[0]
    assert fight["model"]["there"] == [[1, 2], [4, 5]]  # la victime compte, le 3 pas encore
    assert [3, 5] in fight["joined"]
