"""Données de référence du jeu (objets, héros, rangs) depuis l'API d'assets de deadlock-api.

Sorties dans data/reference/ (non versionné) :
    items.csv   : id, nom, type (upgrade = objet du magasin, ability, weapon), palier, prix
    heroes.csv  : id, nom
    ranks.csv   : palier, nom

Usage :
    python scripts/fetch_reference.py
"""

import csv
import json
import urllib.request

from lake import PROJECT_ROOT, utf8_output

API = "https://api.deadlock-api.com/v1/assets"
OUT_DIR = PROJECT_ROOT / "data" / "reference"


def get(path: str):
    req = urllib.request.Request(f"{API}/{path}", headers={"User-Agent": "deadlock-wpa-research/0.1"})
    with urllib.request.urlopen(req, timeout=120) as resp:
        return json.load(resp)


def write(name: str, header: list[str], rows: list[list]) -> None:
    with open(OUT_DIR / name, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(header)
        writer.writerows(rows)
    print(f"{name} : {len(rows)} lignes")


def main() -> None:
    utf8_output()
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    items = get("items")
    write("items.csv", ["item_id", "name", "item_type", "tier", "cost", "slot"],
          [[x["id"], x.get("name"), x.get("type"), x.get("item_tier"), x.get("cost"), x.get("item_slot_type")]
           for x in items])
    heroes = get("heroes")
    write("heroes.csv", ["hero_id", "name"], [[h["id"], h.get("name")] for h in heroes])
    ranks = get("ranks")
    write("ranks.csv", ["tier", "name"], [[r.get("tier"), r.get("name")] for r in ranks])


if __name__ == "__main__":
    main()
