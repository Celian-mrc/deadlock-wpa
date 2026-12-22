"""Attribution du WPA (compute_wpa.py) sur le match fictif de conftest.py.

Le vrai modèle n'est pas nécessaire : on remplace la probabilité de victoire par une fonction simple
et déterministe de l'état. Les règles d'attribution et la conservation ne dépendent pas du modèle.
"""

import math

import pytest
from conftest import DAY, MATCH

from build_tables import build_states
from compute_wpa import ATTRIBUTION_SQL, scope_sql

FAKE_WP = """
CREATE OR REPLACE TABLE wpa_wp AS
SELECT match_id, t,
       1 / (1 + exp(-(0.0005 * (coalesce(t0_net_worth, 0) - coalesce(t1_net_worth, 0))
                      + 0.3 * (t1_deaths - t0_deaths) + 0.2 * (t1_dead - t0_dead)
                      + 0.7 * (t1_lost_tier1 - t0_lost_tier1 + t1_lost_titan - t0_lost_titan)
                      + 0.4 * (t0_midboss - t1_midboss) + 0.1))) AS wp
FROM wpa_states
"""


@pytest.fixture
def wpa(con):
    con.execute(scope_sql([DAY]))
    build_states(con, "wpa_states", queries="wpa_queries")
    con.execute(FAKE_WP)
    con.execute(ATTRIBUTION_SQL)
    return con


def credits(con, where: str) -> list[tuple]:
    return con.execute(f"SELECT t, team, player_slot, credit, wpa FROM wpa_credits WHERE {where} ORDER BY t, team, player_slot").fetchall()


def wp(con, t: int) -> float:
    return con.execute(f"SELECT wp FROM wpa_wp WHERE match_id = {MATCH} AND t = {t}").fetchone()[0]


def test_conservation_par_equipe(wpa):
    totals = dict(wpa.execute("SELECT team, sum(wpa) FROM wpa_credits GROUP BY team").fetchall())
    assert totals["Team0"] == pytest.approx(0.5, abs=1e-9)  # Team0 a gagné
    assert totals["Team1"] == pytest.approx(-0.5, abs=1e-9)


def test_draft_est_la_probabilite_de_depart(wpa):
    draft = credits(wpa, "credit = 'draft'")
    assert draft[0][4] == pytest.approx(wp(wpa, 0) - 0.5)
    assert draft[1][4] == pytest.approx(0.5 - wp(wpa, 0))


def test_kill_credite_le_tueur_et_debite_la_victime(wpa):
    rows = credits(wpa, "t = 100 AND credit IN ('kill', 'mort')")
    delta = wp(wpa, 100) - wp(wpa, 99)
    assert delta > 0
    assert rows == [(100, "Team0", 1, "kill", pytest.approx(delta)), (100, "Team1", 7, "mort", pytest.approx(-delta))]


def test_evenements_simultanes_se_partagent_la_variation(wpa):
    # À 200 s : une mort de Team0 et la chute d'un Guardian de Team1, à la même seconde.
    delta = wp(wpa, 200) - wp(wpa, 199)
    assert abs(delta) > 1e-3  # les deux événements ne doivent pas s'annuler dans la probabilité factice
    team0 = wpa.execute("SELECT sum(wpa) FROM wpa_credits WHERE t = 200 AND team = 'Team0' AND credit <> 'temps'").fetchone()[0]
    assert team0 == pytest.approx(delta)
    structure = credits(wpa, "t = 200 AND credit = 'structure détruite'")
    # Seul le joueur 4 a fait des dégâts aux objectifs entre les instantanés de 180 et 360 s :
    # il reçoit toute la moitié qui revient à la structure, ses coéquipiers rien.
    shares = {r[2]: r[4] for r in structure}
    assert sorted(shares) == [1, 2, 3, 4, 5, 6]
    assert shares[4] == pytest.approx(delta / 2)
    assert all(v == 0 for slot, v in shares.items() if slot != 4)
    lost = credits(wpa, "t = 200 AND credit = 'structure perdue'")
    assert lost == [(200, "Team1", None, "structure perdue", pytest.approx(-delta / 2))]


def test_rejuvenator_vole_credite_l_equipe_qui_le_recupere(wpa):
    delta = wp(wpa, 1008) - wp(wpa, 1007)
    assert delta < 0  # bon pour Team1
    rows = credits(wpa, "credit = 'Rejuvenator'")
    assert rows == [(1008, "Team0", None, "Rejuvenator", pytest.approx(delta)),
                    (1008, "Team1", None, "Rejuvenator", pytest.approx(-delta))]


def test_core_fixe_la_probabilite_a_un(wpa):
    end = wp(wpa, 1599)
    core = credits(wpa, "credit = 'structure détruite' AND t = 1600")
    # Pas d'instantané après la fin dans ce match fictif : part égale entre les 6 attaquants.
    assert len(core) == 6 and all(r[1] == "Team0" for r in core)
    assert sum(r[4] for r in core) == pytest.approx(1 - end)
    assert credits(wpa, "credit = 'structure perdue' AND t = 1600")[0][4] == pytest.approx(-(1 - end))


def test_bilan_par_joueur(wpa):
    p1 = wpa.execute("SELECT wpa_kills, wpa_deaths, wpa_individual FROM wpa_players WHERE player_slot = 1").fetchone()
    assert p1[0] > 0 and p1[1] == 0
    total_players = wpa.execute("SELECT sum(wpa_individual) FROM wpa_players").fetchone()[0]
    total_individual = wpa.execute("SELECT sum(wpa) FROM wpa_credits WHERE player_slot IS NOT NULL").fetchone()[0]
    assert total_players == pytest.approx(total_individual)
    assert not math.isnan(total_players)


def test_equipe_invalide_ignoree_sans_casser_la_conservation(con):
    """Régression : un bonus récupéré par « Spectator » (permis par le format) ne doit être crédité à
    personne, et la conservation doit tenir."""
    con.execute("INSERT INTO mid_boss VALUES (1, 1200, 'Team1', 'Spectator', 1208)")
    con.execute(scope_sql([DAY]))
    build_states(con, "wpa_states", queries="wpa_queries")
    con.execute(FAKE_WP)
    con.execute(ATTRIBUTION_SQL)
    totals = dict(con.execute("SELECT team, sum(wpa) FROM wpa_credits GROUP BY team").fetchall())
    assert set(totals) == {"Team0", "Team1"}
    assert totals["Team0"] == pytest.approx(0.5, abs=1e-9)
    assert totals["Team1"] == pytest.approx(-0.5, abs=1e-9)
    assert credits(con, "t = 1208 AND credit = 'Rejuvenator'") == []
    # La mort du boss, elle, reste créditée à l'équipe qui l'a tué.
    assert [r[1] for r in credits(con, "t = 1200 AND credit = 'Mid-Boss'")] == ["Team0", "Team1"]


def test_assistances_partagent_le_credit_du_kill(con):
    """Le joueur 3 gagne une assistance entre 0 et 180 s, intervalle où Team0 fait un seul kill (à 100 s,
    par le joueur 1) : il a donc participé à ce kill, et le gain se partage à parts égales."""
    con.execute("UPDATE snapshots SET assists = 1 WHERE player_slot = 3")
    con.execute(scope_sql([DAY]))
    build_states(con, "wpa_states", queries="wpa_queries")
    con.execute(FAKE_WP)
    con.execute(ATTRIBUTION_SQL)
    delta = wp(con, 100) - wp(con, 99)
    rows = {(r[2], r[3]): r[4] for r in credits(con, "t = 100 AND credit IN ('kill', 'assistance', 'mort')")}
    assert rows[(1, "kill")] == pytest.approx(delta / 2)
    assert rows[(3, "assistance")] == pytest.approx(delta / 2)
    assert rows[(7, "mort")] == pytest.approx(-delta)  # la victime porte toute la perte
    assert all(v == 0 for (slot, credit), v in rows.items() if credit == "assistance" and slot != 3)
    # L'assistance gagnée entre 180 et 360 s n'existe pas (cumul inchangé) : le kill de 200 s par Team1
    # et ceux de Team0 hors de l'intervalle restent entièrement au tueur.
    p3 = con.execute("SELECT wpa_assists FROM wpa_players WHERE player_slot = 3").fetchone()[0]
    assert p3 == pytest.approx(delta / 2)
    totals = dict(con.execute("SELECT team, sum(wpa) FROM wpa_credits GROUP BY team").fetchall())
    assert totals["Team0"] == pytest.approx(0.5, abs=1e-9)


def test_private_start():
    # L'avis de départ est réduit de moitié en logit ou retiré ; les certitudes (0 et 1) ne changent pas.
    import pandas as pd
    from compute_wpa import RANK_FADE, RANK_WEIGHT, private_start
    wp = pd.DataFrame({"match_id": [1, 1, 1, 2, 2], "t": [0, 60, 120, 0, 60], "wp": [0.8, 0.5, 1.0, 0.3, 0.3]})
    assert private_start(wp, kept=0)["wp"].round(6).tolist() == [0.5, 0.2, 1.0, 0.5, 0.5]
    assert private_start(wp)["wp"].round(6).tolist()[:3] == [0.666667, 0.333333, 1.0]  # cotes 4 -> 2 et 1 -> 1/2
    # L'écart de rang s'ajoute en logit, plafonné à un rang, et s'efface avec le temps.
    even = pd.DataFrame({"match_id": 1, "t": [0, 600, 3600], "wp": 0.5})
    out = private_start(even, rank_gap=3)["wp"]
    expected = [1 / (1 + math.exp(-w)) for w in (RANK_WEIGHT, RANK_WEIGHT - 10 * RANK_FADE, 0)]
    assert out.tolist() == pytest.approx(expected)
    assert private_start(even, rank_gap=-3)["wp"].tolist() == pytest.approx([1 - p for p in expected])


def test_rank_gap():
    # Un rang entier d'écart vaut 1 ; sous quatre rangs connus dans une équipe, pas d'écart.
    import match_review as mr
    mi = {"players": [{"account_id": i, "team": int(i >= 6)} for i in range(12)]}
    ranks = {i: 60 if i < 6 else 54 for i in range(12)}
    assert mr.rank_gap(mi, ranks) == 1
    assert mr.rank_gap(mi, {a: r for a, r in ranks.items() if a >= 3}) is None
