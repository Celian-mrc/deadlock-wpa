"""Étape 1 (bronze) : extraire un échantillon de parties Ranked du data lake vers des Parquet locaux.

On ne lit que les colonnes « garder » et « controle » de config/column_selection.csv, et on ne garde
que les parties Ranked, en mode Normal, terminées par une victoire, hors files de basse priorité,
de nouveaux joueurs et de parties non comptabilisées.

Un fichier source donne un fichier local du même nom. Un fichier déjà extrait n'est pas relu :
relancer le script ne fait que compléter l'échantillon.

Usage :
    python scripts/ingest_sample.py --since 2026-11-05 --n-files 8
"""

import argparse
import time
from pathlib import Path

import duckdb

from lake import (PROJECT_ROOT, SEASON_2_START, file_url, load_manifest, parse_date, pick_files, selected_columns,
                  sql_string, utf8_output)

RAW_DIR = PROJECT_ROOT / "data" / "raw" / "match_player"


def local_name(key: str) -> str:
    """Nom du fichier local pour une clé du manifest.

    Le nom seul ne suffit pas : des fichiers de partitions différentes portent le même nom
    (par exemple part-133/…-12.parquet et part-154/…-12.parquet). On préfixe donc la partition.
    """
    path = Path(key)
    return f"{path.parent.name}_{path.stem}.parquet"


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
    parser.add_argument("--n-files", type=int, default=8, help="nombre de fichiers source à extraire")
    args = parser.parse_args()

    manifest = load_manifest()
    files = pick_files(manifest, parse_date(args.since), args.n_files)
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
        con.execute(
            f"""
            COPY (
                SELECT {projection}
                FROM read_parquet({sql_string(file_url(manifest, f))})
                WHERE {FILTERS}
            ) TO {sql_string(tmp.as_posix())} (FORMAT parquet, COMPRESSION zstd)
            """
        )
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
