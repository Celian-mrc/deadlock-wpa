"""Mesure le poids de chaque colonne de la table match_player du data lake deadlock-api.

Ne lit que le pied (footer) des fichiers Parquet : aucune donnée de match n'est téléchargée.
Les tailles sont celles des fichiers entiers, tous modes de jeu confondus (Ranked, Unranked, bots…),
car c'est ce qu'on paie à la lecture, quelle que soit la façon dont on filtre ensuite.

Usage :
    python scripts/column_sizes.py --since 2026-11-05 --n-files 8 --out docs/column_sizes.csv
"""

import argparse
import csv
from datetime import datetime, timezone

import duckdb

from lake import SEASON_2_START, file_url, load_manifest, parse_date, pick_files, utf8_output


def main() -> None:
    utf8_output()
    parser = argparse.ArgumentParser()
    parser.add_argument("--since", default=SEASON_2_START, help="date de début de la fenêtre (AAAA-MM-JJ)")
    parser.add_argument("--n-files", type=int, default=8)
    parser.add_argument("--out", default="docs/column_sizes.csv")
    args = parser.parse_args()

    manifest = load_manifest()
    files = pick_files(manifest, parse_date(args.since), args.n_files)
    columns = [c["name"] for c in manifest["tables"]["match_player"]["columns"]]
    urls = [file_url(manifest, f) for f in files]
    total_rows = sum(f["rows"] for f in files)

    con = duckdb.connect()
    con.execute("INSTALL httpfs; LOAD httpfs;")
    # path_in_schema vaut par exemple 'death_details.death_pos, list, element, 1' :
    # le premier segment est le nom de la colonne de premier niveau.
    rows = con.execute(
        """
        SELECT split_part(path_in_schema, ', ', 1) AS col,
               sum(total_compressed_size)   AS compressed,
               sum(total_uncompressed_size) AS uncompressed
        FROM parquet_metadata(?)
        GROUP BY col
        """,
        [urls],
    ).fetchall()
    sizes = {col: (c, u) for col, c, u in rows}
    grand_total = sum(c for c, _ in sizes.values())

    unknown = set(sizes) - set(columns)
    if unknown:
        print("Colonnes présentes dans les fichiers mais absentes du manifest :", sorted(unknown))

    with open(args.out, "w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(["column", "compressed_bytes", "uncompressed_bytes", "share_pct", "bytes_per_row"])
        for col in columns:
            c, u = sizes.get(col, (0, 0))
            writer.writerow([col, c, u, round(100 * c / grand_total, 3), round(c / total_rows, 2)])

    print(f"{len(files)} fichiers, {total_rows:,} lignes joueur, {grand_total / 1e9:.2f} Go compressés")
    print(f"Fenêtre : {datetime.fromtimestamp(files[0]['min_start_time'], timezone.utc):%Y-%m-%d} "
          f"-> {datetime.fromtimestamp(files[-1]['max_start_time'], timezone.utc):%Y-%m-%d}")
    print(f"Écrit : {args.out}")
    for col, (c, _) in sorted(sizes.items(), key=lambda kv: -kv[1][0])[:25]:
        print(f"  {100 * c / grand_total:6.2f} %  {c / total_rows:8.1f} o/ligne  {col}")


if __name__ == "__main__":
    main()
