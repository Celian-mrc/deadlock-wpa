"""Modèles des objectifs : qui prend le Mid-Boss, et une structure attaquée va-t-elle tomber ?

Appris par objective_study.py (docs/etude-objectifs.md) ; poids dans docs/donnees/modele-objectifs.json. Les deux
servent à la page de revue pour dire ce qui se jouait avant une perte. Régressions logistiques, comme fight_model.py.
"""

import json

import numpy as np

from fight_model import SIDE, _mean, player_state, shapley, sigmoid
from lake import PROJECT_ROOT

WEIGHTS_PATH = PROJECT_ROOT / "docs" / "donnees" / "modele-objectifs.json"
BOSS_CLOSE, BOSS_NEAR, BOSS_LEAD_S = 2500.0, 6000.0, 30
BOSS = ("close", "near", "alive", "health", "souls")
BOSS_FACTORS = {"players": ("close", "near"), "alive": ("alive",), "health": ("health",), "souls": ("souls",)}
REACH, NEAR, FALL_S = 2000.0, 5000.0, 30  # à portée d'une structure ; à proximité ; « tombe dans les 30 s »
STRUCTURE = ("attackers", "defenders", "attackers_near", "defenders_near", "alive", "health_attackers",
             "health_defenders", "souls", "pressure", "walker", "base", "minute", "minute_guardian", "minute_walker")
TIER = {"tier1": 1, "tier2": 2, "barracks": 3}


def boss_features(dist, hp, souls) -> dict:
    dist, hp, souls = np.asarray(dist, float), np.asarray(hp, float), np.asarray(souls, float)
    alive = hp > 0
    close, near = alive & (dist <= BOSS_CLOSE), alive & (dist > BOSS_CLOSE) & (dist <= BOSS_NEAR)
    health = _mean(hp / 100, close | near, 1.0)
    return {"close": (close * SIDE).sum(1), "near": (near * SIDE).sum(1), "alive": (alive * SIDE).sum(1),
            "health": health[0] - health[1], "souls": (souls * SIDE).sum(1) / np.maximum(souls.sum(1), 1),
            "_": {"close": close, "near": near, "alive": alive}}


def structure_features(dist, hp, souls, owner, tier, pressure, t) -> dict:
    """n relevés d'une structure debout. pressure : secondes-attaquants déjà passées à portée."""
    dist, hp, souls = np.asarray(dist, float), np.asarray(hp, float), np.asarray(souls, float)
    owner, tier, minute = np.asarray(owner), np.asarray(tier), np.asarray(t, float) / 600
    ours = (SIDE[None] < 0) == (owner[:, None] == 1)
    alive = hp > 0
    close, near = alive & (dist <= REACH), alive & (dist > REACH) & (dist <= NEAR)
    count = lambda m: m.sum(1).astype(float)
    health = lambda m: (hp / 100 * m).sum(1) / np.maximum(m.sum(1), 1)
    return {"attackers": count(close & ~ours), "defenders": count(close & ours), "attackers_near": count(near & ~ours),
            "defenders_near": count(near & ours), "alive": count(alive & ours) - count(alive & ~ours),
            "health_attackers": health(close & ~ours), "health_defenders": health(close & ours),
            "souls": ((souls * ours).sum(1) - (souls * ~ours).sum(1)) / np.maximum(souls.sum(1), 1),
            "pressure": np.log1p(np.asarray(pressure, float)), "walker": (tier == 2) * 1.0, "base": (tier == 3) * 1.0,
            "minute": minute, "minute_guardian": (tier == 1) * minute, "minute_walker": (tier == 2) * minute}


def load_weights() -> dict | None:
    return json.loads(WEIGHTS_PATH.read_text(encoding="utf-8")) if WEIGHTS_PATH.exists() else None


def _tracks(paths: dict, players: list[dict]):
    order = sorted(players, key=lambda p: ((p.get("team") or 0), p["player_slot"]))
    slots = [p["player_slot"] for p in order]
    if len(slots) != 12 or any(s not in paths for s in slots):
        return None
    n = min(len(paths[s]["x"]) for s in slots)
    return order, slots, *(np.array([np.asarray(paths[s][k], float)[:n] for s in slots]) for k in ("x", "y", "hp"))


def describe_boss(model: dict, paths: dict, players: list[dict], t: int) -> dict | None:
    """Chances de Team0 de prendre le Mid-Boss, BOSS_LEAD_S secondes avant sa mort."""
    tracks = _tracks(paths, players)
    at = int(t) - BOSS_LEAD_S
    if tracks is None or at < 0 or at >= tracks[2].shape[1]:
        return None
    order, slots, X, Y, H = tracks
    souls = [player_state(p, at)[0] for p in order]
    f = boss_features(np.hypot(X[:, at], Y[:, at])[None], H[:, at][None], [souls])
    shown = f.pop("_")
    z = {k: sum(model["boss"][n] * float(f[n][0]) for n in names) for k, names in BOSS_FACTORS.items()}
    counts = lambda m: [int(m[0, :6].sum()), int(m[0, 6:].sum())]
    return {"t": at, "p": sigmoid(sum(z.values())), "shares": shapley(z), "close": counts(shown["close"]),
            "near": counts(shown["near"]), "alive": counts(shown["alive"])}


def describe_structure(model: dict, paths: dict, players: list[dict], x: float, y: float, owner: int, category: str,
                       fall: int, private: bool = False) -> dict | None:
    """Risque que la structure tombe dans les FALL_S secondes, au premier instant où un attaquant est à portée dans
    les FALL_S secondes qui précèdent sa chute, et le même risque avec un défenseur de plus. private : partie privée, où les
    structures tombent plus souvent que dans les parties classées."""
    tracks = _tracks(paths, players)
    if tracks is None or category not in TIER:
        return None
    order, slots, X, Y, H = tracks
    end = min(int(fall), X.shape[1])
    dist = np.hypot(X[:, :end] - x, Y[:, :end] - y)
    attack = np.array([(p.get("team") or 0) != owner for p in order])
    here = (dist <= REACH) & (H[:, :end] > 0)
    seen = [t for t in range(max(int(fall) - FALL_S, 0), end) if here[attack, t].any()]
    if not seen:
        return None
    at = seen[0]
    f = structure_features(dist[:, at][None], H[:, at][None], [[player_state(p, at)[0] for p in order]], [owner],
                           [TIER[category]], [here[attack, :at + 1].sum()], [at])
    row = {k: float(v[0]) for k, v in f.items()}
    def risk(r):
        return sigmoid(model["structure"]["constant"] + private * model["structure"].get("private", 0.0) + sum(model["structure"][k] * r[k] for k in STRUCTURE))
    helped = {**row, "defenders": row["defenders"] + 1, "defenders_near": max(row["defenders_near"] - 1, 0),
              "health_defenders": row["health_defenders"] if row["defenders"] else 1.0}
    return {"t": at, "p": risk(row), "helped": risk(helped), "attackers": int(row["attackers"]), "defenders": int(row["defenders"]),
            "defenders_near": int(row["defenders_near"])}
