"""Courbe de probabilité de victoire d'un match, vue du vainqueur, avec ses moments clés.

Par défaut : la plus grande remontée des matchs de test (la probabilité la plus basse du futur
vainqueur après 10 min). Nécessite compute_wpa.py.

Usage :
    python scripts/plot_wpa_example.py [--match-id ID] [--out docs/img/remontee.png]
"""

import argparse

import duckdb
import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
from matplotlib.ticker import FuncFormatter, MultipleLocator  # noqa: E402

from build_tables import DB_PATH  # noqa: E402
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
    """Pourcentage à la française ; sous 0,1 %, on n'affiche pas un trompeur « 0,0 % »."""
    return "< 0,1 %" if v < 0.001 else f"{v * 100:.1f} %".replace(".", ",")


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--match-id", type=int)
    parser.add_argument("--out", default=str(PROJECT_ROOT / "docs" / "img" / "remontee.png"))
    args = parser.parse_args()
    con = duckdb.connect(str(DB_PATH), read_only=True)

    match_id = args.match_id or con.execute("""
        SELECT w.match_id FROM wpa_wp w JOIN wpa_scope s USING (match_id) WHERE w.t >= 600
        GROUP BY 1 ORDER BY min(CASE WHEN s.team0_won THEN w.wp ELSE 1 - w.wp END) LIMIT 1""").fetchone()[0]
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
    low_t, low_p = min(((a, b) for a, b in points if a >= 600), key=lambda x: x[1])
    titan = con.execute(f"""
        SELECT destroyed_time_s FROM objectives
        WHERE match_id = {match_id} AND category = 'titan' AND owner_team = '{winner}' AND destroyed_time_s IS NOT NULL""").fetchone()
    cross = next(((a, b) for a, b in points if a > low_t and b >= 0.5), None)
    low_label = f"{mmss(low_t)} · point bas : {percent(low_p)}"
    marks = []
    if titan:
        tp = next(b for a, b in points if a >= titan[0])
        titan_label = f"{mmss(titan[0])} · son Titan tombe"
        if abs(titan[0] - low_t) < 120:
            # Deux moments à moins de 2 min d'écart : une seule étiquette, pour ne pas les superposer.
            marks.append((titan[0], tp, None, None))
            low_label = f"{titan_label}\n{low_label}" if titan[0] < low_t else f"{low_label}\n{titan_label}"
        else:
            marks.append((titan[0], tp, titan_label, (-30, 78)))
    marks.append((low_t, low_p, low_label, (-40, 100)))
    if cross:
        marks.append((cross[0], cross[1], f"{mmss(cross[0])} · repasse au-dessus de 50 %", (-12, 18)))
    marks.append((end_t, 1.0, f"{mmss(end_t)} · Core adverse détruit", (-12, -26)))

    plt.rcParams["font.family"] = ["Segoe UI", "DejaVu Sans"]
    fig, ax = plt.subplots(figsize=(9, 4.6), dpi=160)
    fig.patch.set_facecolor(SURFACE)
    ax.set_facecolor(SURFACE)
    # Tracé linéaire entre les points évalués : entre deux événements, la probabilité évolue
    # progressivement (réapparitions, horloge) ; à un événement, le saut tient en une seconde.
    ax.fill_between(t, p, 0, color=SERIES, alpha=0.10, linewidth=0)
    ax.plot(t, p, color=SERIES, linewidth=1.6, solid_joinstyle="round", solid_capstyle="round")
    ax.axhline(0.5, color=INK_2, linewidth=1.1, linestyle=(0, (6, 4)), zorder=1)
    ax.text(t[-1] + 2.1, 0.515, "50 %", color=INK_2, fontsize=9, ha="right", va="bottom")

    for x, y, label, offset in marks:
        ax.scatter([x / 60], [y], s=46, color=SERIES, edgecolors=SURFACE, linewidths=2, zorder=5)
        if label is None:
            continue
        dx, dy = offset
        ax.annotate(label, (x / 60, y), xytext=(dx, dy), textcoords="offset points", fontsize=9, color=INK,
                    ha="right" if dx < 0 else "left", va="center", multialignment="left",
                    arrowprops=dict(arrowstyle="-", color=AXIS, linewidth=0.8, shrinkA=0, shrinkB=5))

    ax.set_xlim(0, t[-1] + 2.2)
    ax.set_ylim(0, 1.04)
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
    fig.suptitle(f"Une remontée depuis {percent(low_p).replace('< ', 'moins de ')} de chances", x=0.07, ha="left", fontsize=13, color=INK, fontweight="bold")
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
