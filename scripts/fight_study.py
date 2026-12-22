"""Étude : qu'est-ce qui fait gagner un combat ? Apprend le modèle de combat de la page de revue (fight_model.py).

Un combat : au moins deux morts enchaînées (review_moments.group_kills). Son vainqueur est l'équipe qui perd le moins
de héros, première mort comprise ; une égalité compte pour une demi-victoire de chaque côté. Le modèle est une
régression logistique sans constante sur des écarts entre équipes : chaque poids se lit, et la page peut dire ce que
pèse chaque facteur. Il apprend sur les 70 % de parties les plus anciennes, et il est jugé sur les 30 % suivantes.

Le poids des ultis vient des parties dont la démo est déjà extraite (demo_events.py), en plus des autres facteurs.

    WPA_DATA_DIR=data/joueurs python scripts/fight_study.py                      # 2 min, 15 s ensuite
    WPA_DATA_DIR=data/joueurs python scripts/fight_study.py --controle DOSSIER   # + parties d'un autre dossier

Sorties : docs/etude-combats.md et docs/donnees/modele-combat.json, sans identifiant de partie ni de joueur.
"""

import argparse
import gzip
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np
import pandas as pd

import fight_model as fm
import review_moments as rm
from lake import PROJECT_ROOT, data_dir, utf8_output
from match_metadata import load_raw, metadata_dir
from train_model import md_table

REPORT_PATH = PROJECT_ROOT / "docs" / "etude-combats.md"
TRAIN_SHARE, WORKERS, BOOTSTRAPS, SEED = 0.7, 8, 300, 20261222
LABELS = {"close": "Un joueur de plus sur place (moins de 1 500 unités)",
          "near": "Un joueur de plus à proximité (1 500 à 5 000 unités)",
          "health": "10 points de vie moyenne de plus", "souls": "Avance de souls de 5 % du total des deux équipes, à 10 minutes",
          "souls_20": "La même avance à 20 minutes", "ults": "Un ulti prêt de plus"}


def measure(path: str) -> list[dict]:
    """Les combats d'une partie : variables avant et après la première mort, et issue."""
    from match_review import world_paths  # import tardif : lourd, inutile pour l'analyse seule
    mi = load_raw(Path(path))
    paths = world_paths(mi, mi["duration_s"])
    team_of = {p["player_slot"]: p.get("team") or 0 for p in mi["players"]}
    hero = {p["player_slot"]: p["hero_id"] for p in mi["players"]}
    souls = {p["player_slot"]: [(r["time_stamp_s"], r.get("net_worth") or 0) for r in p.get("stats") or []]
             for p in mi["players"]}
    deaths = sorted((d["game_time_s"], p["player_slot"], d.get("killer_player_slot"), d["death_duration_s"])
                    for p in mi["players"] for d in p.get("death_details") or [])
    demo = data_dir() / "reviews" / "demos" / f"{mi['match_id']}.json.gz"
    replay = None
    if demo.exists():
        replay = rm.Replay(json.loads(gzip.decompress(demo.read_bytes())), {h: s for s, h in hero.items()}, team_of)
    kills = rm.match_kills(deaths, {}, None, {}, paths)
    rows = []
    for group in rm.group_kills(kills):
        first = kills[group[0]]
        if len(group) < 2 or first["t"] >= mi["duration_s"]:
            continue
        lost = [sum(team_of[kills[i]["victim"]] == k for i in group) for k in (0, 1)]
        killer = first["killer"]
        args = (paths, team_of, souls, first["victim"], killer, first["t"])
        before = fm.situation(*args, max(first["t"] - fm.BEFORE_S, 0))
        after = fm.situation(*args, first["t"])
        if before is None or after is None:
            continue
        row = {"match": mi["match_id"], "start": mi["start_time"], "t": first["t"],
               "y": 1.0 if lost[1] > lost[0] else 0.0 if lost[1] < lost[0] else 0.5, "ults": np.nan}
        row |= {f"b_{k}": before["x"][k] for k in fm.BEFORE} | {f"a_{k}": after["x"][k] for k in fm.AFTER}
        if replay:
            row["ults"] = sum((1 - 2 * k) * bool(replay.ult_ready(s, first["t"] - fm.BEFORE_S))
                              for k in (0, 1) for s in before["close"][k] + before["near"][k])
        rows.append(row)
    return rows


def measure_all(files: list[Path]) -> pd.DataFrame:
    with ProcessPoolExecutor(WORKERS) as pool:
        rows = [r for part in pool.map(measure, map(str, files), chunksize=20) for r in part]
    return pd.DataFrame(rows).sort_values(["start", "match", "t"], ignore_index=True)


def fit(X: np.ndarray, y: np.ndarray, offset=0.0) -> np.ndarray:
    """Régression logistique sans constante (Newton), pour des issues de 0 à 1."""
    w = np.zeros(X.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-(offset + X @ w)))
        step = np.linalg.solve((X * (p * (1 - p))[:, None]).T @ X + 1e-9 * np.eye(len(w)), X.T @ (y - p))
        w += step
        if abs(step).max() < 1e-9:
            break
    return w


def predict(X, w):
    return 1 / (1 + np.exp(-(X @ w)))


def quality(p: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Log loss, et part des combats décidés dont le vainqueur est le favori."""
    q, decided = np.clip(p, 1e-6, 1 - 1e-6), y != 0.5
    return (float(-(y * np.log(q) + (1 - y) * np.log(1 - q)).mean()),
            float(((p > 0.5) == (y > 0.5))[decided].mean()))


def resample(match: np.ndarray, rng) -> np.ndarray:
    """Lignes d'un tirage avec remise de parties entières : les combats d'une partie se ressemblent."""
    starts = np.flatnonzero(np.r_[True, match[1:] != match[:-1]])
    ends = np.r_[starts[1:], len(match)]
    return np.concatenate([np.arange(starts[k], ends[k]) for k in rng.integers(0, len(starts), len(starts))])


def analyse(df: pd.DataFrame, control: pd.DataFrame | None) -> dict:
    rng = np.random.default_rng(SEED)
    matches = df["match"].drop_duplicates().tolist()
    train = df["match"].isin(matches[:int(len(matches) * TRAIN_SHARE)]).to_numpy()
    y, m = df["y"].to_numpy(), df["match"].to_numpy()
    res = {"n": len(df), "matches": len(matches), "train": int(train.sum()), "draws": float((y == 0.5).mean()),
           "weights": {}, "quality": {}, "ci": {}, "steps": [], "control": {}}
    for moment, names in (("before", fm.BEFORE), ("after", fm.AFTER)):
        X = df[[f"{moment[0]}_{k}" for k in names]].to_numpy(float)
        w = fit(X[train], y[train])
        res["quality"][moment] = quality(predict(X[~train], w), y[~train])
        res["weights"][moment] = dict(zip(names, map(float, w)))
        boots = []
        for _ in range(BOOTSTRAPS if moment == "before" else 0):
            i = resample(m[train], rng)
            boots.append(fit(X[train][i], y[train][i]))
        if moment == "before":
            res["boots"], p = np.array(boots), predict(X[~train], w)
            fav, won = np.maximum(p, 1 - p), np.where(p > 0.5, y[~train], 1 - y[~train])
            res["calibration"] = [(float(fav[k].mean()), float(won[k].mean()), int(k.sum()))
                                  for lo, hi in ((.5, .55), (.55, .6), (.6, .7), (.7, .8), (.8, .9), (.9, 1.01))
                                  if (k := (fav >= lo) & (fav < hi)).sum() >= 30]
            for label, cols in (("Joueurs sur place et à proximité", 2), ("+ vie", 3), ("+ souls", 5)):
                ws = fit(X[train][:, :cols], y[train])
                res["steps"].append((label, *quality(predict(X[~train][:, :cols], ws), y[~train])))
        if control is not None:
            Xc = control[[f"{moment[0]}_{k}" for k in names]].to_numpy(float)
            res["control"][moment] = (len(control), control["match"].nunique(), *quality(predict(Xc, w), control["y"].to_numpy()))
    # Ultis : poids en plus des autres facteurs, sur les parties à démo.
    d = df[df["ults"].notna()]
    if len(d):
        offset = d[[f"b_{k}" for k in fm.BEFORE]].to_numpy(float) @ np.array(list(res["weights"]["before"].values()))
        U, yd, md = d[["ults"]].to_numpy(float), d["y"].to_numpy(), d["match"].to_numpy()
        w = fit(U, yd, offset)
        boots = [fit(U[i], yd[i], offset[i])[0] for i in (resample(md, rng) for _ in range(1000))]
        res["ults"] = (float(w[0]), *map(float, np.percentile(boots, [2.5, 97.5])), len(d), d["match"].nunique())
        res["weights"]["before"]["ults"] = float(w[0])
    return res


def points(w) -> float:
    """Chances gagnées à partir de 50 %, en points."""
    return 100 * (fm.sigmoid(w) - 0.5)


def fr(v: float, d: int = 1) -> str:
    return f"{v:.{d}f}".replace(".", ",").replace("-", "−")


def big(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def write_report(res: dict) -> None:
    names = list(fm.BEFORE)
    unit = {"close": {"close": 1}, "near": {"near": 1}, "health": {"health": 0.1},
            "souls": {"souls": 0.05, "souls_minute": 0.05 * 0.5}, "souls_20": {"souls": 0.05, "souls_minute": 0.05}}
    rows = []
    for key, x in unit.items():
        v = np.array([x.get(k, 0.0) for k in names])
        w = np.array([res["weights"]["before"][k] for k in names])
        lo, hi = np.percentile(res["boots"] @ v, [2.5, 97.5])
        rows.append([LABELS[key], f"+{fr(points(v @ w))}", f"{fr(points(lo))} à {fr(points(hi))}"])
    if "ults" in res:
        w, lo, hi, n, nm = res["ults"]
        rows.append([LABELS["ults"], f"+{fr(points(w))}", f"{fr(points(lo))} à {fr(points(hi))}"])
    (lb, ab), (la, aa) = res["quality"]["before"], res["quality"]["after"]
    out = ["# Ce qui fait gagner un combat", "",
           f"Étude de `scripts/fight_study.py` sur {big(res['n'])} combats d'au moins deux morts, dans {big(res['matches'])} parties "
           "classées. Le modèle apprend sur les 70 % de parties les plus anciennes et il est jugé sur les 30 % suivantes. "
           "Le vainqueur d'un combat est l'équipe qui perd le moins de héros ; "
           f"{fr(100 * res['draws'], 0)} % des combats finissent à égalité.", "",
           "## Résultat", "",
           f"Dix secondes avant la première mort, le modèle désigne le vainqueur dans {fr(100 * ab)} % des combats décidés "
           f"(log loss {fr(lb, 4)}, contre 0,6931 au hasard). Juste après la première mort, c'est {fr(100 * aa)} % ({fr(la, 4)}) : "
           "la première mort compte dans le score, et elle retire un joueur au combat.", "",
           "## Ce que vaut chaque avantage", "",
           "Chances de gagner le combat en plus, à partir d'une situation égale, dix secondes avant la première mort :", "",
           md_table(["Avantage", "Points", "Intervalle à 95 %"], rows), ""]
    if "ults" in res:
        out += [f"Le poids des ultis vient de {n} combats dans {nm} parties dont la démo est lue ; il est plus incertain que les autres.", ""]
    out += ["## Ce qu'apporte chaque facteur", "",
            md_table(["Facteurs", "Log loss", "Bon vainqueur"], [[a, fr(b, 4), f"{fr(100 * c)} %"] for a, b, c in res["steps"]]), "",
            "## Le modèle dit-il vrai ?", "",
            md_table(["Chances annoncées au favori", "Réalité", "Combats"],
                     [[f"{fr(100 * a, 0)} %", f"{fr(100 * b, 0)} %", big(c)] for a, b, c in res["calibration"]]), "",
            "Une égalité compte pour une demi-victoire.", ""]
    if res["control"]:
        nb, nm2, l1, a1 = res["control"]["before"]
        _, _, l2, a2 = res["control"]["after"]
        out += [f"Sur {big(nb)} combats de {big(nm2)} parties privées entre habitués, jamais vues : {fr(100 * a1)} % avant la première "
                f"mort (log loss {fr(l1, 4)}) et {fr(100 * a2)} % juste après ({fr(l2, 4)}).", ""]
    out += ["## Limites", "",
            "- Ce sont des associations. Une équipe plus nombreuse sur place a pu s'y rendre parce que le combat s'annonçait bien.",
            "- Seuls les combats avec au moins deux morts sont étudiés : un combat évité ou sans mort n'est pas vu.",
            "- Les souls datent du dernier relevé de Valve, jusqu'à 5 minutes avant. Les positions sont justes à quelques secondes près.",
            "- Le modèle ignore les héros, les objets, les capacités de base prêtes et le terrain.", ""]
    REPORT_PATH.write_text("\n".join(out), encoding="utf-8")


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser(description="Étude et apprentissage du modèle de combat.")
    parser.add_argument("--recalculer", action="store_true", help="relire les parties même si les mesures existent")
    parser.add_argument("--controle", type=Path, help="dossier de métadonnées sur lequel juger aussi le modèle")
    args = parser.parse_args()
    start = time.monotonic()

    def cached(folder: Path, name: str) -> pd.DataFrame:
        cache = data_dir() / "combats" / f"{name}.parquet"
        if not cache.exists() or args.recalculer:
            cache.parent.mkdir(parents=True, exist_ok=True)
            measure_all(sorted(folder.glob("*.meta.raw"))).to_parquet(cache, index=False)
        return pd.read_parquet(cache)

    df = cached(metadata_dir(), "classees")
    res = analyse(df, cached(args.controle, "controle") if args.controle else None)
    fm.WEIGHTS_PATH.write_text(json.dumps({k: {n: round(v, 4) for n, v in w.items()} for k, w in res["weights"].items()},
                                          indent=1) + "\n", encoding="utf-8")
    write_report(res)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - start:.0f} s)")


if __name__ == "__main__":
    main()
