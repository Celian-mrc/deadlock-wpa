"""Rapport d'équipe : ce qui se répète sur plusieurs matchs d'une même équipe (page HTML autonome).

Chaque match passe par les mêmes calculs que la revue (probabilité de victoire, modèle de combat), sans démo. Une
habitude est une mesure par match. Elle est comparée à celle d'autres équipes à résultat égal : autant de victoires
et de défaites. Une équipe qui gagne souvent a sinon de bons chiffres partout.

    python scripts/team_report.py MATCH1 MATCH2 ... --compte ID --noms Equipe Adversaire
    python scripts/team_report.py --reference DOSSIER   # refait la référence (parties privées .meta.raw), 3 min

La référence, docs/donnees/reference-equipes.json, ne contient que des moyennes et des écarts-types.
"""

import argparse
import json
import math
import time
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import numpy as np

import fight_model
import match_review as mr
from lake import PROJECT_ROOT, utf8_output
from match_metadata import load_raw

REFERENCE_PATH = PROJECT_ROOT / "docs" / "donnees" / "reference-equipes.json"
TEMPLATE_PATH = PROJECT_ROOT / "templates" / "team.html"
WORKERS = 8
AFTER_FIGHT_S = 60   # une structure perdue dans la minute qui suit un combat perdu est comptée avec ce combat
BEFORE_LOSS_S = 30   # morts qui précèdent une structure perdue
SOULS_AT_S = 600
CLEAR_Z = 2.58       # écart jugé net : moins de 1 chance sur 100 avec des équipes tirées au hasard


def _mean(values):
    values = [v for v in values if v is not None]
    return sum(values) / len(values) if values else None


def side_measures(moments: dict, bosses: list[tuple], team_of: dict[int, int], souls: dict, end_t: int, me: int) -> dict:
    """Mesures d'une équipe dans un match, et les moments qui les expliquent."""
    sign, them = (1 if me == 0 else -1), 1 - me
    kills = moments["kills"]
    fights = [f for f in moments["fights"] if f["model"]]
    big = {f["id"] for f in moments["fights"] if len(f["kills"]) >= 2}
    odds = [f["model"]["before"] if me == 0 else 1 - f["model"]["before"] for f in fights]
    result = [0.5 if f["deaths"][0] == f["deaths"][1] else float(f["deaths"][them] > f["deaths"][me]) for f in fights]
    there = [(len(f["model"]["there"][me]), len(f["model"]["there"][them])) for f in fights]
    late = [[(s, d) for s, d in f["joined"] if team_of[s] == me] for f in fights]
    first = [kills[f["kills"][0]]["victim"] for f in fights]
    alone = [k for k in kills if team_of[k["victim"]] == me and k.get("fight") not in big
             and k["ally_distance"] is not None and k["ally_distance"] > mr.review_moments.ALONE_DISTANCE]
    lost = [f for f, r in zip(fights, result) if r == 0]
    structures = [s for s in moments["structures"] if s["owner"] == me and s["category"] != "core" and s["d0"] is not None
                  and not any(f["start"] <= s["t"] <= f["end"] + AFTER_FIGHT_S for f in lost)]
    dead_before = [any(team_of[k["victim"]] == me and 0 <= s["t"] - k["t"] < BEFORE_LOSS_S for k in kills) for s in structures]
    cost = lambda rows: sum(min(sign * (r["d0"] or 0), 0) for r in rows)
    totals = [sum(fight_model.souls_at(souls[s], SOULS_AT_S) for s in team_of if team_of[s] == k) for k in (me, them)]
    minutes = end_t / 60
    share = lambda k: _mean([sign * f["model"]["shares"][k] for f in fights])
    phase = lambda lo, hi: _mean([r - o for f, r, o in zip(fights, result, odds) if lo <= f["model"]["t"] < hi])
    values = {
        "odds": _mean(odds), "execution": _mean([r - o for r, o in zip(result, odds)]),
        "execution_early": phase(0, 600), "execution_mid": phase(600, 1200), "execution_late": phase(1200, 1e9),
        "players": share("players"), "health": share("health"), "souls": share("souls"),
        "outnumbered": _mean([float(a < b) for a, b in there]), "late": _mean([len(x) for x in late]),
        "first_death": _mean([float(team_of[v] == me) for v in first]),
        "alone": 10 * len(alone) / minutes, "undefended": _mean([1 - float(d) for d in dead_before]),
        "midboss": _mean([float(k == me) for _, k in bosses]),
        "lead10": (totals[0] - totals[1]) / max(sum(totals), 1) if end_t > SOULS_AT_S else None,
        "cost_fights": cost(lost) , "cost_alone": cost(alone), "cost_structures": cost(structures)}
    rows = [{"id": f["id"], "t": f["model"]["t"], "odds": o, "won": r, "d0": sign * (f["d0"] or 0), "there": list(n),
             "late": x, "first": v if team_of[v] == me else None, "deaths": [f["deaths"][me], f["deaths"][them]]}
            for f, o, r, n, x, v in zip(fights, odds, result, there, late, first)]
    return {"values": values, "fights": rows, "alone": [[k["t"], k["victim"], sign * (k["d0"] or 0)] for k in alone],
            "structures": [[s["t"], s["category"], s["lane"], sign * s["d0"], d] for s, d in zip(structures, dead_before)],
            "bosses": [[t, int(k == me)] for t, k in bosses]}


def measure(mi: dict) -> dict:
    """Mesures des deux équipes d'un match (métadonnées seules)."""
    con = mr.silver_from_metadata(mi)
    mr.compute_review_tables(con, mi, mr.load_wpa_model())
    end_t = int(con.execute("SELECT end_t FROM wpa_scope").fetchone()[0])
    world = mr.world_paths(mi, mi["duration_s"])
    lanes = (mr.load_map_assets() or {}).get("lanes") or []
    moments = mr.match_moments(con, mi, world, lanes)
    team_of = {s: int(t[-1]) for s, t in con.execute("SELECT player_slot, team FROM players").fetchall()}
    souls = {q["player_slot"]: [(r["time_stamp_s"], r.get("net_worth") or 0) for r in q.get("stats") or []] for q in mi["players"]}
    bosses = [(t, int(k[-1])) for t, k in con.execute(
        "SELECT t, team_killed FROM mid_boss WHERE team_killed IS NOT NULL ORDER BY t").fetchall()]
    won0 = bool(con.execute("SELECT team0_won FROM wpa_scope").fetchone()[0])
    sides = [side_measures(moments, bosses, team_of, souls, end_t, k) | {"won": won0 == (k == 0)} for k in (0, 1)]
    credits = dict(con.execute("SELECT player_slot, sum(wpa) FROM review_credits GROUP BY 1").fetchall())
    con.close()
    return {"sides": sides, "credits": credits, "team_of": team_of, "end_t": end_t}


def reference_rows(path: str) -> list[dict]:
    try:
        return [{"won": s["won"], **s["values"]} for s in measure(load_raw(Path(path)))["sides"]]
    except (SystemExit, Exception) as exc:  # une partie illisible n'arrête pas la référence ; elle est comptée
        return [{"error": f"{type(exc).__name__}: {exc}"}]


def build_reference(folder: Path) -> dict:
    """Moyenne et écart-type de chaque mesure, séparément pour les équipes gagnantes et perdantes."""
    files = sorted(folder.glob("*.meta.raw"))
    with ProcessPoolExecutor(WORKERS) as pool:
        rows = [r for part in pool.map(reference_rows, map(str, files), chunksize=8) for r in part]
    errors = [r["error"] for r in rows if "error" in r]
    rows = [r for r in rows if "error" not in r]
    if errors:
        print(f"{len(errors)} parties illisibles, dont : {errors[0][:120]}")
    if not rows:
        raise SystemExit(f"Aucune partie lisible dans {folder}.")
    out = {"matches": len(rows) // 2, "measures": {}}
    for key in (k for k in rows[0] if k != "won"):
        for won in (True, False):
            v = np.array([r[key] for r in rows if r["won"] == won and r[key] is not None], float)
            out["measures"].setdefault(key, {})["won" if won else "lost"] = [round(float(v.mean()), 5), round(float(v.std(ddof=1)), 5)]
    return out


def compare(sides: list[dict], reference: dict) -> dict:
    """Chaque mesure de l'équipe face à la référence, avec autant de victoires et de défaites que l'équipe.
    z : écart divisé par ce que donne le hasard en tirant autant de matchs d'autres équipes."""
    out = {}
    for key, ref in reference["measures"].items():
        known = [(s["values"][key], ref["won" if s["won"] else "lost"]) for s in sides if s["values"][key] is not None]
        if not known:
            continue
        n = len(known)
        value, base = sum(v for v, _ in known) / n, sum(r[0] for _, r in known) / n
        noise = math.sqrt(sum(r[1] ** 2 for _, r in known)) / n
        z = (value - base) / noise if noise else 0.0
        out[key] = {"value": round(value, 5), "ref": round(base, 5), "z": round(z, 2), "clear": abs(z) >= CLEAR_Z, "n": n}
    return out


def roster(infos: list[dict], account: int) -> tuple[list[int], list[int]]:
    """Côté de l'équipe dans chaque match, et ses joueurs réguliers (au moins la moitié des matchs)."""
    sides, seen = [], {}
    for mi in infos:
        me = next(((p.get("team") or 0) for p in mi["players"] if p["account_id"] == account), None)
        if me is None:
            raise SystemExit(f"Le compte demandé n'a pas joué la partie {mi['match_id']}.")
        sides.append(me)
        for p in mi["players"]:
            if (p.get("team") or 0) == me:
                seen[p["account_id"]] = seen.get(p["account_id"], 0) + 1
    regular = [a for a, n in sorted(seen.items(), key=lambda x: (-x[1], x[0])) if n * 2 >= len(infos)]
    return sides, regular


def report(infos: list[dict], account: int, reference: dict, names: list[str]) -> dict:
    """Données de la page. Aucun identifiant de compte n'y entre : un joueur est désigné par ses héros."""
    infos = sorted(infos, key=lambda mi: mi["start_time"])
    sides_of, regular = roster(infos, account)
    heroes = {k: v["name"] for k, v in mr._names(mr.REFERENCE_DIR / "heroes.csv", "hero_id").items()}
    with ProcessPoolExecutor(min(WORKERS, len(infos))) as pool:
        measured = list(pool.map(measure, infos))
    mine = [m["sides"][k] for m, k in zip(measured, sides_of)]
    matches = []
    for mi, m, side, me in zip(infos, measured, mine, sides_of):
        hero = {p["player_slot"]: heroes.get(p["hero_id"], f"Hero {p['hero_id']}") for p in mi["players"]}
        matches.append({
            "id": mi["match_id"], "date": datetime.fromtimestamp(mi["start_time"], timezone.utc).strftime("%Y-%m-%d"),
            "won": side["won"], "duration": m["end_t"], "heroes": [hero[s] for s in sorted(hero) if m["team_of"][s] == me],
            "opponents": [hero[s] for s in sorted(hero) if m["team_of"][s] != me],
            "fights": [f | {"late": [[hero[s], d] for s, d in f["late"]], "first": hero.get(f["first"])} for f in side["fights"]],
            "alone": [[t, hero[v], d] for t, v, d in side["alone"]], "structures": side["structures"], "bosses": side["bosses"]})
    players = []
    for account_id in regular:
        rows, picks = [], {}
        for mi, m, side in zip(infos, measured, mine):
            p = next((p for p in mi["players"] if p["account_id"] == account_id), None)
            if p is None:
                continue
            slot = p["player_slot"]
            picks[heroes.get(p["hero_id"], "?")] = picks.get(heroes.get(p["hero_id"], "?"), 0) + 1
            rows.append({"wpa": m["credits"].get(slot, 0.0), "deaths": len(p.get("death_details") or []),
                         "first": sum(f["first"] == slot for f in side["fights"]),
                         "firsts": sum(f["first"] is not None for f in side["fights"]),
                         "late": sum(s == slot for f in side["fights"] for s, _ in f["late"]),
                         "alone": sum(v == slot for _, v, _ in side["alone"])})
        total = lambda k: sum(r[k] for r in rows)
        players.append({"heroes": sorted(picks.items(), key=lambda x: (-x[1], x[0])), "matches": len(rows), "wpa": total("wpa") / len(rows),
                        "deaths": total("deaths") / len(rows), "alone": total("alone") / len(rows), "late": total("late"),
                        "first": total("first") / max(total("firsts"), 1)})
    rivals = [{p["account_id"] for p in mi["players"] if (p.get("team") or 0) != me} for mi, me in zip(infos, sides_of)]
    same = all(len(r & rivals[-1]) >= 4 for r in rivals)  # même adversaire : au moins 4 joueurs du dernier match
    return {"names": names, "same_opponent": same, "matches": matches, "measures": compare(mine, reference), "players": players,
            "reference_matches": reference["matches"], "clear_z": CLEAR_Z,
            "generated": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC")}


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser(description="Rapport d'équipe sur plusieurs matchs (page HTML autonome).")
    parser.add_argument("match_ids", type=int, nargs="*")
    parser.add_argument("--compte", type=int, help="compte d'un joueur de l'équipe, présent dans tous les matchs (non écrit)")
    parser.add_argument("--noms", nargs=2, default=["The team", "Opponents"], metavar=("EQUIPE", "ADVERSAIRE"))
    parser.add_argument("--sortie", type=Path, help="fichier HTML (défaut : data/reviews/equipe.html)")
    parser.add_argument("--reference", type=Path, metavar="DOSSIER", help="refait la référence avec ces parties")
    args = parser.parse_args()
    start = time.monotonic()
    if args.reference:
        ref = build_reference(args.reference)
        REFERENCE_PATH.write_text(json.dumps(ref, indent=1) + "\n", encoding="utf-8", newline="\n")
        print(f"Référence : {REFERENCE_PATH.name}, {ref['matches']} parties ({time.monotonic() - start:.0f} s)")
        return
    if not args.match_ids or args.compte is None:
        parser.error("il faut des numéros de partie et --compte")
    infos = [mr.fetch_metadata(m) for m in dict.fromkeys(args.match_ids)]
    data = report(infos, args.compte, json.loads(REFERENCE_PATH.read_text(encoding="utf-8")), args.noms)
    out = args.sortie or mr.review_dir() / "equipe.html"
    payload = json.dumps(data, ensure_ascii=False, separators=(",", ":")).replace("</", "<\\/")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(TEMPLATE_PATH.read_text(encoding="utf-8").replace("/*__TEAM_DATA__*/null", payload), encoding="utf-8")
    print(f"Rapport : {out} ({time.monotonic() - start:.0f} s)")


if __name__ == "__main__":
    main()
