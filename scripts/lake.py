"""Accès au data lake deadlock-api : manifest, choix des fichiers, colonnes retenues."""

import csv
import json
import sys
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

MANIFEST_URL = "https://data.deadlock-api.com/v1/manifest.json"
PROJECT_ROOT = Path(__file__).resolve().parent.parent
COLUMN_SELECTION = PROJECT_ROOT / "config" / "column_selection.csv"

# Début de la Ranked Beta Season 2 : fenêtre de patchs retenue par défaut.
SEASON_2_START = "2026-11-05"


def load_manifest(url: str = MANIFEST_URL) -> dict:
    # L'agent par défaut « Python-urllib » reçoit un 403 : on s'identifie comme un client générique.
    req = urllib.request.Request(url, headers={"User-Agent": "deadlock-wpa-research/0.1"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.load(resp)


def parse_date(value: str) -> datetime:
    return datetime.fromisoformat(value).replace(tzinfo=timezone.utc)


def pick_files(manifest: dict, since: datetime, n_files: int) -> list[dict]:
    """Fichiers « base » de match_player couvrant la fenêtre, répartis régulièrement dans le temps.

    Les fichiers « residual » et « delta » (les ajouts des dernières heures) sont ignorés :
    ils n'indiquent pas toujours leurs dates et un échantillon n'en a pas besoin.
    """
    files = [
        f
        for f in manifest["tables"]["match_player"]["files"]
        if f.get("kind") == "base" and f.get("min_start_time", 0) >= since.timestamp()
    ]
    files.sort(key=lambda f: f["min_start_time"])
    if len(files) <= n_files:
        return files
    step = (len(files) - 1) / (n_files - 1)
    return [files[round(i * step)] for i in range(n_files)]


def file_url(manifest: dict, file: dict) -> str:
    return manifest["public_url"] + "/" + file["key"]


def selected_columns(decisions: tuple[str, ...] = ("garder", "controle")) -> list[str]:
    """Colonnes de config/column_selection.csv dont la décision figure dans `decisions`."""
    with open(COLUMN_SELECTION, encoding="utf-8") as fh:
        return [row["colonne"] for row in csv.DictReader(fh) if row["decision"] in decisions]


def utf8_output() -> None:
    """Sous Windows, une sortie redirigée est encodée en cp1252 et casse sur « ≠ » : on force l'UTF-8."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")


def sql_string(value: str) -> str:
    """Littéral SQL sûr pour une chaîne venue de l'extérieur (clé du manifest, chemin)."""
    return "'" + value.replace("'", "''") + "'"
