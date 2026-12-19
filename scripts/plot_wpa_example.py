"""Courbe de probabilité de victoire d'un match, vue du vainqueur, avec ses moments clés.

Par défaut : la plus grande remontée des matchs de test (la probabilité la plus basse du futur
vainqueur après 10 min). Nécessite compute_wpa.py.

Usage :
    python scripts/plot_wpa_example.py [--match-id ID] [--out docs/img/remontee.png]
"""

import argparse

import duckdb
import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter, MultipleLocator  # noqa: E402

from build_tables import DB_PATH  # noqa: E402
from compute_wpa import biggest_comeback  # noqa: E402
from train_model import PROB_FLOOR  # noqa: E402
from lake import PROJECT_ROOT, utf8_output  # noqa: E402

# Palette de référence (fond clair) : série 1, encres de texte, grille et axes.
SERIES = "#257de0"
SURFACE = "#ffffff"
INK = "#191919"
INK_2 = "#666666"
GRID = "#e7e7e7"
AXIS = "#c2c2c2"


def mmss(t: float) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def percent(v: float) -> str:
    """Pourcentage à la française ; sous 0,05 %, on n'affiche pas un trompeur « 0,0 % »."""
    return "< 0,1 %" if v < 0.0005 else f"{v * 100:.1f} %".replace(".", ",")


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--match-id", type=int)
    parser.add_argument("--out", default=str(PROJECT_ROOT / "docs" / "img" / "remontee.png"))
    args = parser.parse_args()
    con = duckdb.connect(str(DB_PATH), read_only=True)

    match_id = args.match_id or biggest_comeback(con)[0]
    winner_is_t0, end_t, day = con.execute(f"""
        SELECT s.team0_won, s.end_t, m.start_time::DATE FROM wpa_scope s JOIN matches m USING (match_id)
        WHERE s.match_id = {match_id}""").fetchone()
    winner = "Team0" if winner_is_t0 else "Team1"
    points = con.execute(f"""
        SELECT t, CASE WHEN {winner_is_t0} THEN wp ELSE 1 - wp END FROM wpa_wp WHERE match_id = {match_id} ORDER BY t""").fetchall()
    points.append((end_t, 1.0))  # destruction du Core : la probabilité passe à 1
    t = [p[0] / 60 for p in points]
    p = [p[1] for p in points]

    # Moments clés : point bas après 10 min, chute du Titan du vainqueur, retour au-dessus de 50 %, fin.
    # Chaque étiquette a une liste de positions candidates (décalages en points) ; on garde la première
    # qui ne touche ni la courbe, ni une autre étiquette, ni les bords du graphique.
    up = [(-40, 100), (40, 100), (-40, 140), (40, 140), (-40, 60), (40, 60), (-90, 175), (60, 175)]
    low_t, low_p = min(((a, b) for a, b in points if a >= 600), key=lambda x: x[1])
    titan = con.execute(f"""
        SELECT destroyed_time_s FROM objectives
        WHERE match_id = {match_id} AND category = 'titan' AND owner_team = '{winner}' AND destroyed_time_s IS NOT NULL""").fetchone()
    cross = next(((a, b) for a, b in points if a > low_t and b >= 0.5), None)
    at_floor = low_p <= PROB_FLOOR + 1e-6  # le modèle ne descend jamais sous ce plancher
    low_label = f"{mmss(low_t)} · point bas : {percent(low_p)}" + (" (plancher du modèle)" if at_floor else "")
    marks = []
    if titan:
        tp = next(b for a, b in points if a >= titan[0])
        titan_label = f"{mmss(titan[0])} · son Titan tombe"
        if titan[0] == low_t:
            marks.append((titan[0], tp, None, None))
            low_label = f"{mmss(low_t)} · son Titan tombe, point bas : {percent(low_p)}" + (
                " (plancher du modèle)" if at_floor else "")
        elif abs(titan[0] - low_t) < 120:
            # Deux moments à moins de 2 min d'écart : une seule étiquette, pour ne pas les superposer.
            marks.append((titan[0], tp, None, None))
            low_label = f"{titan_label}\n{low_label}" if titan[0] < low_t else f"{low_label}\n{titan_label}"
        else:
            marks.append((titan[0], tp, titan_label, up))
    marks.append((low_t, low_p, low_label, up))
    if cross:
        marks.append((cross[0], cross[1], f"{mmss(cross[0])} · repasse au-dessus de 50 %",
                      [(-12, 18), (-12, 40), (-30, -28), (12, -28), (-60, 60)]))
    marks.append((end_t, 1.0, f"{mmss(end_t)} · Core adverse détruit", [(-12, -26), (-30, -26), (-12, -50), (-40, -50), (-70, -26), (-30, -80)]))

    plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    fig, ax = plt.subplots(figsize=(9, 4.6), dpi=160)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    # Tracé linéaire entre les points évalués : entre deux événements, la probabilité évolue
    # progressivement (réapparitions, horloge) ; à un événement, le saut tient en une seconde.
    ax.fill_between(t, p, 0, color=SERIES, alpha=0.10, linewidth=0)
    ax.plot(t, p, color=SERIES, linewidth=1.6, solid_joinstyle="round", solid_capstyle="round")
    ax.axhline(0.5, color=INK_2, linewidth=1.1, linestyle=(0, (6, 4)), zorder=1)
    ref_label = ax.text(t[-1] + 2.1, 0.515, "50 %", color=INK_2, fontsize=9, ha="right", va="bottom")
    ax.set_xlim(0, t[-1] + 2.2)
    ax.set_ylim(0, 1.04)

    fig.canvas.draw()
    renderer = fig.canvas.get_renderer()
    frame = ax.get_window_extent(renderer)
    xs = np.linspace(t[0], t[-1], 4000)
    curve = ax.transData.transform(np.column_stack([xs, np.interp(xs, t, p)]))
    dots = ax.transData.transform(np.array([[x / 60, y] for x, y, _, _ in marks]))
    placed = [ref_label.get_window_extent(renderer)]

    def collides(box, pad: float = 8.0) -> bool:
        x0, y0, x1, y1 = box.x0 - pad, box.y0 - pad, box.x1 + pad, box.y1 + pad
        on_curve = ((curve[:, 0] >= x0) & (curve[:, 0] <= x1) & (curve[:, 1] >= y0) & (curve[:, 1] <= y1)).any()
        on_dot = ((dots[:, 0] >= x0 - 6) & (dots[:, 0] <= x1 + 6) & (dots[:, 1] >= y0 - 6) & (dots[:, 1] <= y1 + 6)).any()
        outside = x0 < frame.x0 or x1 > frame.x1 or y0 < frame.y0 or y1 > frame.y1
        return on_curve or on_dot or outside or any(box.overlaps(o) for o in placed)

    def annotate(label: str, x: float, y: float, dx: float, dy: float, arrow: bool):
        return ax.annotate(label, (x / 60, y), xytext=(dx, dy), textcoords="offset points", fontsize=9, color=INK,
                           ha="right" if dx < 0 else "left", va="center", multialignment="left",
                           arrowprops=dict(arrowstyle="-", color=AXIS, linewidth=0.8, shrinkA=0, shrinkB=5) if arrow else None)

    for x, y, label, candidates in marks:
        ax.scatter([x / 60], [y], s=46, color=SERIES, edgecolors=SURFACE, linewidths=2, zorder=5)
        if label is None:
            continue
        # On mesure une sonde sans trait de rappel : sa boîte est celle du texte seul, bien placé.
        chosen = None
        for dx, dy in candidates:
            probe = annotate(label, x, y, dx, dy, arrow=False)
            box = probe.get_window_extent(renderer)
            probe.remove()
            if not collides(box):
                chosen = (dx, dy, box)
                break
        if chosen is None:  # aucune position libre : on garde la première, plutôt que rien
            dx, dy = candidates[0]
            probe = annotate(label, x, y, dx, dy, arrow=False)
            chosen = (dx, dy, probe.get_window_extent(renderer))
            probe.remove()
            print(f"Attention : l'étiquette « {label} » touche la courbe ou une autre étiquette.")
        annotate(label, x, y, chosen[0], chosen[1], arrow=True)
        placed.append(chosen[2])

    ax.yaxis.set_major_formatter(FuncFormatter(lambda v, _: f"{v:.0%}".replace("%", " %")))
    ax.xaxis.set_major_locator(MultipleLocator(5))
    ax.yaxis.set_major_locator(MultipleLocator(0.25))
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right", "left"):
        ax.spines[side].set_visible(False)
    ax.spines["bottom"].set_color(AXIS)
    ax.tick_params(colors=INK_2, labelsize=9, length=0)
    ax.set_xlabel("Minute de jeu", color=INK_2, fontsize=9)
    title = (f"Une remontée depuis {percent(low_p)} de chances, le plancher du modèle" if at_floor
             else f"Une remontée depuis {percent(low_p).replace('< ', 'moins de ')} de chances")
    fig.suptitle(title, x=0.07, ha="left", fontsize=13, color=INK, fontweight="bold")
    ax.set_title(f"Probabilité de victoire du futur vainqueur, évaluée à chaque événement · match Ranked du {day:%d/%m/%Y}",
                 loc="left", fontsize=9, color=INK_2, pad=10)
    fig.tight_layout()
    out = PROJECT_ROOT / args.out if not args.out.startswith(("C:", "/")) else args.out
    out = type(PROJECT_ROOT)(out)
    out.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(out, facecolor=SURFACE)
    print(f"Écrit : {out}")


if __name__ == "__main__":
    main()
