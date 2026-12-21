"""Extraits légers de démos de parties (facultatif : demande boon-deadlock, voir requirements-demos.txt).

Une démo enregistre chaque coup ; elle pèse environ 300 Mo. Pour chaque partie demandée, ce script télécharge la
démo (adresse fournie par deadlock-api), en garde quelques tableaux, puis la supprime :

- {match}_damage.parquet : chaque dégât sur un héros (instant en secondes de jeu, tireur, victime, montant) ;
- {match}_kills.parquet : chaque kill, avec ses assistants exacts ;
- {match}_positions_kills.parquet : position et santé de chaque héros à l'instant de chaque kill ;
- {match}_qe.parquet : chaque lancer de Quantum Entanglement (Dynamo) et l'état de chaque joueur protégé juste
  avant (santé, perte de santé sur 3 s, adversaires et alliés proches) et s'il meurt dans les 10 s.

Il télécharge aussi les métadonnées de la partie (match_metadata.py). Tout reste dans data/demos/ (local).

Usage :
    python -m venv .venv-demos && .venv-demos/Scripts/pip install -r requirements-demos.txt
    WPA_DATA_DIR=data/joueurs .venv-demos/Scripts/python scripts/demo_extract.py <match_id> [<match_id> ...]
"""

import argparse
import http.client
import json
import urllib.request
from pathlib import Path

import polars as pl
import zstandard
from boon import Demo

from lake import data_dir, utf8_output
from match_metadata import USER_AGENT, fetch, load_raw, metadata_dir

QE_CLASS = "citadel_ability_void_sphere"  # Quantum Entanglement
NEAR, CLOSE, HORIZON_S, DROP_S = 2300.0, 1000.0, 10, 3  # mêmes définitions que saves_study.py


def get_json(url: str):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def ability_id(class_name: str) -> int:
    items = get_json("https://api.deadlock-api.com/v1/assets/items")
    return next(i["id"] for i in items if i.get("class_name") == class_name)


def download_demo(match_id: int, out_dir: Path, attempts: int = 10) -> Path:
    """Télécharge la démo compressée, en reprenant là où la connexion a coupé (une connexion coupée finit le flux
    sans erreur : on compare les octets reçus à la taille annoncée), puis la décompresse."""
    url = get_json(f"https://api.deadlock-api.com/v1/matches/{match_id}/salts").get("demo_url")
    if not url:
        raise SystemExit(f"{match_id} : pas de démo disponible.")
    packed, target = out_dir / f"{match_id}.dem.zst", out_dir / f"{match_id}.dem"
    packed.unlink(missing_ok=True)
    size = None
    for attempt in range(1, attempts + 1):
        got = packed.stat().st_size if packed.exists() else 0
        headers = {"User-Agent": USER_AGENT, **({"Range": f"bytes={got}-"} if got else {})}
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=headers), timeout=120) as resp:
                if resp.status == 206:
                    size = int(resp.headers["Content-Range"].rsplit("/", 1)[1])
                else:  # reprise refusée : tout depuis le début
                    got, size = 0, int(resp.headers.get("Content-Length") or 0) or None
                with open(packed, "ab" if got else "wb") as out:
                    while chunk := resp.read(1 << 20):
                        out.write(chunk)
        except (OSError, http.client.HTTPException) as exc:
            print(f"Connexion coupée ({exc}), essai {attempt}/{attempts}.", flush=True)
        got = packed.stat().st_size if packed.exists() else 0
        if size and got >= size:
            break
        print(f"Reçu {got:,} octets sur {size or 0:,}, reprise (essai {attempt}/{attempts}).", flush=True)
    else:
        packed.unlink(missing_ok=True)
        raise SystemExit(f"{match_id} : démo incomplète après {attempts} essais.")
    try:
        with open(packed, "rb") as src, open(target, "wb") as out:
            # Malgré l'extension .dem.bz2, les démos récentes sont compressées en zstd.
            zstandard.ZstdDecompressor().copy_stream(src, out)
    finally:
        packed.unlink(missing_ok=True)
    return target


def quantum_entanglement(demo: Demo, team: dict, qe_id: int) -> pl.DataFrame:
    rate = demo.tick_rate
    casts = demo.ability_usages.filter(pl.col("ability_id") == qe_id).select("tick", "hero_id").rows()
    modifiers = demo.active_modifiers.filter((pl.col("ability_id") == qe_id) & (pl.col("event") == "applied"))
    ticks = demo.player_ticks.select("tick", "hero_id", "x", "y", "health", "max_health")
    kills = demo.kills.select("tick", "victim_hero_id")
    rows = []
    for tick, caster in casts:
        protected = modifiers.filter((pl.col("caster_hero_id") == caster) & (pl.col("tick") >= tick)
                                     & (pl.col("tick") <= tick + rate))["hero_id"].unique().to_list()
        now = {r["hero_id"]: r for r in ticks.filter(pl.col("tick") == tick - 1).iter_rows(named=True)}
        before = {r["hero_id"]: r for r in ticks.filter(pl.col("tick") == tick - 1 - DROP_S * rate).iter_rows(named=True)}
        for h in protected:
            if h not in now or h not in team:
                continue
            me = now[h]
            hp = 100 * me["health"] / max(me["max_health"], 1)
            hp_before = 100 * before[h]["health"] / max(before[h]["max_health"], 1) if h in before else hp

            def count(same_team: bool, radius: float) -> int:
                return sum(1 for e, r in now.items() if e != h and e in team and (team[e] == team[h]) == same_team
                           and r["health"] > 0 and ((r["x"] - me["x"]) ** 2 + (r["y"] - me["y"]) ** 2) ** 0.5 <= radius)

            rows.append({"seconds": demo.tick_to_match_seconds(tick), "caster_hero_id": caster, "hero_id": h,
                         "self": h == caster, "hp": hp, "drop3": hp_before - hp, "enemies_near": count(False, NEAR),
                         "enemies_close": count(False, CLOSE), "allies_near": count(True, NEAR),
                         "minute": demo.tick_to_match_seconds(tick) / 60,
                         "dies_10s": kills.filter((pl.col("victim_hero_id") == h) & (pl.col("tick") > tick)
                                                  & (pl.col("tick") <= tick + HORIZON_S * rate)).height > 0})
    return pl.DataFrame(rows)


def extract(match_id: int, out_dir: Path, qe_id: int) -> None:
    fetch([match_id])
    team = {p["hero_id"]: p["team"] for p in load_raw(metadata_dir() / f"{match_id}.meta.raw")["players"]}
    dem = download_demo(match_id, out_dir)
    try:
        demo = Demo(str(dem), preload=False)
        seconds = lambda col: pl.col(col).map_elements(demo.tick_to_match_seconds, return_dtype=pl.Float64)  # noqa: E731
        demo.damage.select("tick", "damage", "victim_hero_id", "attacker_hero_id").with_columns(
            seconds("tick").alias("seconds")).write_parquet(out_dir / f"{match_id}_damage.parquet")
        kills = demo.kills.with_columns(seconds("tick").alias("seconds"))
        kills.write_parquet(out_dir / f"{match_id}_kills.parquet")
        demo.player_ticks.select("tick", "hero_id", "x", "y", "z", "health").filter(
            pl.col("tick").is_in(kills["tick"].to_list())).write_parquet(out_dir / f"{match_id}_positions_kills.parquet")
        qe = quantum_entanglement(demo, team, qe_id)
        if qe.height:
            qe.write_parquet(out_dir / f"{match_id}_qe.parquet")
        print(f"{match_id} : {kills.height} kills, {qe.height} joueurs protégés par Quantum Entanglement")
    finally:
        dem.unlink(missing_ok=True)


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("match_ids", nargs="+", type=int)
    args = parser.parse_args()
    out_dir = data_dir() / "demos"
    out_dir.mkdir(parents=True, exist_ok=True)
    qe_id = ability_id(QE_CLASS)
    for m in args.match_ids:
        extract(m, out_dir, qe_id)


if __name__ == "__main__":
    main()
