"""Étude des joueurs (player_study.py) : règles de partage des kills et estimateurs."""

import numpy as np
import pandas as pd
import pytest
from conftest import DAY
from test_wpa import FAKE_WP

from build_tables import build_states
from compute_wpa import ATTRIBUTION_SQL, scope_sql
from player_study import PLAYER_MATCH_SQL, games_for, prior_skill, team_difference, variance_components


def test_regles_de_partage_du_kill(con):
    """Le joueur 3 a assisté le kill de 100 s du joueur 1 (voir test_wpa) : à égalité, chacun a la moitié ;
    tueur compté double, 2/3 et 1/3 ; tueur seul, tout et rien. Le total de l'équipe ne change pas."""
    con.execute("UPDATE snapshots SET assists = 1 WHERE player_slot = 3")
    con.execute(scope_sql([DAY]))
    build_states(con, "wpa_states", queries="wpa_queries")
    con.execute(FAKE_WP)
    con.execute(ATTRIBUTION_SQL)
    delta = con.execute("SELECT a.wp - b.wp FROM wpa_wp a JOIN wpa_wp b ON b.t = 99 WHERE a.t = 100").fetchone()[0]
    rows = con.execute(f"SELECT player_slot, wpa_partage, wpa_tueur_x2, wpa_tueur FROM ({PLAYER_MATCH_SQL})").fetchall()
    by_slot = {slot: (shared, double, killer) for slot, shared, double, killer in rows}
    shared, double, killer = by_slot[1]
    assert killer - shared == pytest.approx(delta / 2)
    assert double - shared == pytest.approx(delta / 6)
    shared, double, killer = by_slot[3]
    assert killer - shared == pytest.approx(-delta / 2)
    assert double - shared == pytest.approx(-delta / 6)
    for column in (1, 2, 3):
        assert sum(r[column] for r in rows if r[0] <= 6) == pytest.approx(sum(r[1] for r in rows if r[0] <= 6))


def test_composantes_de_variance():
    rng = np.random.default_rng(0)
    players, games = 3000, 12
    level = rng.normal(0, 1, players)  # variance entre joueurs : 1
    groups = np.repeat(np.arange(players), games)
    values = level[groups] + rng.normal(0, 2, players * games)  # variance d'une partie à l'autre : 4
    # Groupes inégaux : on retire au hasard un tiers des parties.
    keep = rng.random(players * games) > 1 / 3
    vb, vw = variance_components(pd.Series(values[keep]), pd.Series(groups[keep]))
    assert vb == pytest.approx(1, rel=0.1)
    assert vw == pytest.approx(4, rel=0.05)
    assert games_for(0.8, 1, 4) == pytest.approx(16)


def test_niveau_estime_n_utilise_que_les_parties_precedentes():
    # Joueur 1 : 1, 3, 5 ; joueur 2 : 10. Triés par joueur puis par date.
    df = pd.DataFrame({"account_id": [1, 1, 1, 2], "x": [1.0, 3.0, 5.0, 10.0]})
    assert prior_skill(df, "x", m=1).tolist() == pytest.approx([0, 1 / 2, 4 / 3, 0])


def test_ecart_entre_equipes():
    df = pd.DataFrame({"match_id": [1, 1, 1, 2, 2], "team": ["Team0", "Team1", "Team1", "Team0", "Team1"]})
    diff = team_difference(df, pd.Series([1.0, 2.0, 0.5, 4.0, 1.0]))
    assert diff.to_dict() == {1: pytest.approx(-1.5), 2: pytest.approx(3.0)}
