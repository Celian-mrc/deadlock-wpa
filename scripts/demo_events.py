"""Événements d'une partie tirés de sa démo, pour la page de revue (facultatif : demande boon-deadlock).

La démo enregistre chaque coup, chaque capacité lancée et chaque effet appliqué. On en garde ce que les
métadonnées ne donnent pas, ou seulement à 3 minutes près :

- chaque lancer d'une capacité de signature : début, héros adverses touchés (dégâts ou effet), alliés affectés,
  dégâts ;
- chaque kill : tueur, victime, assistants exacts, capacité ou arme du coup fatal ;
- les dégâts entre héros adverses, seconde par seconde, par tireur, cible et capacité (avec le nombre de coups) ;
- les tirs : part du chargeur vidée par seconde (la démo n'a pas de compteur de tirs ; le niveau du chargeur est
  enregistré à chaque tick) ;
- l'ulti de chaque héros : quand il est appris, et chaque période où il est en recharge ;
- toutes les 5 secondes, le net worth de chaque héros (le champ des souls non dépensées reste à 0 dans les démos) ;
- toutes les 5 secondes, la ligne de front de chaque voie : le trooper le plus avancé de chaque équipe ;
- les Rifts (apparition, capture, équipe, voie), l'Urne (porteur, livraison), le Mid-Boss (mort, chaque cristal
  cassé et par quelle équipe) et les parades réussies.

Sortie : data/reviews/demos/<match_id>.json.gz, quelques dizaines de Ko. La démo (environ 300 Mo téléchargés,
450 Mo décompressée) est supprimée après extraction, sauf avec --garder. Les joueurs sont désignés par leur
héros ; ni nom ni identifiant Steam n'est écrit.

    .venv-demos/Scripts/python scripts/demo_events.py 157000000
"""

from __future__ import annotations  # annotations polars non évaluées : les tests importent ce module sans polars

import argparse
import gzip
import json
import sys
from pathlib import Path

import polars as pl
from boon import Demo

from demo_extract import download_demo, get_json
from lake import data_dir, utf8_output

VERSION = 5
FRONT_STEP_S = 5         # pas de la ligne de front de chaque voie
DIRECT_S = 3.0           # un effet qui commence à moins de 3 s d'un lancer en est la suite directe
CAST_WINDOW_S = 8.0      # effets rattachés au lancer le plus proche, à 8 s au plus
ECONOMY_STEP_S = 5       # pas des relevés de net worth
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


def ability_uses(demo: Demo, clock: Clock, team: dict[int, int], signatures: dict[int, list[int]],
                 profile: dict | None = None) -> list[dict]:
    """Chaque lancer d'une capacité de signature, avec les héros touchés.

    Un effet (dégât sur un héros, ou effet appliqué à un héros) est rattaché au lancer le plus proche de la même
    capacité, par le même héros, à CAST_WINDOW_S au plus. Le lancer d'une capacité canalisée est daté de sa fin
    dans la démo : l'instant retenu est le premier effet, ou le lancer s'il n'y en a pas.

    profile (rempli si fourni) : héros -> capacité -> [salves d'effets, salves qui commencent à moins de DIRECT_S
    d'un lancer]. Une salve regroupe les effets séparés de moins d'une seconde. Un piège ou une invocation agit
    surtout longtemps après le lancer : la revue ne compte pas ses lancers sans effet immédiat comme des ratés.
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
        if profile is not None:
            bursts, last = [], None
            for tick in eff["tick"].to_list():
                if last is None or tick - last > rate:
                    bursts.append(tick)
                last = tick
            direct = sum(1 for b in bursts if min(abs(b - c) for c in ticks) <= DIRECT_S * rate)
            profile.setdefault(str(hero), {})[str(ability)] = [len(bursts), direct]
        per_cast = {c: [] for c in ticks}
        for tick, _, _, target, dmg in eff.rows():
            nearest = min(ticks, key=lambda c: abs(c - tick))
            if abs(nearest - tick) <= CAST_WINDOW_S * rate:
                per_cast[nearest].append((tick, target, dmg))
        for c, hits in per_cast.items():
            enemies = {t for _, t, _ in hits if team.get(t) is not None and team[t] != team[hero]}
            allies = {t for _, t, _ in hits if t != hero and team.get(t) == team[hero]}
            is_ult = (hero, ability) in ults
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


def match_seconds(demo: Demo, clock: Clock, ticks: pl.Series) -> pl.Series:
    """Seconde de jeu entière de chaque tick (None avant le début du jeu)."""
    table = {t: clock(t) for t in ticks.unique().to_list()}
    return ticks.map_elements(lambda t: None if table[t] is None else int(table[t]), return_dtype=pl.Int64)


def hero_damage(demo: Demo, clock: Clock, team: dict[int, int]) -> list[list]:
    """Dégâts entre héros adverses, par seconde de jeu, tireur, cible et capacité (ou arme) :
    [seconde, tireur, cible, capacité, dégâts, coups]. Chaque balle qui touche est un coup, y compris celles qu'un
    bouclier absorbe entièrement (0 dégât) : Valve les compte aussi dans ses balles sur héros."""
    rows = demo.damage.filter((pl.col("victim_hero_id") > 0) & (pl.col("attacker_hero_id") > 0)
                              & (pl.col("damage") >= 0)).select(
        "tick", "attacker_hero_id", "victim_hero_id", "ability_id", pl.col("damage").cast(pl.Int64))
    enemies = [(a, v) for a in team for v in team if team[a] != team[v]]
    rows = rows.filter(pl.struct("attacker_hero_id", "victim_hero_id").is_in(
        [{"attacker_hero_id": a, "victim_hero_id": v} for a, v in enemies]))
    rows = rows.with_columns(match_seconds(demo, clock, rows["tick"]).alias("s")).drop_nulls("s")
    agg = rows.group_by("s", "attacker_hero_id", "victim_hero_id", "ability_id").agg(
        pl.col("damage").sum(), pl.len().alias("hits")).sort("s", "attacker_hero_id", "victim_hero_id")
    return [list(r) for r in agg.rows()]


def shots(demo: Demo, clock: Clock) -> dict[str, list]:
    """Part du chargeur vidée par seconde, pour chaque héros : [seconde, fraction]. Une baisse du niveau du chargeur
    entre deux ticks est un tir ; une hausse est un rechargement. Le nombre de balles par chargeur n'est pas dans la
    démo : la revue le déduit des tirs comptés par Valve (métadonnées) sur chaque intervalle."""
    pt = demo.player_ticks.select("tick", "hero_id", "ammo_fraction").drop_nulls().sort("hero_id", "tick")
    pt = pt.with_columns((pl.col("ammo_fraction").shift(1).over("hero_id") - pl.col("ammo_fraction")).alias("drop"))
    fired = pt.filter(pl.col("drop") > 1e-6)
    fired = fired.with_columns(match_seconds(demo, clock, fired["tick"]).alias("s")).drop_nulls("s")
    agg = fired.group_by("hero_id", "s").agg(pl.col("drop").sum()).sort("hero_id", "s")
    out = {}
    for hero, sec, frac in agg.rows():
        out.setdefault(str(hero), []).append([sec, round(frac, 4)])
    return out


def ultimates(demo: Demo, clock: Clock) -> dict[str, dict]:
    """Ulti de chaque héros : instant où il est appris, et périodes de recharge [lancer, de nouveau prêt].

    À chaque tick, la démo donne deux valeurs sur l'horloge du serveur : l'instant où l'ulti sera de nouveau prêt
    (la plus grande) et cet instant moins la durée de recharge. Un lancer repousse l'instant « prêt » de toute la
    recharge ; un objet de réduction de recharge le rapproche, et un Refresher le ramène à maintenant. L'horloge du
    serveur a un décalage constant avec le temps de jeu, estimé sur les lancers (prêt − recharge = lancer)."""
    pt = demo.player_ticks.select("tick", "hero_id", "has_ultimate_trained", "ultimate_cooldown_start",
                                  "ultimate_cooldown_end").sort("hero_id", "tick")
    changes = pt.filter((pl.col("ultimate_cooldown_start") != pl.col("ultimate_cooldown_start").shift(1).over("hero_id"))
                        | (pl.col("ultimate_cooldown_end") != pl.col("ultimate_cooldown_end").shift(1).over("hero_id")))
    casts, offsets, previous = [], [], {}
    for tick, hero, _, a, b in changes.rows():
        ready_g, cast_g = max(a, b), min(a, b)
        new_cast = cast_g > 0 and ready_g > previous.get(hero, 0.0) + 5
        previous[hero] = ready_g
        t = clock(tick)
        if t is None:
            continue
        if new_cast:
            offsets.append(cast_g - t)
        casts.append((hero, t, ready_g, new_cast))
    offset = sorted(offsets)[len(offsets) // 2] if offsets else 0.0
    out = {}
    trained = pt.filter(pl.col("has_ultimate_trained")).group_by("hero_id").agg(pl.col("tick").min())
    for hero, tick in trained.rows():
        out[str(hero)] = {"trained": clock(tick), "down": []}
    for hero, t, ready_g, new_cast in casts:
        if str(hero) not in out:
            continue
        down = out[str(hero)]["down"]
        ready_s = round(max(ready_g - offset, t), 1)
        if new_cast:
            down.append([round(t, 1), ready_s])
        elif down and down[-1][0] <= t <= down[-1][1]:
            down[-1][1] = ready_s       # recharge raccourcie (objet, Refresher) pendant la période en cours
    return out


def economy(demo: Demo, clock: Clock) -> dict[str, list]:
    """Toutes les ECONOMY_STEP_S secondes : [seconde, net worth] de chaque héros."""
    step = ECONOMY_STEP_S * demo.tick_rate
    pt = demo.player_ticks.select("tick", "hero_id", "gold_net_worth").filter(pl.col("tick") % step == 0)
    pt = pt.with_columns(match_seconds(demo, clock, pt["tick"]).alias("s")).drop_nulls("s").sort("hero_id", "s")
    out = {}
    for _, hero, nw, sec in pt.rows():
        out.setdefault(str(hero), []).append([sec, nw])
    return out


def lane_fronts(demo: Demo, clock: Clock) -> list[list]:
    """Ligne de front de chaque voie, toutes les FRONT_STEP_S secondes : [seconde, voie, équipe, y, troopers].

    Pour chaque équipe, y du trooper vivant le plus avancé vers la base adverse (Team0 défend le bas de la carte,
    y < 0 ; Team1 le haut). Les trois voies relient les deux bases du bas vers le haut : y mesure l'avancée le long
    de la voie. Voies de boon : 1 (jaune, à gauche), 4 (bleue, au centre), 6 (verte, à droite). Les « trooper_boss »
    sont les Guardians, immobiles : écartés."""
    step = FRONT_STEP_S * demo.tick_rate
    tr = demo.troopers.filter((pl.col("trooper_type") == "trooper") & (pl.col("health") > 0)
                              & (pl.col("tick") % step == 0) & pl.col("team_num").is_in(list(DEMO_TEAMS)))
    agg = tr.group_by("tick", "lane", "team_num").agg(pl.col("y").max().alias("ymax"), pl.col("y").min().alias("ymin"),
                                                      pl.len().alias("n")).sort("tick", "lane", "team_num")
    out = []
    for tick, lane, team_num, ymax, ymin, n in agg.rows():
        t = clock(tick)
        if t is None:
            continue
        team = DEMO_TEAMS[team_num]
        out.append([int(t), lane, team, round(ymax if team == 0 else ymin), n])
    return out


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
        profile = {}
        events = {
            "version": VERSION, "match_id": match_id, "build": demo.build, "teams": {str(h): t for h, t in team.items()},
            "abilities": ability_uses(demo, clock, team, signatures, profile), "ability_profile": profile,
            "kills": kills(demo, clock),
            "hero_damage": hero_damage(demo, clock, team), "shots": shots(demo, clock),
            "ultimates": ultimates(demo, clock), "economy": economy(demo, clock),
            "fronts": lane_fronts(demo, clock), "rifts": rifts(demo, clock), "urn": urn(demo, clock, team),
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
