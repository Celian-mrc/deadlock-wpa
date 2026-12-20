"""Contribution de chaque joueur à chaque kill, reconstituée à la seconde à partir des métadonnées de la partie.

La matrice de dégâts (match_metadata.py) est exacte mais cumulée par tranches de 180 s ; les trajectoires sont à la
seconde mais ne disent pas qui frappe qui. On les combine :

1. Recalage. Les trajectoires de certains joueurs gagnent des points en trop au fil de la partie (jusqu'à plus
   d'une minute de décalage, cause inconnue). Chaque mort (points de vie à 0) et chaque réapparition donne un repère
   exact entre l'instant de jeu et l'indice de la trajectoire ; on interpole entre deux repères.
2. Répartition. Les dégâts d'un adversaire sur la victime pendant une tranche sont répartis sur les secondes où il
   est à moins de RANGE de la victime pendant qu'elle perd des points de vie, au prorata de la perte. Ses contrôles
   (étourdissements…) sont répartis de la même façon. Les soins d'un joueur à un allié sont répartis sur les
   secondes où l'allié regagne des points de vie à portée du soigneur.
3. Combat fatal. On garde la part tombée dans les `time_to_kill_s` + 1 secondes avant la mort (60 s au plus).

Vérifié sur des démos, qui enregistrent chaque coup (docs/etude-partage-kills.md) : le premier contributeur aux
dégâts est retrouvé dans 82 % des kills, contre 73 % avec la seule tranche de 180 s. Deux variantes ont été
écartées : exiger que l'adversaire soit « en combat contre un joueur » (73 % des tueurs seulement reçoivent des
dégâts, contre 96 %) et un ajustement proportionnel itératif sur les pertes de chaque seconde (un peu moins juste).
"""

import bisect
import collections
import math

RANGE = 2500.0  # unités de jeu ; une assistance est donnée à tout coéquipier à moins d'environ 2 300 unités
MAX_FIGHT_S = 60
GENERIC_SOURCES = {"Bullet", "Ability", "Melee"}  # catégories qui recomptent les sources précises
STAT_TYPES = {"damage": 0, "heal": 1, "cc": 6}
# Poids des contrôles, en secondes équivalentes d'étourdissement (choix de modélisation).
CC_WEIGHTS = {"Stun": 1.0, "Sleep": 1.0, "Fear": 1.0, "Root": 0.5, "Silence": 0.5, "Disarm": 0.5, "Tether": 0.5,
              "Slow": 0.2}
# Score d'un coéquipier du tueur dans le partage selon la contribution (expression SQL). dps : dégâts de l'équipe sur
# la victime par seconde de combat, pour convertir une seconde de contrôle pondérée en dégâts.
CONTRIBUTION_SCORE = "damage + heal + cc * dps"


def anchors(player: dict, health: list[int], duration: int) -> list[tuple[int, int]]:
    """Repères (instant de jeu, indice de trajectoire) : début, chaque mort, chaque réapparition, fin."""
    out, offset = [(0, 1)], 1  # au début, la trajectoire a une seconde d'avance
    for d in sorted(player.get("death_details") or [], key=lambda d: d["game_time_s"]):
        s = d["game_time_s"]
        lo, hi = max(1, s + offset - 5), min(len(health), s + offset + 150)
        u0 = next((u for u in range(lo, hi) if health[u] == 0 and health[u - 1] > 0), None)
        if u0 is None:
            continue
        out.append((s, u0))
        offset = u0 - s
        u1 = next((u for u in range(u0, len(health)) if health[u] > 0), None)
        if u1 is not None:
            out.append((s + round(d["death_duration_s"]), u1))
    out.append((duration - 1, len(health) - 1))
    out.sort()
    return out


def indexer(marks: list[tuple[int, int]], n: int):
    """Fonction instant de jeu -> (indice de trajectoire, incertitude en s du recalage)."""
    times = [m[0] for m in marks]

    def idx(t: int) -> tuple[int, int]:
        k = min(max(bisect.bisect_right(times, t) - 1, 0), len(marks) - 2)
        (t0, i0), (t1, i1) = marks[k], marks[k + 1]
        drift = (i1 - t1) - (i0 - t0)
        i = t + (i0 - t0) if drift == 0 or t1 == t0 else round(i0 + (t - t0) * (i1 - i0) / (t1 - t0))
        return min(max(i, 0), n - 1), abs(drift)

    return idx


def matrix_windows(mi: dict, kind: str) -> tuple[list[int], dict]:
    """Cumul par échantillon de 180 s et par (joueur, cible).

    kind = "damage" : dégâts aux adversaires, sources précises seulement ; "heal" : soins aux alliés, hors
    soi-même ; "cc" : contrôles sur les adversaires, en secondes pondérées par CC_WEIGHTS. Dans le fichier, les
    zéros initiaux de chaque liste sont omis : la liste s'aligne sur le dernier échantillon.
    """
    stat = STAT_TYPES[kind]
    team = {p["player_slot"]: p["team"] for p in mi["players"]}
    dm = mi["damage_matrix"]
    types, names = dm["source_details"]["stat_type"], dm["source_details"]["source_name"]
    samples = dm["sample_time_s"]
    cum = collections.defaultdict(lambda: [0.0] * len(samples))
    for dealer in dm["damage_dealers"]:
        a = dealer["dealer_player_slot"]
        if a not in team:
            continue
        for src in dealer["damage_sources"]:
            i = src["source_details_index"]
            if types[i] != stat or (kind == "damage" and names[i] in GENERIC_SOURCES):
                continue
            weight = CC_WEIGHTS.get(names[i].rsplit("_", 1)[-1], 0.0) / 1000 if kind == "cc" else 1.0
            for tgt in src["damage_to_players"]:
                b, values = tgt["target_player_slot"], tgt["damage"]
                if b not in team or not values or b == a or (team[b] != team[a]) != (kind != "heal"):
                    continue
                offset = len(samples) - len(values)
                for j, x in enumerate(values):
                    cum[(a, b)][offset + j] += x * weight
    return samples, cum


def _window_delta(cum: dict, key: tuple, j: int) -> float:
    if key not in cum:
        return 0.0
    return cum[key][j] - (cum[key][j - 1] if j else 0.0)


def reconstruct_match(mi: dict, rng: float = RANGE) -> dict:
    """Contributions au combat fatal de chaque kill de joueur.

    Renvoie {(victime, instant): {"killer", "damage", "heal", "cc", "fight_len", "deaths_in_window",
    "uncertain"}} ; "damage", "heal", "cc" et "uncertain" sont des dictionnaires par coéquipier du tueur. Les kills
    sans échantillon de matrice (après le dernier) ou par un PNJ sont absents.
    """
    team = {p["player_slot"]: p["team"] for p in mi["players"]}
    mp = mi["match_paths"]
    res = mp["x_resolution"]
    paths = {p["player_slot"]: p for p in mp["paths"]}
    pos = {s: ([p["x_min"] + v / res * (p["x_max"] - p["x_min"]) for v in p["x_pos"]],
               [p["y_min"] + v / res * (p["y_max"] - p["y_min"]) for v in p["y_pos"]]) for s, p in paths.items()}
    idx = {p["player_slot"]: indexer(anchors(p, paths[p["player_slot"]]["health"], mi["duration_s"]),
                                     len(paths[p["player_slot"]]["health"]))
           for p in mi["players"] if p["player_slot"] in paths}
    stats = {p["player_slot"]: p["stats"] for p in mi["players"]}

    def max_hp(slot: int, t: int) -> float:
        st = [s for s in stats[slot] if s["time_stamp_s"] <= t] or stats[slot][:1]
        return st[-1]["max_health"] if st else 0.0

    def at(slot: int, t: int) -> tuple[float, float, int, int]:
        i, unc = idx[slot](t)
        return pos[slot][0][i], pos[slot][1][i], paths[slot]["health"][i], unc

    samples, dmg = matrix_windows(mi, "damage")
    _, cc = matrix_windows(mi, "cc")
    _, heal = matrix_windows(mi, "heal")
    heal_cache: dict = {}

    def heal_per_second(tm: int, j: int) -> dict:
        """{(soigneur, allié): {seconde: soins}} pour l'équipe tm dans la tranche j."""
        if (tm, j) not in heal_cache:
            w0 = samples[j - 1] if j else 0
            members = [s for s in team if team[s] == tm and s in idx]
            out = {}
            for h in members:
                for g in members:
                    total = _window_delta(heal, (h, g), j) if g != h else 0.0
                    if total <= 0:
                        continue
                    weights = {}
                    for t in range(w0 + 1, samples[j] + 1):
                        xg, yg, hg, _ = at(g, t)
                        hg_prev = at(g, t - 1)[2]
                        if hg_prev == 0 or hg <= hg_prev:  # réapparition ou pas de gain
                            continue
                        xh, yh, hh, _ = at(h, t)
                        if hh > 0 and math.dist((xh, yh), (xg, yg)) <= rng:
                            weights[t] = (hg - hg_prev) * max_hp(g, t) / 100
                    norm = sum(weights.values())
                    if norm > 0:
                        out[(h, g)] = {t: total * w / norm for t, w in weights.items()}
            heal_cache[tm, j] = out
        return heal_cache[tm, j]

    result = {}
    for p in mi["players"]:
        b = p["player_slot"]
        if b not in idx:
            continue
        deaths = p.get("death_details") or []
        windows = [next((j for j, st in enumerate(samples) if d["game_time_s"] <= st), None) for d in deaths]
        per_window = collections.Counter(windows)
        for d, j in zip(deaths, windows):
            k, t = d["killer_player_slot"], d["game_time_s"]
            if j is None or k not in team or team[k] == team[b]:
                continue
            mates = [a for a in team if team[a] == team[k] and a in idx]
            w0 = samples[j - 1] if j else 0
            fight0 = t - min(math.ceil(d["time_to_kill_s"]) + 1, MAX_FIGHT_S)
            in_window, in_fight, uncertain = collections.Counter(), collections.Counter(), collections.Counter()
            for s in range(w0 + 1, samples[j] + 1):
                xb, yb, hb, _ = at(b, s)
                hb_prev = at(b, s - 1)[2]
                loss = max(hb_prev - hb, 0) * max_hp(b, s) / 100
                if loss <= 0:
                    continue
                for a in mates:
                    xa, ya, ha, unc = at(a, s)
                    if ha == 0 or math.dist((xa, ya), (xb, yb)) > rng:
                        continue
                    in_window[a] += loss
                    if fight0 < s <= t:
                        in_fight[a] += loss
                        uncertain[a] = max(uncertain[a], unc)
            share = {a: in_fight[a] / in_window[a] if in_window[a] > 0 else 0.0 for a in mates}
            healed = collections.Counter()
            for (h, g), per_s in heal_per_second(team[k], j).items():
                for s, x in per_s.items():
                    if fight0 < s <= t:
                        xg, yg, _, _ = at(g, s)
                        xb, yb, _, _ = at(b, s)
                        if math.dist((xg, yg), (xb, yb)) <= rng:  # allié qui combat près de la victime
                            healed[h] += x
            result[(b, t)] = {
                "killer": k,
                "damage": {a: _window_delta(dmg, (a, b), j) * share[a] for a in mates},
                "cc": {a: _window_delta(cc, (a, b), j) * share[a] for a in mates},
                "heal": {a: healed[a] for a in mates},
                "fight_len": t - fight0,
                "deaths_in_window": per_window[j],
                "uncertain": {a: uncertain[a] for a in mates},
            }
    return result


def contribution_shares(kill: dict, heal: bool = True, cc: bool = True) -> dict | None:
    """Part de chaque coéquipier du tueur : dégâts + soins + contrôles convertis en dégâts.

    Une seconde de contrôle (pondérée) vaut une seconde des dégâts de l'équipe sur la victime pendant le combat.
    Renvoie None si personne n'a de contribution reconstituée.
    """
    dps = sum(kill["damage"].values()) / kill["fight_len"] if kill["fight_len"] > 0 else 0.0
    score = {a: kill["damage"][a] + (kill["heal"][a] if heal else 0.0) + (kill["cc"][a] * dps if cc else 0.0)
             for a in kill["damage"]}
    total = sum(score.values())
    return {a: v / total for a, v in score.items()} if total > 0 else None
