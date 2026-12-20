"""Étape 1 (bronze) : extraire un échantillon de parties Ranked du data lake vers des Parquet locaux.

On ne lit que les colonnes « garder » et « controle » de config/column_selection.csv, et on ne garde
que les parties Ranked, en mode Normal, terminées par une victoire, hors files de basse priorité,
de nouveaux joueurs et de parties non comptabilisées.

Un fichier source donne un fichier local du même nom. Un fichier déjà extrait n'est pas relu :
relancer le script ne fait que compléter l'échantillon.

Usage :
    python scripts/ingest_sample.py --since 2026-11-05 --n-files 8

    # Toutes les parties d'une période (étude des joueurs), dans une base séparée :
    WPA_DATA_DIR=data/joueurs python scripts/ingest_sample.py --since 2026-12-07 --until 2026-12-16 --all
"""

import argparse
import time
from pathlib import Path

import duckdb

from lake import (SEASON_2_START, data_dir, file_url, load_manifest, parse_date, pick_files, selected_columns,
                  sql_string, utf8_output)

RAW_DIR = data_dir() / "raw" / "match_player"


def local_name(key: str) -> str:
    """Nom du fichier local pour une clé du manifest.

    Le nom seul ne suffit pas : des fichiers de partitions différentes portent le même nom
    (par exemple part-133/…-12.parquet et part-154/…-12.parquet). On préfixe donc la partition.
    """
    path = Path(key)
    return f"{path.parent.name}_{path.stem}.parquet"


ATTEMPTS = 3  # lectures réseau tentées par fichier

FILTERS = """
    match_mode = 'Ranked'
    AND game_mode = 'Normal'
    AND match_outcome = 'TeamWin'
    AND NOT coalesce(low_pri_pool, false)
    AND NOT coalesce(new_player_pool, false)
    AND NOT coalesce(not_scored, false)
"""


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default=SEASON_2_START, help="date de début de la fenêtre (AAAA-MM-JJ)")
    parser.add_argument("--until", help="date de fin exclue (AAAA-MM-JJ) ; sans elle, la fenêtre est ouverte")
    parser.add_argument("--n-files", type=int, default=8, help="nombre de fichiers source à extraire")
    parser.add_argument("--all", action="store_true", help="extraire tous les fichiers de la fenêtre")
    args = parser.parse_args()

    manifest = load_manifest()
    until = parse_date(args.until) if args.until else None
    files = pick_files(manifest, parse_date(args.since), None if args.all else args.n_files, until)
    columns = selected_columns()
    projection = ", ".join(f'"{c}"' for c in columns)
    RAW_DIR.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    print(f"Manifest version {manifest['version']} ; {len(files)} fichiers ; {len(columns)} colonnes")

    for i, f in enumerate(files, 1):
        target = RAW_DIR / local_name(f["key"])
        if target.exists():
            present = {r[0] for r in con.execute(
                f"DESCRIBE SELECT * FROM read_parquet({sql_string(target.as_posix())})").fetchall()}
            missing = [c for c in columns if c not in present]
            if not missing:
                print(f"[{i}/{len(files)}] déjà extrait : {target.name}")
                continue
            # La sélection de colonnes a changé depuis l'extraction : on refait ce fichier.
            print(f"[{i}/{len(files)}] colonnes manquantes {missing} : nouvelle extraction de {target.name}")
        tmp = target.with_suffix(".parquet.tmp")
        start = time.monotonic()
        for attempt in range(1, ATTEMPTS + 1):
            try:
                con.execute(
                    f"""
                    COPY (
                        SELECT {projection}
                        FROM read_parquet({sql_string(file_url(manifest, f))})
                        WHERE {FILTERS}
                    ) TO {sql_string(tmp.as_posix())} (FORMAT parquet, COMPRESSION zstd)
                    """
                )
                break
            except duckdb.IOException as exc:  # coupure réseau : on réessaie, puis on abandonne
                if attempt == ATTEMPTS:
                    raise
                print(f"[{i}/{len(files)}] échec de lecture ({exc.__class__.__name__}), nouvel essai dans {30 * attempt} s")
                time.sleep(30 * attempt)
        tmp.replace(target)  # écriture atomique : pas de fichier à moitié écrit si on interrompt
        n, m = con.execute(
            f"SELECT count(*), count(DISTINCT match_id) FROM read_parquet({sql_string(target.as_posix())})"
        ).fetchone()
        print(
            f"[{i}/{len(files)}] {target.name} : {n:,} lignes Ranked sur {f['rows']:,}, "
            f"{m:,} matchs, {target.stat().st_size / 1e6:.0f} Mo, {time.monotonic() - start:.0f} s"
        )

    n, m = con.execute(
        f"SELECT count(*), count(DISTINCT match_id) FROM read_parquet({sql_string((RAW_DIR / '*.parquet').as_posix())})"
    ).fetchone()
    print(f"Total extrait : {n:,} lignes joueur, {m:,} matchs")


if __name__ == "__main__":
    main()
