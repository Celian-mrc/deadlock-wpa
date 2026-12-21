"""Références par héros pour la revue : précision au tir et capacités qui infligent des dégâts aux héros.

La précision dépend surtout de l'arme du héros (un fusil à pompe ne se compare pas à un fusil de précision). La revue
compare donc chaque joueur à la médiane de son héros, calculée ici sur les métadonnées complètes déjà téléchargées
(match_metadata.py, dans <données>/metadata/), à partir du dernier relevé de chaque joueur :

- précision : tirs qui touchent / tirs (toutes cibles : héros, troopers, neutres) ;
- part des tirs qui touchent un héros ;
- headshots : coups critiques / balles qui touchent un héros.

Elle a aussi besoin de savoir quelles capacités sont faites pour toucher un adversaire. La matrice de dégâts
répond pour celles qui infligent des dégâts : pour chaque capacité de signature, la part des parties où elle a
touché au moins un héros adverse.

Sorties (agrégats, sans identifiant) : docs/donnees/precision-heros.csv et docs/donnees/capacites-heros.csv.

    WPA_DATA_DIR=data/joueurs python scripts/hero_reference.py
"""

import csv
import statistics
import time
from collections import defaultdict

import match_metadata as mm
from lake import PROJECT_ROOT, REFERENCE_DIR, utf8_output
from review_assets import hero_catalog, item_catalog

OUT_DIR = PROJECT_ROOT / "docs" / "donnees"
PRECISION_TABLE = OUT_DIR / "precision-heros.csv"
ABILITY_TABLE = OUT_DIR / "capacites-heros.csv"
MIN_SHOTS = 300          # un joueur qui a tiré moins de 300 balles ne compte pas dans les médianes
DAMAGE_STAT = 0          # stat_type des dégâts dans la matrice


def load(path):
    """Métadonnées sans les trajectoires (deux fois plus rapide)."""
    schema = mm.SCHEMA["MatchInfo"]
    mm.SCHEMA["MatchInfo"] = {k: v for k, v in schema.items() if k != 12}
    try:
        return mm.load_raw(path)
    finally:
        mm.SCHEMA["MatchInfo"] = schema


def quantile(values: list[float], q: float) -> float:
    values = sorted(values)
    i = q * (len(values) - 1)
    lo, hi = int(i), min(int(i) + 1, len(values) - 1)
    return values[lo] + (values[hi] - values[lo]) * (i - lo)


def main() -> None:
    utf8_output()
    files = sorted(mm.metadata_dir().glob("*.meta.raw"))
    if not files:
        raise SystemExit(f"Aucune métadonnée dans {mm.metadata_dir()} : lancer d'abord match_metadata.py.")
    start = time.monotonic()
    accuracy, hero_share, headshots = defaultdict(list), defaultdict(list), defaultdict(list)
    hero_matches = defaultdict(int)
    hits_heroes = defaultdict(int)  # (héros, classe de la capacité) -> parties où elle a touché un héros adverse
    for n, path in enumerate(files, 1):
        mi = load(path)
        team = {p["player_slot"]: p["team"] for p in mi["players"]}
        hero_of = {p["player_slot"]: p["hero_id"] for p in mi["players"]}
        for p in mi["players"]:
            hero_matches[p["hero_id"]] += 1
            last = p["stats"][-1] if p["stats"] else None
            if not last:
                continue
            shots = last["shots_hit"] + last["shots_missed"]
            if shots < MIN_SHOTS:
                continue
            accuracy[p["hero_id"]].append(last["shots_hit"] / shots)
            hero_share[p["hero_id"]].append(last["hero_bullets_hit"] / shots)
            if last["hero_bullets_hit"] >= 50:
                headshots[p["hero_id"]].append(last["hero_bullets_hit_crit"] / last["hero_bullets_hit"])
        dm = mi.get("damage_matrix") or {}
        details = dm.get("source_details") or {}
        names, types = details.get("source_name") or [], details.get("stat_type") or []
        seen = set()
        for dealer in dm.get("damage_dealers") or []:
            slot = dealer["dealer_player_slot"]
            if slot not in hero_of:
                continue
            for src in dealer["damage_sources"]:
                i = src["source_details_index"]
                if i >= len(names) or types[i] != DAMAGE_STAT:
                    continue
                if any(t["target_player_slot"] in team and team[t["target_player_slot"]] != team[slot] and any(t["damage"])
                       for t in src["damage_to_players"]):
                    seen.add((hero_of[slot], names[i]))
        for key in seen:
            hits_heroes[key] += 1
        if n % 500 == 0:
            print(f"{n} / {len(files)} parties ({time.monotonic() - start:.0f} s)", flush=True)

    heroes = hero_catalog()
    names_csv = {}
    with open(REFERENCE_DIR / "heroes.csv", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            names_csv[int(r["hero_id"])] = r["name"]
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    with open(PRECISION_TABLE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["hero_id", "hero", "joueurs", "precision_mediane", "precision_q1", "precision_q3",
                    "part_tirs_sur_heros_mediane", "headshots_mediane"])
        for h in sorted(accuracy):
            if len(accuracy[h]) < 30:
                continue
            w.writerow([h, names_csv.get(h, h), len(accuracy[h]), round(statistics.median(accuracy[h]), 4),
                        round(quantile(accuracy[h], 0.25), 4), round(quantile(accuracy[h], 0.75), 4),
                        round(statistics.median(hero_share[h]), 4),
                        round(statistics.median(headshots[h]), 4) if len(headshots[h]) >= 30 else ""])
    items = item_catalog()
    by_class = {i.get("class_name"): i for i in items.values() if i.get("class_name")}
    with open(ABILITY_TABLE, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["ability_id", "capacite", "hero_id", "hero", "emplacement", "parties", "part_parties_touche_un_heros"])
        for h, info in sorted(heroes.items()):
            slots = (info.get("items") or {})
            if not hero_matches.get(h):
                continue
            for k in ("signature1", "signature2", "signature3", "signature4"):
                cls = slots.get(k)
                ability = by_class.get(cls)
                if not ability:
                    continue
                w.writerow([ability["id"], ability.get("name"), h, names_csv.get(h, h), k, hero_matches[h],
                            round(hits_heroes.get((h, cls), 0) / hero_matches[h], 3)])
    print(f"{len(files)} parties en {time.monotonic() - start:.0f} s -> {PRECISION_TABLE.name}, {ABILITY_TABLE.name}")


if __name__ == "__main__":
    main()
