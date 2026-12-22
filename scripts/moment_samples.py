"""Mesures pour les modèles de la revue : combats, Mid-Boss et structures attaquées, lus dans les métadonnées.

Une passe sur les parties, gardée dans data/joueurs/combats/<nom>.npz (local). Chaque ligne donne, pour les 12
joueurs (Team0 puis Team1), leur distance au lieu de l'action et leur vie à plusieurs instants, et ce que Valve ou les
achats disent d'eux juste avant : souls, objets, tirs. Les études (fight_study.py, objective_study.py) en tirent leurs
variables ; rien ici ne connaît l'issue sauf les colonnes prévues pour cela.
"""

import gzip
import json
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

import review_moments as rm
from fight_model import OFFSETS, player_state
from lake import data_dir
from match_metadata import load_raw
from objective_model import FALL_S, REACH, TIER

WORKERS = 8
BOSS_OFFSETS = (-45, -30, -20, -15, -10)  # instants avant la mort du Mid-Boss
STEP_S = 10                               # structures : un relevé toutes les 10 s


def distances(X, Y, H, t: int, x: float, y: float) -> tuple[np.ndarray, np.ndarray]:
    t = max(0, min(int(t), X.shape[1] - 1))
    return np.hypot(X[:, t] - x, Y[:, t] - y), H[:, t]


def samples(path: str) -> dict | None:
    from match_review import load_map_assets, world_paths  # import tardif : lourd
    mi = load_raw(Path(path))
    end = mi["duration_s"]
    paths = world_paths(mi, end)
    players = sorted(mi["players"], key=lambda p: ((p.get("team") or 0), p["player_slot"]))
    if len(players) != 12 or len(paths) != 12 or sum(p.get("team") or 0 for p in players) != 6:
        return None
    slots = [p["player_slot"] for p in players]
    index = {s: i for i, s in enumerate(slots)}
    X, Y, H = (np.array([paths[s][k][:end] for s in slots], float) for k in ("x", "y", "hp"))
    deaths = sorted((d["game_time_s"], p["player_slot"], d.get("killer_player_slot"), d["death_duration_s"])
                    for p in players for d in p.get("death_details") or [])
    kills = rm.match_kills(deaths, {}, None, {}, paths)
    team = np.array([0] * 6 + [1] * 6)
    demo, replay = data_dir() / "reviews" / "demos" / f"{mi['match_id']}.json.gz", None
    if demo.exists():
        replay = rm.Replay(json.loads(gzip.decompress(demo.read_bytes())), {p["hero_id"]: p["player_slot"] for p in players},
                           {s: int(team[i]) for s, i in index.items()})
    out = {k: [] for k in ("f_meta", "f_dist", "f_hp", "f_dead", "f_state", "f_ult", "b_meta", "b_dist", "b_hp", "b_state",
                           "s_meta", "s_dist", "s_hp", "s_state")}
    base = [mi["match_id"], mi["start_time"]]
    heroes = [p["hero_id"] for p in players]
    for g in rm.group_kills(kills):
        first, last = kills[g[0]]["t"], kills[g[-1]]["t"]
        if len(g) < 2 or first >= end or first < 35:
            continue
        victim = index[kills[g[0]]["victim"]]
        killer = index.get(kills[g[0]]["killer"], victim)
        lost = [sum(team[index[kills[i]["victim"]]] == k for i in g) for k in (0, 1)]
        D, P, N = [], [], []
        for o in OFFSETS:
            c = min(first + o, first - 1)  # après la première mort, le centre ne bouge plus
            d, h = distances(X, Y, H, first + o, (X[victim, c] + X[killer, c]) / 2, (Y[victim, c] + Y[killer, c]) / 2)
            D.append(d), P.append(h)
            N.append([sum(kills[i]["t"] <= first + o and team[index[kills[i]["victim"]]] == k for i in g) for k in (0, 1)])
        out["f_meta"].append([*base, first, last, *lost, victim, killer, *heroes])
        out["f_dist"].append(D), out["f_hp"].append(P), out["f_dead"].append(N)
        out["f_state"].append([player_state(p, first - 30) for p in players])
        out["f_ult"].append([[-1 if replay is None or (r := replay.ult_ready(s, first + o)) is None else int(r) for s in slots] for o in OFFSETS])
    for b in mi.get("mid_boss") or []:
        t = b.get("destroyed_time_s") or 0
        if not 60 < t < end:
            continue
        rows = [distances(X, Y, H, t + o, 0.0, 0.0) for o in BOSS_OFFSETS]
        out["b_meta"].append([*base, t, b.get("team_killed") or 0, *heroes])
        out["b_dist"].append([r[0] for r in rows]), out["b_hp"].append([r[1] for r in rows])
        out["b_state"].append([player_state(p, t - 45) for p in players])
    # Structures : chaque relevé où au moins un attaquant vivant est à portée d'une structure debout.
    import match_review as mr
    con = mr.silver_from_metadata(mi)
    gone = {(o, c, l): t for o, c, l, t in ((int(o[-1]), c, rm.LANE_OF_OBJECTIVE.get(n[-1]), t) for n, c, o, t in con.execute(
        "SELECT objective, category, owner_team, destroyed_time_s FROM objectives WHERE destroyed_time_s IS NOT NULL "
        "AND owner_team IN ('Team0', 'Team1')").fetchall())}
    con.close()
    assets = load_map_assets()
    for st in assets["structures"]:
        lane = rm.LANE_OF_OBJECTIVE.get(str(st["lane"]))
        if st["category"] not in TIER or lane is None:
            continue
        x, y = (st["rel"][0] - 0.5) * 2 * assets["radius"], (0.5 - st["rel"][1]) * 2 * assets["radius"]
        fall = gone.get((st["owner"], st["category"], lane), 10 ** 6)
        atk, dist = team != st["owner"], np.hypot(X - x, Y - y)
        near = (dist <= REACH) & (H > 0)
        pressure = np.cumsum(near[atk].sum(0))  # secondes-attaquants déjà passées sous la structure
        offset = 3 + (mi["match_id"] + st["owner"]) % STEP_S
        for t in range(120 + offset, min(end, fall), STEP_S):
            if near[atk, t].any():
                out["s_meta"].append([*base, t, st["owner"], TIER[st["category"]], pressure[t], int(fall <= t + FALL_S), fall if fall < 10 ** 6 else -1])
                out["s_dist"].append(dist[:, t]), out["s_hp"].append(H[:, t])
                out["s_state"].append([sum(player_state(p, t)[:1]) for p in players])
    return {k: np.array(v, np.int64 if k.endswith("meta") else np.float32) for k, v in out.items() if v}


def _safe(path: str):
    try:
        return samples(path)
    except (Exception, SystemExit) as exc:  # une partie illisible est comptée, pas fatale
        return f"{type(exc).__name__}: {exc}"


def collect(files: list[Path], cache: Path) -> dict[str, np.ndarray]:
    with ProcessPoolExecutor(WORKERS) as pool:
        parts = list(pool.map(_safe, map(str, files), chunksize=10))
    errors = [p for p in parts if isinstance(p, str)]
    parts = [p for p in parts if isinstance(p, dict)]
    print(f"{len(parts)} parties lues sur {len(files)}" + (f" ; première erreur : {errors[0][:150]}" if errors else ""))
    data = {k: np.concatenate([p[k] for p in parts if k in p]) for k in {k for p in parts for k in p}}
    cache.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(cache, **data)
    return data


def cached(folder: Path, name: str, refresh: bool = False) -> dict[str, np.ndarray]:
    cache = data_dir() / "combats" / f"{name}.npz"
    if refresh or not cache.exists():
        return collect(sorted(folder.glob("*.meta.raw")), cache)
    with np.load(cache) as z:
        return {k: z[k] for k in z.files}
