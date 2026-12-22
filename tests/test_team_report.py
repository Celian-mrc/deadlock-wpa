"""Rapport d'équipe : comparaison à résultat égal, mesures d'un camp, équipe régulière."""

import pytest

import team_report as tr


def _side(won, **values):
    return {"won": won, "values": values}


def test_compare_uses_the_same_mix_of_wins_and_losses():
    ref = {"measures": {"alone": {"won": [1.0, 0.5], "lost": [3.0, 0.5]}}}
    out = tr.compare([_side(True, alone=1.0)] * 3 + [_side(False, alone=3.0)], ref)["alone"]
    assert out["ref"] == 1.5 and out["z"] == 0 and not out["clear"]
    # 4 matchs à un écart-type : 1 / (0,5 / racine de 4) = 4 fois le hasard
    out = tr.compare([_side(True, alone=2.0)] * 4, ref)["alone"]
    assert out["z"] == pytest.approx(4) and out["clear"]
    assert tr.compare([_side(True, alone=None)], ref) == {}


def _moments():
    kill = lambda t, victim, d0, fight, ally=500: {"t": t, "victim": victim, "d0": d0, "fight": fight, "ally_distance": ally}
    fight = {"id": 1, "start": 95, "end": 110, "kills": [0, 1], "deaths": [2, 0], "d0": -0.1, "joined": [[3, 6], [5, 4]],
             "model": {"before": 0.6, "t": 100, "there": [[1, 2], [4, 5, 6]],
                       "shares": {"players": -0.1, "health": 0.1, "souls": 0.1, "ults": 0.0}}}
    single = {"id": 2, "start": 300, "end": 300, "kills": [2], "deaths": [1, 0], "d0": -0.05, "joined": [], "model": None}
    structure = lambda t: {"t": t, "category": "tier1", "owner": 0, "lane": "verte", "d0": -0.04}
    return {"kills": [kill(100, 1, -0.05, 1), kill(110, 2, -0.05, 1), kill(300, 3, -0.05, 2, 5000)],
            "fights": [fight, single], "structures": [structure(150), structure(320), structure(500)]}


def test_side_measures():
    team_of = {s: int(s > 3) for s in range(1, 7)}
    souls = {s: [(590, 1000 if s > 3 else 3000)] for s in team_of}
    ours, theirs = (tr.side_measures(_moments(), [(700, 1)], team_of, souls, 1200, k)["values"] for k in (0, 1))
    assert ours["odds"] == 0.6 and ours["execution"] == pytest.approx(-0.6)
    assert theirs["odds"] == pytest.approx(0.4) and theirs["execution"] == pytest.approx(0.6)
    assert ours["outnumbered"] == 1 and theirs["outnumbered"] == 0
    assert ours["late"] == 1 and ours["first_death"] == 1 and ours["alone"] == 0.5
    assert ours["undefended"] == 0.5  # 150 s suit le combat perdu ; 320 s suit une mort ; 500 s, personne
    assert ours["cost_structures"] == pytest.approx(-0.08) and theirs["cost_structures"] == 0
    assert ours["midboss"] == 0 and theirs["midboss"] == 1 and ours["lead10"] == 0.5


def test_roster_keeps_regular_players():
    match = lambda ids, i: {"match_id": i, "players": [{"account_id": a, "team": 1} for a in ids] + [{"account_id": 99}]}
    sides, regular = tr.roster([match([1, 2], 1), match([1, 3], 2), match([1, 2], 3)], 1)
    assert sides == [1, 1, 1] and regular == [1, 2]
    with pytest.raises(SystemExit):
        tr.roster([match([2], 1)], 1)
