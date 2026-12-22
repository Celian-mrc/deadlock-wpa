"""Macro et synthèse de coach pour la revue d'une partie : fonctions pures, sans base ni réseau.

- présence de chaque joueur sur la carte, minute par minute (voie, jungle de Team0 ou de Team1, base, mort) ;
- bilan de chaque voie à 10 minutes : joueurs, souls, kills, Guardian ;
- contrôle de chaque voie, minute par minute : où se rencontrent les vagues (démo) ;
- présence de chaque équipe aux Rifts et au Mid-Boss, bonus des statues ;
- économie de chaque joueur : sources de souls, souls perdues, temps mort, farm et premiers objets de palier 3 et 4
  comparés à la médiane du héros au même rang (docs/donnees/farm-heros.csv) ;
- participation aux combats ;
- ganks de la phase de voie : combats livrés dans une voie avant 10 minutes avec au moins un héros d'une autre voie ;
- points forts et points à corriger de chaque joueur, tirés de tout ce qui précède et des moments
  (review_moments.py). Ce sont des pistes de revue : chaque note donne ses chiffres et son seuil.
"""

import math

from review_moments import OBJECTIVE_SOON_S, RISK_NEAR, _pos, zone

LANE_NAMES = {1: "jaune", 4: "bleue", 6: "verte"}  # voies des joueurs (assigned_lane) et des démos
PLAYED_FROM_S, PLAYED_TO_S = 30, 240  # voie jouée : positions de 0:30 à 4:00
PLAYED_MIN, PLAYED_SHARE = 20, 0.6    # ... au moins 20 positions (1 minute) en voie, dont 60 % dans la même
LANING_END_S = 600        # bilan des voies à 10 minutes
SAMPLE_S = 3              # présence : une position toutes les 3 secondes
NEUTRAL_RADIUS = 2500.0   # présent à un Rift ou au Mid-Boss : à moins de 2 500 unités du site
NEUTRAL_WINDOW_S = 15     # ... pendant les 15 secondes qui précèdent la prise
FRONT_SCALE = 8000.0      # ligne de front ramenée à [-1, 1] : ±8 000 unités, la hauteur des bases
MIN_FIGHTS = 3            # participation aux combats jugée sur au moins 3 combats d'au moins 2 kills

# Seuils des notes de coach. Ceux des notes sans démo sont réglés par notes_study.py (docs/etude-notes.md) : chaque
# note se déclenche pour un joueur sur dix environ, sur 23 844 joueurs-parties.
AIM_GAP = 0.08            # précision à 8 points ou plus de la médiane du héros
FARM_HIGH, FARM_LOW = 0.20, -0.12  # souls 20 % au-dessus ou 12 % en dessous de la médiane du héros au même rang
SPIKE_EARLY_S, SPIKE_LATE_S = 300, 300  # premier objet de palier 4 : 5 minutes d'avance ou de retard
PRESENT_SHARE = 0.8       # présent à au moins 80 % des combats de l'équipe
DEAD_SHARE = 0.18         # mort au moins 18 % de la partie
LOST_SHARE = 0.08         # souls perdues à la mort : au moins 8 % du net worth final
LANE_GAP = 2500           # voie gagnée ou perdue : au moins 2 500 souls d'écart à 10 minutes
MULTIKILL_MIN = 3         # triple kill ou plus
ISOLATED_MIN, ISOLATED_SHARE = 3, 0.4  # au moins 3 morts isolées, et au moins 40 % des morts
OBJECTIVE_DEATHS_MIN = 3  # au moins 3 morts suivies d'un objectif perdu
MIN_GANKS_NOTE = 2        # ganks gagnés : à partir de 2

# Notes de la démo, réglées sur les parties de l'étude dont la démo a été lue (même rapport). La part attendue des
# morts avec l'ulti prêt, par héros, vient de ces démos : docs/donnees/ulti-heros.csv.
ULT_DECISIVE_HITS, ULT_DECISIVE_KILLS = 3, 2  # ulti décisif : 3 héros touchés et 2 de ses cibles tuées ensuite
TEAMFIGHT_DEATHS = 3      # combat d'équipe : au moins 3 morts
ULT_HELD_MIN = 2          # ulti prêt dès le début et gardé dans au moins 2 combats d'équipe perdus
ULT_DEATHS_MIN, ULT_DEATHS_EXCESS = 3, 1.5  # morts avec l'ulti prêt : au moins 3, et 1,5 de plus qu'attendu
ULT_REF_DEATHS = 30       # part attendue pour le héros tirée d'au moins 30 morts
OVEREXTENDED_MIN = 2      # morts devant sa vague : à partir de 2


def decisive_ults(ults: list[dict]) -> list[dict]:
    return [h for h in ults if len(h["enemies"]) >= ULT_DECISIVE_HITS and len(h["kills"]) >= ULT_DECISIVE_KILLS]


def held_in_lost_teamfights(fights: list[dict], slot: int, team: int) -> list[dict]:
    """Combats d'équipe perdus où l'ulti du joueur, prêt dès le début, n'a pas servi."""
    return [f for f in fights if sum(f["deaths"]) >= TEAMFIGHT_DEATHS and f["deaths"][team] > f["deaths"][1 - team]
            and (f.get("stats") or {}).get(str(slot), {}).get("ult") == "held"
            and slot in (((f.get("setup") or {}).get("ults_ready")) or [[], []])[team]]


def expected_ult_deaths(deaths: int, hero_id: int, ref: dict | None) -> float | None:
    """Morts avec l'ulti prêt attendues pour ce héros (part de ses morts avec l'ulti prêt dans les démos)."""
    r = (ref or {}).get(hero_id)
    return deaths * r["share"] if r and r["deaths"] >= ULT_REF_DEATHS else None


def interpolate(snaps: list[tuple], t: float) -> float | None:
    """Valeur à l'instant t entre deux relevés (instant, valeur), ou None hors des relevés."""
    before = [s for s in snaps if s[0] <= t]
    after = [s for s in snaps if s[0] >= t]
    if not before or not after:
        return None
    (ta, a), (tb, b) = before[-1], after[0]
    return a if tb == ta else a + (b - a) * (t - ta) / (tb - ta)


def presence(paths: dict, team_of: dict[int, int], lanes: list[dict], end_t: int) -> tuple[dict, dict]:
    """Présence de chaque joueur sur la carte, une position toutes les SAMPLE_S secondes.

    Renvoie (zones, parts) : zones = la zone où il passe le plus de temps, minute par minute (« lane:jaune »,
    « lane:bleue », « lane:verte », « jungle:0 » : moitié de la carte de Team0, en bas, « jungle:1 », « base:0 »,
    « base:1 » ou « dead ») ; parts = la part du temps passé dans chaque zone, sur toute la partie. Les parts se
    comptent sur toutes les positions : une incursion d'une demi-minute y figure, alors qu'elle disparaît de la
    zone dominante de sa minute. Le centre de la carte compte avec la voie bleue, qui le traverse."""
    zones, shares = {}, {}
    for slot in team_of:
        row, total = [], {}
        for m in range(0, max(end_t, 1), 60):
            counts = {}
            for t in range(m, min(m + 60, end_t), SAMPLE_S):
                p = _pos(paths, slot, t)
                if p is None:
                    continue
                z = "dead" if p[2] <= 0 else zone(p[0], p[1], lanes)
                if z == "midboss":
                    z = "lane:bleue"
                elif z == "jungle":  # jungle de l'équipe dont c'est la moitié de la carte
                    z = "jungle:0" if p[1] < 0 else "jungle:1"
                counts[z] = counts.get(z, 0) + 1
                total[z] = total.get(z, 0) + 1
            row.append(max(counts, key=counts.get) if counts else "")
        zones[str(slot)] = row
        n = sum(total.values())
        shares[str(slot)] = {z: round(c / n, 4) for z, c in sorted(total.items())} if n else {}
    return zones, shares


def played_lanes(players: list[dict], paths: dict, lanes: list[dict]) -> list[dict]:
    """Joueurs avec la voie vraiment jouée au départ. Le jeu donne une voie à chacun (assigned_lane), mais une équipe
    peut les échanger, surtout en partie organisée. La voie où le joueur passe le plus de temps de PLAYED_FROM_S à
    PLAYED_TO_S remplace alors la voie attribuée ; sans majorité nette, la voie attribuée reste."""
    ids = {name: i for i, name in LANE_NAMES.items()}
    out = []
    for p in players:
        counts: dict[str, int] = {}
        for t in range(PLAYED_FROM_S, PLAYED_TO_S, SAMPLE_S):
            pos = _pos(paths, p["slot"], t)
            z = zone(pos[0], pos[1], lanes) if pos and pos[2] > 0 else ""
            if z.startswith("lane:"):
                counts[z[5:]] = counts.get(z[5:], 0) + 1
        best = max(counts, key=counts.get) if counts else None
        clear = best in ids and sum(counts.values()) >= PLAYED_MIN and counts[best] >= PLAYED_SHARE * sum(counts.values())
        out.append({**p, "lane": ids[best] if clear else p.get("lane")})
    return out


def lanes_at_10(players: list[dict], snapshots: dict[int, list], kills: list[dict], structures: list[dict]) -> list[dict]:
    """Bilan de chaque voie à 10 minutes, d'après les voies de départ : joueurs de chaque équipe, souls à 10 minutes,
    kills entre ces joueurs avant 10 minutes, Guardian de la voie tombé avant 10 minutes."""
    out = []
    for lane_id, name in LANE_NAMES.items():
        slots = [[p["slot"] for p in players if p.get("lane") == lane_id and p["team"] == k] for k in (0, 1)]
        if not slots[0] and not slots[1]:
            continue
        souls = []
        for team in slots:
            vals = [interpolate(snapshots.get(s, []), LANING_END_S) for s in team]
            souls.append(round(sum(vals)) if team and all(v is not None for v in vals) else None)
        lane_players = set(slots[0]) | set(slots[1])
        kills_by = [0, 0]
        for k in kills:
            if k["t"] < LANING_END_S and k["victim"] in lane_players and k["killer"] in lane_players:
                kills_by[0 if k["killer"] in slots[0] else 1] += 1
        guardians = [next((s["t"] for s in structures if s["category"] == "tier1" and s["lane"] == name
                           and s["owner"] == k and s["t"] <= LANING_END_S), None) for k in (0, 1)]
        out.append({"lane": name, "players": slots, "souls": souls, "kills": kills_by, "guardian_lost": guardians})
    return out


def fronts(demo: dict | None) -> dict[str, list]:
    """Contrôle de chaque voie, vu de Team0 : position moyenne des vagues sur chaque minute, de -1 (contre sa base)
    à +1 (contre la base adverse) ; None si aucune vague n'est relevée sur la minute. Toutes les 5 secondes, la
    position est le milieu entre les troopers les plus avancés des deux équipes (une seule équipe présente : son
    trooper le plus avancé). Les Guardians sont à ±0,24, les Walkers à ±0,6."""
    out = {}
    by = {}
    for sec, lane, team, y, _ in (demo or {}).get("fronts") or []:
        if sec < 0:
            continue
        by.setdefault((LANE_NAMES.get(lane), sec), {})[team] = y
    for (name, sec), ys in sorted(by.items(), key=lambda kv: (str(kv[0][0]), kv[0][1])):
        if name is None:
            continue
        y = (ys[0] + ys[1]) / 2 if len(ys) == 2 else next(iter(ys.values()))
        out.setdefault(name, []).append([sec, max(-1.0, min(1.0, y / FRONT_SCALE))])
    minutes = {}
    for name, rows in out.items():
        last = max(sec for sec, _ in rows) // 60
        per = [[] for _ in range(last + 1)]
        for sec, v in rows:
            per[sec // 60].append(v)
        minutes[name] = [round(sum(v) / len(v), 3) if v else None for v in per]
    return minutes


def neutral_presence(paths: dict, team_of: dict[int, int], rifts: list[dict], rift_sites: list, bosses: list[tuple]) -> dict:
    """Joueurs de chaque équipe présents à chaque Rift pris et à chaque Mid-Boss tué, dans les NEUTRAL_WINDOW_S
    secondes qui précèdent. rift_sites : positions (unités du jeu) du site de gauche (voie jaune) et de droite."""
    def near(x, y, t0, t1):
        found = [set(), set()]
        for slot, team in team_of.items():
            for t in range(int(t0), int(t1) + 1):
                p = _pos(paths, slot, t)
                if p and p[2] > 0 and math.hypot(p[0] - x, p[1] - y) <= NEUTRAL_RADIUS:
                    found[team].add(slot)
                    break
        return [sorted(f) for f in found]

    out = {"rifts": [], "bosses": []}
    for r in rifts:
        if not r.get("captured") or len(rift_sites) < 2:
            continue
        x, y = rift_sites[0] if r["lane"] == "jaune" else rift_sites[1]
        out["rifts"].append({"t": r["t"], "team": r["team"], "lane": r["lane"],
                             "present": near(x, y, r["t"] - NEUTRAL_WINDOW_S, r["t"])})
    for t, team in bosses:
        out["bosses"].append({"t": t, "team": team, "present": near(0, 0, t - NEUTRAL_WINDOW_S, t)})
    return out


def power_ups(buffs: dict[int, list]) -> dict[str, dict]:
    """Bonus ramassés par chaque joueur : permanents (statues) et temporaires."""
    out = {}
    for slot, rows in buffs.items():
        permanent = sum(len(b.get("pickup_times_s") or []) for b in rows if b.get("is_permanent"))
        temporary = sum(len(b.get("pickup_times_s") or []) for b in rows if not b.get("is_permanent"))
        out[str(slot)] = {"permanent": permanent, "temporary": temporary}
    return out


def economy(players: list[dict], stats: dict[int, list], deaths: list[tuple], end_t: int, rank_tier: int,
            reference: dict, firsts: dict[int, dict]) -> dict[str, dict]:
    """Économie de chaque joueur.

    stats : emplacement -> relevés de Valve (dictionnaires du JSON des métadonnées). reference : (héros, rang) ->
    médianes et quartiles (farm-heros.csv), rang 0 = tous rangs. firsts : emplacement -> {"t3": instant, "t4": ...}.
    """
    out = {}
    for p in players:
        s = p["slot"]
        rows = stats.get(s) or []
        last = rows[-1] if rows else {}
        snaps = [(r["time_stamp_s"], r.get("net_worth") or 0) for r in rows]
        ref = reference.get((p["hero_id"], rank_tier)) or reference.get((p["hero_id"], 0)) or {}
        farm = {}
        for m in (10, 20, 30):
            if end_t < 60 * m:
                continue
            v = interpolate(snaps, 60 * m)
            if v is not None and ref.get(f"souls_{m}_mediane"):
                farm[str(m)] = {"souls": round(v), "median": ref[f"souls_{m}_mediane"], "q1": ref[f"souls_{m}_q1"],
                                "q3": ref[f"souls_{m}_q3"]}
        dead = sum(min(d, max(end_t - t, 0)) for t, v, _, d in deaths if v == s)
        out[str(s)] = {
            "net_worth": last.get("net_worth") or 0,
            "sources": {"lane": last.get("gold_lane_creep") or 0, "jungle": last.get("gold_neutral_creep") or 0,
                        "heroes": last.get("gold_player") or 0,
                        "objectives": (last.get("gold_boss") or 0) + (last.get("gold_boss_orb") or 0),
                        "treasure": last.get("gold_treasure") or 0},
            "denied": last.get("gold_denied") or 0, "lost": last.get("gold_death_loss") or 0,
            "dead_s": dead, "farm": farm,
            "first_t3": firsts.get(s, {}).get("t3"), "first_t4": firsts.get(s, {}).get("t4"),
            "ref_t3": ref.get("premier_t3_mediane_s"), "ref_t4": ref.get("premier_t4_mediane_s"),
            "ref_players": ref.get("joueurs"), "ref_rank": rank_tier if reference.get((p["hero_id"], rank_tier)) else 0,
        }
    return out


def attendance(fight_list: list[dict], team_of: dict[int, int]) -> dict[str, dict]:
    """Combats d'au moins 2 kills où chaque joueur est présent, mort au début, ou vivant mais ailleurs."""
    out = {str(s): {"fights": 0, "present": 0, "dead": 0, "away": 0, "missed": []} for s in team_of}
    for f in fight_list:
        if len(f["kills"]) < 2 or not f.get("setup"):
            continue
        for s, team in team_of.items():
            e = out[str(s)]
            e["fights"] += 1
            if s in f["setup"]["present"][team]:
                e["present"] += 1
            elif s in f["setup"]["dead"][team]:
                e["dead"] += 1
            else:
                e["away"] += 1
                e["missed"].append(f["id"])
    return out


def ganks(players: list[dict], moments: dict, paths: dict, lanes: list[dict]) -> list[dict]:
    """Ganks de la phase de voie : combats (un kill isolé compte comme un combat) dont le premier kill a lieu avant
    LANING_END_S, dans une voie, et auxquels prend part au moins un héros d'une autre voie.

    Prennent part à un kill : le tueur et ses assistants (démo) ou, sans démo, le tueur et les adversaires de la
    victime à moins de 2 300 unités (portée d'assistance), ainsi que la victime. Une entrée par équipe qui fait tourner
    quelqu'un : voie, héros venus d'ailleurs et leurs voies, kills obtenus et morts subies dans le combat, valeur du combat (d0, du
    point de vue de Team0)."""
    lane_of = {p["slot"]: LANE_NAMES.get(p.get("lane")) for p in players}
    team_of = {p["slot"]: p["team"] for p in players}
    kills = moments.get("kills") or []
    out = []
    for f in moments.get("fights") or []:
        ks = [kills[i] for i in f["kills"]]
        if not ks or ks[0]["t"] >= LANING_END_S or not f.get("zone"):
            continue
        z = "lane:bleue" if f["zone"] == "midboss" else f["zone"]
        if not z.startswith("lane:"):
            continue
        lane = z[5:]
        part: list[set[int]] = [set(), set()]
        for k in ks:
            victim_team = team_of.get(k["victim"])
            if victim_team is None:
                continue
            part[victim_team].add(k["victim"])
            if k["killer"] in team_of:
                part[team_of[k["killer"]]].add(k["killer"])
            if k.get("assisters") is not None:
                helpers = [a for a in k["assisters"] if a in team_of]
            else:
                here = _pos(paths, k["victim"], max(k["t"] - 1, 0))
                helpers = []
                for other, team in team_of.items():
                    there = _pos(paths, other, max(k["t"] - 1, 0)) if here else None
                    if (team != victim_team and there and there[2] > 0
                            and math.hypot(there[0] - here[0], there[1] - here[1]) <= RISK_NEAR):
                        helpers.append(other)
            for a in helpers:
                part[team_of[a]].add(a)
        for team in (0, 1):
            rotators = sorted(s for s in part[team] if lane_of.get(s) and lane_of[s] != lane)
            if rotators:
                out.append({"t": int(ks[0]["t"]), "lane": lane, "team": team, "rotators": rotators, "fight": f["id"],
                            "from": sorted({lane_of[r] for r in rotators}),
                            "kills": f["deaths"][1 - team], "deaths": f["deaths"][team], "d0": f.get("d0")})
    return out


def player_measures(players: list[dict], moments: dict, econ: dict, attend: dict, lanes10: list[dict],
                    precision: dict, end_t: int, gank_list: list[dict] | None = None,
                    demo_ref: dict | None = None) -> dict[str, dict]:
    """Mesures brutes derrière les notes de coach, pour chaque joueur (None quand la mesure ne s'applique pas, ou
    sans démo pour les notes qui la demandent). Mêmes définitions que notes() ; notes_study.py s'en sert pour
    éprouver les seuils (quelques mesures gardent la règle d'avant l'étude, pour la comparer)."""
    team_of = {p["slot"]: p["team"] for p in players}
    out = {}
    for p in players:
        s, key = p["slot"], str(p["slot"])
        aim = (moments.get("aim") or {}).get(key) or {}
        ref = precision.get(str(p["hero_id"])) if precision else None
        my_deaths = [k for k in moments.get("kills") or [] if k["victim"] == s]
        hl = [h for h in moments.get("highlights") or [] if h["slot"] == s]
        mine = [g for g in gank_list or [] if s in g["rotators"]]
        e = econ.get(key) or {}
        farm = e.get("farm") or {}
        mark = farm.get("20") or farm.get("10")
        a = attend.get(key) or {}
        lane_gap = None
        for lane in lanes10:
            team = team_of[s]
            if s in lane["players"][team] and None not in lane["souls"]:
                lane_gap = lane["souls"][team] - lane["souls"][1 - team]
        enough = a.get("fights", 0) >= MIN_FIGHTS
        demo = bool(moments.get("demo"))
        rates = [x["landed"] / x["casts"] for x in aim.get("abilities") or [] if x["casts"] >= 6]  # règle d'avant
        ults = [h for h in hl if h["kind"] == "ulti"]
        held = [f for f in moments.get("fights") or [] if (f.get("stats") or {}).get(key, {}).get("ult") == "held"
                and f["deaths"][team_of[s]] > f["deaths"][1 - team_of[s]]]  # règle d'avant : tout combat perdu
        ult_deaths = sum(1 for k in my_deaths if k.get("ult_ready"))
        out[key] = {
            "aim_gap": aim["hit"] / aim["shots"] - ref["median"] if aim.get("shots") and ref else None,
            "multikill": max((h["count"] for h in hl if h["kind"] == "multikill"), default=0),
            "deaths": len(my_deaths),
            "isolated": sum(1 for k in my_deaths if k.get("ally_distance") is None or k["ally_distance"] > 3000),
            "lost_soon": sum(1 for k in my_deaths if k.get("lost_soon")),
            "ganks": len(mine),
            "ganks_won": sum(1 for g in mine if g["kills"] > g["deaths"]),
            "ganks_lost": sum(1 for g in mine if g["deaths"] > g["kills"]),
            # Farm : la note juge la marque de 20 minutes, sinon celle de 10. Position dans la moitié centrale du héros
            # à ce rang : 0 au premier quartile, 1 au troisième ; la note se déclenche à 0 ou moins, 1 ou plus.
            "farm_minute": 20 if farm.get("20") else 10 if farm.get("10") else None,
            "farm_ratio": mark["souls"] / mark["median"] - 1 if mark else None,
            "farm_pos": (mark["souls"] - mark["q1"]) / (mark["q3"] - mark["q1"]) if mark and mark["q3"] > mark["q1"] else None,
            "t4_gap": e["first_t4"] - e["ref_t4"] if e.get("first_t4") and e.get("ref_t4") else None,
            "lost_share": e["lost"] / e["net_worth"] if e.get("net_worth") else None,
            "dead_share": e.get("dead_s", 0) / end_t if end_t else None,
            "away_share": a["away"] / a["fights"] if enough else None,
            "present_share": a["present"] / a["fights"] if enough else None,
            "lane_gap": lane_gap,
            # Notes de la démo (None sans démo). Règles d'avant l'étude : part des lancers qui touchent (6 lancers),
            # ulti à 3 héros ou 2 kills, ulti sans cible, ulti gardé dans tout combat perdu.
            "ability_worst": min(rates) if rates else None,
            "ability_best": max(rates) if rates else None,
            "ults": len(ults) if demo else None,
            "ult_big": sum(1 for h in ults if len(h["enemies"]) >= 3 or len(h["kills"]) >= 2) if demo else None,
            "ult_decisive": len(decisive_ults(ults)) if demo else None,
            "ult_wasted": sum(1 for h in ults if not h["enemies"] and not h["allies"]) if demo else None,
            "ult_held": len(held) if demo else None,
            "ult_held_teamfights": len(held_in_lost_teamfights(moments.get("fights") or [], s, team_of[s])) if demo else None,
            "died_with_ult": ult_deaths if demo else None,
            "ult_deaths_expected": expected_ult_deaths(len(my_deaths), p["hero_id"], (demo_ref or {}).get("ult_deaths")) if demo else None,
            "overextended": sum(1 for k in my_deaths if k.get("overextended")) if demo else None,
            "saves": sum(1 for h in hl if h["kind"] == "sauvetage") if moments.get("saves_model") else None,
        }
    return out


def notes(players: list[dict], moments: dict, econ: dict, attend: dict, lanes10: list[dict], precision: dict,
          end_t: int, gank_list: list[dict] | None = None, limit: int | None = 3,
          demo_ref: dict | None = None) -> dict[str, dict]:
    """Points forts et points à corriger de chaque joueur : [code, valeur de tri, paramètres]. La page les écrit.
    Au plus `limit` de chaque (3 dans la page ; None : toutes), les plus marqués d'abord. demo_ref : références des
    démos ({"ult_deaths": héros -> {"share": part de ses morts avec l'ulti prêt, "deaths": morts observées}})."""
    team_of = {p["slot"]: p["team"] for p in players}
    out = {}
    for p in players:
        s, key = p["slot"], str(p["slot"])
        good, bad = [], []
        aim = (moments.get("aim") or {}).get(key) or {}
        ref = precision.get(str(p["hero_id"])) if precision else None
        if aim.get("shots") and ref:
            acc = aim["hit"] / aim["shots"]
            gap = acc - ref["median"]
            if gap >= AIM_GAP:
                good.append(["aim_high", gap, {"accuracy": acc, "median": ref["median"]}])
            elif gap <= -AIM_GAP:
                bad.append(["aim_low", -gap, {"accuracy": acc, "median": ref["median"]}])
        # Capacités qui touchent peu ou souvent : pas de note. La part des lancers qui touchent ne dit rien du
        # résultat, même rapportée à la médiane de chaque capacité (docs/etude-notes.md) ; les détails des combats
        # la montrent, sans jugement.
        hl = [h for h in moments.get("highlights") or [] if h["slot"] == s]
        ults = [h for h in hl if h["kind"] == "ulti"]
        big = decisive_ults(ults)
        if big:
            good.append(["ult_impact", 0.1 * len(big) + 0.1, {"count": len(big), "t": big[0]["t"], "ability": big[0]["ability"]}])
        # Ulti sans cible : pas de note. Il sert souvent à se déplacer ou à fuir, et les équipes de ces joueurs ne
        # perdent pas plus que prévu (docs/etude-notes.md).
        multi = [h for h in hl if h["kind"] == "multikill"]
        top = max(multi, key=lambda h: h["count"], default=None)
        if top and top["count"] >= MULTIKILL_MIN:
            good.append(["multikill", 0.1 * top["count"], {"count": top["count"], "t": top["t"]}])
        held = held_in_lost_teamfights(moments.get("fights") or [], s, team_of[s])
        if len(held) >= ULT_HELD_MIN:
            bad.append(["ult_held", 0.15 * len(held), {"count": len(held), "t": held[0]["start"]}])
        my_deaths = [k for k in moments.get("kills") or [] if k["victim"] == s]
        isolated = [k for k in my_deaths if k.get("ally_distance") is None or k["ally_distance"] > 3000]
        if len(isolated) >= ISOLATED_MIN and len(isolated) >= ISOLATED_SHARE * len(my_deaths):
            bad.append(["isolated_deaths", 0.08 * len(isolated), {"count": len(isolated), "deaths": len(my_deaths), "t": isolated[0]["t"]}])
        ult_deaths = [k for k in my_deaths if k.get("ult_ready")]
        expected = expected_ult_deaths(len(my_deaths), p["hero_id"], (demo_ref or {}).get("ult_deaths"))
        if expected is not None and len(ult_deaths) >= ULT_DEATHS_MIN and len(ult_deaths) - expected >= ULT_DEATHS_EXCESS:
            bad.append(["died_with_ult", 0.08 * (len(ult_deaths) - expected),
                        {"count": len(ult_deaths), "expected": expected, "deaths": len(my_deaths), "t": ult_deaths[0]["t"]}])
        ahead = [k for k in my_deaths if k.get("overextended")]
        if len(ahead) >= OVEREXTENDED_MIN:
            bad.append(["overextended", 0.08 * len(ahead), {"count": len(ahead), "deaths": len(my_deaths), "t": ahead[0]["t"]}])
        costly = [k for k in my_deaths if k.get("lost_soon")]
        if len(costly) >= OBJECTIVE_DEATHS_MIN:
            kinds = sorted({kind for k in costly for t, kind in k["lost_while_dead"] if t - k["t"] <= OBJECTIVE_SOON_S})
            bad.append(["objective_while_dead", 0.06 * len(costly),
                        {"count": len(costly), "deaths": len(my_deaths), "kinds": kinds, "t": costly[0]["t"]}])
        saved = [h for h in hl if h["kind"] == "sauvetage"]
        if saved:
            top = max(saved, key=lambda h: h["risk"])
            good.append(["saves", 0.2 * len(saved) + 0.1,
                         {"count": len(saved), "t": top["t"], "risk": top["risk"], "target": top["target"]}])
        mine = [g for g in gank_list or [] if s in g["rotators"]]
        won = [g for g in mine if g["kills"] > g["deaths"]]
        if len(won) >= MIN_GANKS_NOTE:
            good.append(["ganks_won", 0.1 * len(won), {"count": len(won), "total": len(mine), "t": won[0]["t"],
                                                       "kills": sum(g["kills"] for g in won)}])
        e = econ.get(key) or {}
        farm = e.get("farm") or {}
        mark = farm.get("20") or farm.get("10")
        if mark:
            minute = 20 if "20" in farm else 10
            ratio = mark["souls"] / mark["median"] - 1
            if ratio >= FARM_HIGH:
                good.append(["farm_high", ratio, {"minute": minute, "ratio": ratio, **mark}])
            elif ratio <= FARM_LOW:
                bad.append(["farm_low", -ratio, {"minute": minute, "ratio": ratio, **mark}])
        if e.get("first_t4") and e.get("ref_t4"):
            d = e["first_t4"] - e["ref_t4"]
            if d <= -SPIKE_EARLY_S:
                good.append(["spike_early", -d / 600, {"t": e["first_t4"], "median": e["ref_t4"]}])
            elif d >= SPIKE_LATE_S:
                bad.append(["spike_late", d / 600, {"t": e["first_t4"], "median": e["ref_t4"]}])
        if e.get("lost") and e.get("net_worth") and e["lost"] / e["net_worth"] >= LOST_SHARE:
            bad.append(["souls_lost", e["lost"] / e["net_worth"], {"lost": e["lost"], "net_worth": e["net_worth"]}])
        if end_t and e.get("dead_s", 0) / end_t >= DEAD_SHARE:
            bad.append(["dead_time", e["dead_s"] / end_t, {"dead_s": e["dead_s"], "share": e["dead_s"] / end_t}])
        a = attend.get(key) or {}
        # Absent des combats : pas de note. Les équipes de ces joueurs ne gagnent pas moins que prévu
        # (docs/etude-notes.md) ; la page le montre dans le tableau d'économie, sans jugement.
        if a.get("fights", 0) >= MIN_FIGHTS:
            if a["present"] / a["fights"] >= PRESENT_SHARE:
                good.append(["present_fights", a["present"] / a["fights"] - 0.5, {"present": a["present"], "fights": a["fights"]}])
        for lane in lanes10:
            team = team_of[s]
            if s not in lane["players"][team] or None in lane["souls"]:
                continue
            gap = lane["souls"][team] - lane["souls"][1 - team]
            if gap >= LANE_GAP:
                good.append(["lane_won", gap / 5000, {"lane": lane["lane"], "gap": gap}])
            elif gap <= -LANE_GAP:
                bad.append(["lane_lost", -gap / 5000, {"lane": lane["lane"], "gap": gap}])
        out[key] = {"good": sorted(good, key=lambda n: -n[1])[:limit], "bad": sorted(bad, key=lambda n: -n[1])[:limit]}
    return out


def build(players: list[dict], paths: dict, lanes: list[dict], end_t: int, moments: dict, demo: dict | None,
          snapshots: dict[int, list], stats: dict[int, list], deaths: list[tuple], buffs: dict[int, list],
          rift_sites: list, bosses: list[tuple], rank_tier: int, reference: dict, firsts: dict[int, dict],
          precision: dict, demo_ref: dict | None = None) -> dict:
    """Macro et synthèse de la partie, pour la page."""
    team_of = {p["slot"]: p["team"] for p in players}
    players = played_lanes(players, paths, lanes)
    lanes10 = lanes_at_10(players, snapshots, moments["kills"], moments["structures"])
    econ = economy(players, stats, deaths, end_t, rank_tier, reference, firsts)
    attend = attendance(moments["fights"], team_of)
    zones, shares = presence(paths, team_of, lanes, end_t)
    gank_list = ganks(players, moments, paths, lanes)
    return {
        "presence": zones, "presence_share": shares, "lanes10": lanes10, "fronts": fronts(demo),
        "neutral": neutral_presence(paths, team_of, moments.get("rifts") or [], rift_sites, bosses),
        "power_ups": power_ups(buffs), "economy": econ, "attendance": attend, "ganks": gank_list,
        "notes": notes(players, moments, econ, attend, lanes10, precision, end_t, gank_list, demo_ref=demo_ref),
    }
