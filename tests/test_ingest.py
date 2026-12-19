"""Nommage des fichiers extraits : deux partitions peuvent contenir des fichiers de même nom."""

from ingest_sample import local_name


def test_deux_partitions_meme_nom_donnent_deux_fichiers_locaux():
    a = local_name("v1/tables/match_player/g3/base/part-133/20261219T112400Z-613140eab876-12.parquet")
    b = local_name("v1/tables/match_player/g3/base/part-154/20261219T112400Z-613140eab876-12.parquet")
    assert a != b
    assert a == "part-133_20261219T112400Z-613140eab876-12.parquet"
