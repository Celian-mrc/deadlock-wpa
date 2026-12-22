"""Étude : qu'est-ce qui fait gagner un combat ? Apprend le modèle de combat de la page de revue (fight_model.py).

Un combat : au moins deux morts enchaînées (review_moments.group_kills). Son vainqueur est l'équipe qui perd le moins
de héros ; une égalité compte pour une demi-victoire de chaque côté. Une régression logistique sans constante par
instant, de 30 s avant la première mort à 20 s après : chaque poids se lit, et la page peut dire ce que pèse chaque
facteur. Apprentissage sur les 70 % de parties les plus anciennes, jugement sur les 30 % suivantes.

Le poids des ultis et la précision pendant le combat viennent des parties dont la démo est déjà extraite.

    WPA_DATA_DIR=data/joueurs python scripts/fight_study.py                      # 4 min, 1 min ensuite
    WPA_DATA_DIR=data/joueurs python scripts/fight_study.py --controle DOSSIER   # + parties d'un autre dossier

Sorties : docs/etude-combats.md et docs/donnees/modele-combat.json, sans identifiant de partie ni de joueur.
"""

import argparse
import csv
import gzip
import json
import time
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

import fight_model as fm
import moment_samples
import review_moments as rm
from lake import PROJECT_ROOT, REFERENCE_DIR, data_dir, utf8_output
from match_metadata import load_raw, metadata_dir
from train_model import md_table

REPORT_PATH = PROJECT_ROOT / "docs" / "etude-combats.md"
TRAIN_SHARE, WORKERS, BOOTSTRAPS, SEED = 0.7, 6, 200, 20261222
HERO_RIDGE = 100.0  # pénalité des poids de héros, choisie sur les parties d'apprentissage
STEPS = (("Joueurs sur place et à proximité", ("close", "near")), ("+ dispersion", ("spread",)), ("+ vie", ("health",)),
         ("+ souls", ("souls", "souls_minute")), ("+ objets", ("invest", "invest_minute")), ("+ précision", ("aim",)), ("+ héros", ("hero",)))
UNITS = (("Un joueur de plus sur place (moins de 1 500 unités)", {"close": 1}),
         ("Un joueur de plus à proximité (1 500 à 5 000 unités)", {"near": 1}),
         ("Équipe plus proche du combat de 1 000 unités en moyenne", {"spread": -1}),
         ("10 points de vie moyenne de plus", {"health": 0.1}),
         ("Avance de 5 % en souls et en objets, à 10 minutes", {"souls": .05, "invest": .05, "souls_minute": .025, "invest_minute": .025}),
         ("La même avance à 20 minutes", {"souls": .05, "invest": .05, "souls_minute": .05, "invest_minute": .05}),
         ("10 points de précision de plus que d'habitude, avant le combat", {"aim": 0.1}))


def fit(X: np.ndarray, y: np.ndarray, offset=0.0, ridge=1e-9) -> np.ndarray:
    """Régression logistique sans constante (Newton), pour des issues de 0 à 1. ridge : pénalité de chaque poids."""
    w, penalty = np.zeros(X.shape[1]), np.broadcast_to(ridge, X.shape[1])
    for _ in range(25):
        p = 1 / (1 + np.exp(-(offset + X @ w)))
        step = np.linalg.solve((X * (p * (1 - p))[:, None]).T @ X + np.diag(penalty), X.T @ (y - p) - penalty * w)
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


def oldest_first(data: dict, key: str) -> dict:
    """Lignes du préfixe `key` dans l'ordre des parties."""
    meta = data[f"{key}_meta"]
    order = np.lexsort((np.arange(len(meta)), meta[:, 0], meta[:, 1]))
    return {k: v[order] for k, v in data.items() if k.startswith(f"{key}_")}


def training_rows(match: np.ndarray) -> np.ndarray:
    ids = match[np.sort(np.unique(match, return_index=True)[1])]
    return np.isin(match, ids[:int(len(ids) * TRAIN_SHARE)])


def fight_features(d: dict, i: int, heroes: dict | None = None) -> dict:
    m = d["f_meta"]
    return fm.features(d["f_dist"][:, i], d["f_hp"][:, i], d["f_state"], m[:, 8:20], m[:, 2], d["f_dead"][:, i], heroes)


def outcome(d: dict) -> np.ndarray:
    lost = d["f_meta"][:, 4:6]
    return 0.5 + 0.5 * np.sign(lost[:, 1] - lost[:, 0])


def table(f: dict, names) -> np.ndarray:
    return np.column_stack([f[k] for k in names])


def hero_weights(d: dict, y: np.ndarray, train: np.ndarray, i: int) -> dict[int, float]:
    """Force propre de chaque héros en combat, à situation égale (pénalisée : peu de combats, poids proche de 0)."""
    f, heroes = fight_features(d, i), d["f_meta"][:, 8:20]
    ids = sorted(set(heroes.ravel().tolist()))
    H = np.column_stack([(f["_"]["weight"] * (heroes == h)).sum(1) for h in ids])
    X = np.c_[table(f, fm.NAMES[:9]), H]
    ridge = np.r_[np.full(9, 1e-9), HERO_RIDGE * H[train].var(0) + 1e-9]
    return dict(zip(ids, fit(X[train], y[train], ridge=ridge)[9:]))


def aim_rows(path: str) -> list[tuple]:
    """Précision pendant chaque combat d'une partie à démo : (partie, première mort, écart entre les équipes)."""
    import match_review as mr  # import tardif : lourd
    mi = load_raw(Path(path))
    demo = json.loads(gzip.decompress((data_dir() / "reviews" / "demos" / f"{mi['match_id']}.json.gz").read_bytes()))
    team_of = {p["player_slot"]: p.get("team") or 0 for p in mi["players"]}
    stats = mr.shot_stats(mi)
    replay = rm.Replay(demo, {p["hero_id"]: p["player_slot"] for p in mi["players"]}, team_of,
                       {i for i, x in mr.item_catalog().items() if x.get("type") == "weapon"}, (), *rm.shot_totals(stats))
    deaths = sorted((d["game_time_s"], p["player_slot"], d.get("killer_player_slot"), d["death_duration_s"])
                    for p in mi["players"] for d in p.get("death_details") or [])
    kills = rm.match_kills(deaths, {}, None, {}, mr.world_paths(mi, mi["duration_s"]))
    windows = [(kills[g[0]]["t"] - fm.BEFORE_S, kills[g[-1]]["t"]) for g in rm.group_kills(kills) if len(g) >= 2]
    return [(mi["match_id"], a + fm.BEFORE_S, rm.aim_edge(r)) for (a, _), r in zip(windows, rm.fight_aim(replay, windows, team_of)) if r]


def analyse(d: dict, control: dict | None) -> tuple[dict, dict]:
    rng = np.random.default_rng(SEED)
    y, m = outcome(d), d["f_meta"][:, 0]
    train, b = training_rows(m), fm.OFFSETS.index(-fm.BEFORE_S)
    heroes = hero_weights(d, y, train, b)
    model = {"offsets": list(fm.OFFSETS), "weights": [], "heroes": {str(h): round(w, 4) for h, w in heroes.items()}}
    res = {"n": len(y), "matches": len(np.unique(m)), "draws": float((y == 0.5).mean()), "curve": [], "steps": [],
           "control_n": None if control is None else (len(control["f_meta"]), len(np.unique(control["f_meta"][:, 0])))}
    ongoing = lambda data, o: np.ones(len(data["f_meta"]), bool) if o <= 0 else data["f_meta"][:, 3] > data["f_meta"][:, 2] + o
    scores = {}
    for i, o in enumerate(fm.OFFSETS):
        names = fm.NAMES if o >= 0 else fm.NAMES[:-1]
        X, ok = table(fight_features(d, i, heroes), names), ongoing(d, o)
        w = fit(X[train & ok], y[train & ok])
        model["weights"].append({k: round(float(v), 4) for k, v in zip(names, w)})
        p, row = predict(X, w), [o, int(ok.sum())]
        row += quality(p[~train & ok], y[~train & ok])
        if control is not None:
            okc = ongoing(control, o)
            row += quality(predict(table(fight_features(control, i, heroes), names), w)[okc], outcome(control)[okc])
        res["curve"].append(row)
        scores[o] = X @ w
        if i == b:
            boots = [fit(X[train][j], y[train][j]) for j in (resample(m[train], rng) for _ in range(BOOTSTRAPS))]
            for label, unit in UNITS:
                v = np.array([unit.get(k, 0.0) for k in names])
                res.setdefault("units", []).append((label, float(v @ w), *map(float, np.percentile(np.array(boots) @ v, [2.5, 97.5]))))
            cols = []
            for label, add in STEPS:
                cols += [names.index(k) for k in add]
                res["steps"].append((label, *quality(predict(X[~train][:, cols], fit(X[train][:, cols], y[train])), y[~train])))
        if o in (-30, -10, 0):
            fav, won = np.maximum(p, 1 - p)[~train], np.where(p > 0.5, y, 1 - y)[~train]
            for lo, hi in ((.5, .6), (.6, .7), (.7, .8), (.8, .9), (.9, 1.01)):
                k = (fav >= lo) & (fav < hi)
                if k.sum() >= 50:
                    res.setdefault("calibration", []).append((o, float(fav[k].mean()), float(won[k].mean()), int(k.sum())))
    # Ultis : poids en plus des autres facteurs, sur les parties à démo. Un seul poids loin de la première mort, un
    # seul autour et après : il y a trop peu de combats pour un poids par instant.
    seen = (d["f_ult"] >= 0).all((1, 2))
    if seen.any():
        rows = {True: [], False: []}
        for i, o in enumerate(fm.OFFSETS):
            f, ok = fight_features(d, i)["_"], seen & ongoing(d, o)
            ready = ((d["f_ult"][:, i] == 1) & (f["close"] | f["near"]))[ok]
            rows[o >= -10].append((m[ok], (ready * fm.SIDE).sum(1).astype(float), y[ok], scores[o][ok]))
        for near, part in rows.items():
            mm, u, yy, off = (np.concatenate([r[k] for r in part]) for k in range(4))
            s = np.argsort(mm, kind="stable")
            mm, u, yy, off = mm[s], u[s, None], yy[s], off[s]
            w = float(fit(u, yy, off)[0])
            for o, weights in zip(fm.OFFSETS, model["weights"]):
                if (o >= -10) == near:
                    weights["ults"] = round(w, 4)
            if near:
                boots = [fit(u[j], yy[j], off[j])[0] for j in (resample(mm, rng) for _ in range(500))]
                res["ults"] = (w, *map(float, np.percentile(boots, [2.5, 97.5])), int(seen.sum()), len(np.unique(m[seen])))
    files = [metadata_dir() / f"{i}.meta.raw" for i in np.unique(m[seen])]
    with ProcessPoolExecutor(WORKERS) as pool:
        gaps = {(a, t): g for part in pool.map(aim_rows, map(str, files)) for a, t, g in part}
    k = np.array([(a, t) in gaps for a, t in zip(m, d["f_meta"][:, 2])])
    if k.any():
        g = np.array([gaps[(a, t)] for a, t in zip(m[k], d["f_meta"][k, 2])])[:, None]
        w = float(fit(g, y[k], scores[-10][k])[0])
        boots = [fit(g[j], y[k][j], scores[-10][k][j])[0] for j in (resample(m[k], rng) for _ in range(500))]
        res["shooting"] = (w, *map(float, np.percentile(boots, [2.5, 97.5])), int(k.sum()), len(np.unique(m[k])))
    return res, model


def points(w) -> float:
    """Chances gagnées à partir de 50 %, en points."""
    return 100 * (fm.sigmoid(w) - 0.5)


def fr(v: float, d: int = 1) -> str:
    return f"{v:.{d}f}".replace(".", ",").replace("-", "−")


def big(n: int) -> str:
    return f"{n:,}".replace(",", " ")


def write_report(res: dict, model: dict) -> None:
    span = lambda w, lo, hi, k=1.0: [f"+{fr(points(k * w))}", f"{fr(points(k * lo))} à {fr(points(k * hi))}"]
    rows = [[label, *span(w, lo, hi)] for label, w, lo, hi in res["units"]]
    if "ults" in res:
        rows.append(["Un ulti prêt de plus", *span(*res["ults"][:3])])
    curve = {r[0]: r for r in res["curve"]}
    with (REFERENCE_DIR / "heroes.csv").open(encoding="utf-8", newline="") as f:
        names = {r["hero_id"]: r["name"] for r in csv.DictReader(f)}
    ranked = sorted(model["heroes"].items(), key=lambda x: -x[1])
    mean = float(np.mean(list(model["heroes"].values())))
    listed = lambda part: ", ".join(f"{names.get(h, h)} ({'+' if w > mean else ''}{fr(points(w - mean))})" for h, w in part)
    when = lambda o: f"{-o} s avant" if o < 0 else "à la première mort" if o == 0 else f"{o} s après"
    out = ["# Ce qui fait gagner un combat", "",
           f"Étude de `scripts/fight_study.py` sur {big(res['n'])} combats d'au moins deux morts, dans {big(res['matches'])} parties "
           "classées. Le modèle apprend sur les 70 % de parties les plus anciennes et il est jugé sur les 30 % suivantes. "
           "Le vainqueur d'un combat est l'équipe qui perd le moins de héros ; "
           f"{fr(100 * res['draws'], 0)} % des combats finissent à égalité.", "",
           "## Ce que vaut chaque avantage", "",
           "Chances de gagner le combat en plus, à partir d'une situation égale, dix secondes avant la première mort :", "",
           md_table(["Avantage", "Points", "Intervalle à 95 %"], rows), ""]
    if "ults" in res:
        out += [f"Le poids des ultis vient de {res['ults'][3]} combats dans {res['ults'][4]} parties à démo : il est moins sûr que les autres.", ""]
    out += [f"À situation égale, les héros qui gagnent le plus de combats sont {listed(ranked[:5])} ; ceux qui en gagnent le moins, "
            f"{listed(ranked[-5:])}. L'écart est en points, par rapport au héros moyen.", "",
            "## Ce qu'apporte chaque facteur", "",
            "Dix secondes avant la première mort (log loss : plus bas est meilleur, 0,6931 au hasard).", "",
            md_table(["Facteurs", "Log loss", "Bon vainqueur"], [[a, fr(b, 4), f"{fr(100 * c)} %"] for a, b, c in res["steps"]]), "",
            "## Les chances seconde par seconde", "",
            "La page trace les chances pendant tout le combat. Le modèle a un jeu de poids par instant ; voici sa qualité à "
            "chacun. Après la première mort, seuls les combats encore en cours comptent.", ""]
    head = ["Instant", "Combats", "Log loss", "Bon vainqueur"] + (["Privées : log loss", "Privées : bon vainqueur"] if res["control_n"] else [])
    out += [md_table(head, [[when(r[0]), big(r[1]), fr(r[2], 4), f"{fr(100 * r[3])} %"] +
                            ([fr(r[4], 4), f"{fr(100 * r[5])} %"] if len(r) > 4 else []) for r in res["curve"]]), ""]
    if res["control_n"]:
        out += [f"Les parties privées ({big(res['control_n'][0])} combats, {big(res['control_n'][1])} parties entre habitués) n'ont pas servi à l'apprentissage.", ""]
    out += ["## Le modèle dit-il vrai ?", "",
            md_table(["Instant", "Chances annoncées au favori", "Réalité", "Combats"],
                     [[when(o), f"{fr(100 * a, 0)} %", f"{fr(100 * b, 0)} %", big(c)] for o, a, b, c in res["calibration"]]), "",
            "Une égalité compte pour une demi-victoire.", ""]
    if "shooting" in res:
        w, lo, hi, n, nm = res["shooting"]
        out += ["## La précision pendant le combat", "",
                f"Sur {n} combats dans {nm} parties à démo : quand une équipe touche 10 points de plus que d'habitude, comparée à l'autre, "
                f"ses chances montent de {fr(points(0.1 * w))} points par rapport à la situation de départ ({fr(points(0.1 * lo))} à {fr(points(0.1 * hi))}). "
                "Ce n'est pas forcément une cause : on vise aussi mieux quand le combat tourne bien.", ""]
    out += ["## Limites", "",
            "- Ce sont des associations. Une équipe plus nombreuse sur place a pu s'y rendre parce que le combat s'annonçait bien.",
            "- Les instants sont comptés autour de la première mort, connue après coup : la courbe explique un combat passé, elle ne le prédit pas en direct.",
            "- Seuls les combats avec au moins deux morts sont étudiés : un combat évité ou sans mort n'est pas vu.",
            "- Souls et précision datent du dernier relevé de Valve avant le combat, jusqu'à 5 minutes avant ; les achats sont datés à la seconde. "
            "Les positions sont justes à quelques secondes près.",
            "- Un héros a un poids moyen : le modèle ignore les combinaisons de héros, les effets propres aux objets et le terrain.", ""]
    REPORT_PATH.write_text("\n".join(out), encoding="utf-8", newline="\n")


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser(description="Étude et apprentissage du modèle de combat.")
    parser.add_argument("--recalculer", action="store_true", help="relire les parties même si les mesures existent")
    parser.add_argument("--controle", type=Path, help="dossier de métadonnées sur lequel juger aussi le modèle")
    args = parser.parse_args()
    start = time.monotonic()
    data = oldest_first(moment_samples.cached(metadata_dir(), "classees", args.recalculer), "f")
    control = oldest_first(moment_samples.cached(args.controle, "controle", args.recalculer), "f") if args.controle else None
    res, model = analyse(data, control)
    fm.WEIGHTS_PATH.write_text(json.dumps(model, indent=1) + "\n", encoding="utf-8", newline="\n")
    write_report(res, model)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - start:.0f} s)")


if __name__ == "__main__":
    main()
