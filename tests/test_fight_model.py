"""Modèles de la revue : combats seconde par seconde, Mid-Boss et structures, précision pendant un combat."""

import numpy as np
import pytest

import fight_model as fm
import objective_model as om
import review_moments as rm

N = 200


@pytest.fixture(autouse=True)
def no_reference_files(monkeypatch):
    monkeypatch.setattr(fm, "item_costs", lambda: {7: 3000})
    monkeypatch.setattr(fm, "usual_accuracy", lambda: {1: 0.5})


def _path(x, y=0.0, hp=100):
    return {"x": np.full(N, float(x)), "y": np.full(N, float(y)), "hp": np.full(N, float(hp))}


def _arena():
    """1 et 2 (Team0) contre 7, 8 et 9 (Team1) autour de x = 0 ; le 9 arrive à 88 s et le 3 à 105 s ; les autres sont loin."""
    xs = {1: -100, 2: 200, 3: 9000, 4: 9000, 5: 9000, 6: 9000, 7: 100, 8: 400, 9: 9000, 10: 9000, 11: 9000, 12: 9000}
    paths = {s: _path(x) for s, x in xs.items()}
    paths[9]["x"][88:] = 300
    paths[3]["x"][105:] = 300
    paths[1]["hp"][100:] = 0
    players = [{"player_slot": s, "team": int(s > 6), "hero_id": s, "items": [], "stats": [
        {"time_stamp_s": 60, "net_worth": 1000, "shots_hit": 70, "shots_missed": 30},
        {"time_stamp_s": 95, "net_worth": 99999}]} for s in xs]  # ce relevé tombe après le début de la courbe
    kills = [{"t": 100, "victim": 1, "killer": 7}, {"t": 110, "victim": 2, "killer": 8}]
    return paths, players, kills


MODEL = {"offsets": [-30, -10, 0, 20], "heroes": {},
         "weights": [{"close": 0.1}, {"close": 0.4, "health": 1.5, "ults": 0.2}, {"close": 0.4, "deaths": 1.0}, {"deaths": 2.0}]}


def test_player_state_reads_only_the_past():
    p = {"stats": [{"time_stamp_s": 60, "net_worth": 500}, {"time_stamp_s": 100, "net_worth": 900}],
         "items": [{"item_id": 7, "game_time_s": 50, "sold_time_s": 0}, {"item_id": 7, "game_time_s": 40, "sold_time_s": 90},
                   {"item_id": 7, "game_time_s": 100, "sold_time_s": 0}, {"item_id": 8, "game_time_s": 10}]}
    assert fm.player_state(p, 100)[:2] == [500, 3000]
    assert fm.player_state(p, 80)[:2] == [500, 6000]


def test_features_change_sign_with_the_teams():
    rng = np.random.default_rng(1)
    dist, hp = rng.uniform(0, 7000, (50, 12)), rng.choice([0, 40, 100], (50, 12))
    state, heroes = rng.uniform(0, 500, (50, 12, 4)), rng.integers(1, 9, (50, 12))
    dead, first, hero = rng.integers(0, 3, (50, 2)), rng.uniform(60, 1500, 50), {1: 0.3, 2: -0.2}
    swap = np.r_[6:12, 0:6]
    a = fm.features(dist, hp, state, heroes, first, dead, hero)
    b = fm.features(dist[:, swap], hp[:, swap], state[:, swap], heroes[:, swap], first, dead[:, ::-1], hero)
    for k in fm.NAMES:
        assert np.allclose(a[k], -b[k]), k


def test_weights_never_mix_before_and_after_the_first_death():
    assert fm.weights_at(MODEL, -20)["close"] == pytest.approx(0.25)
    assert fm.weights_at(MODEL, -1)["deaths"] == 0 and fm.weights_at(MODEL, 10)["deaths"] == pytest.approx(1.5)
    assert fm.weights_at(MODEL, 60)["deaths"] == 2


def test_shapley_adds_up_to_the_change():
    z = {"players": -0.8, "health": 0.3, "souls": 1.1, "ults": 0.0}
    out = fm.shapley(z, 0.4)
    assert sum(out.values()) == pytest.approx(fm.sigmoid(1.0) - fm.sigmoid(0.4), abs=1e-3) and out["ults"] == 0


def test_describe_follows_the_fight():
    paths, players, kills = _arena()
    m = fm.describe(MODEL, paths, players, kills, lambda s, t: s == 7)
    assert (m["start"], m["t"], len(m["curve"])) == (70, 100, 40)  # de 30 s avant la première mort à la dernière
    assert m["close"] == [2, 3] and m["there"] == [[1, 2], [7, 8, 9]] and m["ults"] == [0, 1]
    assert m["souls"] == [6000, 6000]
    assert m["before"] == pytest.approx(fm.sigmoid(-0.4 - 0.2), abs=1e-3)
    assert sum(m["shares"].values()) == pytest.approx(m["before"] - 0.5, abs=1e-3)
    assert m["turn"]["from"] <= 88 <= m["turn"]["to"] and m["turn"]["joined"] == [[], [9]] and m["turn"]["p"][1] < m["turn"]["p"][0]
    assert m["turn"]["to"] <= 100 - fm.TURN_END_S
    del paths[12]
    assert fm.describe(MODEL, paths, players, kills) is None


def test_late_arrival():
    paths, players, _ = _arena()
    kills = [{"t": t, "victim": v, "killer": k, "x": 0, "y": 0, "d0": 0.0, "assisters": None} for t, v, k in ((100, 1, 7), (110, 2, 8))]
    fight = rm.fights(kills, {p["player_slot"]: p["team"] for p in players}, paths, None, [], players, MODEL)[0]
    assert fight["model"]["there"][0] == [1, 2] and [3, 5] in fight["joined"]


def test_fight_aim_compares_with_the_other_fights():
    class Replay:
        def shots_fired(self, s, a, b):
            return 100.0

        def bullet_hits(self, s, a, b):
            return {(1, 0): 10, (2, 0): 30}.get((s, a), 20)
    team_of = {1: 0, 2: 1}
    first, second = rm.fight_aim(Replay(), [(0, 10), (50, 60)], team_of)
    assert first == [[100, 10, 20.0], [100, 30, 20.0]] and rm.aim_edge(first) == pytest.approx(-0.2)
    Replay.bullet_hits = lambda self, s, a, b: 90 if a == 0 else 10  # comptage de la démo impossible à croire
    assert rm.fight_aim(Replay(), [(0, 10), (50, 60)], team_of) == [None, None]


def test_objective_models():
    paths, players, _ = _arena()
    model = {"boss": {"close": 1.0, "near": 0.0, "alive": 1.0, "health": 0.0, "souls": 0.0},
             "structure": {**dict.fromkeys(om.STRUCTURE, 0.0), "constant": -1.0, "attackers": 1.0, "defenders": -1.0, "private": 0.5}}
    boss = om.describe_boss(model, paths, players, 120)  # 90 s : 2 contre 3 sur place, tous en vie
    assert boss["close"] == [2, 3] and boss["p"] == pytest.approx(fm.sigmoid(-1))
    # Structure de Team0 en x = 0, tombée à 99 s : à 69 s, deux attaquants et deux défenseurs à portée.
    s = om.describe_structure(model, paths, players, 0.0, 0.0, 0, "tier1", 99)
    assert (s["t"], s["attackers"], s["defenders"]) == (69, 2, 2)
    assert s["p"] == pytest.approx(fm.sigmoid(-1)) and s["helped"] == pytest.approx(fm.sigmoid(-2))
    assert om.describe_structure(model, paths, players, 0.0, 0.0, 0, "tier1", 99, private=True)["p"] == pytest.approx(fm.sigmoid(-0.5))
    assert om.describe_structure(model, paths, players, 0.0, 9000.0, 0, "tier1", 99) is None  # personne à portée
