"""Modèle de combat : les chances de gagner un combat d'après sa situation, et ce que pèse chaque facteur.

Appris par fight_study.py sur les combats des parties classées (docs/etude-combats.md) ; les poids sont dans
docs/donnees/modele-combat.json. La page de revue (match_review.py) lit ces poids : elle n'appelle aucun service.

Deux instants :
- « avant », BEFORE_S secondes avant la première mort : joueurs proches, vie, souls, ultis prêts (avec la démo) ;
- « après », à la première mort : les mêmes positions et souls, le nombre de joueurs en vie et l'équipe
  qui a fait le premier kill.

Tout est écrit en écart Team0 - Team1, sans constante : échanger les équipes échange les chances. Le centre du combat
est le milieu entre le premier tueur et sa victime. Compter autour de la seule victime fausserait l'écart de joueurs :
on meurt plus souvent près des siens ou près des adversaires.
"""

import json
import math
from itertools import combinations

from lake import PROJECT_ROOT

WEIGHTS_PATH = PROJECT_ROOT / "docs" / "donnees" / "modele-combat.json"
BEFORE_S = 10
CLOSE, NEAR = 1500.0, 5000.0  # joueur « sur place », joueur « à proximité » (unités du jeu)
# Facteur affiché -> variables du modèle
FACTORS = {"players": ("close", "near"), "health": ("health",), "souls": ("souls", "souls_minute"), "ults": ("ults",)}
BEFORE = ("close", "near", "health", "souls", "souls_minute")
AFTER = ("close", "near", "souls", "souls_minute", "alive", "first")


def _at(path: dict, t: int):
    i = max(0, min(int(t), len(path["x"]) - 1))
    return float(path["x"][i]), float(path["y"][i]), float(path["hp"][i])


def souls_at(rows: list[tuple], t: float) -> float:
    """Souls au dernier relevé de Valve strictement avant t (un relevé postérieur contiendrait l'issue du combat)."""
    best = 0
    for sec, value in rows:
        if sec >= t:
            break
        best = value
    return best


def situation(paths: dict, team_of: dict[int, int], souls: dict[int, list[tuple]], victim: int, killer: int | None,
              first: int, t: int) -> dict | None:
    """État du combat à l'instant t (first : la première mort). None si une trajectoire manque."""
    if any(s not in paths or not len(paths[s]["x"]) for s in team_of):
        return None
    pos = {s: _at(paths[s], t) for s in team_of}
    a, b = pos[victim], pos[killer if killer in pos else victim]
    cx, cy = (a[0] + b[0]) / 2, (a[1] + b[1]) / 2
    close, near, health, alive, total = [[], []], [[], []], [0.0, 0.0], [0, 0], [0.0, 0.0]
    for s, team in sorted(team_of.items()):
        x, y, hp = pos[s]
        total[team] += souls_at(souls.get(s) or [], first)
        if hp <= 0:
            continue
        alive[team] += 1
        d = math.hypot(x - cx, y - cy)
        if d <= CLOSE:
            close[team].append(s)
        elif d <= NEAR:
            near[team].append(s)
        if d <= NEAR:
            health[team] += hp / 100
    counts = [len(close[k]) + len(near[k]) for k in (0, 1)]
    mean = [health[k] / counts[k] if counts[k] else 0.0 for k in (0, 1)]
    share = (total[0] - total[1]) / max(sum(total), 1.0)
    return {"close": close, "near": near, "health": mean, "souls": total, "alive": alive,
            "x": {"close": len(close[0]) - len(close[1]), "near": len(near[0]) - len(near[1]),
                  "health": mean[0] - mean[1], "souls": share, "souls_minute": share * first / 1200,
                  "alive": alive[0] - alive[1],
                  "first": 1 if team_of[victim] == 1 else -1}}


def load_weights() -> dict | None:
    return json.loads(WEIGHTS_PATH.read_text(encoding="utf-8")) if WEIGHTS_PATH.exists() else None


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-max(min(z, 35.0), -35.0)))


def score(weights: dict, x: dict) -> float:
    return sigmoid(sum(w * x[k] for k, w in weights.items() if k in x))


def shares(weights: dict, x: dict) -> dict[str, float]:
    """Ce que chaque facteur ajoute ou retire à 50 % (valeurs de Shapley) : la somme redonne la chance moins 50 %."""
    z = {f: sum(weights[k] * x[k] for k in keys if k in weights and k in x) for f, keys in FACTORS.items()}
    names = [f for f, keys in FACTORS.items() if any(k in weights and k in x for k in keys)]
    n, out = len(names), {}
    for f in names:
        others, value = [g for g in names if g != f], 0.0
        for size in range(n):
            weight = math.factorial(size) * math.factorial(n - size - 1) / math.factorial(n)
            for group in combinations(others, size):
                base = sum(z[g] for g in group)
                value += weight * (sigmoid(base + z[f]) - sigmoid(base))
        out[f] = round(value, 4) + 0.0  # + 0.0 : jamais de « -0 »
    return out


def describe(weights: dict, paths: dict, team_of: dict[int, int], souls: dict[int, list[tuple]], kill: dict,
             ult_ready=None) -> dict | None:
    """Pour la page : chances de Team0 avant et après la première mort, poids des facteurs et joueurs sur place.
    ult_ready : fonction (joueur, instant) -> bool ou None, quand la démo existe."""
    first = kill["t"]
    before = situation(paths, team_of, souls, kill["victim"], kill["killer"], first, max(first - BEFORE_S, 0))
    after = situation(paths, team_of, souls, kill["victim"], kill["killer"], first, first)
    # Joueurs sur place à la première mort, victime comprise.
    there = situation(paths, team_of, souls, kill["victim"], kill["killer"], first, max(first - 1, 0))
    if before is None:
        return None
    x, ults = dict(before["x"]), None
    if ult_ready is not None:
        ready = [[s for s in before["close"][k] + before["near"][k] if ult_ready(s, first - BEFORE_S)] for k in (0, 1)]
        ults = [len(r) for r in ready]
        x["ults"] = ults[0] - ults[1]
    return {"before": score(weights["before"], x), "after": score(weights["after"], after["x"]),
            "shares": shares(weights["before"], x), "t": first,
            "close": [len(c) for c in before["close"]], "near": [len(c) for c in before["near"]],
            "health": [round(h, 3) for h in before["health"]], "souls": [round(v) for v in before["souls"]],
            "ults": ults, "there": there["close"]}
