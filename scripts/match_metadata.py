"""Métadonnées complètes d'une partie (fichier .meta.bz2 de Valve), absentes du data lake.

Le data lake ne garde qu'une table par joueur. Le fichier de métadonnées de chaque partie contient en plus :
- la matrice de dégâts (`damage_matrix`) : dégâts, soins et contrôles de chaque joueur sur chaque héros, par
  source, cumulés toutes les 180 s ;
- les trajectoires (`match_paths`) : position, points de vie (en %) et type de combat de chaque joueur, à la
  seconde.

deadlock-api sert ce fichier partie par partie (`/v1/matches/{id}/metadata/raw`). Malgré son extension, il est
compressé en zstd (bzip2 pour les plus anciens). Il contient un message `CMsgMatchMetaData` qui enveloppe
`CMsgMatchMetaDataContents`. Plutôt que de générer du code protobuf, on décode ici le format binaire en Python
pur, limité aux champs utiles (numéros de champs de citadel_gcmessages_common.proto, GameTracking-Deadlock).
Le dictionnaire obtenu a la même forme que le JSON de `/v1/matches/{id}/metadata`, pour les champs que lisent les
études et la page de revue (objectifs, Mid-Boss, objets, relevés de chaque joueur, bonus des statues, rang…) : la
revue d'une partie peut ainsi se construire depuis un fichier téléchargé, sans l'API JSON.

Usage :
    python scripts/match_metadata.py --ids data/partage/match_ids.txt   # télécharge dans data/metadata/
"""

import argparse
import bz2
import struct
import time
import urllib.error
import urllib.request
from pathlib import Path

import zstandard

from lake import data_dir, utf8_output

API = "https://api.deadlock-api.com/v1/matches/{}/metadata/raw"
USER_AGENT = "deadlock-wpa-research/0.1"
DELAY_S = 1.5  # pause entre deux requêtes : l'API est gratuite

# Schéma : message -> {numéro de champ: (nom, type, répété)}. Types : "uint" (varint), "float" (fixed32),
# "string", "bytes", ou le nom d'un message imbriqué. Les champs absents du schéma sont ignorés.
SCHEMA = {
    "MetaData": {1: ("version", "uint", False), 2: ("match_details", "bytes", False), 3: ("match_id", "uint", False)},
    "Contents": {2: ("match_info", "MatchInfo", False)},
    "MatchInfo": {1: ("duration_s", "uint", False), 2: ("match_outcome", "uint", False),
                  3: ("winning_team", "uint", False), 4: ("players", "Players", True), 5: ("start_time", "uint", False),
                  6: ("match_id", "uint", False), 9: ("game_mode", "uint", False), 10: ("match_mode", "uint", False),
                  11: ("objectives", "Objective", True), 12: ("match_paths", "PathsData", False),
                  13: ("damage_matrix", "DamageMatrix", False), 19: ("mid_boss", "MidBoss", True),
                  23: ("average_badge_team0", "uint", False), 24: ("average_badge_team1", "uint", False),
                  25: ("game_mode_version", "uint", False)},
    "Players": {1: ("account_id", "uint", False), 2: ("player_slot", "uint", False),
                3: ("death_details", "Deaths", True), 4: ("items", "Items", True), 5: ("stats", "PlayerStats", True),
                6: ("team", "uint", False), 8: ("kills", "uint", False), 9: ("deaths", "uint", False),
                10: ("assists", "uint", False), 11: ("net_worth", "uint", False), 12: ("hero_id", "uint", False),
                13: ("last_hits", "uint", False), 14: ("denies", "uint", False), 15: ("ability_points", "uint", False),
                17: ("assigned_lane", "uint", False), 18: ("level", "uint", False),
                23: ("abandon_match_time_s", "uint", False), 30: ("power_up_buffs", "PowerUpBuff", True),
                32: ("player_rank_data", "RankData", False)},
    "Deaths": {1: ("game_time_s", "uint", False), 2: ("time_to_kill_s", "float", False),
               9: ("killer_player_slot", "uint", False), 10: ("death_pos", "Position", False),
               11: ("killer_pos", "Position", False), 12: ("death_duration_s", "uint", False)},
    "Position": {1: ("x", "float", False), 2: ("y", "float", False), 3: ("z", "float", False)},
    "Items": {1: ("game_time_s", "uint", False), 2: ("item_id", "uint", False), 3: ("upgrade_id", "uint", False),
              4: ("sold_time_s", "uint", False), 5: ("flags", "uint", False), 6: ("imbued_ability_id", "uint", False),
              7: ("upgrade_info", "uint", False)},
    "GoldSource": {1: ("source", "uint", False), 2: ("kills", "uint", False), 3: ("damage", "uint", False),
                   4: ("gold", "uint", False), 5: ("gold_orbs", "uint", False)},
    "PowerUpBuff": {1: ("type", "string", False), 2: ("value", "uint", False), 3: ("is_permanent", "bool", False),
                    4: ("pickup_times_s", "uint", True), 5: ("pickup_stat_values", "float", True)},
    "RankData": {1: ("initial_display_rank", "uint", False)},
    "PlayerStats": {**{n: (name, "uint", False) for n, name in enumerate([
        "time_stamp_s", "net_worth", "gold_player", "gold_player_orbs", "gold_lane_creep_orbs", "gold_neutral_creep_orbs",
        "gold_boss", "gold_boss_orb", "gold_treasure", "gold_denied", "gold_death_loss", "gold_lane_creep",
        "gold_neutral_creep", "kills", "deaths", "assists", "creep_kills", "neutral_kills", "possible_creeps",
        "creep_damage", "player_damage", "neutral_damage", "boss_damage", "denies", "player_healing", "ability_points",
        "self_healing", "player_damage_taken", "max_health", "weapon_power", "tech_power", "shots_hit", "shots_missed",
        "damage_absorbed", "absorption_provided", "hero_bullets_hit", "hero_bullets_hit_crit", "heal_prevented",
        "heal_lost"], start=1)},
        40: ("gold_sources", "GoldSource", True),
        **{n: (name, "uint", False) for n, name in enumerate([
            "damage_mitigated", "level", "player_barriering", "teammate_healing", "teammate_barriering", "self_damage",
            "bullet_kills", "melee_kills", "ability_kills", "headshot_kills"], start=42)}},
    "Objective": {1: ("legacy_objective_id", "uint", False), 2: ("destroyed_time_s", "uint", False),
                  4: ("creep_damage", "uint", False), 5: ("creep_damage_mitigated", "uint", False),
                  6: ("player_damage", "uint", False), 7: ("player_damage_mitigated", "uint", False),
                  8: ("first_damage_time_s", "uint", False), 9: ("team_objective_id", "uint", False),
                  10: ("team", "uint", False), 11: ("player_spirit_damage", "uint", False)},
    "MidBoss": {1: ("team_killed", "uint", False), 2: ("team_claimed", "uint", False),
                3: ("destroyed_time_s", "uint", False)},
    "PathsData": {1: ("version", "uint", False), 2: ("interval_s", "float", False),
                  3: ("x_resolution", "uint", False), 4: ("y_resolution", "uint", False), 5: ("paths", "Path", True)},
    "Path": {1: ("player_slot", "uint", False), 2: ("x_min", "float", False), 3: ("y_min", "float", False),
             4: ("x_max", "float", False), 5: ("y_max", "float", False), 6: ("x_pos", "uint", True),
             7: ("y_pos", "uint", True), 9: ("health", "uint", True), 10: ("combat_type", "uint", True),
             11: ("move_type", "uint", True)},
    "DamageMatrix": {1: ("damage_dealers", "DamageDealer", True), 2: ("sample_time_s", "uint", True),
                     3: ("source_details", "SourceDetails", False)},
    "DamageDealer": {1: ("dealer_player_slot", "uint", False), 2: ("damage_sources", "DamageSource", True)},
    "DamageSource": {2: ("damage_to_players", "DamageToPlayer", True), 4: ("source_details_index", "uint", False)},
    "DamageToPlayer": {1: ("target_player_slot", "uint", False), 2: ("damage", "uint", True)},
    "SourceDetails": {1: ("stat_type", "uint", True), 2: ("source_name", "string", True)},
}
SCALARS = {"uint": 0, "float": 0.0, "bool": False, "string": "", "bytes": b""}


def _varint(buf: bytes, i: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        b = buf[i]
        i += 1
        result |= (b & 0x7F) << shift
        if b < 0x80:
            return result, i
        shift += 7


def decode(buf: bytes, message: str) -> dict:
    """Décode un message protobuf selon SCHEMA. Un champ absent prend sa valeur par défaut (0, liste vide…)."""
    fields = SCHEMA[message]
    out = {}
    for name, kind, repeated in fields.values():
        out[name] = [] if repeated else (SCALARS[kind] if kind in SCALARS else None)
    i, n = 0, len(buf)
    while i < n:
        key, i = _varint(buf, i)
        number, wire = key >> 3, key & 7
        if wire == 0:
            value, i = _varint(buf, i)
        elif wire == 1:
            value, i = buf[i:i + 8], i + 8
        elif wire == 2:
            length, i = _varint(buf, i)
            value, i = buf[i:i + length], i + length
        elif wire == 5:
            value, i = buf[i:i + 4], i + 4
        else:
            raise ValueError(f"type de champ protobuf non géré : {wire}")
        if number not in fields:
            continue
        name, kind, repeated = fields[number]
        if kind in ("uint", "bool") and wire == 2:  # répété « packed » : une suite de varints
            values, j = [], 0
            while j < len(value):
                v, j = _varint(value, j)
                values.append(v)
            out[name].extend(values)
            continue
        if kind == "float" and wire == 2:  # répété « packed » : une suite de float32
            out[name].extend(struct.unpack(f"<{len(value) // 4}f", value))
            continue
        if kind == "bool":
            value = bool(value)
        elif kind == "float":
            value = struct.unpack("<f", value)[0]
        elif kind == "string":
            value = value.decode("utf-8")
        elif kind not in SCALARS:
            value = decode(value, kind)
        if repeated:
            out[name].append(value)
        else:
            out[name] = value
    return out


def decompress(raw: bytes) -> bytes:
    if raw[:4] == b"\x28\xb5\x2f\xfd":  # signature zstd
        return zstandard.ZstdDecompressor().decompress(raw, max_output_size=1 << 30)
    return bz2.decompress(raw)


def load_raw(path: Path) -> dict:
    """Le contenu `match_info` d'un fichier .meta.bz2, sous la forme du JSON de deadlock-api."""
    wrapper = decode(decompress(Path(path).read_bytes()), "MetaData")
    return decode(wrapper["match_details"], "Contents")["match_info"]


def metadata_dir() -> Path:
    return data_dir() / "metadata"


def fetch(match_ids: list[int], out_dir: Path | None = None, delay_s: float = DELAY_S) -> list[int]:
    """Télécharge les fichiers manquants (reprise possible). Renvoie les parties en échec."""
    out_dir = out_dir or metadata_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    failed = []
    todo = [m for m in match_ids if not (out_dir / f"{m}.meta.raw").exists()]
    for k, m in enumerate(todo, 1):
        req = urllib.request.Request(API.format(m), headers={"User-Agent": USER_AGENT})
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                data = resp.read()
            tmp = out_dir / f"{m}.meta.tmp"
            tmp.write_bytes(data)
            tmp.replace(out_dir / f"{m}.meta.raw")  # pas de fichier à moitié écrit si on interrompt
        except (urllib.error.URLError, TimeoutError) as exc:
            failed.append(m)
            print(f"{m} : échec ({exc})")
        if k % 100 == 0:
            print(f"{k}/{len(todo)} téléchargées", flush=True)
        time.sleep(delay_s)
    return failed


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--ids", required=True, help="fichier texte : un match_id par ligne")
    args = parser.parse_args()
    ids = [int(x) for x in Path(args.ids).read_text().split()]
    failed = fetch(ids)
    print(f"{len(ids) - len(failed)} parties disponibles dans {metadata_dir()}, {len(failed)} échecs")


if __name__ == "__main__":
    main()
