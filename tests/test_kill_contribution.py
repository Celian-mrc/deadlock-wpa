"""Tests de la lecture des métadonnées et de la reconstruction des contributions, sur des parties fictives."""

import struct

import pytest
import zstandard

from kill_contribution import anchors, contribution_shares, indexer, matrix_windows, reconstruct_match
from match_metadata import load_raw


# --- Encodeur protobuf minimal, pour fabriquer des fichiers de test ----------------------------------

def varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def field(number: int, value) -> bytes:
    if isinstance(value, float):
        return varint(number << 3 | 5) + struct.pack("<f", value)
    if isinstance(value, int):
        return varint(number << 3 | 0) + varint(value)
    if isinstance(value, str):
        value = value.encode()
    return varint(number << 3 | 2) + varint(len(value)) + value


def packed(number: int, values: list[int]) -> bytes:
    return field(number, b"".join(varint(v) for v in values))


def test_decodage_des_metadonnees(tmp_path):
    death = field(1, 50) + field(2, 3.5) + field(9, 2) + field(12, 10) + field(10, field(1, 1.5) + field(2, -2.0))
    player = field(1, 123) + field(2, 1) + field(3, death) + field(5, field(1, 0) + field(29, 1000)) + field(12, 11)
    path = field(1, 1) + field(2, -10.0) + field(4, 10.0) + packed(6, [0, 16383]) + field(9, 100) + field(9, 0)
    matrix = packed(2, [180, 360]) + field(3, packed(1, [0, 6]) + field(2, "Bullet") + field(2, "x_Stun"))
    info = field(1, 100) + field(4, player) + field(6, 987654321012) + field(12, field(3, 16383) + field(5, path)) \
        + field(13, matrix) + field(99, "champ inconnu, ignoré")
    raw = field(1, 7) + field(2, field(2, info)) + field(3, 987654321012)
    f = tmp_path / "partie.meta.raw"
    f.write_bytes(zstandard.ZstdCompressor().compress(raw))

    mi = load_raw(f)
    assert mi["duration_s"] == 100 and mi["match_id"] == 987654321012
    p = mi["players"][0]
    assert (p["account_id"], p["player_slot"], p["hero_id"], p["team"], p["kills"]) == (123, 1, 11, 0, 0)
    d = p["death_details"][0]
    assert (d["game_time_s"], d["killer_player_slot"], d["death_duration_s"]) == (50, 2, 10)
    assert d["time_to_kill_s"] == pytest.approx(3.5) and d["death_pos"]["y"] == pytest.approx(-2.0)
    assert p["stats"][0]["max_health"] == 1000
    q = mi["match_paths"]["paths"][0]
    assert q["x_pos"] == [0, 16383] and q["health"] == [100, 0]  # « packed » et répété classique
    assert q["x_min"] == pytest.approx(-10.0) and q["y_min"] == 0.0
    assert mi["damage_matrix"]["sample_time_s"] == [180, 360]
    assert mi["damage_matrix"]["source_details"] == {"stat_type": [0, 6], "source_name": ["Bullet", "x_Stun"]}


def test_decodage_des_champs_de_la_revue(tmp_path):
    # Objets, relevés avec sources de souls, bonus des statues (flottants « packed », booléen, texte), rang, voie,
    # objectifs et Mid-Boss : ce que lit la page de revue, décodé comme le JSON de deadlock-api.
    stats = field(1, 180) + field(2, 4200) + field(40, field(1, 6) + field(4, 75)) + field(45, 300)
    buff = field(1, "spirit") + field(2, 4) + field(3, 1) + packed(4, [120, 480]) \
        + field(5, struct.pack("<2f", 1.5, 2.5))
    player = field(2, 3) + field(4, field(1, 50) + field(2, 777) + field(4, 300)) + field(5, stats) + field(11, 9000) \
        + field(17, 4) + field(23, 0) + field(30, buff) + field(32, field(1, 53))
    info = field(4, player) + field(10, 1) + field(11, field(2, 600) + field(9, 1) + field(10, 1)) \
        + field(19, field(1, 0) + field(2, 1) + field(3, 1200))
    f = tmp_path / "partie.meta.raw"
    f.write_bytes(zstandard.ZstdCompressor().compress(field(2, field(2, info))))
    mi = load_raw(f)
    p = mi["players"][0]
    assert p["items"][0] == {"game_time_s": 50, "item_id": 777, "upgrade_id": 0, "sold_time_s": 300, "flags": 0,
                             "imbued_ability_id": 0, "upgrade_info": 0}
    assert p["stats"][0]["net_worth"] == 4200 and p["stats"][0]["teammate_healing"] == 300
    assert p["stats"][0]["gold_sources"] == [{"source": 6, "kills": 0, "damage": 0, "gold": 75, "gold_orbs": 0}]
    assert (p["net_worth"], p["assigned_lane"], p["player_rank_data"]) == (9000, 4, {"initial_display_rank": 53})
    b = p["power_up_buffs"][0]
    assert (b["type"], b["value"], b["is_permanent"], b["pickup_times_s"]) == ("spirit", 4, True, [120, 480])
    assert b["pickup_stat_values"] == pytest.approx([1.5, 2.5])
    assert mi["match_mode"] == 1 and mi["objectives"][0]["destroyed_time_s"] == 600
    assert mi["objectives"][0]["team_objective_id"] == 1 and mi["objectives"][0]["team"] == 1
    assert mi["mid_boss"] == [{"team_killed": 0, "team_claimed": 1, "destroyed_time_s": 1200}]


# --- Partie fictive ----------------------------------------------------------------------------------

def make_match() -> dict:
    """Victime 1 (équipe 0) tuée deux fois dans la même tranche :
    - à 100 s par 3, seul à portée pendant qu'elle perd ses points de vie ; 5 soigne 3 pendant ce combat ;
    - à 150 s par 4, seul à portée cette fois.
    Les trajectoires ont une seconde d'avance (indice = instant + 1)."""
    duration = 200

    def path(slot, x_of_t, health_of_t):
        xs = [x_of_t(i - 1) for i in range(duration + 1)]
        return {"player_slot": slot, "x_min": -20000.0, "x_max": 20000.0, "y_min": 0.0, "y_max": 0.0,
                "x_pos": [round((x + 20000) / 40000 * 16383) for x in xs], "y_pos": [0] * (duration + 1),
                "health": [health_of_t(i - 1) for i in range(duration + 1)], "combat_type": [0] * (duration + 1)}

    def victim_health(t):
        if 96 <= t <= 99:
            return 100 - 20 * (t - 95)
        if 100 <= t < 110 or 150 <= t < 160:
            return 0
        if 146 <= t <= 149:
            return 100 - 20 * (t - 145)
        return 100

    def shooter_health(t):
        if 90 <= t <= 95:
            return 60
        if 96 <= t <= 99:
            return 60 + 10 * (t - 95)
        return 100

    far = 30000.0 / 3  # hors de portée
    paths = [
        path(1, lambda t: 0.0, victim_health),
        path(2, lambda t: -far, lambda t: 100),
        path(3, lambda t: 100.0 if t <= 120 else far, shooter_health),
        path(4, lambda t: 150.0 if t >= 140 else far, lambda t: 100),
        path(5, lambda t: 200.0, lambda t: 100),
    ]
    deaths = [{"game_time_s": 100, "time_to_kill_s": 4.0, "killer_player_slot": 3, "death_duration_s": 10},
              {"game_time_s": 150, "time_to_kill_s": 4.0, "killer_player_slot": 4, "death_duration_s": 10}]
    players = [{"player_slot": s, "team": 0 if s <= 2 else 1, "hero_id": s, "stats": [{"time_stamp_s": 0, "max_health": 1000}],
                "death_details": deaths if s == 1 else []} for s in range(1, 6)]

    def dealer(slot, entries):
        return {"dealer_player_slot": slot, "damage_sources": [
            {"source_details_index": i, "damage_to_players": [{"target_player_slot": t, "damage": v}]} for i, t, v in entries]}

    matrix = {
        "sample_time_s": [180, 360],
        "source_details": {"stat_type": [0, 0, 1, 6, 6], "source_name": ["citadel_weapon", "Bullet", "upgrade_heal",
                                                                         "Citadel_Graph_CrowdControl_Stun",
                                                                         "Citadel_Graph_CrowdControl_Slow"]},
        "damage_dealers": [
            dealer(3, [(0, 1, [600, 600]), (1, 1, [600, 600]), (3, 1, [1000, 1000])]),  # Bullet : catégorie ignorée
            dealer(4, [(0, 1, [400, 400]), (4, 1, [5000, 5000])]),
            dealer(5, [(2, 3, [300, 300]), (2, 5, [900, 900])]),  # soins à 3, et à soi-même (ignorés)
        ],
    }
    return {"duration_s": duration, "players": players, "damage_matrix": matrix,
            "match_paths": {"x_resolution": 16383, "paths": paths}}


def test_matrice_par_tranche():
    mi = make_match()
    samples, dmg = matrix_windows(mi, "damage")
    assert samples == [180, 360]
    assert dmg[(3, 1)] == [600, 600] and dmg[(4, 1)] == [400, 400]  # la catégorie « Bullet » n'est pas recomptée
    _, heal = matrix_windows(mi, "heal")
    assert heal[(5, 3)] == [300, 300] and (5, 5) not in heal
    _, cc = matrix_windows(mi, "cc")
    assert cc[(3, 1)] == pytest.approx([1.0, 1.0]) and cc[(4, 1)] == pytest.approx([1.0, 1.0])  # 5 s de ralenti × 0,2
    mi["damage_matrix"]["damage_dealers"][0]["damage_sources"][0]["damage_to_players"][0]["damage"] = [250]
    _, dmg = matrix_windows(mi, "damage")
    assert dmg[(3, 1)] == [0, 250]  # zéros initiaux omis : la liste s'aligne sur le dernier échantillon


def test_recalage_d_une_trajectoire_decalee():
    player = {"death_details": [{"game_time_s": 50, "death_duration_s": 10}]}
    health = [100] * 53 + [0] * 10 + [100] * 40  # deux points en trop avant la mort : 0 PV à l'indice 53
    marks = anchors(player, health, duration=100)
    assert marks == [(0, 1), (50, 53), (60, 63), (99, 102)]
    idx = indexer(marks, len(health))
    assert idx(50) == (53, 0) and idx(55) == (58, 0)  # repère exact, puis décalage constant pendant la mort
    assert idx(25)[1] == 2  # avant la mort : interpolé, incertain de 2 s


def test_reconstruction_de_deux_morts_dans_la_meme_tranche():
    kills = reconstruct_match(make_match())
    assert set(kills) == {(1, 100), (1, 150)}
    first, second = kills[(1, 100)], kills[(1, 150)]
    assert first["killer"] == 3 and first["deaths_in_window"] == 2 and first["fight_len"] == 5
    # Chaque tireur n'est à portée que pendant « son » combat : ses dégâts de la tranche lui reviennent en entier.
    assert first["damage"] == pytest.approx({3: 600, 4: 0, 5: 0})
    assert second["damage"] == pytest.approx({3: 0, 4: 400, 5: 0})
    assert first["cc"][3] == pytest.approx(1.0) and second["cc"][4] == pytest.approx(1.0)
    # 5 soigne 3 pendant le premier combat, à portée de lui et de la victime.
    assert first["heal"] == pytest.approx({3: 0, 4: 0, 5: 300})
    assert second["heal"][5] == 0


def test_conversion_des_controles_en_degats():
    kill = {"damage": {3: 600.0, 4: 0.0}, "heal": {3: 0.0, 4: 300.0}, "cc": {3: 0.0, 4: 2.0}, "fight_len": 5}
    # dps de l'équipe sur la victime : 600 / 5 = 120 ; 2 s de contrôle valent donc 240 de dégâts.
    assert contribution_shares(kill) == pytest.approx({3: 600 / 1140, 4: 540 / 1140})
    assert contribution_shares(kill, heal=False, cc=False) == pytest.approx({3: 1.0, 4: 0.0})
    assert contribution_shares({**kill, "damage": {3: 0.0, 4: 0.0}, "heal": {3: 0.0, 4: 0.0}}) is None
