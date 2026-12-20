"""Nommage des fichiers extraits : deux partitions peuvent contenir des fichiers de même nom."""

from ingest_sample import local_name


def test_deux_partitions_meme_nom_donnent_deux_fichiers_locaux():
    a = local_name("v1/tables/match_player/g3/base/part-133/20261219T112400Z-613140eab876-12.parquet")
    b = local_name("v1/tables/match_player/g3/base/part-154/20261219T112400Z-613140eab876-12.parquet")
    assert a != b
    assert a == "part-133_20261219T112400Z-613140eab876-12.parquet"


def _manifest(*spans):
    files = [{"key": f"f{i}", "kind": "base", "min_start_time": lo, "max_start_time": hi} for i, (lo, hi) in enumerate(spans)]
    files.append({"key": "r", "kind": "residual"})
    return {"tables": {"match_player": {"files": files}}}


def test_fenetre_fermee_garde_tout_fichier_qui_la_chevauche():
    from datetime import datetime, timezone

    from lake import pick_files

    ts = lambda h: datetime(2026, 12, 7, h, tzinfo=timezone.utc)  # noqa: E731
    manifest = _manifest((ts(0).timestamp() - 600, ts(1).timestamp()),  # commence la veille, finit dedans
                         (ts(2).timestamp(), ts(3).timestamp()),
                         (ts(5).timestamp(), ts(6).timestamp()))      # après la fin
    keys = [f["key"] for f in pick_files(manifest, ts(0), None, until=ts(4))]
    assert keys == ["f0", "f1"]
    # Sans date de fin, seuls comptent les fichiers qui commencent après le début.
    assert [f["key"] for f in pick_files(manifest, ts(0), None)] == ["f1", "f2"]
