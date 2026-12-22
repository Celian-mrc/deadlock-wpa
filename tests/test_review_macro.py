"""Macro et synthèse de coach (review_macro.py) : présence, voies à 10 minutes, ligne de front, objectifs neutres,
économie, participation aux combats et notes de coach.

Partie fictive : 12 joueurs (emplacements 1 à 6 dans l'équipe 0, 7 à 12 dans l'équipe 1), héros 100 + emplacement.
"""

import review_macro as rx

PLAYERS = [{"slot": s, "team": 0 if s <= 6 else 1, "hero_id": 100 + s, "lane": (1, 1, 4, 4, 6, 6)[(s - 1) % 6]}
           for s in range(1, 13)]
TEAM = {p["slot"]: p["team"] for p in PLAYERS}
LANES = [{"name": "jaune", "points": [(-7000.0, y) for y in range(-6000, 6001, 500)]},
         {"name": "verte", "points": [(7000.0, y) for y in range(-6000, 6001, 500)]}]


def path(points: list[tuple[float, float, float]]) -> dict:
    return {"x": [p[0] for p in points], "y": [p[1] for p in points], "hp": [p[2] for p in points]}


def test_interpolate():
    snaps = [(540, 5000), (720, 8000)]
    assert rx.interpolate(snaps, 600) == 6000
    assert rx.interpolate(snaps, 540) == 5000
    assert rx.interpolate(snaps, 900) is None


def test_presence_by_minute():
    # Voie jaune ; centre de la carte (compté voie bleue) ; mort ; jungle de Team1 (en haut) ; jungle de Team0.
    pts = ([(-7000, 0, 100)] * 60 + [(200, 100, 100)] * 60 + [(0, 0, 0)] * 60 + [(3500, 3000, 100)] * 60
           + [(3500, -3000, 100)] * 60)
    zones, shares = rx.presence({1: path(pts)}, {1: 0}, LANES, 300)
    assert zones["1"] == ["lane:jaune", "lane:bleue", "dead", "jungle:1", "jungle:0"]
    assert shares["1"] == {"dead": 0.2, "jungle:0": 0.2, "jungle:1": 0.2, "lane:bleue": 0.2, "lane:jaune": 0.2}


def test_presence_shares_count_short_trips():
    # 24 s en jungle adverse dans une minute passée surtout en voie : la minute reste « voie », la part compte 40 %.
    pts = [(-7000, 0, 100)] * 36 + [(3500, 3000, 100)] * 24
    zones, shares = rx.presence({1: path(pts)}, {1: 0}, LANES, 60)
    assert zones["1"] == ["lane:jaune"] and shares["1"] == {"jungle:1": 0.4, "lane:jaune": 0.6}


def test_played_lanes():
    # 1 : attribué en jaune, joue en verte. 2 : partagé entre deux voies, garde la sienne. 3 : sans position, idem.
    paths = {1: path([(7000, 0, 100)] * 300), 2: path([(-7000, 0, 100)] * 135 + [(7000, 0, 100)] * 165)}
    lane = {p["slot"]: p["lane"] for p in rx.played_lanes(PLAYERS, paths, LANES)}
    assert (lane[1], lane[2], lane[3]) == (6, 1, 4)


def test_lanes_at_10():
    snaps = {s: [(540, 5000 + 100 * s), (720, 8000 + 100 * s)] for s in range(1, 13)}
    kills = [{"t": 300, "victim": 7, "killer": 1}, {"t": 400, "victim": 2, "killer": 8},
             {"t": 450, "victim": 1, "killer": 7}, {"t": 700, "victim": 8, "killer": 1}]  # après 10 minutes : ignoré
    structures = [{"t": 500, "category": "tier1", "lane": "jaune", "owner": 1}]
    lanes = rx.lanes_at_10(PLAYERS, snaps, kills, structures)
    yellow = next(lane for lane in lanes if lane["lane"] == "jaune")
    assert yellow["players"] == [[1, 2], [7, 8]]
    assert yellow["souls"] == [12300, 13500]               # 6 000 + 100 × emplacement, à 10 minutes
    assert yellow["kills"] == [1, 2] and yellow["guardian_lost"] == [None, 500]


def test_fronts():
    demo = {"fronts": [[10, 1, 0, -800, 4], [10, 1, 1, 0, 4], [15, 1, 0, 2000, 3], [130, 1, 0, 4000, 4],
                       [10, 6, 1, 4000, 4]]}
    out = rx.fronts(demo)
    # Minute 0 : milieu des deux fronts (-0,05) puis front seul (0,25) : moyenne 0,1 ; minute 1 : aucun relevé.
    assert out["jaune"] == [0.1, None, 0.5]
    assert out["verte"] == [0.5]
    assert rx.fronts(None) == {}
    # Relevé avant le début de la partie (horloge de démo décalée) : ignoré.
    assert rx.fronts({"fronts": demo["fronts"] + [[-1378, 1, 0, -6930, 4]]})["jaune"] == [0.1, None, 0.5]


def test_neutral_presence():
    paths = {1: path([(-7600, 0, 100)] * 100), 2: path([(-7600, 0, 0)] * 100),      # le 2 est mort
             7: path([(-5500, 0, 100)] * 100), 8: path([(0, 0, 100)] * 100)}
    team = {1: 0, 2: 0, 7: 1, 8: 1}
    rifts = [{"t": 90, "team": 0, "lane": "jaune", "captured": True}]
    out = rx.neutral_presence(paths, team, rifts, [[-7648, 0], [7648, 0]], [(50, 1)])
    assert out["rifts"] == [{"t": 90, "team": 0, "lane": "jaune", "present": [[1], [7]]}]
    assert out["bosses"] == [{"t": 50, "team": 1, "present": [[], [8]]}]


def test_economy_and_attendance():
    stats = {1: [{"time_stamp_s": 540, "net_worth": 6000}, {"time_stamp_s": 720, "net_worth": 9000},
                 {"time_stamp_s": 1260, "net_worth": 20000, "gold_lane_creep": 9000, "gold_neutral_creep": 4000,
                  "gold_player": 3000, "gold_boss": 1500, "gold_boss_orb": 500, "gold_treasure": 1000,
                  "gold_death_loss": 2000, "gold_denied": 50}]}
    reference = {(101, 5): {"souls_10_mediane": 6500, "souls_10_q1": 6000, "souls_10_q3": 7200,
                            "souls_20_mediane": 18000, "souls_20_q1": 16500, "souls_20_q3": 19500,
                            "premier_t4_mediane_s": 1400, "joueurs": 500}}
    econ = rx.economy(PLAYERS[:1], stats, [(300, 1, 7, 40), (1250, 1, 8, 60)], 1270, 5, reference, {1: {"t4": 1200}})
    e = econ["1"]
    assert e["farm"]["10"] == {"souls": 7000, "median": 6500, "q1": 6000, "q3": 7200}
    assert e["sources"] == {"lane": 9000, "jungle": 4000, "heroes": 3000, "objectives": 2000, "treasure": 1000}
    assert e["lost"] == 2000 and e["dead_s"] == 40 + 20                      # la 2e mort est coupée par la fin
    assert (e["first_t4"], e["ref_t4"], e["ref_rank"]) == (1200, 1400, 5)
    fights = [{"id": 1, "kills": [0, 1], "setup": {"present": [[1], [7]], "dead": [[2], []], "away": [[3, 4, 5, 6], [8, 9, 10, 11, 12]]}},
              {"id": 2, "kills": [2], "setup": {"present": [[], []], "dead": [[], []], "away": [[], []]}}]  # 1 kill : ignoré
    a = rx.attendance(fights, TEAM)
    assert a["1"] == {"fights": 1, "present": 1, "dead": 0, "away": 0, "missed": []}
    assert a["3"]["away"] == 1 and a["3"]["missed"] == [1] and a["2"]["dead"] == 1


def test_notes():
    def teamfight(start, ready=True):  # combat d'équipe perdu (3 morts contre 1), ulti gardé
        return {"start": start, "deaths": [3, 1], "stats": {"1": {"ult": "held"}},
                "setup": {"ults_ready": [[1] if ready else [], []]}}

    moments = {
        "aim": {"1": {"shots": 1000, "hit": 450, "abilities": [{"ability": 5, "ult": False, "casts": 10, "landed": 3, "heroes": 3}]}},
        "highlights": [{"kind": "ulti", "slot": 1, "t": 300, "ability": 9, "enemies": [], "allies": [], "kills": []}],
        "fights": [teamfight(500), teamfight(900)],
        "kills": [{"victim": 1, "t": 100, "ally_distance": None, "ult_ready": True},
                  {"victim": 1, "t": 200, "ally_distance": 1000, "ult_ready": True},
                  {"victim": 1, "t": 1000, "ally_distance": 1000, "ult_ready": True}],
    }
    econ = {"1": {"farm": {"20": {"souls": 15000, "median": 18000, "q1": 16500, "q3": 19500}}, "first_t4": 1700,
                  "ref_t4": 1400, "lost": 100, "net_worth": 20000, "dead_s": 60}}
    attend = {"1": {"fights": 5, "present": 2, "dead": 0, "away": 3, "missed": [1, 2, 3]}}
    lanes10 = [{"lane": "jaune", "players": [[1, 2], [7, 8]], "souls": [10000, 13000]}]
    pair = PLAYERS[:1] + PLAYERS[6:7]
    ref = {"ult_deaths": {101: {"share": 0.2, "deaths": 100}}}  # ce héros meurt avec l'ulti prêt une fois sur cinq
    out = rx.notes(pair, moments, econ, attend, lanes10, {"101": {"median": 0.55}}, 1800, demo_ref=ref)
    # Les trois plus marquées : voie perdue de 3 000 souls (0,6), premier palier 4 en retard de 5 min (0,5), ulti
    # gardé dans 2 combats d'équipe perdus (0,3). Absent de 3 combats sur 5, capacité qui touche 3 fois sur 10, ulti
    # sans cible : pas de note (docs/etude-notes.md). Farm 17 % sous la médiane (0,17) : plus loin.
    assert [n[0] for n in out["1"]["bad"]] == ["lane_lost", "spike_late", "ult_held"] and out["1"]["good"] == []
    assert "farm_low" in [n[0] for n in rx.notes(pair, moments, econ, attend, lanes10, {}, 1800, limit=None,
                                                  demo_ref=ref)["1"]["bad"]]
    # Sans ces notes d'économie : ulti gardé, puis 3 morts avec l'ulti prêt pour 0,6 attendue (0,08 × 2,4), puis la
    # précision à 10 points sous la médiane.
    calm_econ = {"1": {"farm": {}, "lost": 0, "net_worth": 20000, "dead_s": 0}}
    out = rx.notes(pair, moments, calm_econ, {}, [], {"101": {"median": 0.55}}, 1800, demo_ref=ref)
    weights = [(n[0], round(n[1], 3)) for n in out["1"]["bad"]]
    assert weights == [("ult_held", 0.3), ("died_with_ult", 0.192), ("aim_low", 0.1)]
    assert out["1"]["bad"][1][2]["expected"] == 3 * 0.2
    # Sans référence pour le héros, pas de note sur les morts avec l'ulti prêt ; un seul combat d'équipe perdu, ou
    # un ulti revenu de recharge en cours de combat, ne suffit pas pour l'ulti gardé.
    moments["fights"] = [teamfight(500), teamfight(900, ready=False)]
    out = rx.notes(pair, moments, calm_econ, {}, [], {"101": {"median": 0.55}}, 1800)
    assert [n[0] for n in out["1"]["bad"]] == ["aim_low"]
    # Ulti décisif : 3 héros touchés et 2 d'entre eux tués ensuite ; 3 touchés sans kill ne suffit pas.
    moments["highlights"] = [{"kind": "ulti", "slot": 1, "t": 300, "ability": 9, "enemies": [7, 8, 9], "allies": [], "kills": []},
                             {"kind": "ulti", "slot": 1, "t": 600, "ability": 9, "enemies": [7, 8, 9], "allies": [], "kills": [0, 1]}]
    good = rx.notes(pair, moments, calm_econ, {}, [], {}, 1800)["1"]["good"]
    assert [(n[0], n[2]["count"], n[2]["t"]) for n in good] == [("ult_impact", 1, 600)]


def test_ganks_before_ten_minutes():
    # Emplacements 1-2 voie jaune, 3-4 bleue, 5-6 verte (et de même 7 à 12).
    paths = {s: path([(0, -9000 if s <= 6 else 9000, 100)] * 700) for s in range(1, 13)}  # chacun dans sa base
    paths[4] = path([(-7000, 500, 100)] * 700)
    paths[9] = path([(-7000, 1000, 100)] * 700)        # assistant probable sans démo : à 500 unités de la victime
    kills = [{"t": 300, "victim": 7, "killer": 3, "assisters": [1], "duration": 10, "x": -7000, "y": 0},
             {"t": 302, "victim": 4, "killer": 8, "assisters": None, "duration": 10, "x": -7000, "y": 500},
             {"t": 400, "victim": 1, "killer": 7, "assisters": [], "duration": 10, "x": 3500, "y": 3000},
             {"t": 650, "victim": 2, "killer": 11, "assisters": [], "duration": 10, "x": -7000, "y": 0}]
    fights = [{"id": 1, "kills": [0, 1], "zone": "lane:jaune", "deaths": [1, 1], "d0": 0.0},
              {"id": 2, "kills": [2], "zone": "jungle", "deaths": [1, 0], "d0": -0.01},
              {"id": 3, "kills": [3], "zone": "lane:jaune", "deaths": [1, 0], "d0": -0.02}]   # après 10 minutes
    out = rx.ganks(PLAYERS, {"kills": kills, "fights": fights}, paths, LANES)
    assert out == [
        {"t": 300, "lane": "jaune", "team": 0, "rotators": [3, 4], "fight": 1, "from": ["bleue"], "kills": 1, "deaths": 1, "d0": 0.0},
        {"t": 300, "lane": "jaune", "team": 1, "rotators": [9], "fight": 1, "from": ["bleue"], "kills": 1, "deaths": 1, "d0": 0.0}]


def test_notes_deaths_saves_and_ganks():
    kills = [{"t": t, "victim": 1, "killer": 7, "assisters": [], "ally_distance": 500, "ult_ready": False,
              "overextended": True, "lost_soon": True, "lost_while_dead": [[t + 5, "tier1"]]} for t in (300, 500, 700)]
    moments = {"kills": kills, "fights": [], "highlights": [
        {"kind": "sauvetage", "t": 700, "slot": 1, "target": 2, "ability": 5, "risk": 0.4}], "aim": {}}
    ganks = [{"t": 200, "rotators": [1], "kills": 2, "deaths": 0}, {"t": 400, "rotators": [1], "kills": 1, "deaths": 0}]
    out = rx.notes(PLAYERS, moments, {}, {}, [], {}, 1800, ganks)["1"]
    bad = {code: q for code, _, q in out["bad"]}
    good = {code: q for code, _, q in out["good"]}
    assert bad["overextended"]["count"] == 3 and bad["objective_while_dead"]["kinds"] == ["tier1"]
    assert good["saves"] == {"count": 1, "t": 700, "risk": 0.4, "target": 2}
    assert good["ganks_won"]["count"] == 2 and good["ganks_won"]["kills"] == 3
