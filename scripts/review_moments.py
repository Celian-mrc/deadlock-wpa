"""Moments de la revue d'une partie : combats, objectifs, kills et actions marquantes de chaque héros.

Fonctions pures, sans base ni réseau : elles prennent les tables de la partie (morts, événements du WPA,
objectifs), les positions à la seconde et, si elle existe, l'extraction de la démo (demo_events.py), et
renvoient ce que la page affiche.

Ce qui vient des métadonnées vaut pour toute partie : combats (kills groupés dans le temps et l'espace),
objectifs, morts loin de tout allié. La démo ajoute la capacité de chaque coup fatal, les assistants exacts, chaque
ulti et ses cibles, les Rifts, l'Urne, les cristaux du Mid-Boss et les parades.
"""

import math

FIGHT_GAP_S = 15         # deux kills à plus de 15 s l'un de l'autre ouvrent deux combats
FIGHT_RADIUS = 4000.0    # ... ou à plus de 4 000 unités du dernier kill du combat
FIGHT_LEAD_S = 40        # début d'un combat : on remonte au plus 40 s avant son premier kill
FIGHT_QUIET_S = 4        # ... tant que les héros du combat échangent des dégâts sans pause de plus de 4 s
NEAR_FIGHT = 3000.0      # un héros prend part au combat s'il passe à moins de 3 000 unités de son centre
MULTI_KILL_GAP_S = 10    # kills d'un même héros enchaînés à moins de 10 s : multi-kill
ULT_FOLLOW_S = 6         # kills des cibles d'un ulti dans les 6 s qui suivent sa fin
ALONE_DISTANCE = 3000.0  # mort sans allié vivant à moins de 3 000 unités (portée d'assistance : ~2 300)
KILL_MATCH_S = 2         # un kill de la démo et une mort des métadonnées se correspondent à 2 s près
BASE_Y = 6000.0          # au-delà, on est dans une base (la carte va de -10 752 à 10 752)
MIDBOSS_RADIUS = 1800.0
LANE_OF_OBJECTIVE = {"1": "jaune", "3": "bleue", "4": "verte"}  # TierXLaneN, BarrackBossLaneN


def zone(x: float, y: float, lanes: list[dict]) -> str:
    """Lieu lisible d'un point : « lane:jaune », « midboss », « base:0 », « base:1 » ou « jungle »."""
    if y < -BASE_Y:
        return "base:0"
    if y > BASE_Y:
        return "base:1"
    if math.hypot(x, y) < MIDBOSS_RADIUS:
        return "midboss"
    best, dist = None, 1800.0
    for lane in lanes:
        for px, py in lane["points"]:
            d = math.hypot(px - x, py - y)
            if d < dist:
                best, dist = lane["name"], d
    return f"lane:{best}" if best else "jungle"


def _pos(paths: dict, slot: int, t: int):
    """Position (x, y) et santé du joueur à la seconde t, ou None sans trajectoire."""
    p = paths.get(slot)
    if p is None or not len(p["x"]):
        return None
    i = max(0, min(int(t), len(p["x"]) - 1))
    return float(p["x"][i]), float(p["y"][i]), float(p["hp"][i])


def match_kills(deaths: list[tuple], kill_events: dict, demo: dict | None, hero_slot: dict[int, int],
                paths: dict) -> list[dict]:
    """Les kills de la partie (morts des métadonnées), complétés par la démo quand elle existe.

    deaths : (t, victime, tueur ou None, durée de la mort). kill_events : (victime, t) -> (event_id, d0).
    """
    demo_kills = list((demo or {}).get("kills") or [])
    used = set()
    out = []
    for t, victim, killer, duration in deaths:
        k = {"t": int(t), "victim": victim, "killer": killer, "duration": duration, "assisters": None,
             "source": None, "event_id": None, "d0": None, "x": None, "y": None}
        ev = kill_events.get((victim, int(t)))
        if ev:
            k["event_id"], k["d0"] = ev
        here = _pos(paths, victim, max(int(t) - 1, 0))
        if here:
            k["x"], k["y"] = round(here[0]), round(here[1])
        best = None
        for i, dk in enumerate(demo_kills):
            if i in used or hero_slot.get(dk["victim"]) != victim or abs(dk["t"] - t) > KILL_MATCH_S:
                continue
            if best is None or abs(dk["t"] - t) < abs(demo_kills[best]["t"] - t):
                best = i
        if best is not None:
            used.add(best)
            dk = demo_kills[best]
            k["assisters"] = sorted(hero_slot[h] for h in dk["assisters"] if h in hero_slot and hero_slot[h] != killer)
            k["source"] = dk.get("ability")
        out.append(k)
    return out


def death_context(kills: list[dict], team_of: dict[int, int], paths: dict) -> None:
    """Ajoute à chaque kill la distance du plus proche allié vivant de la victime, et le nombre d'alliés et
    d'adversaires vivants à moins de ALONE_DISTANCE, à la seconde de la mort : une mort loin de tout allié est une
    mort isolée."""
    for k in kills:
        here = _pos(paths, k["victim"], max(k["t"] - 1, 0))
        k["ally_distance"], k["allies_near"], k["enemies_near"] = None, None, None
        if not here:
            continue
        allies, enemies = [], 0
        for slot, team in team_of.items():
            if slot == k["victim"]:
                continue
            other = _pos(paths, slot, max(k["t"] - 1, 0))
            if not other or other[2] <= 0:
                continue
            d = math.hypot(other[0] - here[0], other[1] - here[1])
            if team == team_of[k["victim"]]:
                allies.append(d)
            elif d <= ALONE_DISTANCE:
                enemies += 1
        k["ally_distance"] = round(min(allies)) if allies else None
        k["allies_near"] = sum(1 for d in allies if d <= ALONE_DISTANCE)
        k["enemies_near"] = enemies


def fights(kills: list[dict], team_of: dict[int, int], paths: dict, demo: dict | None,
           lanes: list[dict]) -> list[dict]:
    """Combats : kills enchaînés à moins de FIGHT_GAP_S et FIGHT_RADIUS du précédent. Un combat d'au moins
    deux kills devient un moment d'équipe ; un kill isolé reste un kill."""
    groups: list[list[int]] = []
    for i, k in enumerate(kills):
        if groups:
            last = kills[groups[-1][-1]]
            near = (k["x"] is None or last["x"] is None or
                    math.hypot(k["x"] - last["x"], k["y"] - last["y"]) <= FIGHT_RADIUS)
            if k["t"] - last["t"] <= FIGHT_GAP_S and near:
                groups[-1].append(i)
                continue
        groups.append([i])
    dealt = {int(h): dict(map(tuple, v)) for h, v in ((demo or {}).get("damage") or {}).get("dealt", {}).items()}
    taken = {int(h): dict(map(tuple, v)) for h, v in ((demo or {}).get("damage") or {}).get("taken", {}).items()}
    slot_hero = {s: h for h, s in (demo or {}).get("_hero_slot", {}).items()}
    out = []
    for n, g in enumerate(groups):
        ks = [kills[i] for i in g]
        xs = [k["x"] for k in ks if k["x"] is not None]
        ys = [k["y"] for k in ks if k["y"] is not None]
        cx, cy = (sum(xs) / len(xs), sum(ys) / len(ys)) if xs else (None, None)
        first, last = ks[0]["t"], ks[-1]["t"]
        involved = {k["victim"] for k in ks} | {k["killer"] for k in ks if k["killer"] is not None}
        for k in ks:
            involved |= set(k["assisters"] or [])
        # Héros présents : impliqués dans un kill, ou passés près du centre du combat.
        present = set(involved)
        if cx is not None:
            for slot in team_of:
                for t in range(max(first - 10, 0), last + 1, 2):
                    p = _pos(paths, slot, t)
                    if p and p[2] > 0 and math.hypot(p[0] - cx, p[1] - cy) <= NEAR_FIGHT:
                        present.add(slot)
                        break
        start = max(first - 5, 0)
        if dealt:
            heroes = [slot_hero[s] for s in present if s in slot_hero]
            active = first
            for s in range(first, max(first - FIGHT_LEAD_S, 0) - 1, -1):
                if any(dealt.get(h, {}).get(s, 0) for h in heroes):
                    active = s
                elif active - s > FIGHT_QUIET_S:
                    break
            start = active
            if out:
                start = max(start, out[-1]["end"] + 1)
        damage = {}
        if dealt:
            for s in present:
                h = slot_hero.get(s)
                if h is None:
                    continue
                damage[s] = [sum(v for sec, v in dealt.get(h, {}).items() if start <= sec <= last),
                             sum(v for sec, v in taken.get(h, {}).items() if start <= sec <= last)]
        deaths_by_team = [sum(1 for k in ks if team_of.get(k["victim"]) == team) for team in (0, 1)]
        d0 = [k["d0"] for k in ks if k["d0"] is not None]
        out.append({"id": n + 1, "start": int(start), "end": int(last), "kills": g, "deaths": deaths_by_team,
                    "zone": zone(cx, cy, lanes) if cx is not None else None,
                    "x": None if cx is None else round(cx), "y": None if cy is None else round(cy),
                    "players": sorted(present), "damage": {str(k): v for k, v in damage.items()},
                    "d0": sum(d0) if d0 else None})
        for i in g:
            kills[i]["fight"] = n + 1
    return out


def multi_kills(kills: list[dict]) -> list[dict]:
    """Kills d'un même héros enchaînés à moins de MULTI_KILL_GAP_S : double kill, triple kill…"""
    by_killer: dict[int, list[int]] = {}
    for i, k in enumerate(kills):
        if k["killer"] is not None:
            by_killer.setdefault(k["killer"], []).append(i)
    out = []
    for killer, idx in by_killer.items():
        run = [idx[0]]
        for i in idx[1:] + [None]:
            if i is not None and kills[i]["t"] - kills[run[-1]]["t"] <= MULTI_KILL_GAP_S:
                run.append(i)
                continue
            if len(run) >= 2:
                d0 = [kills[j]["d0"] for j in run if kills[j]["d0"] is not None]
                out.append({"kind": "multikill", "t": kills[run[0]]["t"], "end": kills[run[-1]]["t"], "slot": killer,
                            "kills": run, "count": len(run), "d0": sum(d0) if d0 else None})
            run = [i] if i is not None else []
    return sorted(out, key=lambda m: m["t"])


def ability_highlights(demo: dict | None, kills: list[dict], hero_slot: dict[int, int],
                       team_of: dict[int, int]) -> list[dict]:
    """Chaque ulti (et chaque capacité qui touche au moins 3 héros), avec les kills de ses cibles par l'équipe du
    lanceur dans les ULT_FOLLOW_S secondes qui suivent."""
    out = []
    for use in (demo or {}).get("abilities") or []:
        slot = hero_slot.get(use["hero"])
        if slot is None:
            continue
        enemies = [hero_slot[h] for h in use["enemies"] if h in hero_slot]
        allies = [hero_slot[h] for h in use["allies"] if h in hero_slot]
        follow = [i for i, k in enumerate(kills)
                  if k["victim"] in enemies and k["killer"] is not None and team_of.get(k["killer"]) == team_of[slot]
                  and use["t"] <= k["t"] <= (use.get("end") or use["t"]) + ULT_FOLLOW_S]
        d0 = [kills[i]["d0"] for i in follow if kills[i]["d0"] is not None]
        out.append({"kind": "ulti" if use["ult"] else "capacite", "t": int(use["t"]), "end": int(use.get("end") or use["t"]),
                    "slot": slot, "ability": use["ability"], "enemies": enemies, "allies": allies,
                    "damage": sum(use["damage"].values()), "kills": follow, "d0": sum(d0) if d0 else None})
    return out


def parries(demo: dict | None, hero_slot: dict[int, int]) -> list[dict]:
    return [{"kind": "parade", "t": int(t), "slot": hero_slot[d], "target": hero_slot[a]}
            for t, d, a in (demo or {}).get("parries") or [] if d in hero_slot and a in hero_slot]


def objectives(objective_rows: list[tuple], structure_events: dict) -> list[dict]:
    """Structures détruites : catégorie, voie, équipe propriétaire, valeur (événement du WPA).

    objective_rows : (objectif, catégorie, équipe propriétaire 0/1, instant). structure_events :
    (instant, catégorie, équipe propriétaire) -> (event_id, d0).
    """
    out = []
    for name, category, owner, t in objective_rows:
        lane = LANE_OF_OBJECTIVE.get(name[-1]) if "Lane" in name else None
        ev = structure_events.get((t, category, owner))
        out.append({"t": int(t), "category": category, "owner": owner, "lane": lane, "name": name,
                    "event_id": ev[0] if ev else None, "d0": ev[1] if ev else None})
    return sorted(out, key=lambda o: o["t"])


def demo_objectives(demo: dict | None, hero_slot: dict[int, int]) -> dict:
    """Rifts, Urne et cristaux du Mid-Boss, tels que la démo les donne (équipes 0/1, joueurs en emplacements)."""
    if not demo:
        return {"rifts": [], "urn": [], "crystals": []}
    rifts = [{"t": int(r["capture"] if r["capture"] is not None else r["expire"] or r["active"]),
              "active": int(r["active"]), "captured": r["capture"] is not None, "team": r["team"],
              "lane": "jaune" if r["x"] < 0 else "verte"} for r in demo.get("rifts") or []]
    urn = [{"t": int(u["end"] if u["end"] is not None else u["t"]), "pickup": int(u["t"]),
            "slot": hero_slot.get(u["hero"]), "team": u["team"], "delivered": u["delivered"]}
           for u in demo.get("urn") or []]
    crystals = [{"t": int(b["t"]), "crystals": [[int(c[0]), c[1]] for c in b["crystals"]]}
                for b in demo.get("mid_boss") or []]
    return {"rifts": rifts, "urn": urn, "crystals": crystals}


def build(players: list[dict], deaths: list[tuple], events: list[tuple], objective_rows: list[tuple],
          paths: dict, demo: dict | None, lanes: list[dict]) -> dict:
    """Tous les moments de la partie, pour la page.

    players : {slot, team, hero_id}. events : (event_id, t, kind, d0, loser_slot, category, loser_team 0/1).
    paths : emplacement -> {x, y, hp} à la seconde, en unités du jeu.
    """
    team_of = {p["slot"]: p["team"] for p in players}
    hero_slot = {p["hero_id"]: p["slot"] for p in players}
    if demo is not None:
        demo = dict(demo, _hero_slot=hero_slot)
    kill_events = {(loser, t): (eid, d0) for eid, t, kind, d0, loser, _, _ in events if kind == "kill"}
    structure_events = {(t, cat, team): (eid, d0) for eid, t, kind, d0, _, cat, team in events if kind == "structure"}
    kills = match_kills(deaths, kill_events, demo, hero_slot, paths)
    death_context(kills, team_of, paths)
    fight_list = fights(kills, team_of, paths, demo, lanes)
    highlights = multi_kills(kills) + ability_highlights(demo, kills, hero_slot, team_of) + parries(demo, hero_slot)
    return {"kills": kills, "fights": fight_list, "structures": objectives(objective_rows, structure_events),
            "highlights": sorted(highlights, key=lambda h: (h["t"], h["slot"])), **demo_objectives(demo, hero_slot),
            "demo": demo is not None}
