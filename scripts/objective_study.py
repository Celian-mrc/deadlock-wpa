"""Étude : qui prend le Mid-Boss, et quelles structures attaquées tombent ? Apprend objective_model.py.

Mid-Boss : la situation 30 s avant sa mort. Structures : un relevé toutes les 10 s dès qu'un attaquant est à portée ;
la question est « tombe-t-elle dans les 30 s ? ». Mesures de moment_samples.py, apprentissage sur les 70 % de parties
les plus anciennes, jugement sur les 30 % suivantes.

    WPA_DATA_DIR=data/joueurs python scripts/objective_study.py --controle DOSSIER   # 1 min, une fois fight_study.py lancé

Sorties : docs/etude-objectifs.md et docs/donnees/modele-objectifs.json, sans identifiant de partie ni de joueur.
"""

import argparse
import json
import time
from pathlib import Path

import numpy as np

import moment_samples
import objective_model as om
from fight_model import sigmoid
from fight_study import big, fit, fr, oldest_first, points, predict, quality, table, training_rows
from lake import PROJECT_ROOT, utf8_output
from match_metadata import metadata_dir
from train_model import md_table

REPORT_PATH = PROJECT_ROOT / "docs" / "etude-objectifs.md"
BINS = ((0, .05), (.05, .1), (.1, .2), (.2, .35), (.35, .5), (.5, .7), (.7, 1.01))


def boss_rows(d: dict, i: int) -> tuple[np.ndarray, np.ndarray]:
    f = om.boss_features(d["b_dist"][:, i], d["b_hp"][:, i], d["b_state"][:, :, 0])
    return table(f, om.BOSS), (d["b_meta"][:, 3] == 0).astype(float)


def structure_rows(d: dict) -> tuple[np.ndarray, np.ndarray]:
    m = d["s_meta"]
    f = om.structure_features(d["s_dist"], d["s_hp"], d["s_state"], m[:, 3], m[:, 4], m[:, 5], m[:, 2])
    return np.c_[np.ones(len(m)), table(f, om.STRUCTURE)], m[:, 6].astype(float)


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser(description="Étude et apprentissage des modèles d'objectifs.")
    parser.add_argument("--controle", type=Path, help="dossier de métadonnées sur lequel juger aussi les modèles")
    args = parser.parse_args()
    start = time.monotonic()
    data = moment_samples.cached(metadata_dir(), "classees")
    control = moment_samples.cached(args.controle, "controle") if args.controle else None
    boss, rows = oldest_first(data, "b"), []
    train = training_rows(boss["b_meta"][:, 0])
    for i, o in enumerate(moment_samples.BOSS_OFFSETS):
        X, y = boss_rows(boss, i)
        w = fit(X[train], y[train])
        row = [f"{-o} s avant", *quality(predict(X[~train], w), y[~train])]
        if control:
            Xc, yc = boss_rows(control, i)
            row += quality(predict(Xc, w), yc)
        rows.append(row)
        if o == -om.BOSS_LEAD_S:
            boss_weights = {k: round(float(v), 4) for k, v in zip(om.BOSS, w)}
    s = oldest_first(data, "s")
    X, y = structure_rows(s)
    st = training_rows(s["s_meta"][:, 0])
    w = fit(X[st], y[st])
    p, yt = predict(X[~st], w), y[~st]
    private = structure_rows(control) if control else None
    shift = 0.0
    if control:  # une seule constante : en parties privées, les structures tombent plus souvent à situation égale
        shift = float(fit(np.ones((len(private[1]), 1)), private[1], private[0] @ w)[0])
    pc = 1 / (1 + np.exp(-(private[0] @ w + shift))) if control else None
    model = {"boss": boss_weights, "structure": {"constant": round(float(w[0]), 4), **{k: round(float(v), 4) for k, v in zip(om.STRUCTURE, w[1:])}, "private": round(shift, 4)}}
    om.WEIGHTS_PATH.write_text(json.dumps(model, indent=1) + "\n", encoding="utf-8", newline="\n")

    calibration = []
    for lo, hi in BINS:
        k = (p >= lo) & (p < hi)
        row = [f"{fr(100 * p[k].mean(), 0)} %", f"{fr(100 * yt[k].mean(), 0)} %", big(int(k.sum()))]
        if control:
            c = (pc >= lo) & (pc < hi)
            row += [f"{fr(100 * pc[c].mean(), 0)} %", f"{fr(100 * private[1][c].mean(), 0)} %"]
        calibration.append(row)
    base = float(np.log(y[st].mean() / (1 - y[st].mean())))
    move = lambda v: 100 * (sigmoid(base + v) - sigmoid(base))
    sw = model["structure"]
    out = ["# Mid-Boss et structures : ce qui se joue avant", "",
           f"Étude de `scripts/objective_study.py` sur {big(len(boss['b_meta']))} Mid-Boss et {big(len(X))} relevés de structures attaquées, dans "
           f"{big(len(np.unique(s['s_meta'][:, 0])))} parties classées. Apprentissage sur les 70 % les plus anciennes, jugement sur les suivantes.", "",
           "## Mid-Boss", "", "Part des Mid-Boss dont le modèle désigne la bonne équipe :", "",
           md_table(["Instant", "Log loss", "Bonne équipe"] + (["Privées : log loss", "Privées : bonne équipe"] if control else []),
                    [[r[0], fr(r[1], 4), f"{fr(100 * r[2])} %"] + ([fr(r[3], 4), f"{fr(100 * r[4])} %"] if control else []) for r in rows]), "",
           f"La page lit la situation {om.BOSS_LEAD_S} secondes avant. À partir d'une situation égale :", "",
           md_table(["Avantage", "Points"], [["Un joueur de plus près du Mid-Boss (2 500 unités)", f"+{fr(points(boss_weights['close']))}"],
                                             ["Un joueur de plus en vie", f"+{fr(points(boss_weights['alive']))}"],
                                             ["10 points de vie moyenne de plus", f"+{fr(points(0.1 * boss_weights['health']))}"],
                                             ["Avance de 5 % en souls", f"+{fr(points(0.05 * boss_weights['souls']))}"]]), "",
           "## Structures", "",
           f"Un relevé toutes les dix secondes dès qu'un attaquant vivant est à moins de 2 000 unités. Dans {fr(100 * y.mean(), 0)} % des cas, la "
           "structure tombe dans les 30 secondes.", "",
           md_table(["Risque annoncé", "Réalité", "Relevés"] + (["Privées : annoncé", "Privées : réalité"] if control else []), calibration), "",
           f"À partir d'un risque moyen, un attaquant de plus à portée ajoute {fr(move(sw['attackers']))} points et un défenseur de plus en retire "
           f"{fr(-move(sw['defenders']))}.", "",
           "## Limites", "",
           "- Ce sont des associations : « un défenseur de plus » décrit les situations où il y en avait un, pas ce qu'il aurait changé à coup sûr.",
           "- Mid-Boss : seuls ceux qui ont été tués sont étudiés, pas les tentatives abandonnées.",
           "- La vie de la structure et la vague de sbires ne sont pas dans les métadonnées. Le temps déjà passé par les attaquants à portée les remplace en partie.",
           "- En parties privées, les structures tombent plus souvent à situation égale (jusqu'à 12 points). Une constante, "
           "réglée sur ces mêmes parties, corrige le risque ; les colonnes « Privées » la comprennent.", ""]
    REPORT_PATH.write_text("\n".join(out), encoding="utf-8", newline="\n")
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - start:.0f} s)")


if __name__ == "__main__":
    main()
