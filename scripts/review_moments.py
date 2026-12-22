"""Moments de la revue d'une partie : combats, objectifs, kills et actions marquantes de chaque héros.

Fonctions pures, sans base ni réseau : elles prennent les tables de la partie (morts, événements du WPA,
objectifs), les positions à la seconde et, si elle existe, l'extraction de la démo (demo_events.py), et
renvoient ce que la page affiche.

Ce qui vient des métadonnées vaut pour toute partie : combats (kills groupés dans le temps et l'espace),
objectifs, morts loin de tout allié, précision au tir sur toute la partie. La démo ajoute la capacité de chaque
coup fatal, les assistants exacts, chaque ulti et ses cibles, les Rifts, l'Urne, les cristaux du Mid-Boss, les
parades, et pour chaque combat : la mise en place (présents, absents, ultis prêts, souls), l'engagement, le focus,
la précision de chacun et ce que l'équipe en a tiré.

Pour chaque mort : objectifs pris par l'adversaire pendant le temps de mort, et (démo) distance à sa propre vague
quand elle survient dans une voie. Sauvetages (démo et modèle de risque de saves_study.py) : un allié touché par une
capacité alors qu'il risquait fort de mourir dans les 10 s, et qui survit.
"""

import math

import fight_model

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
LANE_WIDTH = 1000.0      # une voie : 1 000 unités de part et d'autre de sa ligne de tyrolienne
ZONE_GRID = 50.0         # zone mise en cache par case de 50 unités
LANE_OF_OBJECTIVE = {"1": "jaune", "3": "bleue", "4": "verte"}  # TierXLaneN, BarrackBossLaneN
CONVERSION_S = 60        # objectifs pris dans la minute qui suit la fin d'un combat
COMBAT_WINDOW_S = 3      # un lancer compte « en combat » si le lanceur échange des dégâts de héros à 3 s près
MIN_MULTI_HIT = 3        # une capacité autre que l'ulti devient un moment si elle touche au moins 3 héros adverses
MIN_ALLIES = 3           # ... ou si elle agit sur au moins 3 alliés (soin, bouclier, téléportation…)
MIN_MAGAZINE = 0.5       # au moins un demi-chargeur vidé sur l'intervalle pour en déduire les balles par chargeur
DIRECT_SHARE = 0.6       # capacité « visée » : au moins 60 % de ses salves d'effets suivent un lancer de près
MIN_BURSTS = 5           # ... jugé sur au moins 5 salves ; en dessous, on la considère visée
FRONT_LANES = {1: "jaune", 4: "bleue", 6: "verte"}  # voies des joueurs (assigned_lane) et des démos
FRONT_MAX_AGE_S = 10     # ligne de front de la vague relevée au plus 10 s avant la mort
OVEREXTEND_GAP = 1500.0  # mort trop avancée : 1 500 unités ou plus devant sa vague, dans la moitié adverse de la carte
LATE_S = 3               # héros arrivé après la première mort : au moins 3 s après
AIM_MIN_SHOTS, AIM_MIN_REST, AIM_MIN_TEAM = 10, 60, 20  # balles : joueur dans le combat, dans les autres, équipe
AIM_MAX_GAP = 0.3        # écart de précision au-delà duquel le comptage de la démo n'est pas crédible
OBJECTIVE_SOON_S = 30    # objectif perdu « à cause » d'une mort : pris par l'adversaire dans les 30 s qui suivent
SAVE_RISK = 0.25         # sauvetage : l'allié avait au moins 25 % de risque de mourir dans les 10 s
RISK_NEAR, RISK_CLOSE, RISK_DROP_S, RISK_HORIZON_S = 2300.0, 1000.0, 3, 10  # mêmes définitions que saves_study.py


class Replay:
    """Extraction de la démo (demo_events.py), indexée par emplacement de joueur et par seconde.

    weapon_ids : identifiants des armes (une balle qui touche est un coup de l'arme). offensive : capacités faites
    pour toucher un adversaire (docs/donnees/capacites-heros.csv). shot_counts : emplacement -> relevés de Valve
    [(instant, tirs cumulés)], pour convertir les chargeurs vidés en balles sur chaque intervalle. hero_hits :
    emplacement -> balles sur héros comptées par Valve sur la partie, pour recaler celles de la démo.
    """

    def __init__(self, demo: dict, hero_slot: dict[int, int], team_of: dict[int, int], weapon_ids=frozenset(),
                 offensive=frozenset(), shot_counts: dict | None = None, hero_hits: dict | None = None):
        self.team_of, self.offensive = team_of, set(offensive)
        self.profile = {(hero_slot.get(int(h)), int(a)): v for h, per in (demo.get("ability_profile") or {}).items()
                        for a, v in per.items()}
        slot = hero_slot.get
        self.hits = []        # (seconde, tireur, cible, capacité, dégâts, coups)
        self.dealt, self.taken, self.bullets = {}, {}, {}
        for sec, a, v, ability, dmg, n in demo.get("hero_damage") or []:
            sa, sv = slot(a), slot(v)
            if sa is None or sv is None:
                continue
            self.hits.append((sec, sa, sv, ability, dmg, n))
            self.dealt.setdefault(sa, {}).setdefault(sec, 0)
            self.dealt[sa][sec] += dmg
            self.taken.setdefault(sv, {}).setdefault(sec, 0)
            self.taken[sv][sec] += dmg
            if ability in weapon_ids:
                self.bullets.setdefault(sa, {}).setdefault(sec, 0)
                self.bullets[sa][sec] += n
        self.shots = {slot(int(h)): dict(map(tuple, v)) for h, v in (demo.get("shots") or {}).items() if slot(int(h))}
        self.ult = {slot(int(h)): u for h, u in (demo.get("ultimates") or {}).items() if slot(int(h))}
        self.networth = {slot(int(h)): v for h, v in (demo.get("economy") or {}).items() if slot(int(h))}
        self.casts = []
        for use in demo.get("abilities") or []:
            s = slot(use["hero"])
            if s is None:
                continue
            self.casts.append({"slot": s, "ability": use["ability"], "ult": use["ult"], "t": use["t"],
                               "end": use.get("end") or use["t"], "damage": sum(use["damage"].values()),
                               "enemies": [slot(h) for h in use["enemies"] if slot(h)],
                               "allies": [slot(h) for h in use["allies"] if slot(h)]})
        # Balles sur héros : la démo en manque ou en compte en trop pour certaines armes (fusils à pompe,
        # tourelles) ; on la recale sur le total de Valve, joueur par joueur.
        self.bullet_scale = {}
        for s, total in (hero_hits or {}).items():
            seen = sum(self.bullets.get(s, {}).values())
            if seen >= 30 and total:
                self.bullet_scale[s] = min(2.0, max(0.5, total / seen))
        # Balles par chargeur sur chaque intervalle entre deux relevés de Valve.
        self.magazine = {}
        for s, counts in (shot_counts or {}).items():
            fired = self.shots.get(s, {})
            rows, prev_t, prev_n = [], 0, 0
            for t, n in counts:
                frac = sum(f for sec, f in fired.items() if prev_t <= sec < t)
                if frac >= MIN_MAGAZINE and n > prev_n:
                    rows.append((prev_t, t, (n - prev_n) / frac))
                prev_t, prev_n = t, n
            self.magazine[s] = rows

    def ult_ready(self, s: int, t: float) -> bool | None:
        """L'ulti du joueur est-il prêt à l'instant t ? None si la démo ne le dit pas."""
        u = self.ult.get(s)
        if u is None:
            return None
        if u.get("trained") is None or t < u["trained"]:
            return False
        return not any(a <= t < b for a, b in u["down"])

    def ult_down_at(self, s: int, a: float, b: float) -> float | None:
        """Début de la première recharge de l'ulti entre a et b : c'est un lancer, même quand la démo ne le montre pas
        comme tel (l'ulti de Grey Talon, un hibou qu'il pilote, n'apparaît pas parmi les lancers)."""
        u = self.ult.get(s)
        return min((lo for lo, _ in (u or {}).get("down") or [] if a <= lo <= b), default=None)

    def ult_ready_from(self, s: int, a: float, b: float) -> float | None:
        """Instant où l'ulti, en recharge (ou pas encore appris) en a, redevient prêt avant b ; None sinon."""
        u = self.ult.get(s)
        if u is None or self.ult_ready(s, a) is not False:
            return None
        t = max(a, u["trained"]) if u.get("trained") is not None else None
        if t is None:
            return None
        for lo, hi in u["down"]:
            if lo <= t < hi:
                t = hi
        return t if t <= b and self.ult_ready(s, t) else None

    def networth_at(self, s: int, t: float) -> int | None:
        rows = self.networth.get(s) or []
        best = None
        for sec, nw in rows:
            if sec > t:
                break
            best = nw
        return best

    def shots_fired(self, s: int, a: float, b: float) -> float | None:
        """Balles tirées entre a et b (estimées : chargeurs vidés × balles par chargeur sur l'intervalle)."""
        fired = self.shots.get(s)
        mags = self.magazine.get(s)
        if not fired or not mags:
            return None
        total = 0.0
        for sec, frac in fired.items():
            if a <= sec <= b:
                ratio = next((r for t0, t1, r in mags if t0 <= sec < t1), None)
                if ratio is None:  # pas d'intervalle exploitable : celui dont le milieu est le plus proche
                    ratio = min(mags, key=lambda m: abs((m[0] + m[1]) / 2 - sec))[2]
                total += frac * ratio
        return total

    def in_combat(self, s: int, t: float) -> bool:
        lo, hi = int(t) - COMBAT_WINDOW_S, int(t) + COMBAT_WINDOW_S
        return any(lo <= sec <= hi for d in (self.dealt.get(s, {}), self.taken.get(s, {})) for sec in d)

    def bullet_hits(self, s: int, a: float, b: float) -> int:
        n = sum(v for sec, v in self.bullets.get(s, {}).items() if a <= sec <= b)
        return round(n * self.bullet_scale.get(s, 1.0))

    def counts_as_aimed(self, cast: dict) -> bool:
        """Capacité faite pour toucher un adversaire : l'ulti, ou une capacité qui inflige des dégâts aux héros dans
        la plupart des parties et dont les effets suivent le lancer de près (pas un piège ni une invocation)."""
        if cast["ult"]:
            return True
        if cast["ability"] not in self.offensive:
            return False
        bursts, direct = self.profile.get((cast["slot"], cast["ability"]), (0, 0))
        return bursts < MIN_BURSTS or direct / bursts >= DIRECT_SHARE


def _segment_distance(px: float, py: float, ax: float, ay: float, bx: float, by: float) -> float:
    dx, dy = bx - ax, by - ay
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / ((dx * dx + dy * dy) or 1.0)))
    return math.hypot(px - ax - t * dx, py - ay - t * dy)


_ZONE_CACHE: dict = {}


def zone(x: float, y: float, lanes: list[dict]) -> str:
    """Lieu lisible d'un point : « lane:jaune », « midboss », « base:0 », « base:1 » ou « jungle ».

    Une voie est la bande de LANE_WIDTH unités de part et d'autre de sa ligne de tyrolienne. Largeur choisie sur
    les données : 47 des 51 camps de neutres de la carte tombent hors des voies, et les joueurs restent dans leur
    voie 87 % du temps entre 1:30 et 6:00 (deux parties de test). La précédente règle (1 800 unités autour de points
    espacés de 2 500) mettait 15 camps sur 51 dans les voies."""
    key = (id(lanes), round(x / ZONE_GRID), round(y / ZONE_GRID))
    if key in _ZONE_CACHE:
        return _ZONE_CACHE[key]
    if y < -BASE_Y:
        out = "base:0"
    elif y > BASE_Y:
        out = "base:1"
    else:
        best, dist = None, LANE_WIDTH
        for lane in lanes:
            pts = lane["points"]
            for i in range(len(pts) - 1):
                d = _segment_distance(x, y, *pts[i], *pts[i + 1])
                if d < dist:
                    best, dist = lane["name"], d
        if best:
            out = f"lane:{best}"
        elif math.hypot(x, y) < MIDBOSS_RADIUS:
            out = "midboss"
        else:
            out = "jungle"
    if len(_ZONE_CACHE) > 200_000:
        _ZONE_CACHE.clear()
    _ZONE_CACHE[key] = out
    return out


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


def death_context(kills: list[dict], team_of: dict[int, int], paths: dict, replay: Replay | None = None) -> None:
    """Ajoute à chaque kill la distance du plus proche allié vivant de la victime, et le nombre d'alliés et
    d'adversaires vivants à moins de ALONE_DISTANCE, à la seconde de la mort : une mort loin de tout allié est une
    mort isolée. Avec la démo, dit aussi si la victime meurt avec son ulti prêt."""
    for k in kills:
        here = _pos(paths, k["victim"], max(k["t"] - 1, 0))
        k["ult_ready"] = replay.ult_ready(k["victim"], k["t"] - 1) if replay else None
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


def group_kills(kills: list[dict]) -> list[list[int]]:
    """Kills enchaînés à moins de FIGHT_GAP_S et FIGHT_RADIUS du précédent : les indices de chaque combat."""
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
    return groups


def fights(kills: list[dict], team_of: dict[int, int], paths: dict, replay: Replay | None,
           lanes: list[dict], rows: list[dict] | None = None, weights: dict | None = None) -> list[dict]:
    """Combats (voir group_kills). Un combat d'au moins deux kills devient un moment d'équipe ; un kill isolé reste
    un kill. rows et weights : joueurs tels que Valve les décrit et poids du modèle de combat (fight_model.py)."""
    groups = group_kills(kills)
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
        present &= set(team_of)
        start = max(first - 5, 0)
        if replay and replay.dealt:
            active = first
            for s in range(first, max(first - FIGHT_LEAD_S, 0) - 1, -1):
                if any(replay.dealt.get(h, {}).get(s, 0) for h in present):
                    active = s
                elif active - s > FIGHT_QUIET_S:
                    break
            start = active
            if out:
                start = max(start, out[-1]["end"] + 1)
        deaths_by_team = [sum(1 for k in ks if team_of.get(k["victim"]) == team) for team in (0, 1)]
        d0 = [k["d0"] for k in ks if k["d0"] is not None]
        fight = {"id": n + 1, "start": int(start), "end": int(last), "kills": g, "deaths": deaths_by_team,
                 "zone": zone(cx, cy, lanes) if cx is not None else None,
                 "x": None if cx is None else round(cx), "y": None if cy is None else round(cy),
                 "players": sorted(present), "damage": {}, "d0": sum(d0) if d0 else None,
                 "setup": setup(int(start), present, team_of, paths, replay)}
        if replay:
            fight.update(fight_details(fight, present, team_of, replay))
        fight["model"], fight["joined"] = None, []
        if weights and rows and len(g) >= 2:
            fight["model"] = fight_model.describe(weights, paths, rows, ks, replay.ult_ready if replay else None)
        if fight["model"]:
            fight["joined"] = joined(fight, present, team_of, paths, replay)
        out.append(fight)
        for i in g:
            kills[i]["fight"] = n + 1
    if replay and weights:
        rated = [f for f in out if f["model"]]
        aims = fight_aim(replay, [(f["model"]["t"] - fight_model.BEFORE_S, f["end"]) for f in rated], team_of)
        for f, aimed in zip(rated, aims):
            f["model"]["shooting"] = aimed
    return out


def fight_aim(replay: Replay, windows: list[tuple[int, int]], team_of: dict[int, int]) -> list[list | None]:
    """Précision sur les héros pendant chaque combat : par équipe, [balles tirées, touchées, touchées attendues au taux
    habituel de chaque joueur dans ses autres combats]. None si une équipe a trop peu tiré pour en juger."""
    seen = {s: [(replay.shots_fired(s, a, b) or 0.0, replay.bullet_hits(s, a, b)) for a, b in windows] for s in team_of}
    out = []
    for i in range(len(windows)):
        rows = [[0.0, 0, 0.0], [0.0, 0, 0.0]]
        for s, team in team_of.items():
            fired, hit = seen[s][i]
            others = [v for j, v in enumerate(seen[s]) if j != i]
            total = sum(f for f, _ in others)
            if fired >= AIM_MIN_SHOTS and total >= AIM_MIN_REST:
                rows[team][0] += fired
                rows[team][1] += hit
                rows[team][2] += fired * sum(h for _, h in others) / total
        # Un écart énorme avec les habitudes vient du comptage de la démo (tourelles, fusils à pompe), pas du joueur.
        fair = min(r[0] for r in rows) >= AIM_MIN_TEAM and max(abs(h - e) / f for f, h, e in rows) <= AIM_MAX_GAP
        out.append([[round(f), h, round(e, 1)] for f, h, e in rows] if fair else None)
    return out


def aim_edge(rows: list[list]) -> float:
    """Écart de précision Team0 - Team1 d'un combat, chaque équipe étant comparée à ses propres habitudes."""
    gap = [(hit - expected) / fired for fired, hit, expected in rows]
    return gap[0] - gap[1]


def shot_totals(shot_stats: dict[int, list]) -> tuple[dict, dict]:
    """Relevés de tirs de Valve, sous la forme qu'attend Replay : tirs cumulés, et total de balles sur héros."""
    return ({s: [(t, h + m) for t, h, m, _, _ in rows] for s, rows in shot_stats.items()},
            {s: rows[-1][3] for s, rows in shot_stats.items() if rows})


def joined(fight: dict, present: set[int], team_of: dict[int, int], paths: dict, replay: Replay | None) -> list[list]:
    """Héros arrivés après la première mort : [joueur, secondes après]. Avec la démo, l'arrivée est le premier dégât
    échangé avec un héros ; sans démo, le premier passage à moins de fight_model.CLOSE du centre du combat."""
    first, there, out = fight["model"]["t"], {s for side in fight["model"]["there"] for s in side}, []
    for s in sorted(present - there):
        for t in range(first, fight["end"] + 1):
            if replay and replay.dealt:
                here = replay.dealt.get(s, {}).get(t) or replay.taken.get(s, {}).get(t)
            else:
                p = _pos(paths, s, t)
                here = p and p[2] > 0 and math.hypot(p[0] - fight["x"], p[1] - fight["y"]) <= fight_model.CLOSE
            if here:
                if t - first >= LATE_S:
                    out.append([s, t - first])
                break
    return sorted(out, key=lambda r: r[1])


def setup(start: int, present: set[int], team_of: dict[int, int], paths: dict, replay: Replay | None) -> dict:
    """Mise en place d'un combat, pour chaque équipe : présents, morts au début, absents (vivants mais ailleurs),
    ultis prêts au début parmi les présents et net worth de toute l'équipe (démo). Les ultis qui reviennent de
    recharge pendant le combat sont ajoutés par fight_details (ults_later)."""
    out = {"present": [[], []], "dead": [[], []], "away": [[], []], "ults_ready": None, "ults_later": None,
           "networth": None}
    for slot, team in sorted(team_of.items()):
        p = _pos(paths, slot, start)
        if slot in present:
            out["present"][team].append(slot)
        elif p is not None and p[2] <= 0:
            out["dead"][team].append(slot)
        else:
            out["away"][team].append(slot)
    if replay:
        out["ults_ready"] = [[s for s in out["present"][k] if replay.ult_ready(s, start)] for k in (0, 1)]
        worth = [[replay.networth_at(s, start) for s, team in team_of.items() if team == k] for k in (0, 1)]
        if all(v is not None for team in worth for v in team):
            out["networth"] = [sum(team) for team in worth]
    return out


def fight_details(fight: dict, present: set[int], team_of: dict[int, int], replay: Replay) -> dict:
    """Ce que la démo dit d'un combat : qui engage, sur qui va le focus, la précision et les capacités de chacun."""
    a, b = fight["start"], fight["end"]
    hits = [h for h in replay.hits if a <= h[0] <= b and h[1] in present and h[2] in present]
    engage = None
    if hits:
        first = min(h[0] for h in hits)
        top = max((h for h in hits if h[0] == first), key=lambda h: h[4])
        engage = {"t": first, "slot": top[1], "victim": top[2], "ability": top[3]}
    focus = [{}, {}]  # équipe -> {cible: dégâts}
    for _, sa, sv, _, dmg, _ in hits:
        focus[team_of[sa]][str(sv)] = focus[team_of[sa]].get(str(sv), 0) + dmg
    stats = {}
    for s in sorted(present):
        dealt = sum(v for sec, v in replay.dealt.get(s, {}).items() if a <= sec <= b)
        taken = sum(v for sec, v in replay.taken.get(s, {}).items() if a <= sec <= b)
        bullets = replay.bullet_hits(s, a, b)
        fired = replay.shots_fired(s, a, b)
        casts = [c for c in replay.casts if c["slot"] == s and a - 2 <= c["t"] <= b and replay.counts_as_aimed(c)]
        ult_casts = [c for c in replay.casts if c["slot"] == s and c["ult"] and a - 2 <= c["t"] <= b]
        ready = replay.ult_ready(s, a)
        ready_from = replay.ult_ready_from(s, a, b)  # en recharge au début, prêt avant la fin
        # used : lancé (ou entré en recharge) ; held : prêt (au début ou en cours de combat) mais pas lancé ; down : en
        # recharge tout du long.
        down_at = replay.ult_down_at(s, a - 2, b)
        used = bool(ult_casts) or down_at is not None
        ult = "used" if used else "held" if ready or ready_from is not None else "down" if ready is False else None
        stats[str(s)] = {"dealt": dealt, "taken": taken, "bullets": bullets,
                         "shots": round(fired) if fired is not None else None,
                         "casts": len(casts), "landed": sum(1 for c in casts if c["enemies"]), "ult": ult,
                         "ult_hits": max((len(c["enemies"]) for c in ult_casts), default=None),
                         "ult_at": int(ult_casts[0]["t"]) if ult_casts else int(down_at) if down_at is not None else None,
                         "ult_seen": bool(ult_casts),  # lancer vu (cibles connues), pas seulement sa recharge
                         "ult_ready_from": int(ready_from) if ready_from is not None else None}
    later = [[[int(s), v["ult_ready_from"]] for s, v in stats.items() if v["ult_ready_from"] is not None
              and team_of[int(s)] == k] for k in (0, 1)]
    fight["setup"]["ults_later"] = later
    return {"engage": engage, "focus": focus, "stats": stats,
            "damage": {k: [v["dealt"], v["taken"]] for k, v in stats.items()}}


def conversion(fight_list: list[dict], gains: list[tuple]) -> None:
    """Ajoute à chaque combat les objectifs pris dans la minute qui suit sa fin : (instant, type, équipe)."""
    for f in fight_list:
        f["conversion"] = [[t, kind, team] for t, kind, team in sorted(gains)
                           if f["end"] < t <= f["end"] + CONVERSION_S and team is not None]


def aim(replay: Replay | None, shot_stats: dict[int, list], team_of: dict[int, int]) -> dict:
    """Précision de chaque joueur sur la partie.

    Balles (métadonnées, toute partie) : tirs, tirs qui touchent (toutes cibles), balles qui touchent un héros,
    headshots sur les héros, et la précision par intervalle entre deux relevés. Capacités (démo) : pour chaque
    capacité faite pour toucher un adversaire, les lancers en combat et ceux qui touchent au moins un héros adverse.

    shot_stats : emplacement -> [(instant, tirs touchés, tirs manqués, balles sur héros, headshots)], cumulés.
    """
    out = {}
    for s in team_of:
        rows = shot_stats.get(s) or []
        entry = {"shots": None, "hit": None, "hero_hits": None, "crits": None, "phases": [], "abilities": []}
        if rows:
            t_end, hit, miss, hero_hits, crits = rows[-1]
            entry.update(shots=hit + miss, hit=hit, hero_hits=hero_hits, crits=crits)
            prev = (0, 0, 0)
            for t, h, m, _, _ in rows:
                n = (h + m) - (prev[1] + prev[2])
                if n >= 50:
                    entry["phases"].append([prev[0], t, round((h - prev[1]) / n, 4), n])
                prev = (t, h, m)
        if replay:
            per = {}
            for c in replay.casts:
                if c["slot"] != s or not replay.counts_as_aimed(c):
                    continue
                if not (c["enemies"] or replay.in_combat(s, c["t"])):
                    continue  # lancer hors combat (farm, déplacement) : ne compte pas
                e = per.setdefault(c["ability"], {"ability": c["ability"], "ult": c["ult"], "casts": 0, "landed": 0, "heroes": 0})
                e["casts"] += 1
                e["landed"] += 1 if c["enemies"] else 0
                e["heroes"] += len(c["enemies"])
            entry["abilities"] = sorted(per.values(), key=lambda e: (not e["ult"], -e["casts"]))
        out[str(s)] = entry
    return out


def wave_fronts(demo: dict | None) -> dict[tuple[str, int], list[tuple[int, float]]]:
    """(voie, équipe) -> [(seconde, y du trooper le plus avancé)], d'après la démo (demo_events.lane_fronts)."""
    out: dict[tuple[str, int], list[tuple[int, float]]] = {}
    for sec, lane, team, y, _ in (demo or {}).get("fronts") or []:
        if lane in FRONT_LANES:
            out.setdefault((FRONT_LANES[lane], team), []).append((int(sec), float(y)))
    for rows in out.values():
        rows.sort()
    return out


def front_at(rows: list[tuple[int, float]], t: float) -> float | None:
    """Dernière ligne de front relevée avant t, si elle date de moins de FRONT_MAX_AGE_S."""
    best = None
    for sec, y in rows:
        if sec > t:
            break
        best = (sec, y)
    return best[1] if best is not None and t - best[0] <= FRONT_MAX_AGE_S else None


def death_flags(kills: list[dict], team_of: dict[int, int], lanes: list[dict], fronts: dict,
                gains: list[tuple]) -> None:
    """Ajoute à chaque mort :

    - lost_while_dead : objectifs pris par l'adversaire pendant le temps de mort, [[instant, type]] (le Patron final
      exclu) ; lost_soon : l'un d'eux tombe dans les OBJECTIVE_SOON_S secondes qui suivent la mort. En fin de partie,
      le temps de mort dépasse la minute : un objectif perdu bien plus tard tient au combat, plus qu'à cette mort ;
    - wave_gap : avance de la victime sur sa propre vague, en unités le long de la voie (négatif : derrière), quand
      elle meurt dans une voie et que la démo donne la vague ; sinon None ;
    - overextended : morte à OVEREXTEND_GAP unités ou plus devant sa vague, dans la moitié adverse de la carte.

    gains : (instant, type, équipe qui prend l'objectif)."""
    for k in kills:
        team = team_of.get(k["victim"])
        end = k["t"] + (k.get("duration") or 0)
        k["lost_while_dead"] = [[int(t), kind] for t, kind, by in sorted(gains)
                                if by is not None and by != team and kind != "core" and k["t"] < t <= end]
        k["lost_soon"] = any(t - k["t"] <= OBJECTIVE_SOON_S for t, _ in k["lost_while_dead"])
        k["wave_gap"], k["overextended"] = None, None
        if team is None or k["x"] is None or not fronts:
            continue
        z = zone(k["x"], k["y"], lanes)
        if z == "midboss":
            z = "lane:bleue"
        if not z.startswith("lane:"):
            continue
        own = front_at(fronts.get((z[5:], team)) or [], k["t"])
        if own is None:
            continue
        forward = 1 if team == 0 else -1  # Team0 avance vers le haut de la carte (y croissant), Team1 vers le bas
        gap = forward * (k["y"] - own)
        k["wave_gap"] = round(gap)
        k["overextended"] = bool(gap >= OVEREXTEND_GAP and forward * k["y"] > 0)


def risk_features(paths: dict, team_of: dict[int, int], slot: int, t: float) -> list[float] | None:
    """Variables du modèle de risque de mort (saves_study.py), juste avant l'instant t : santé (%), santé perdue sur
    3 s, adversaires vivants à moins de 2 300 et 1 000 unités, alliés vivants à moins de 2 300, minute de jeu.
    None si le joueur est mort ou sans trajectoire."""
    i = max(int(t) - 1, 0)
    me = _pos(paths, slot, i)
    if not me or me[2] <= 0:
        return None
    before = _pos(paths, slot, max(i - RISK_DROP_S, 0))
    near = close = allies = 0
    for other, team in team_of.items():
        if other == slot:
            continue
        p = _pos(paths, other, i)
        if not p or p[2] <= 0:
            continue
        d = math.hypot(p[0] - me[0], p[1] - me[1])
        if team != team_of[slot]:
            near += d <= RISK_NEAR
            close += d <= RISK_CLOSE
        else:
            allies += d <= RISK_NEAR
    return [me[2], (before[2] if before and before[2] > 0 else me[2]) - me[2], near, close, allies, t / 60.0]


def saves(replay: Replay | None, kills: list[dict], paths: dict, team_of: dict[int, int], risk) -> list[dict]:
    """Sauvetages : un allié touché par la capacité d'un coéquipier (soin, bouclier, téléportation, invulnérabilité…)
    alors que son risque de mourir dans les 10 s atteignait SAVE_RISK, et qui survit ces 10 s.

    risk : fonction qui prend une liste de variables (risk_features) et rend les probabilités de mourir dans les 10 s
    (modèle de saves_study.py). Le modèle voit l'état observable juste avant le lancer, pas ce que la capacité a
    changé : c'est le risque que l'allié courait. Un même lanceur qui aide le même allié plusieurs fois en 10 s ne
    compte qu'une fois, au lancer le plus risqué."""
    if replay is None or risk is None:
        return []
    cases = []
    for c in replay.casts:
        for a in c["allies"]:
            f = risk_features(paths, team_of, a, c["t"])
            if f is not None:
                cases.append((c, a, f))
    if not cases:
        return []
    out: list[dict] = []
    for (c, a, f), p in sorted(zip(cases, risk([f for _, _, f in cases])), key=lambda z: z[0][0]["t"]):
        if p < SAVE_RISK:
            continue
        if any(k["victim"] == a and c["t"] < k["t"] <= c["t"] + RISK_HORIZON_S for k in kills):
            continue
        save = {"kind": "sauvetage", "t": int(c["t"]), "slot": c["slot"], "target": a, "ability": c["ability"],
                "risk": round(float(p), 3), "hp": round(f[0]), "enemies_near": int(f[2])}
        prev = next((x for x in reversed(out) if x["slot"] == c["slot"] and x["target"] == a
                     and save["t"] - x["t"] <= RISK_HORIZON_S), None)
        if prev is None:
            out.append(save)
        elif save["risk"] > prev["risk"]:
            out[out.index(prev)] = save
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
        if not use["ult"] and len(enemies) < MIN_MULTI_HIT and len(allies) < MIN_ALLIES:
            continue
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
              "lane": "jaune" if r["x"] < 0 else "verte"} for r in demo.get("rifts") or [] if r.get("active") is not None]
    urn = [{"t": int(u["end"] if u["end"] is not None else u["t"]), "pickup": int(u["t"]),
            "slot": hero_slot.get(u["hero"]), "team": u["team"], "delivered": u["delivered"]}
           for u in demo.get("urn") or []]
    crystals = [{"t": int(b["t"]), "crystals": [[int(c[0]), c[1]] for c in b["crystals"]]}
                for b in demo.get("mid_boss") or []]
    return {"rifts": rifts, "urn": urn, "crystals": crystals}


def build(players: list[dict], deaths: list[tuple], events: list[tuple], objective_rows: list[tuple],
          paths: dict, demo: dict | None, lanes: list[dict], shot_stats: dict | None = None,
          weapon_ids=frozenset(), offensive=frozenset(), bosses: list[tuple] = (), risk=None,
          rows: list[dict] | None = None, weights: dict | None = None) -> dict:
    """Tous les moments de la partie, pour la page.

    players : {slot, team, hero_id}. events : (event_id, t, kind, d0, loser_slot, category, loser_team 0/1).
    paths : emplacement -> {x, y, hp} à la seconde, en unités du jeu. shot_stats : voir aim(). bosses : (instant,
    équipe qui tue le Mid-Boss). risk : modèle de risque de mort, pour les sauvetages (voir saves()).
    rows, weights : voir fights().
    """
    team_of = {p["slot"]: p["team"] for p in players}
    hero_slot = {p["hero_id"]: p["slot"] for p in players}
    replay = None
    if demo is not None:
        replay = Replay(demo, hero_slot, team_of, weapon_ids, offensive, *shot_totals(shot_stats or {}))
    kill_events = {(loser, t): (eid, d0) for eid, t, kind, d0, loser, _, _ in events if kind == "kill"}
    structure_events = {(t, cat, team): (eid, d0) for eid, t, kind, d0, _, cat, team in events if kind == "structure"}
    kills = match_kills(deaths, kill_events, demo, hero_slot, paths)
    death_context(kills, team_of, paths, replay)
    fight_list = fights(kills, team_of, paths, replay, lanes, rows, weights)
    structures = objectives(objective_rows, structure_events)
    neutral = demo_objectives(demo, hero_slot)
    gains = ([(o["t"], o["category"], 1 - o["owner"]) for o in structures]
             + [(t, "midboss", team) for t, team in bosses]
             + [(r["t"], "rift", r["team"]) for r in neutral["rifts"] if r["captured"]]
             + [(u["t"], "urn", u["team"]) for u in neutral["urn"] if u["delivered"]])
    conversion(fight_list, gains)
    death_flags(kills, team_of, lanes, wave_fronts(demo), gains)
    highlights = (multi_kills(kills) + ability_highlights(demo, kills, hero_slot, team_of) + parries(demo, hero_slot)
                  + saves(replay, kills, paths, team_of, risk))
    return {"kills": kills, "fights": fight_list, "structures": structures,
            "highlights": sorted(highlights, key=lambda h: (h["t"], h["slot"])), **neutral,
            "aim": aim(replay, shot_stats or {}, team_of), "demo": demo is not None,
            "saves_model": demo is not None and risk is not None}
