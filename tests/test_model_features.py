"""Souls par héros et objets possédés (train_model.py), WPA des objets (item_study.py), sur le match fictif."""

import pytest


@pytest.fixture
def features(con, state_at):
    from train_model import build_features, load, owned_item_ids, owned_items

    state_at([179, 180, 399, 400])  # table s
    states, context, souls = load("s", con)
    ids = owned_item_ids(con)
    X = build_features(states, context, list(range(1, 13)), souls, owned_items(con, "s", ids), ids)
    return {int(t): row for t, (_, row) in zip(states["t"], X.iterrows())}, states, ids


def test_souls_par_heros_au_dernier_instantane(features):
    X, states, _ = features
    # Avant le premier instantané (180 s), personne n'a de souls connues.
    assert all(X[179][f"souls_{h}"] == 0 for h in range(1, 13))
    # Héros 1 chez Team0 (1 000 + 100), héros 7 chez Team1 (signe moins).
    assert X[180]["souls_1"] == 1100 and X[180]["souls_7"] == -1000
    # À 400 s, le dernier instantané est celui de 360 s.
    assert X[400]["souls_1"] == 2600 and X[400]["souls_7"] == -2500
    # La somme sur les héros redonne l'écart de net worth entre équipes.
    for t, row in X.items():
        assert sum(row[f"souls_{h}"] for h in range(1, 13)) == pytest.approx(row["net_worth_diff"])


def test_objets_possedes_a_partir_de_la_seconde_d_achat(features):
    X, _, ids = features
    # Seul l'objet de palier 4 (222) compte ; celui de palier 1 est sous le seuil.
    assert ids == [222]
    assert X[399]["own_222"] == 0 and X[400]["own_222"] == 1


def test_wpa_des_objets_compare_a_situation_egale():
    import duckdb

    from item_study import item_values, prepare_purchases

    con = duckdb.connect()
    # Même situation (héros 1, palier 2, 1re tranche de 5 min, probabilité 0,5) : les acheteurs de l'objet 10
    # gagnent, ceux de l'objet 20 perdent. L'objet 30 est seul dans sa situation : rien à comparer. L'achat de
    # l'objet 40, revendu au bout de 5 s, n'est pas un choix.
    con.execute("""
        CREATE TABLE achats AS SELECT * FROM (VALUES
            (DATE '2026-12-10', 1::UBIGINT, 'Team0', 1, 10, 2, 'spirit', 100::BIGINT, NULL::BIGINT, true, 0.5),
            (DATE '2026-12-10', 2, 'Team0', 1, 10, 2, 'spirit', 120, NULL, true, 0.5),
            (DATE '2026-12-10', 3, 'Team1', 1, 20, 2, 'spirit', 110, NULL, false, 0.5),
            (DATE '2026-12-10', 4, 'Team1', 1, 20, 2, 'spirit', 130, NULL, false, 0.5),
            (DATE '2026-12-10', 5, 'Team0', 2, 30, 3, 'weapon', 900, NULL, true, 0.6),
            (DATE '2026-12-10', 6, 'Team0', 1, 40, 2, 'spirit', 100, 105, false, 0.5)
        ) a(day, match_id, team, hero_id, item_id, tier, slot, t, sold_time_s, won, wp)""")
    prepare_purchases(con, "2026-12-10", "2026-12-10")
    assert con.execute("SELECT count(*) FROM a").fetchone()[0] == 5  # l'achat revendu aussitôt est écarté
    v = item_values(con).set_index("item_id")
    assert set(v.index) == {10, 20}
    # Écart au modèle : +0,5 pour 10, -0,5 pour 20 ; chacun est comparé à l'autre.
    assert v.loc[10, "wpa"] == pytest.approx(1.0) and v.loc[20, "wpa"] == pytest.approx(-1.0)
    assert v.loc[10, "n"] == 2 and v.loc[10, "win_rate"] == 1.0 and v.loc[10, "wp_buy"] == pytest.approx(0.5)



def test_une_paire_rare_reste_pres_de_la_valeur_de_l_objet():
    import pandas as pd

    from item_study import shrink

    overall = pd.DataFrame({"item_id": [1], "wpa": [0.01]})
    # Une paire fréquente, bien mesurée, et une paire achetée une seule fois (erreur type estimée nulle).
    by_hero = pd.DataFrame({"hero_id": [1, 2, 3], "item_id": [1, 1, 1], "n": [50000, 40000, 1],
                            "wpa": [0.03, -0.01, 0.30], "se": [0.002, 0.002, 0.0]})
    out, tau2 = shrink(by_hero, overall, "hero_id")
    assert tau2 > 0
    rare = out.set_index("hero_id").loc[3]
    assert abs(rare["wpa_shrunk"] - 0.01) < 0.001  # pas +30 points
    common = out.set_index("hero_id").loc[1]
    assert abs(common["wpa_shrunk"] - 0.03) < 0.002
