"""Étape 5 : Win Probability Added (WPA) par événement, par joueur et par équipe.

On évalue la probabilité de victoire de Team0 (modèle sans les objets, voir train_model.py) à t = 0,
puis juste avant (t - 1) et juste après (t) chaque instant où survient un événement daté :
    - la variation à l'instant t revient aux événements de cet instant (à parts égales s'il y en a
      plusieurs à la même seconde) ;
    - la variation entre deux instants est du « temps qui passe » : réapparitions, expiration des
      crédits Rejuvenator, horloge ;
    - la probabilité à t = 0, moins 0,5, revient au draft (et aux rangs) ;
    - la fin du match fixe la probabilité à 1 ou 0 : la variation revient à la destruction du Core.
Par construction, la somme des WPA d'une équipe sur un match vaut +0,5 pour le vainqueur et -0,5
pour le perdant ; le script le vérifie.

Attribution aux joueurs (actions individuelles) :
    - kill : le gain de l'équipe est partagé entre le tueur et ses assistants probables (voir
      wpa_kill_shares), la victime reçoit la perte de la sienne ;
    - structure détruite (Core compris) : le gain de l'équipe est partagé entre ses joueurs selon les
      dégâts aux objectifs (boss_damage) gagnés dans l'intervalle d'instantanés qui la contient ;
    - abandon : le joueur qui part reçoit la perte de son équipe.
Le reste revient à l'équipe : draft, économie (instantanés), Mid-Boss, Rejuvenator, structures
perdues, kills par des PNJ, abandons adverses, temps qui passe.

Le WPA est calculé sur les journées de test du modèle : des parties qu'il n'a jamais vues.

Sorties : tables wpa_* dans data/wpa.duckdb et docs/rapport-wpa.md.

Usage :
    python scripts/compute_wpa.py
"""

import time
from datetime import datetime, timezone

import duckdb
import joblib
import numpy as np
import pandas as pd

from build_tables import DB_PATH, build_states
from lake import PROJECT_ROOT, utf8_output
from train_model import HEROES_CSV, WPA_MODEL_PATH, build_features, load, md_table, predict_symmetric, with_time_interactions

REPORT_PATH = PROJECT_ROOT / "docs" / "rapport-wpa.md"

# Libellés des crédits. Les quatre premiers vont à un joueur, les autres à l'équipe.
PLAYER_CREDITS = ["kill", "assistance", "mort", "structure détruite", "abandon"]
# Tables lues par build_states, restreintes aux matchs du périmètre avant le calcul des états.
SCOPED_TABLES = ["deaths", "objectives", "mid_boss", "players", "snapshots", "matches", "items"]
TEAM_CREDITS = ["draft", "économie", "temps", "structure perdue", "Mid-Boss", "Rejuvenator",
                "kill par un PNJ", "abandon adverse", "fin de partie"]


def scope_sql(test_days: list[str]) -> str:
    days = ", ".join(f"DATE '{d}'" for d in test_days)
    return f"""
    -- Matchs du test. end_t = destruction du Core (ou fin du match si le Core n'est pas détruit).
    CREATE OR REPLACE TABLE wpa_scope AS
    SELECT m.match_id, m.team0_won, m.duration_s::BIGINT AS duration_s,
           coalesce(c.destroyed_time_s::BIGINT, m.duration_s::BIGINT) AS end_t,
           c.owner_team AS core_owner
    FROM matches m
    LEFT JOIN (
        SELECT * FROM objectives WHERE category = 'core' AND destroyed_time_s IS NOT NULL AND owner_team IN ('Team0', 'Team1')
        QUALIFY row_number() OVER (PARTITION BY match_id ORDER BY destroyed_time_s) = 1
    ) c ON c.match_id = m.match_id
    WHERE m.start_time::DATE IN ({days});

    -- Événements datés. gain_team = équipe qui en profite, loser_team = l'autre ;
    -- actor_slot = joueur crédité du gain, loser_slot = joueur débité de la perte.
    CREATE OR REPLACE TABLE wpa_events AS
    SELECT row_number() OVER () AS event_id, e.*
    FROM (
        SELECT d.match_id, d.t::BIGINT AS t, 'kill' AS kind,
               CASE WHEN d.victim_team = 'Team0' THEN 'Team1' ELSE 'Team0' END AS gain_team,
               d.victim_team AS loser_team,
               CASE WHEN d.killer_team IS NOT NULL AND d.killer_team <> d.victim_team THEN d.killer_slot END AS actor_slot,
               d.victim_slot AS loser_slot, NULL AS category
        FROM deaths d
        UNION ALL
        SELECT match_id, destroyed_time_s::BIGINT, 'structure',
               CASE WHEN owner_team = 'Team0' THEN 'Team1' ELSE 'Team0' END, owner_team, NULL, NULL, category
        FROM objectives
        WHERE destroyed_time_s IS NOT NULL AND category <> 'core' AND owner_team IN ('Team0', 'Team1')
        UNION ALL
        SELECT match_id, t::BIGINT, 'midboss', team_killed,
               CASE WHEN team_killed = 'Team0' THEN 'Team1' ELSE 'Team0' END, NULL, NULL, NULL
        FROM mid_boss
        -- Une équipe vide ou « Spectator » (permise par le format) ne peut pas être créditée : la
        -- table d'états n'en tient pas compte non plus, l'événement est ignoré.
        WHERE team_killed IN ('Team0', 'Team1')
        UNION ALL
        SELECT match_id, claim_t::BIGINT, 'rejuvenator', team_claimed,
               CASE WHEN team_claimed = 'Team0' THEN 'Team1' ELSE 'Team0' END, NULL, NULL, NULL
        FROM mid_boss
        WHERE team_claimed IN ('Team0', 'Team1')
        UNION ALL
        SELECT match_id, abandon_time_s::BIGINT, 'abandon',
               CASE WHEN team = 'Team0' THEN 'Team1' ELSE 'Team0' END, team, NULL, player_slot, NULL
        FROM players
        WHERE abandon_time_s IS NOT NULL
        UNION ALL
        SELECT DISTINCT match_id, t::BIGINT, 'economie', NULL, NULL, NULL, NULL, NULL
        FROM snapshots
    ) e
    JOIN wpa_scope s ON s.match_id = e.match_id
    WHERE e.t >= 1 AND e.t < s.end_t;

    CREATE OR REPLACE TABLE wpa_change_times AS SELECT DISTINCT match_id, t FROM wpa_events;

    -- Instants où évaluer la probabilité : 0, chaque instant d'événement et la seconde d'avant,
    -- et la dernière seconde avant la fin.
    CREATE OR REPLACE TABLE wpa_queries AS
    SELECT DISTINCT match_id, t FROM (
        SELECT match_id, 0::BIGINT AS t FROM wpa_scope
        UNION ALL SELECT match_id, t FROM wpa_change_times
        UNION ALL SELECT match_id, t - 1 FROM wpa_change_times
        UNION ALL SELECT match_id, end_t - 1 FROM wpa_scope
    );
    """


ATTRIBUTION_SQL = """
-- Variation à chaque instant d'événement (delta) et dérive depuis l'instant précédent (drift),
-- vues de Team0.
CREATE OR REPLACE TABLE wpa_steps AS
WITH ct AS (
    SELECT match_id, t, lag(t, 1, 0) OVER (PARTITION BY match_id ORDER BY t) AS prev_t
    FROM wpa_change_times
)
SELECT ct.match_id, ct.t, a.wp - b.wp AS delta, b.wp - p.wp AS drift
FROM ct
JOIN wpa_wp a ON a.match_id = ct.match_id AND a.t = ct.t
JOIN wpa_wp b ON b.match_id = ct.match_id AND b.t = ct.t - 1
JOIN wpa_wp p ON p.match_id = ct.match_id AND p.t = ct.prev_t;

CREATE OR REPLACE TABLE wpa_end AS
SELECT s.match_id, s.end_t, s.core_owner,
       CASE WHEN s.core_owner = 'Team0' THEN 'Team1' WHEN s.core_owner = 'Team1' THEN 'Team0' END AS core_attacker,
       b.wp - p.wp AS drift,
       s.team0_won::INT - b.wp AS delta
FROM wpa_scope s
LEFT JOIN (SELECT match_id, max(t) AS last_t FROM wpa_change_times GROUP BY 1) l ON l.match_id = s.match_id
JOIN wpa_wp b ON b.match_id = s.match_id AND b.t = s.end_t - 1
JOIN wpa_wp p ON p.match_id = s.match_id AND p.t = coalesce(l.last_t, 0);

-- Part de chaque événement (vue de Team0) et gain vu de l'équipe qui en profite.
CREATE OR REPLACE TABLE wpa_event_values AS
SELECT e.*, st.delta / count(*) OVER (PARTITION BY e.match_id, e.t) AS d0,
       CASE WHEN e.gain_team = 'Team0' THEN 1 ELSE -1 END * st.delta / count(*) OVER (PARTITION BY e.match_id, e.t) AS gain
FROM wpa_events e
JOIN wpa_steps st ON st.match_id = e.match_id AND st.t = e.t;

-- Destructions de structures (Core compris) : part de chaque attaquant dans les dégâts aux objectifs
-- gagnés entre l'instantané précédent et le suivant. Si personne n'a de dégâts, part égale.
CREATE OR REPLACE TABLE wpa_structure_shares AS
WITH st AS (
    SELECT event_id, match_id, t, gain_team FROM wpa_event_values WHERE kind = 'structure'
    UNION ALL
    SELECT -row_number() OVER (), match_id, end_t, core_attacker FROM wpa_end WHERE core_owner IS NOT NULL
),
dmg AS (
    SELECT st.event_id, p.player_slot,
           greatest(coalesce(nx.boss_damage, 0)::DOUBLE - coalesce(pv.boss_damage, 0)::DOUBLE, 0) AS dmg
    FROM st
    JOIN players p ON p.match_id = st.match_id AND p.team = st.gain_team
    ASOF LEFT JOIN snapshots pv ON pv.match_id = p.match_id AND pv.player_slot = p.player_slot AND st.t > pv.t
    ASOF LEFT JOIN snapshots nx ON nx.match_id = p.match_id AND nx.player_slot = p.player_slot AND st.t <= nx.t
)
SELECT st.event_id, st.match_id, st.t, dmg.player_slot,
       CASE WHEN sum(dmg.dmg) OVER (PARTITION BY st.event_id) > 0
            THEN dmg.dmg / sum(dmg.dmg) OVER (PARTITION BY st.event_id)
            ELSE 1.0 / count(*) OVER (PARTITION BY st.event_id) END AS share
FROM st JOIN dmg USING (event_id);

-- Kills : part du tueur et de ses assistants probables. Les données ne disent pas qui a assisté
-- chaque kill, seulement combien d'assistances chaque joueur a gagnées entre deux instantanés.
-- Si l'équipe a fait K kills dans l'intervalle et qu'un coéquipier y a gagné A assistances, il a
-- participé en moyenne à A / K de ces kills (plafonné à 1). Le tueur compte pour 1 ; le gain du kill
-- est partagé au prorata. Sans assistance connue, le tueur reçoit tout.
CREATE OR REPLACE TABLE wpa_kill_shares AS
WITH kills AS (
    SELECT event_id, match_id, t, gain_team, actor_slot FROM wpa_event_values
    WHERE kind = 'kill' AND actor_slot IS NOT NULL
),
snap_times AS (SELECT DISTINCT match_id, t FROM snapshots),
iv AS (
    SELECT k.*, coalesce(pv.t, 0) AS t0, nx.t AS t1
    FROM kills k
    ASOF LEFT JOIN snap_times pv ON pv.match_id = k.match_id AND k.t > pv.t
    ASOF LEFT JOIN snap_times nx ON nx.match_id = k.match_id AND k.t <= nx.t
),
team_kills AS (
    SELECT iv.event_id, count(*) AS n_kills
    FROM iv JOIN deaths d ON d.match_id = iv.match_id AND d.killer_team = iv.gain_team AND d.victim_team <> iv.gain_team
         AND d.t > iv.t0 AND d.t <= iv.t1
    GROUP BY 1
),
w AS (
    SELECT iv.event_id, p.player_slot, p.player_slot = iv.actor_slot AS is_killer,
           CASE WHEN p.player_slot = iv.actor_slot THEN 1.0
                WHEN tk.n_kills IS NULL THEN 0.0
                ELSE least(greatest(coalesce(a1.assists, 0)::BIGINT - coalesce(a0.assists, 0)::BIGINT, 0)::DOUBLE
                           / tk.n_kills, 1.0) END AS w
    FROM iv
    JOIN players p ON p.match_id = iv.match_id AND p.team = iv.gain_team
    LEFT JOIN team_kills tk ON tk.event_id = iv.event_id
    LEFT JOIN snapshots a1 ON a1.match_id = iv.match_id AND a1.player_slot = p.player_slot AND a1.t = iv.t1
    LEFT JOIN snapshots a0 ON a0.match_id = iv.match_id AND a0.player_slot = p.player_slot AND a0.t = iv.t0
)
SELECT event_id, player_slot, is_killer, w / sum(w) OVER (PARTITION BY event_id) AS share
FROM w;

-- Crédits : une ligne par (événement, bénéficiaire). wpa est vu de l'équipe `team`.
CREATE OR REPLACE TABLE wpa_credits AS
WITH ev AS (SELECT * FROM wpa_event_values)
-- Kills : l'équipe si le tueur n'est pas un joueur adverse ; sinon le tueur et ses assistants
-- probables (wpa_kill_shares). La victime reçoit la perte de son équipe.
SELECT match_id, t, event_id, gain_team AS team, NULL::INTEGER AS player_slot, 'kill par un PNJ' AS credit,
       gain AS wpa, NULL AS category
FROM ev WHERE kind = 'kill' AND actor_slot IS NULL
UNION ALL
SELECT ev.match_id, ev.t, ev.event_id, ev.gain_team, ks.player_slot,
       CASE WHEN ks.is_killer THEN 'kill' ELSE 'assistance' END, ev.gain * ks.share, NULL
FROM ev JOIN wpa_kill_shares ks ON ks.event_id = ev.event_id
WHERE ev.kind = 'kill'
UNION ALL
SELECT match_id, t, event_id, loser_team, loser_slot, 'mort', -gain, NULL FROM ev WHERE kind = 'kill'
UNION ALL
-- Structures : les attaquants selon leurs dégâts, la perte pour l'équipe propriétaire.
SELECT ev.match_id, ev.t, ev.event_id, ev.gain_team, sh.player_slot, 'structure détruite', ev.gain * sh.share, ev.category
FROM ev JOIN wpa_structure_shares sh ON sh.event_id = ev.event_id
WHERE ev.kind = 'structure'
UNION ALL
SELECT match_id, t, event_id, loser_team, NULL, 'structure perdue', -gain, category FROM ev WHERE kind = 'structure'
UNION ALL
-- Mid-Boss et Rejuvenator : crédits d'équipe.
SELECT match_id, t, event_id, gain_team, NULL, CASE kind WHEN 'midboss' THEN 'Mid-Boss' ELSE 'Rejuvenator' END, gain, NULL
FROM ev WHERE kind IN ('midboss', 'rejuvenator')
UNION ALL
SELECT match_id, t, event_id, loser_team, NULL, CASE kind WHEN 'midboss' THEN 'Mid-Boss' ELSE 'Rejuvenator' END, -gain, NULL
FROM ev WHERE kind IN ('midboss', 'rejuvenator')
UNION ALL
-- Abandon : le joueur qui part, et l'équipe adverse.
SELECT match_id, t, event_id, loser_team, loser_slot, 'abandon', -gain, NULL FROM ev WHERE kind = 'abandon'
UNION ALL
SELECT match_id, t, event_id, gain_team, NULL, 'abandon adverse', gain, NULL FROM ev WHERE kind = 'abandon'
UNION ALL
-- Économie (nouvel instantané de stats) : crédit d'équipe des deux côtés.
SELECT match_id, t, event_id, 'Team0', NULL, 'économie', d0, NULL FROM ev WHERE kind = 'economie'
UNION ALL
SELECT match_id, t, event_id, 'Team1', NULL, 'économie', -d0, NULL FROM ev WHERE kind = 'economie'
UNION ALL
-- Temps qui passe entre deux instants d'événement, et avant la fin.
SELECT match_id, t, NULL, 'Team0', NULL, 'temps', drift, NULL FROM wpa_steps
UNION ALL
SELECT match_id, t, NULL, 'Team1', NULL, 'temps', -drift, NULL FROM wpa_steps
UNION ALL
SELECT match_id, end_t, NULL, 'Team0', NULL, 'temps', drift, NULL FROM wpa_end
UNION ALL
SELECT match_id, end_t, NULL, 'Team1', NULL, 'temps', -drift, NULL FROM wpa_end
UNION ALL
-- Fin du match : destruction du Core (attaquants selon leurs dégâts) ou, à défaut, crédit d'équipe.
SELECT e.match_id, e.end_t, NULL, e.core_attacker, sh.player_slot, 'structure détruite',
       CASE WHEN e.core_attacker = 'Team0' THEN 1 ELSE -1 END * e.delta * sh.share, 'core'
FROM wpa_end e JOIN wpa_structure_shares sh ON sh.match_id = e.match_id AND sh.t = e.end_t AND sh.event_id < 0
UNION ALL
SELECT match_id, end_t, NULL, core_owner, NULL, 'structure perdue',
       CASE WHEN core_owner = 'Team0' THEN 1 ELSE -1 END * delta, 'core'
FROM wpa_end WHERE core_owner IS NOT NULL
UNION ALL
SELECT match_id, end_t, NULL, 'Team0', NULL, 'fin de partie', delta, NULL FROM wpa_end WHERE core_owner IS NULL
UNION ALL
SELECT match_id, end_t, NULL, 'Team1', NULL, 'fin de partie', -delta, NULL FROM wpa_end WHERE core_owner IS NULL
UNION ALL
-- Draft : probabilité de départ moins 0,5.
SELECT match_id, 0, NULL, 'Team0', NULL, 'draft', wp - 0.5, NULL FROM wpa_wp WHERE t = 0
UNION ALL
SELECT match_id, 0, NULL, 'Team1', NULL, 'draft', 0.5 - wp, NULL FROM wpa_wp WHERE t = 0;

-- Bilan par joueur et par match.
CREATE OR REPLACE TABLE wpa_players AS
SELECT p.match_id, p.player_slot, p.team, p.hero_id, (p.team = 'Team0') = s.team0_won AS won,
       p.final_kills AS kills, p.final_deaths AS deaths,
       p.final_assists AS assists,
       coalesce(sum(c.wpa) FILTER (WHERE c.credit = 'kill'), 0)               AS wpa_kills,
       coalesce(sum(c.wpa) FILTER (WHERE c.credit = 'assistance'), 0)         AS wpa_assists,
       coalesce(sum(c.wpa) FILTER (WHERE c.credit = 'mort'), 0)               AS wpa_deaths,
       coalesce(sum(c.wpa) FILTER (WHERE c.credit = 'structure détruite'), 0) AS wpa_structures,
       coalesce(sum(c.wpa) FILTER (WHERE c.credit = 'abandon'), 0)            AS wpa_abandon,
       coalesce(sum(c.wpa), 0)                                                AS wpa_individual
FROM players p
JOIN wpa_scope s ON s.match_id = p.match_id
LEFT JOIN wpa_credits c ON c.match_id = p.match_id AND c.player_slot = p.player_slot AND c.team = p.team
GROUP BY ALL;
"""


def compute_probabilities(con, model: dict, chunk: int = 4000) -> pd.DataFrame:
    """Probabilité de victoire de Team0 pour chaque état de wpa_states, par paquets de matchs (mémoire)."""
    pipe, iso, cols = model["pipeline"], model["isotonic"], model["columns"]
    match_ids = [r[0] for r in con.execute("SELECT DISTINCT match_id FROM wpa_states ORDER BY 1").fetchall()]
    out = []
    for i in range(0, len(match_ids), chunk):
        con.execute("CREATE OR REPLACE TEMP TABLE wpa_chunk AS SELECT * FROM wpa_states WHERE match_id IN (SELECT unnest(?))",
                    [match_ids[i:i + chunk]])
        states, context, souls = load("wpa_chunk", con)
        unknown = {int(h) for col in ("t0_heroes", "t1_heroes") for lst in context[col] for h in lst} - set(model["heroes"])
        if unknown:
            raise SystemExit(f"Héros inconnus du modèle : {sorted(unknown)}. Relancer train_model.py.")
        X = build_features(states, context, model["heroes"], souls)
        raw = predict_symmetric(lambda Z: pipe.predict_proba(with_time_interactions(Z[cols]))[:, 1], X)
        wp = (iso.predict(raw) + 1 - iso.predict(1 - raw)) / 2
        out.append(pd.DataFrame({"match_id": states["match_id"].to_numpy(), "t": states["t"].to_numpy(), "wp": wp}))
    wp = pd.concat(out, ignore_index=True)
    return private_start(wp, model.get("rank_gap")) if model.get("private_match") else wp


# Parties privées (scripts/match_review.py), réglé sur 853 parties de décembre 2026
START_KEPT = 0.5  # part gardée de l'avis de départ du modèle
RANK_WEIGHT, RANK_FADE = 1.5, 0.04  # effet d'un rang d'écart entre les équipes (en logit), et sa baisse par minute


def private_start(wp: pd.DataFrame, rank_gap: float | None = None, kept: float = START_KEPT) -> pd.DataFrame:
    """Corrige la courbe d'une partie privée : avis de départ réduit, et écart de rang des équipes s'il est connu.

    Le draft. Sur 853 parties privées entre habitués (décembre 2026), cet avis prédit le vainqueur,
    mais deux fois moins fort qu'annoncé : pente de calibration 0,54 (intervalle à 95 % : 0,29 à 0,80).

    Le rang. `rank_gap` est le rang moyen de Team0 moins celui de Team1, en rangs entiers, plafonné à un rang : au-delà,
    l'avantage est surestimé. Son effet baisse avec le temps, à mesure que l'état de la partie le reflète."""
    eps = 1e-6
    p = wp["wp"].clip(eps, 1 - eps)
    logit = np.log(p / (1 - p))
    start = wp["match_id"].map(logit[wp["t"] == 0].groupby(wp["match_id"]).first())
    if start.isna().any():
        raise SystemExit("Départ de partie privée impossible : un match n'a pas d'état à t = 0.")
    logit = logit - (1 - kept) * start
    if rank_gap is not None:
        weight = (RANK_WEIGHT - RANK_FADE * wp["t"] / 60).clip(lower=0)
        logit = logit + weight * min(max(rank_gap, -1.0), 1.0)
    out = 1 / (1 + np.exp(-logit))
    return wp.assign(wp=out.where((wp["wp"] > 0) & (wp["wp"] < 1), wp["wp"]))


def biggest_comeback(con) -> tuple[int, float, int]:
    """Match du test où le futur vainqueur est descendu le plus bas après 10 min : (match_id, minimum, fin).

    Départage les ex aequo par match_id, pour que le rapport et le graphique montrent le même match.
    """
    return con.execute("""
        SELECT w.match_id, min(CASE WHEN s.team0_won THEN w.wp ELSE 1 - w.wp END) AS low, any_value(s.end_t)
        FROM wpa_wp w JOIN wpa_scope s USING (match_id) WHERE w.t >= 600
        GROUP BY 1 ORDER BY 2, 1 LIMIT 1""").fetchone()


def mmss(t: int) -> str:
    return f"{int(t) // 60}:{int(t) % 60:02d}"


def write_report(con, n_states: int, elapsed: float) -> None:
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731
    one = lambda sql: con.execute(sql).fetchone()  # noqa: E731
    pct = lambda v: f"{v:+.1%}"  # noqa: E731
    hero_names = pd.read_csv(HEROES_CSV).set_index("hero_id")["name"].to_dict() if HEROES_CSV.exists() else {}

    n_matches, n_events = one("SELECT (SELECT count(*) FROM wpa_scope), (SELECT count(*) FROM wpa_events)")
    days = one("SELECT min(m.start_time)::DATE, max(m.start_time)::DATE FROM wpa_scope s JOIN matches m USING (match_id)")
    max_err = one("""
        SELECT max(abs(total - CASE WHEN (c.team = 'Team0') = s.team0_won THEN 0.5 ELSE -0.5 END))
        FROM (SELECT match_id, team, sum(wpa) AS total FROM wpa_credits GROUP BY ALL) c
        JOIN wpa_scope s USING (match_id)""")[0]

    # Comment les vainqueurs construisent leur +0,5, et ce qui fait bouger la courbe.
    winners = q("""
        SELECT c.credit, sum(c.wpa) / (SELECT count(*) FROM wpa_scope) AS per_match
        FROM wpa_credits c JOIN wpa_scope s USING (match_id)
        WHERE (c.team = 'Team0') = s.team0_won
        GROUP BY 1 ORDER BY 2 DESC""")
    winners_net = q("""
        SELECT CASE WHEN c.credit IN ('kill', 'assistance', 'mort', 'kill par un PNJ') THEN 'Kills et morts'
                    WHEN c.credit IN ('structure détruite', 'structure perdue') THEN 'Structures (Core compris)'
                    WHEN c.credit IN ('Mid-Boss', 'Rejuvenator') THEN 'Mid-Boss et Rejuvenator'
                    WHEN c.credit IN ('abandon', 'abandon adverse') THEN 'Abandons'
                    WHEN c.credit = 'temps' THEN 'Temps qui passe (réapparitions, horloge)'
                    WHEN c.credit = 'économie' THEN 'Économie (nouveaux instantanés)'
                    WHEN c.credit = 'draft' THEN 'Draft et rangs (départ)'
                    ELSE 'Fin de partie sans Core' END AS grp,
               sum(c.wpa) / (SELECT count(*) FROM wpa_scope) AS per_match
        FROM wpa_credits c JOIN wpa_scope s USING (match_id)
        WHERE (c.team = 'Team0') = s.team0_won
        GROUP BY 1 ORDER BY 2 DESC""")
    movement = q("""
        SELECT credit_group, sum(abs(v)) / (SELECT sum(abs(v)) FROM (
                   SELECT sum(wpa) v FROM wpa_credits WHERE team = 'Team0'
                   GROUP BY match_id, t, coalesce(event_id, -1), CASE WHEN credit IN ('kill', 'assistance', 'mort', 'kill par un PNJ') THEN 'kill'
                        WHEN credit IN ('structure détruite', 'structure perdue') THEN 'structure' ELSE credit END)) AS share
        FROM (SELECT CASE WHEN credit IN ('kill', 'assistance', 'mort', 'kill par un PNJ') THEN 'kills'
                          WHEN credit IN ('structure détruite', 'structure perdue') THEN 'structures'
                          ELSE credit END AS credit_group, sum(wpa) AS v
              FROM wpa_credits WHERE team = 'Team0'
              GROUP BY match_id, t, coalesce(event_id, -1), credit_group)
        GROUP BY 1 ORDER BY 2 DESC""")

    # Où passe le « temps qui passe » : entre deux événements, aucune mort ne survient, donc le nombre
    # de morts ne peut que baisser (réapparitions) ; s'il reste un mort, son temps restant diminue.
    drift_split = q("""
        WITH seg AS (
            SELECT match_id, t, drift, lag(t, 1, 0) OVER (PARTITION BY match_id ORDER BY t) AS prev_t FROM wpa_steps
        )
        SELECT CASE WHEN (b.t0_dead + b.t1_dead) < (a.t0_dead + a.t1_dead) THEN 'Au moins une réapparition'
                    WHEN (b.t0_rejuv_active + b.t1_rejuv_active) < (a.t0_rejuv_active + a.t1_rejuv_active)
                         THEN 'Fin des crédits Rejuvenator'
                    WHEN (a.t0_dead + a.t1_dead) > 0 THEN 'Un joueur est mort, son temps restant diminue'
                    ELSE 'Personne n''est mort' END,
               sum(CASE WHEN s.team0_won THEN seg.drift ELSE -seg.drift END) / (SELECT count(*) FROM wpa_scope)
        FROM seg
        JOIN wpa_states a ON a.match_id = seg.match_id AND a.t = seg.prev_t
        JOIN wpa_states b ON b.match_id = seg.match_id AND b.t = seg.t - 1
        JOIN wpa_scope s ON s.match_id = seg.match_id
        GROUP BY 1 ORDER BY 2""")
    end_drift = one("""SELECT sum(CASE WHEN s.team0_won THEN e.drift ELSE -e.drift END) / count(*)
                       FROM wpa_end e JOIN wpa_scope s USING (match_id)""")[0]
    kill_by_phase = q("""
        SELECT CASE WHEN t < 600 THEN '0–10 min' WHEN t < 1200 THEN '10–20 min' WHEN t < 1800 THEN '20–30 min' ELSE '30 min et +' END,
               avg(gain), count(*)
        FROM wpa_event_values WHERE kind = 'kill' GROUP BY 1 ORDER BY 1""")
    kill_by_victim = q("""
        WITH k AS (
            SELECT e.gain, v.net_worth::DOUBLE AS victim_nw,
                   (SELECT avg(s2.net_worth) FROM snapshots s2 WHERE s2.match_id = e.match_id AND s2.t = v.t AND s2.team = e.loser_team) AS team_avg
            FROM wpa_event_values e
            ASOF JOIN snapshots v ON v.match_id = e.match_id AND v.player_slot = e.loser_slot AND e.t >= v.t
            WHERE e.kind = 'kill' AND e.t >= 600
        )
        SELECT CASE WHEN victim_nw >= 1.2 * team_avg THEN 'victime au moins 20 % plus riche que son équipe'
                    WHEN victim_nw <= 0.8 * team_avg THEN 'victime au moins 20 % plus pauvre que son équipe'
                    ELSE 'victime dans la moyenne de son équipe' END, avg(gain), count(*)
        FROM k GROUP BY 1 ORDER BY 2 DESC""")
    structures = q("""
        SELECT category, avg(gain), count(*) FROM wpa_event_values WHERE kind = 'structure'
        GROUP BY 1 ORDER BY 2 DESC""")
    core = one("SELECT avg(abs(delta)), count(*) FROM wpa_end WHERE core_owner IS NOT NULL")
    neutral = q("""
        SELECT CASE e.kind WHEN 'midboss' THEN 'Mort du Mid-Boss' WHEN 'rejuvenator' THEN
                    CASE WHEN mb.team_claimed = mb.team_killed THEN 'Rejuvenator récupéré par l''équipe qui a tué le boss'
                         ELSE 'Rejuvenator volé par l''autre équipe' END
                    ELSE 'Abandon (gain pour l''équipe adverse)' END, avg(e.gain), count(*)
        FROM wpa_event_values e
        LEFT JOIN mid_boss mb ON mb.match_id = e.match_id AND e.kind = 'rejuvenator' AND mb.claim_t = e.t
        WHERE e.kind IN ('midboss', 'rejuvenator', 'abandon') GROUP BY 1 ORDER BY 1""")

    players = one("""
        SELECT avg(wpa_individual) FILTER (WHERE won), avg(wpa_individual) FILTER (WHERE NOT won),
               corr(wpa_individual, kills::DOUBLE - deaths::DOUBLE), count(*),
               corr(wpa_individual, kills::DOUBLE + assists::DOUBLE - deaths::DOUBLE)
        FROM wpa_players""")
    assist_share = one("""
        SELECT sum(wpa) FILTER (WHERE credit = 'assistance') / sum(wpa) FILTER (WHERE credit IN ('kill', 'assistance'))
        FROM wpa_credits""")[0]
    heroes = q("""
        SELECT hero_id, avg(wpa_individual), avg(wpa_kills), avg(wpa_assists), avg(wpa_deaths), avg(wpa_structures),
               avg(won::INT), count(*)
        FROM wpa_players GROUP BY 1 HAVING count(*) >= 1000 ORDER BY 2 DESC""")

    # Exemple : la plus grande remontée (probabilité minimale du vainqueur la plus basse).
    example = biggest_comeback(con)
    swings = q(f"""
        SELECT c.t, c.credit, c.category, p.hero_id, (c.team = 'Team0') = s.team0_won AS winner_side, sum(c.wpa) AS wpa
        FROM wpa_credits c JOIN wpa_scope s USING (match_id)
        LEFT JOIN players p ON p.match_id = c.match_id AND p.player_slot = c.player_slot
        WHERE c.match_id = {example[0]} AND c.credit NOT IN ('mort', 'structure perdue', 'temps', 'économie', 'draft')
              AND (c.team = 'Team0') = s.team0_won OR (c.match_id = {example[0]} AND c.credit IN ('kill', 'assistance', 'kill par un PNJ', 'structure détruite', 'Mid-Boss', 'Rejuvenator') AND (c.team = 'Team0') <> s.team0_won)
        GROUP BY ALL
        -- Ex aequo départagés (somme arrondie : l'ordre d'addition en parallèle varie au dernier chiffre).
        ORDER BY round(abs(sum(c.wpa)), 9) DESC, c.t, c.credit, winner_side DESC, p.hero_id NULLS FIRST LIMIT 10""")
    # Probabilité aux instants des instantanés de stats (toujours évaluée : ce sont des événements « économie »).
    curve = q(f"""
        SELECT w.t, CASE WHEN s.team0_won THEN w.wp ELSE 1 - w.wp END FROM wpa_wp w JOIN wpa_scope s USING (match_id)
        WHERE w.match_id = {example[0]}
          AND (w.t = 0 OR w.t IN (SELECT t FROM wpa_events WHERE match_id = {example[0]} AND kind = 'economie'))
        ORDER BY w.t""")

    name = lambda h: hero_names.get(int(h), str(h)) if h is not None else "—"  # noqa: E731
    report = [
        "# Rapport WPA (Win Probability Added)",
        "",
        f"*Généré par `scripts/compute_wpa.py` le {datetime.now(timezone.utc):%Y-%m-%d %H:%M} UTC. "
        "Ne pas modifier à la main : relancer le script.*",
        "",
        "## Méthode",
        "",
        "La probabilité de victoire vient du modèle de régression logistique calibrée **sans les variables "
        "d'objets** (un achat dépense des souls déjà gagnées : il ne doit pas compter comme une action). "
        "Elle est évaluée à t = 0, puis une seconde avant et à l'instant de chaque événement daté.",
        "",
        "- **Variation à l'instant d'un événement** : elle revient à cet événement, à parts égales si plusieurs "
        "tombent à la même seconde.",
        "- **Variation entre deux événements** : « temps qui passe » (réapparitions, fin des crédits "
        "Rejuvenator, horloge).",
        "- **Probabilité de départ moins 0,5** : draft et rangs.",
        "- **Fin du match** : la probabilité passe à 1 ou 0 ; la variation revient à la destruction du Core.",
        "",
        "Côté joueurs, seules les actions individuelles sont créditées. Le gain d'un kill est partagé entre "
        "le tueur et ses assistants probables : un coéquipier qui a gagné A assistances pendant que son équipe "
        "faisait K kills (entre deux instantanés) compte pour A / K, le tueur pour 1. La victime reçoit la "
        "perte. Le gain d'une structure détruite est partagé entre les attaquants selon leurs dégâts aux "
        "objectifs ; le joueur qui abandonne reçoit la perte de son équipe. Le reste revient à l'équipe.",
        "",
        "## Périmètre et contrôle",
        "",
        f"- **{n_matches:,} matchs** de test ({days[0]} → {days[1]}), jamais vus par le modèle ; "
        f"{n_events:,} événements, {n_states:,} états évalués.",
        f"- **Conservation** : la somme des WPA de chaque équipe vaut +0,5 (vainqueur) ou -0,5 (perdant). "
        f"Écart maximal constaté : {max_err:.1e}.",
        "",
        "## Comment les vainqueurs construisent leur victoire",
        "",
        "Moyenne par match des WPA de l'équipe gagnante, en solde net par famille d'événements (total : +50 %).",
        "",
        md_table(["Famille", "WPA net moyen par match"], [[c, pct(v)] for c, v in winners_net]),
        "",
        "Le temps qui passe coûte aux vainqueurs : l'avantage d'un kill est en partie temporaire "
        "(l'adversaire mort finit par réapparaître), et ce reflux est compté ici plutôt que dans le kill. "
        "La décomposition le confirme : la dérive se concentre dans les intervalles où un joueur est mort "
        "ou réapparaît.",
        "",
        md_table(["Intervalle entre deux événements", "Dérive moyenne par match (vainqueur)"],
                 [[k, pct(v)] for k, v in drift_split] + [["Entre le dernier événement et la fin", pct(end_drift)]]),
        "",
        "Détail par type de crédit :",
        "",
        md_table(["Crédit", "WPA moyen par match"], [[c, pct(v)] for c, v in winners]),
        "",
        "Part des mouvements de la courbe (somme des variations en valeur absolue) :",
        "",
        md_table(["Origine", "Part"], [[c, f"{v:.1%}"] for c, v in movement]),
        "",
        "## Valeur des événements",
        "",
        "Gain moyen pour l'équipe qui en profite.",
        "",
        md_table(["Kill", "Gain moyen", "Nombre"], [[p, pct(v), f"{n:,}"] for p, v, n in kill_by_phase]),
        "",
        md_table(["Kill après 10 min, selon la richesse de la victime", "Gain moyen", "Nombre"],
                 [[p, pct(v), f"{n:,}"] for p, v, n in kill_by_victim]),
        "",
        md_table(["Structure détruite", "Gain moyen", "Nombre"],
                 [[c, pct(v), f"{n:,}"] for c, v, n in structures] + [["core (fin du match)", pct(core[0]), f"{core[1]:,}"]]),
        "",
        md_table(["Événement", "Gain moyen", "Nombre"], [[k, pct(v), f"{n:,}"] for k, v, n in neutral]),
        "",
        "## Joueurs",
        "",
        f"- WPA individuel moyen par match : {pct(players[0])} chez les vainqueurs, {pct(players[1])} chez les perdants "
        f"({players[3]:,} joueurs-matchs).",
        f"- Les assistants reçoivent {assist_share:.1%} du gain des kills.",
        f"- Corrélation entre le WPA individuel et kills − morts : {players[2]:.2f} ; avec kills + assistances − "
        f"morts : {players[4]:.2f}.",
        "- Le WPA individuel n'est pas à somme nulle : une structure détruite crédite ses attaquants, mais sa "
        "perte est comptée à l'équipe propriétaire, pas à un joueur. D'où un WPA individuel plutôt positif.",
        "- Il mesure les kills, les assistances, les morts et la destruction de structures. Les soins et les "
        "boucliers qui ne mènent pas à un kill ne sont pas crédités, faute de données : les héros de soutien "
        "restent en partie sous-évalués.",
        "",
        "Héros classés par WPA individuel moyen par match (au moins 1 000 parties) :",
        "",
        md_table(["Héros", "WPA individuel", "dont kills", "dont assistances", "dont morts", "dont structures",
                  "Victoires", "Parties"],
                 [[name(h), pct(w), pct(k), pct(a), pct(d), pct(s), f"{v:.1%}", f"{n:,}"]
                  for h, w, k, a, d, s, v, n in heroes]),
        "",
        "## Exemple : la plus grande remontée du test",
        "",
        f"Match {example[0]} : la probabilité du vainqueur est descendue à {example[1]:.1%} après 10 min. "
        f"Fin du match à {mmss(example[2])}.",
        "",
        md_table(["Instant", "Probabilité du vainqueur"], [[mmss(t), f"{p:.1%}"] for t, p in curve]),
        "",
        md_table(["Instant", "Crédit", "Détail", "Héros", "Pour", "WPA"],
                 [[mmss(t), c, cat or "", name(h), "vainqueur" if w else "perdant", pct(v)]
                  for t, c, cat, h, w, v in swings]),
        "",
        "## Limites",
        "",
        "- **Les assistants de chaque kill sont estimés** : les données ne donnent que le nombre d'assistances "
        "par intervalle de 3 à 5 minutes. Le partage est juste en moyenne, pas kill par kill. Le jeu donne en plus "
        "une assistance à tout coéquipier proche de la victime, même sans dégâts. Les métadonnées complètes de chaque "
        "partie permettent de partager le kill selon les dégâts, soins et contrôles réels du combat "
        "([etude-partage-kills.md](etude-partage-kills.md)), mais elles ne sont pas dans le data lake.",
        "- **Compter le tueur et chaque assistant à égalité est une convention.** Créditer le tueur seul "
        "favorise les héros qui achèvent (Haze passe alors en tête) ; le partage favorise les soutiens. "
        "L'[étude sur les joueurs](etude-joueurs.md) a testé les deux règles sur 360 192 parties : une fois "
        "corrigé du héros, le WPA « tueur seul » prédit mieux les parties suivantes d'un joueur. Le partage "
        "reste la règle de ce rapport, parce qu'il crédite les assistances ; il mesure moins bien le niveau.",
        "- **L'économie est créditée à l'équipe** : le farm n'est pas encore réparti entre les joueurs, ce qui "
        "défavorise les rôles qui farment.",
        "- **Les dégâts aux objectifs** ne sont connus qu'aux instantanés : la part de chaque attaquant est "
        "mesurée sur l'intervalle de 3 à 5 minutes qui contient la destruction.",
        "- **La récupération du Rejuvenator est datée par estimation**, et `team_claimed` ne dit pas comment les "
        "cristaux ont été partagés (voir docs/mecaniques-du-jeu.md).",
        "- **Le WPA mesure une association, pas un effet causal** : il dépend du modèle et de sa calibration.",
        "",
        f"*Calcul : {elapsed:.0f} s.*",
        "",
    ]
    REPORT_PATH.write_text("\n".join(report), encoding="utf-8")


def load_wpa_model() -> dict:
    if not WPA_MODEL_PATH.exists():
        raise SystemExit(f"Modèle introuvable ({WPA_MODEL_PATH}) : lancer d'abord scripts/train_model.py.")
    return joblib.load(WPA_MODEL_PATH)


def run_wpa(con, model: dict, days: list[str], verbose: bool = True) -> int:
    """Calcule les tables wpa_* pour les matchs des journées `days` et vérifie la conservation.

    Renvoie le nombre d'états évalués. Les tables wpa_* sont remplacées à chaque appel.
    """
    start = time.monotonic()
    con.execute(scope_sql(days))
    # Les états ne dépendent que des lignes de chaque match : on restreint d'abord les tables aux matchs
    # du périmètre, sans quoi chaque appel parcourt toute la base (13 min par jour sur 9 jours complets).
    scoped = {}
    for table in SCOPED_TABLES:
        con.execute(f"CREATE OR REPLACE TEMP TABLE wpa_in_{table} AS "
                    f"SELECT * FROM {table} WHERE match_id IN (SELECT match_id FROM wpa_scope)")
        scoped[table] = f"wpa_in_{table}"
    build_states(con, "wpa_states", queries="wpa_queries", **scoped)
    n_states = con.execute("SELECT count(*) FROM wpa_states").fetchone()[0]
    if verbose:
        print(f"{n_states:,} états évalués ({time.monotonic() - start:.0f} s)")

    wp = compute_probabilities(con, model)
    con.register("wp_df", wp)
    con.execute("CREATE OR REPLACE TABLE wpa_wp AS SELECT match_id, t::BIGINT AS t, wp FROM wp_df")
    con.unregister("wp_df")
    con.execute(ATTRIBUTION_SQL)
    if verbose:
        print(f"Crédits calculés ({time.monotonic() - start:.0f} s)")

    max_err = con.execute("""
        SELECT max(abs(total - CASE WHEN (c.team = 'Team0') = s.team0_won THEN 0.5 ELSE -0.5 END))
        FROM (SELECT match_id, team, sum(wpa) AS total FROM wpa_credits GROUP BY ALL) c
        JOIN wpa_scope s USING (match_id)""").fetchone()[0]
    if max_err is None or max_err > 1e-6:
        raise SystemExit(f"Conservation non respectée : écart maximal {max_err}.")
    if verbose:
        print(f"Conservation vérifiée (écart maximal {max_err:.1e})")
    return n_states


def main() -> None:
    utf8_output()
    start = time.monotonic()
    model = load_wpa_model()
    con = duckdb.connect(str(DB_PATH))
    n_states = run_wpa(con, model, model["splits"]["test"])
    write_report(con, n_states, time.monotonic() - start)
    print(f"Rapport : {REPORT_PATH.relative_to(PROJECT_ROOT)} ({time.monotonic() - start:.0f} s)")


if __name__ == "__main__":
    main()
