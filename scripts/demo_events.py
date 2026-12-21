"""Événements d'une partie tirés de sa démo, pour la page de revue (facultatif : demande boon-deadlock).

La démo enregistre chaque coup, chaque capacité lancée et chaque effet appliqué. On en garde ce que les
métadonnées ne donnent pas, ou seulement à 3 minutes près :

- chaque utilisation d'une capacité (l'ulti à chaque fois ; les autres quand elles touchent au moins
  MIN_MULTI_HIT héros adverses ou MIN_ALLIES alliés) : début, héros adverses touchés (dégâts ou effet), alliés
  affectés, dégâts ;
- chaque kill : tueur, victime, assistants exacts, capacité ou arme du coup fatal ;
- les dégâts entre héros adverses, seconde par seconde (infligés et subis par chaque héros) ;
- les Rifts (apparition, capture, équipe, voie), l'Urne (porteur, livraison), le Mid-Boss (mort, chaque cristal
  cassé et par quelle équipe) et les parades réussies.

Sortie : data/reviews/demos/<match_id>.json.gz, quelques dizaines de Ko. La démo (environ 300 Mo téléchargés,
450 Mo décompressée) est supprimée après extraction, sauf avec --garder. Les joueurs sont désignés par leur
héros ; ni nom ni identifiant Steam n'est écrit.

    .venv-demos/Scripts/python scripts/demo_events.py 157000000
"""

import argparse
import gzip
import json
import sys
from pathlib import Path

import polars as pl
from boon import Demo

from demo_extract import download_demo, get_json
from lake import data_dir, utf8_output

VERSION = 2
MIN_MULTI_HIT = 3        # une capacité autre que l'ulti compte si elle touche au moins 3 héros adverses
MIN_ALLIES = 3           # ... ou si elle agit sur au moins 3 alliés (soin, bouclier, téléportation…)
CAST_WINDOW_S = 8.0      # effets rattachés au lancer le plus proche, à 8 s au plus
URN_DELIVERY_RADIUS = 600.0
DEMO_TEAMS = {2: 0, 3: 1}  # équipes de la démo -> équipes des métadonnées


def demos_dir() -> Path:
    return data_dir() / "reviews" / "demos"


def events_path(match_id: int) -> Path:
    return demos_dir() / f"{match_id}.json.gz"


def assets_items() -> dict[int, dict]:
    return {i["id"]: i for i in get_json("https://api.deadlock-api.com/v1/assets/items")}


def assets_heroes() -> dict[int, dict]:
    return {h["id"]: h for h in get_json("https://api.deadlock-api.com/v1/assets/heroes")}


class Clock:
    """Instant de jeu (secondes, pauses exclues, comme les métadonnées) d'un tick de la démo."""

    def __init__(self, demo: Demo):
        self.demo, self.cache = demo, {}

    def __call__(self, tick: int) -> float | None:
        tick = int(tick)
        if tick not in self.cache:
            s = self.demo.tick_to_match_seconds(tick)
            self.cache[tick] = None if s is None else round(float(s), 2)
        return self.cache[tick]


def ability_uses(demo: Demo, clock: Clock, team: dict[int, int], signatures: dict[int, list[int]]) -> list[dict]:
    """Chaque lancer d'une capacité de signature, avec les héros touchés.

    Un effet (dégât sur un héros, ou effet appliqué à un héros) est rattaché au lancer le plus proche de la même
    capacité, par le même héros, à CAST_WINDOW_S au plus. Le lancer d'une capacité canalisée est daté de sa fin
    dans la démo : l'instant retenu est le premier effet, ou le lancer s'il n'y en a pas.
    """
    wanted = {(h, a) for h, abilities in signatures.items() for a in abilities}
    ults = {(h, abilities[-1]) for h, abilities in signatures.items() if len(abilities) == 4}
    uses = demo.ability_usages.filter(pl.col("usage_kind") == "cast").select("tick", "hero_id", "ability_id").rows()
    casts: dict[tuple[int, int], list[int]] = {}
    for tick, hero, ability in uses:
        if (hero, ability) in wanted:
            casts.setdefault((hero, ability), []).append(tick)
    damage = demo.damage.filter(pl.col("victim_hero_id") > 0).select(
        "tick", pl.col("attacker_hero_id").alias("hero"), "ability_id", pl.col("victim_hero_id").alias("target"),
        pl.col("damage").cast(pl.Int64))
    applied = demo.active_modifiers.filter(pl.col("event") == "applied").select(
        "tick", pl.col("caster_hero_id").alias("hero"), "ability_id", pl.col("hero_id").alias("target"),
        pl.lit(0, pl.Int64).alias("damage"))
    effects = pl.concat([damage, applied]).filter(pl.col("target").is_in(list(team)))
    rate = demo.tick_rate
    out = []
    for (hero, ability), ticks in casts.items():
        eff = effects.filter((pl.col("hero") == hero) & (pl.col("ability_id") == ability)).sort("tick")
        per_cast = {c: [] for c in ticks}
        for tick, _, _, target, dmg in eff.rows():
            nearest = min(ticks, key=lambda c: abs(c - tick))
            if abs(nearest - tick) <= CAST_WINDOW_S * rate:
                per_cast[nearest].append((tick, target, dmg))
        for c, hits in per_cast.items():
            enemies = {t for _, t, _ in hits if team.get(t) is not None and team[t] != team[hero]}
            allies = {t for _, t, _ in hits if t != hero and team.get(t) == team[hero]}
            is_ult = (hero, ability) in ults
            if not is_ult and len(enemies) < MIN_MULTI_HIT and len(allies) < MIN_ALLIES:
                continue
            start = clock(min([c] + [t for t, _, _ in hits]))
            if start is None:
                continue
            dmg_by = {}
            for _, t, d in hits:
                if t in enemies:
                    dmg_by[t] = dmg_by.get(t, 0) + d
            out.append({"t": start, "end": clock(max([c] + [t for t, _, _ in hits])), "hero": hero, "ability": ability,
                        "ult": is_ult, "enemies": sorted(enemies), "allies": sorted(allies),
                        "damage": {str(k): v for k, v in sorted(dmg_by.items())}})
    return sorted(out, key=lambda u: u["t"])


def kills(demo: Demo, clock: Clock) -> list[dict]:
    """Chaque kill, avec la capacité ou l'arme du dernier coup du tueur sur la victime."""
    damage = demo.damage.filter(pl.col("victim_hero_id") > 0).select(
        "tick", "victim_hero_id", "attacker_hero_id", "ability_id")
    out = []
    for tick, victim, killer, assisters in demo.kills.select(
            "tick", "victim_hero_id", "attacker_hero_id", "assister_hero_ids").rows():
        t = clock(tick)
        if t is None:
            continue
        last = damage.filter((pl.col("victim_hero_id") == victim) & (pl.col("attacker_hero_id") == killer)
                             & (pl.col("tick") <= tick) & (pl.col("tick") >= tick - 3 * demo.tick_rate)).tail(1)
        out.append({"t": t, "victim": victim, "killer": killer, "assisters": sorted(assisters or []),
                    "ability": int(last["ability_id"][0]) if last.height and last["ability_id"][0] else None})
    return out


def damage_per_second(demo: Demo, clock: Clock, team: dict[int, int]) -> dict[str, dict[str, list]]:
    """Dégâts entre héros adverses, par seconde de jeu : infligés par chaque héros (« dealt ») et subis par chaque
    héros (« taken »). Listes creuses [seconde, dégâts]. Les combats se découpent ensuite à partir des kills."""
    rows = demo.damage.filter((pl.col("victim_hero_id") > 0) & (pl.col("attacker_hero_id") > 0)).select(
        "tick", "attacker_hero_id", "victim_hero_id", pl.col("damage").cast(pl.Int64)).rows()
    dealt, taken = {}, {}
    for tick, a, v, dmg in rows:
        if dmg <= 0 or team.get(a) is None or team.get(v) is None or team[a] == team[v]:
            continue
        t = clock(tick)
        if t is None:
            continue
        s = int(t)
        dealt.setdefault(a, {}).setdefault(s, 0)
        dealt[a][s] += dmg
        taken.setdefault(v, {}).setdefault(s, 0)
        taken[v][s] += dmg
    pack = lambda d: {str(h): [[s, v] for s, v in sorted(per.items())] for h, per in sorted(d.items())}  # noqa: E731
    return {"dealt": pack(dealt), "taken": pack(taken)}


def rifts(demo: Demo, clock: Clock) -> list[dict]:
    out = []
    for r in demo.rift.iter_rows(named=True):
        out.append({"active": clock(r["active_tick"]),
                    "capture": clock(r["capture_tick"]) if r["capture_tick"] is not None else None,
                    "expire": clock(r["expire_tick"]) if r["expire_tick"] is not None else None,
                    "team": DEMO_TEAMS.get(r["winning_team"]) if r["winning_team"] is not None else None,
                    "x": round(r["x"]), "y": round(r["y"])})
    return out


def urn_carries(rows: list[tuple], clock, team: dict[int, int]) -> list[dict]:
    """Chaque prise de l'Urne : porteur, instant où il la lâche, et si c'était sur le point de livraison actif.

    rows : (tick, événement, héros, équipe, x, y) de boon, dans l'ordre. La livraison se lit à la position : selon
    les parties, boon la note « dropped » ou « returned », sur le point de livraison. Lâchée ailleurs (porteur
    tué), l'Urne n'est pas livrée."""
    out, current, pad = [], None, None
    for tick, event, hero, _, x, y in rows:
        if event == "delivery_active":
            pad = (x, y)
        elif event == "picked_up":
            current = {"t": clock(tick), "hero": hero, "team": team.get(hero), "end": None, "delivered": False}
        elif event in ("dropped", "returned") and current is not None:
            current["end"] = clock(tick)
            current["delivered"] = bool(pad is not None and
                                        ((x - pad[0]) ** 2 + (y - pad[1]) ** 2) ** 0.5 <= URN_DELIVERY_RADIUS)
            out.append(current)
            current = None
    return [u for u in out if u["t"] is not None]


def urn(demo: Demo, clock: Clock, team: dict[int, int]) -> list[dict]:
    return urn_carries(demo.urn.select("tick", "event", "hero_id", "team_num", "x", "y").rows(), clock, team)


def mid_boss(demo: Demo, clock: Clock) -> list[dict]:
    """Chaque mort du Mid-Boss et ses cristaux. Boon ne nomme pas l'événement du cristal cassé (« unknown ») :
    ce sont les 3 événements d'équipe qui suivent la mort, quelques secondes après (temps de chute des cristaux)."""
    out = []
    for tick, team_num, event in demo.mid_boss.select("tick", "team_num", "event").rows():
        if event == "killed":
            out.append({"t": clock(tick), "crystals": []})
        elif event == "unknown" and out and len(out[-1]["crystals"]) < 3:
            out[-1]["crystals"].append([clock(tick), DEMO_TEAMS.get(team_num)])
    return [b for b in out if b["t"] is not None]


def parries(demo: Demo, clock: Clock) -> list[list]:
    return [[clock(t), d, a] for t, d, a in demo.parries.select("tick", "defender_hero_id", "attacker_hero_id").rows()
            if clock(t) is not None and d and a]


def extract(match_id: int, keep: bool = False) -> Path:
    out_dir = demos_dir()
    out_dir.mkdir(parents=True, exist_ok=True)
    dem = out_dir / f"{match_id}.dem"
    if not dem.exists():
        print(f"Téléchargement de la démo de la partie {match_id} (environ 300 Mo)…", flush=True)
        dem = download_demo(match_id, out_dir)
    try:
        demo = Demo(str(dem), preload=False)
        if demo.match_id not in (None, match_id):
            raise SystemExit(f"La démo est celle de la partie {demo.match_id}, pas de la {match_id}.")
        clock = Clock(demo)
        team = {h: DEMO_TEAMS[t] for h, t in demo.players.select("hero_id", "team_num").rows() if t in DEMO_TEAMS}
        items, heroes = assets_items(), assets_heroes()
        by_class = {i.get("class_name"): i["id"] for i in items.values() if i.get("class_name")}
        signatures = {}
        for h in team:
            names = (heroes.get(h) or {}).get("items") or {}
            signatures[h] = [by_class[names[k]] for k in ("signature1", "signature2", "signature3", "signature4")
                             if names.get(k) in by_class]
        events = {
            "version": VERSION, "match_id": match_id, "build": demo.build, "teams": {str(h): t for h, t in team.items()},
            "abilities": ability_uses(demo, clock, team, signatures), "kills": kills(demo, clock),
            "damage": damage_per_second(demo, clock, team), "rifts": rifts(demo, clock), "urn": urn(demo, clock, team),
            "mid_boss": mid_boss(demo, clock), "parries": parries(demo, clock),
        }
    finally:
        if not keep:
            dem.unlink(missing_ok=True)
    path = events_path(match_id)
    tmp = path.with_suffix(".tmp")
    tmp.write_bytes(gzip.compress(json.dumps(events, separators=(",", ":")).encode("utf-8")))
    tmp.replace(path)
    print(f"Démo {match_id} : {len(events['kills'])} kills, {sum(u['ult'] for u in events['abilities'])} ultis, "
          f"{len(events['rifts'])} Rifts, {len(events['urn'])} prises de l'Urne -> {path}")
    return path


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser(description="Événements de la démo d'une partie, pour la page de revue.")
    parser.add_argument("match_id", type=int)
    parser.add_argument("--garder", action="store_true", help="garder la démo décompressée (environ 450 Mo)")
    args = parser.parse_args()
    try:
        extract(args.match_id, args.garder)
    except SystemExit:
        raise
    except Exception as exc:  # la revue continue sans démo : le message dit pourquoi
        print(f"Démo inutilisable : {exc}", file=sys.stderr)
        sys.exit(2)


if __name__ == "__main__":
    main()
