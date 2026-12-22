"""Modèle de combat : les chances de gagner un combat, seconde par seconde, et ce que pèse chaque facteur.

Appris par fight_study.py sur les combats des parties classées (docs/etude-combats.md) ; les poids sont dans
docs/donnees/modele-combat.json. La page de revue (match_review.py) lit ces poids : elle n'appelle aucun service.

Un jeu de poids par instant, de 30 s avant la première mort à 20 s après ; entre deux instants, on interpole. Tout est
écrit en écart Team0 - Team1, sans constante : échanger les équipes échange les chances. Le centre du combat est le
milieu entre le premier tueur et sa victime ; compter autour de la seule victime fausserait l'écart de joueurs.
Les souls, les objets et la précision sont ceux d'avant le combat : ses propres gains n'entrent pas dans ses chances.
features() sert à l'apprentissage comme à la page.
"""

import csv
import json
import math
from functools import lru_cache
from itertools import combinations

import numpy as np

from lake import PROJECT_ROOT, REFERENCE_DIR

WEIGHTS_PATH = PROJECT_ROOT / "docs" / "donnees" / "modele-combat.json"
PRECISION_PATH = PROJECT_ROOT / "docs" / "donnees" / "precision-heros.csv"
OFFSETS = (-30, -25, -20, -15, -10, -5, -2, 0, 3, 6, 10, 15, 20)  # instants appris, autour de la première mort
BEFORE_S, LEAD_S = 10, 30     # « avant » le combat ; début de la courbe
TURN_S, TURN_END_S = 10, 5    # moment où le combat bascule : voir turn()
CLOSE, NEAR = 1500.0, 5000.0  # joueur « sur place », joueur « à proximité » (unités du jeu)
NEAR_HERO = 0.6               # un héros à proximité compte 0,6 fois un héros sur place
MIN_SHOTS = 60                # précision d'un joueur : à partir de 60 tirs dans la partie
# Facteur affiché -> variables du modèle
FACTORS = {"players": ("close", "near"), "spacing": ("spread",), "health": ("health",),
           "souls": ("souls", "souls_minute", "invest", "invest_minute"), "aim": ("aim",), "heroes": ("hero",),
           "ults": ("ults",), "deaths": ("deaths",)}
NAMES = ("close", "near", "spread", "health", "souls", "souls_minute", "invest", "invest_minute", "aim", "hero", "deaths")
STAT_KEYS = ("shots_hit", "shots_missed")
SIDE = np.r_[np.ones(6), -np.ones(6)]


@lru_cache(maxsize=1)
def item_costs() -> dict[int, int]:
    with (REFERENCE_DIR / "items.csv").open(encoding="utf-8", newline="") as f:
        return {int(r["item_id"]): int(float(r["cost"])) for r in csv.DictReader(f)
                if r["cost"] and r["slot"] in ("weapon", "vitality", "spirit")}


@lru_cache(maxsize=1)
def usual_accuracy() -> dict[int, float]:
    with PRECISION_PATH.open(encoding="utf-8", newline="") as f:
        return {int(r["hero_id"]): float(r["precision_mediane"]) for r in csv.DictReader(f) if r["precision_mediane"]}


def player_state(p: dict, t: float) -> list[float]:
    """Avant l'instant t : souls au dernier relevé de Valve, souls en objets portés (l'achat est daté à la seconde),
    tirs touchés et manqués."""
    last = {}
    for r in p.get("stats") or []:
        if r["time_stamp_s"] >= t:
            break
        last = r
    items = sum(item_costs().get(i["item_id"], 0) for i in p.get("items") or []
                if i["game_time_s"] < t and not 0 < (i.get("sold_time_s") or 0) <= t)
    return [last.get("net_worth") or 0, items, *(last.get(k) or 0 for k in STAT_KEYS)]


def aim_gap(state: np.ndarray, heroes: np.ndarray) -> np.ndarray:
    """Précision de chaque joueur moins celle qui est habituelle pour son héros (0 sous MIN_SHOTS tirs)."""
    usual = usual_accuracy()
    shots = state[..., 2] + state[..., 3]
    typical = np.vectorize(lambda h: usual.get(int(h), 0.5), otypes=[float])(heroes)
    return np.where(shots >= MIN_SHOTS, state[..., 2] / np.maximum(shots, 1) - typical, 0.0)


def _mean(values, mask, empty: float = 0.0):
    """Moyenne par équipe des joueurs retenus ; `empty` pour une équipe qui n'a personne (son absence compte déjà
    dans l'écart de joueurs)."""
    return [np.where(mask[:, s].any(1), (values * mask)[:, s].sum(1) / np.maximum(mask[:, s].sum(1), 1), empty)
            for s in (slice(0, 6), slice(6, 12))]


def features(dist, hp, state, heroes, first, dead, hero_weights: dict[int, float] | None = None) -> dict[str, np.ndarray]:
    """Variables de n situations, 12 joueurs chacune (Team0 puis Team1). dist, hp (0-100) : [n, 12] ; state :
    [n, 12, 4] (player_state) ; heroes : [n, 12] ; first : instant de la première mort [n] ; dead : morts dans le
    combat [n, 2]. Rend aussi, sous « _ », ce que la page affiche."""
    dist, hp, state, heroes = np.asarray(dist, float), np.asarray(hp, float), np.asarray(state, float), np.asarray(heroes)
    alive = hp > 0
    close, near = alive & (dist <= CLOSE), alive & (dist > CLOSE) & (dist <= NEAR)
    here, minute = close | near, np.asarray(first, float) / 1200
    health, spread = _mean(hp / 100, here, 1.0), _mean(np.minimum(dist, NEAR) / 1000, here, NEAR / 1000)
    aim = _mean(aim_gap(state, heroes), here)
    out = {"close": (close * SIDE).sum(1), "near": (near * SIDE).sum(1), "spread": spread[0] - spread[1],
           "health": health[0] - health[1], "aim": aim[0] - aim[1]}
    for key, col in (("souls", 0), ("invest", 1)):
        out[key] = (state[..., col] * SIDE).sum(1) / np.maximum(state[..., col].sum(1), 1)
        out[f"{key}_minute"] = out[key] * minute
    weight = (close + NEAR_HERO * near) * SIDE
    values = np.vectorize(lambda h: (hero_weights or {}).get(int(h), 0.0), otypes=[float])(heroes)
    out["hero"] = (weight * values).sum(1)
    dead = np.asarray(dead, float)
    out["deaths"] = dead[:, 1] - dead[:, 0]
    out["_"] = {"close": close, "near": near, "health": health, "spread": spread, "aim": aim, "weight": weight}
    return out


def load_weights() -> dict | None:
    return json.loads(WEIGHTS_PATH.read_text(encoding="utf-8")) if WEIGHTS_PATH.exists() else None


def weights_at(model: dict, offset: float) -> dict[str, float]:
    """Poids à un instant : interpolés entre deux instants appris, sans mélanger avant et après la première mort."""
    offsets = [o for o in model["offsets"] if (o >= 0) == (offset >= 0)]
    rows = [model["weights"][model["offsets"].index(o)] for o in offsets]
    return {k: float(np.interp(offset, offsets, [r.get(k, 0.0) for r in rows])) for k in (*NAMES, "ults")}


def sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-max(min(z, 35.0), -35.0)))


def score(weights: dict, x: dict) -> float:
    return sigmoid(sum(w * x[k] for k, w in weights.items() if k in x))


def parts(weights: dict, x: dict) -> dict[str, float]:
    """Part de chaque facteur dans le score, avant passage en probabilité."""
    return {f: sum(weights[k] * x[k] for k in keys if k in weights and k in x) for f, keys in FACTORS.items()
            if any(k in weights and k in x for k in keys)}


def shapley(z: dict[str, float], base: float = 0.0) -> dict[str, float]:
    """Ce que chaque facteur ajoute ou retire aux chances (valeurs de Shapley) : la somme redonne l'écart total."""
    names, out = [f for f in z if z[f]], {f: 0.0 for f in z}
    n = len(names)
    for f in names:
        others, value = [g for g in names if g != f], 0.0
        for size in range(n):
            weight = math.factorial(size) * math.factorial(n - size - 1) / math.factorial(n)
            for group in combinations(others, size):
                start = base + sum(z[g] for g in group)
                value += weight * (sigmoid(start + z[f]) - sigmoid(start))
        out[f] = round(value, 4) + 0.0  # + 0.0 : jamais de « -0 »
    return out


def shares(weights: dict, x: dict) -> dict[str, float]:
    return shapley(parts(weights, x))


def describe(model: dict, paths: dict, players: list[dict], kills: list[dict], ult_ready=None) -> dict | None:
    """Pour la page : chances de Team0 à chaque seconde, poids des facteurs, et le moment où le combat bascule.
    players : lignes de Valve ; kills : morts du combat, dans l'ordre ; ult_ready : (joueur, instant) -> bool ou None."""
    order = sorted(players, key=lambda p: ((p.get("team") or 0), p["player_slot"]))
    slots = [p["player_slot"] for p in order]
    if len(slots) != 12 or any(s not in paths or not len(paths[s]["x"]) for s in slots):
        return None
    index, first, last = {s: i for i, s in enumerate(slots)}, int(kills[0]["t"]), int(kills[-1]["t"])
    n = min(len(paths[s]["x"]) for s in slots)
    victim = index[kills[0]["victim"]]
    killer = index.get(kills[0]["killer"], victim)
    times = list(range(max(first - LEAD_S, 0), max(last, first + 1)))
    at = np.clip(times, 0, n - 1)
    X, Y, H = (np.array([np.asarray(paths[s][k], float)[:n] for s in slots]) for k in ("x", "y", "hp"))
    c = np.clip(np.minimum(times, first - 1), 0, n - 1)
    cx, cy = (X[victim, c] + X[killer, c]) / 2, (Y[victim, c] + Y[killer, c]) / 2
    dist, hp = np.hypot(X[:, at] - cx, Y[:, at] - cy).T, H[:, at].T
    dead = [[sum(k["t"] <= t and index[k["victim"]] // 6 == side for k in kills) for side in (0, 1)] for t in times]
    state = np.array([player_state(p, first - LEAD_S) for p in order])
    heroes = np.array([p["hero_id"] for p in order])
    rows = len(times)
    f = features(dist, hp, np.repeat(state[None], rows, 0), np.repeat(heroes[None], rows, 0), np.full(rows, first), dead,
                 {int(h): w for h, w in model["heroes"].items()})
    shown = f.pop("_")
    xs, zs, ready = [], [], []
    for i, t in enumerate(times):
        x = {k: float(v[i]) for k, v in f.items()}
        ready.append(None)
        if ult_ready is not None:
            have = [[s for s in slots[k * 6:k * 6 + 6] if (shown["close"] | shown["near"])[i, index[s]] and ult_ready(s, t)] for k in (0, 1)]
            ready[-1] = [len(h) for h in have]
            x["ults"] = len(have[0]) - len(have[1])
        xs.append(x)
        zs.append(parts(weights_at(model, t - first), x))
    curve = [sigmoid(sum(z.values())) for z in zs]
    b, d = times.index(max(first - BEFORE_S, 0)), times.index(first)
    j = max(d - 1, 0)
    side = lambda mask, k: [slots[s] for s in range(k * 6, k * 6 + 6) if mask[s]]
    counts = lambda mask: [int(mask[:6].sum()), int(mask[6:].sum())]
    pair = lambda key, i, r=3: [round(float(v[i]), r) for v in shown[key]]
    z = {k: v for k, v in zs[b].items() if k != "deaths"}
    return {"t": first, "start": times[0], "curve": [round(p, 4) for p in curve], "before": curve[b], "after": curve[d],
            "shares": shapley(z), "close": counts(shown["close"][b]), "near": counts(shown["near"][b]),
            "health": pair("health", b), "spread": pair("spread", b), "aim": pair("aim", b),
            "souls": [round(float(state[k * 6:k * 6 + 6, 0].sum())) for k in (0, 1)],
            "invest": [round(float(state[k * 6:k * 6 + 6, 1].sum())) for k in (0, 1)],
            "ults": ready[b], "there": [side(shown["close"][j], k) for k in (0, 1)],
            "turn": turn(times[:max(d - TURN_END_S, 0) + 1], zs[:max(d - TURN_END_S, 0) + 1], shown["close"] | shown["near"], slots)}


def turn(times: list[int], zs: list[dict], here: np.ndarray, slots: list[int]) -> dict | None:
    """Le plus grand mouvement des chances jusqu'à TURN_END_S secondes avant la première mort (ensuite, la vie de la
    victime s'effondre : c'est déjà le kill). C'est la fenêtre de TURN_S secondes au plus où elles
    changent le plus, ce qui les a fait bouger, et qui est arrivé ou parti à ce moment-là."""
    p = [sigmoid(sum(z.values())) for z in zs]
    pairs = [(abs(p[j] - p[i]), -(j - i), i, j) for i in range(len(p)) for j in range(i + 1, min(i + TURN_S, len(p) - 1) + 1)]
    if not pairs:
        return None
    _, _, i, j = max(pairs)
    delta = {k: zs[j][k] - zs[i][k] for k in zs[i]}
    side = lambda mask, k: [slots[s] for s in range(k * 6, k * 6 + 6) if mask[s]]
    return {"from": times[i], "to": times[j], "p": [round(p[i], 4), round(p[j], 4)],
            "shares": shapley(delta, sum(zs[i].values())),
            "joined": [side(here[j] & ~here[i], k) for k in (0, 1)], "left": [side(here[i] & ~here[j], k) for k in (0, 1)]}

