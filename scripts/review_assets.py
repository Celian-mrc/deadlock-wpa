"""Icônes et carte du jeu pour la page de revue, depuis l'API d'assets de deadlock-api.

Les réponses de l'API (héros, objets et capacités, carte) et les images utilisées sont gardées dans
data/reference/assets/ (non versionné). Les images sont réduites puis intégrées à la page en data URI : la revue
reste un fichier autonome, qui n'appelle aucun serveur à l'affichage.

Sans réseau ni cache, la page s'affiche quand même, sans icônes.
"""

import base64
import io
import json
import urllib.error
import urllib.request
from pathlib import Path

from lake import REFERENCE_DIR
from match_metadata import USER_AGENT

API = "https://api.deadlock-api.com/v1/assets/{}"
ASSETS_DIR = REFERENCE_DIR / "assets"
ICON_PX = 64      # côté des icônes de héros, d'objets et de capacités
MAP_PX = 900      # côté de la minicarte
TIMEOUT_S = 60


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=TIMEOUT_S) as resp:
        return resp.read()


def catalog(name: str, query: str = "") -> list | dict | None:
    """Réponse de l'API (heroes, items, map), téléchargée une fois. None si indisponible."""
    path = ASSETS_DIR / f"{name}.json"
    if not path.exists():
        try:
            data = _get(API.format(name) + query)
        except (urllib.error.URLError, TimeoutError, OSError):
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
    return json.loads(path.read_text(encoding="utf-8"))


def image_uri(url: str | None, size: int = ICON_PX) -> str | None:
    """Image réduite à `size` pixels de côté au plus, en data URI WebP. None si indisponible."""
    if not url:
        return None
    name = url.split("/images/")[-1].replace("/", "_").rsplit(".", 1)[0] + f"_{size}.webp"
    path = ASSETS_DIR / "img" / name
    if not path.exists():
        try:
            from PIL import Image
            raw = _get(url)
            img = Image.open(io.BytesIO(raw)).convert("RGBA")
            img.thumbnail((size, size), Image.LANCZOS)
            buf = io.BytesIO()
            img.save(buf, "WEBP", quality=82, method=6)
        except (ImportError, urllib.error.URLError, TimeoutError, OSError):
            return None
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(buf.getvalue())
    return "data:image/webp;base64," + base64.b64encode(path.read_bytes()).decode("ascii")


def hero_catalog() -> dict[int, dict]:
    """Héros par identifiant : nom, images, capacités (signature1 à signature4, cette dernière étant l'ulti)."""
    return {h["id"]: h for h in catalog("heroes") or []}


def item_catalog() -> dict[int, dict]:
    """Objets, capacités et armes par identifiant (le même que dans les métadonnées et les démos)."""
    return {i["id"]: i for i in catalog("items") or []}


# Couleur des voies sur la carte du jeu (lignes de tyrolienne) : la voie de gauche est jaune, celle du centre bleue,
# celle de droite verte. Leurs numéros sont 1, 3 et 4 dans les métadonnées et 1, 4 et 6 dans les démos.
LANE_COLORS = {"#F1CC30": "jaune", "#29B1CC": "bleue", "#59B247": "verte"}


def map_assets() -> dict | None:
    """Minicarte : image, rayon de la carte (unités du jeu), positions des objectifs, voies et sites spéciaux."""
    m = catalog("map")
    if not m:
        return None
    lanes = []
    for z in m.get("zipline_paths") or []:
        ox, oy = z["origin"][0], z["origin"][1]
        pts = [(ox + p[0], oy + p[1]) for p in z["P0_points"]]
        name = LANE_COLORS.get(str(z.get("color", "")).upper())
        if name:
            lanes.append({"name": name, "color": z["color"], "points": pts})  # tracé complet de la tyrolienne
    ents = m.get("entities") or {}
    # Les positions d'objectifs de l'API sont le coin haut-gauche d'une case de 10 % de la carte : leur centre est
    # 0,05 plus loin. Vérifié sur la démo : centre = position des Walkers et des Patrons à moins de 1 pixel sur 1 024.
    # « core » (Patron, phase 2) tombe hors de la carte : le Patron garde la position de « titan », la même entité.
    structures = []
    for key, pos in (m.get("objective_positions") or {}).items():
        parts = key.split("_")  # team0_tier1_3, team1_titan
        if len(parts) < 2 or parts[1] == "core" or not parts[0].startswith("team"):
            continue
        structures.append({"owner": int(parts[0][4:]), "category": parts[1],
                           "lane": parts[2] if len(parts) > 2 else None,
                           "rel": [pos["left_relative"] + 0.05, pos["top_relative"] + 0.05]})
    return {
        "image": image_uri(m["images"].get("minimap"), MAP_PX),
        "radius": m["radius"],
        "structures": structures,
        "rifts": [e["position"][:2] for e in ents.get("unstable_rifts") or []],
        "urn_pads": [e["position"][:2] for e in ents.get("soul_urn_pads") or []],
        "lanes": lanes,
    }


def page_assets(hero_ids: set[int], item_ids: set[int], ability_ids: set[int]) -> dict:
    """Ce que la page affiche : nom et icônes des héros, objets et capacités (ou armes) de la partie."""
    heroes, items = hero_catalog(), item_catalog()
    out = {"heroes": {}, "items": {}, "abilities": {}}
    for h in hero_ids:
        info = heroes.get(h)
        if not info:
            continue
        img = info.get("images") or {}
        out["heroes"][str(h)] = {"name": info.get("name"), "icon": image_uri(img.get("icon_image_small_webp")),
                                 "mm": image_uri(img.get("minimap_image_webp"), 40)}
    for i in item_ids:
        info = items.get(i)
        if info:
            out["items"][str(i)] = {"icon": image_uri(info.get("shop_image_webp") or info.get("image_webp"))}
    for a in ability_ids:
        info = items.get(a)
        if info:
            out["abilities"][str(a)] = {"name": info.get("name"), "icon": image_uri(info.get("image_webp")),
                                        "ult": info.get("ability_type") == "ultimate"}
    return out


if __name__ == "__main__":
    for name in ("heroes", "items", "map"):
        data = catalog(name)
        print(name, "indisponible" if data is None else f"{len(data)} entrées", Path(ASSETS_DIR / f"{name}.json"))
