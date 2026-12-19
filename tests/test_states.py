"""Règles de la table d'états (build_states), vérifiées sur le match fictif de conftest.py."""


def test_morts_et_temps_de_mort_restant(state_at):
    s = state_at([99, 100, 119, 120])
    assert s[99]["t1_deaths"] == 0 and s[99]["t1_dead"] == 0
    # La mort compte à l'instant même (événements d'instant <= t).
    assert s[100]["t1_deaths"] == 1 and s[100]["t1_dead"] == 1
    assert s[100]["t1_respawn_wait_s"] == 20
    assert s[119]["t1_dead"] == 1 and s[119]["t1_respawn_wait_s"] == 1
    # Réapparition à 100 + 20 = 120 s.
    assert s[120]["t1_dead"] == 0 and s[120]["t1_respawn_wait_s"] == 0
    assert s[120]["t1_deaths"] == 1


def test_last_stand_avance_la_reapparition(state_at):
    # Mort à 1 500 s pour 60 s (r0 = 1 560). Le Titan de Team1 tombe à 1 520 s : il restait 40 s,
    # donc 20 s de moins, réapparition à 1 540 s.
    s = state_at([1519, 1520, 1539, 1540])
    assert s[1519]["t1_respawn_wait_s"] == 41
    assert s[1520]["t1_respawn_wait_s"] == 20
    assert s[1539]["t1_dead"] == 1 and s[1539]["t1_respawn_wait_s"] == 1
    assert s[1540]["t1_dead"] == 0 and s[1540]["t1_respawn_wait_s"] == 0
    assert s[1540]["t1_lost_titan"] == 1


def test_structures_perdues_par_categorie(state_at):
    s = state_at([199, 200])
    assert s[199]["t1_lost_tier1"] == 0
    assert s[200]["t1_lost_tier1"] == 1
    # Une structure jamais détruite (destroyed_time_s NULL) ne compte pas.
    assert s[200]["t0_lost_tier1"] == 0


def test_mid_boss_et_fenetre_rejuvenator(state_at):
    s = state_at([999, 1000, 1007, 1008, 1187, 1188])
    assert s[999]["t0_midboss_kills"] == 0
    assert s[1000]["t0_midboss_kills"] == 1
    # Le bonus n'est compté qu'à sa récupération estimée, pour l'équipe qui le prend (vol ici).
    assert s[1007]["t1_midboss"] == 0 and s[1007]["t1_rejuv_active"] == 0
    assert s[1008]["t1_midboss"] == 1 and s[1008]["t1_rejuv_active"] == 1
    assert s[1008]["t0_midboss"] == 0
    # Les crédits expirent 180 s après la récupération.
    assert s[1187]["t1_rejuv_active"] == 1
    assert s[1188]["t1_rejuv_active"] == 0 and s[1188]["t1_midboss"] == 1


def test_valeur_des_objets_possedes(state_at):
    s = state_at([49, 50, 299, 300, 400])
    assert s[49]["t0_item_value"] == 0
    assert s[50]["t0_item_value"] == 800
    # Les améliorations de capacités ne sont pas des objets du magasin.
    assert s[299]["t0_item_value"] == 800
    assert s[300]["t0_item_value"] == 0  # revendu
    assert s[400]["t0_item_value"] == 6400 and s[400]["t0_items_t4"] == 1


def test_instantanes_et_evenements_depuis_le_dernier(state_at):
    s = state_at([179, 180, 250, 360])
    # Avant le premier instantané : pas d'économie, l'information date du début du match.
    assert s[179]["t0_net_worth"] is None and s[179]["info_age_s"] == 179
    assert s[180]["t0_net_worth"] == 6 * 1100 and s[180]["t1_net_worth"] == 6 * 1000
    assert s[250]["snap_t"] == 180 and s[250]["info_age_s"] == 70
    # La mort de 200 s n'est pas encore dans le net worth de 180 s…
    assert s[250]["t0_deaths_since_snap"] == 1 and s[250]["t1_lost_since_snap"] == 1
    # … elle l'est dans celui de 360 s.
    assert s[360]["t0_deaths_since_snap"] == 0 and s[360]["t0_deaths"] == 1


def test_aucune_fuite_par_troncature(con, state_at):
    """Recalculer l'état sur des données tronquées à une coupure ne change rien avant la coupure."""
    times = list(range(0, 1600, 7))
    full = state_at(times)
    for cutoff in (150, 600, 1010, 1530):
        con.execute(f"""
            CREATE OR REPLACE TABLE tr_deaths AS SELECT * FROM deaths WHERE t <= {cutoff};
            CREATE OR REPLACE TABLE tr_objectives AS
                SELECT * REPLACE (CASE WHEN destroyed_time_s <= {cutoff} THEN destroyed_time_s END AS destroyed_time_s)
                FROM objectives;
            CREATE OR REPLACE TABLE tr_mid_boss AS SELECT * FROM mid_boss WHERE t <= {cutoff};
            CREATE OR REPLACE TABLE tr_snapshots AS SELECT * FROM snapshots WHERE t <= {cutoff};
            CREATE OR REPLACE TABLE tr_items AS
                SELECT * REPLACE (CASE WHEN sold_time_s <= {cutoff} THEN sold_time_s END AS sold_time_s)
                FROM items WHERE t <= {cutoff};
        """)
        truncated = state_at([t for t in times if t <= cutoff], deaths="tr_deaths", objectives="tr_objectives",
                             mid_boss="tr_mid_boss", snapshots="tr_snapshots", items="tr_items")
        for t, row in truncated.items():
            assert row == full[t], f"fuite détectée à t = {t} (coupure {cutoff})"
