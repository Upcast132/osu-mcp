import hashlib

import pytest
from factories import OSU, build_osr, put

from osu_mcp.lazer import LazerError, LazerIndex, classify, parse_since


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "osu"
    md5 = hashlib.md5(OSU).hexdigest()
    s_osu = put(root, OSU)
    s_osr = put(root, build_osr([(0, 1, 1, 0), (10, 2, 2, 1)], md5=md5, player="Tester", counts=(8, 1, 0, 0, 0, 1)))
    put(root, b"\x89PNG\r\n\x1a\n" + b"x" * 100)
    return root, tmp_path / "idx.sqlite", md5, s_osu, s_osr


def test_classify():
    assert classify(OSU[:64]) == "osu"
    assert classify(b"\xef\xbb\xbf" + OSU[:61]) == "osu"
    assert classify(build_osr([(0, 1, 1, 0)])[:64]) == "osr"
    assert classify(b"\x89PNG" + b"0" * 60) == "other"


def test_update_and_queries(store):
    root, db, md5, s_osu, s_osr = store
    idx = LazerIndex(root, db)
    assert not idx.exists()
    with pytest.raises(LazerError):
        idx.ensure()
    assert idx.update() == dict(new=3, removed=0, osu=1, osr=1)
    assert idx.map_path(md5) == root / "files" / s_osu[0] / s_osu[:2] / s_osu
    rows = idx.replays(player="tester")
    assert len(rows) == 1
    row = rows[0]
    assert row["map"] == "Art - Song [Hard]" and row["beatmap_id"] == 123
    assert row["id"] == "lazer:" + s_osr[:12] and row["mods"] == "NM"
    assert row["accuracy"] == round(100 * (300 * 8 + 100) / (300 * 10), 2)
    assert idx.replay_path(row["id"]).name == s_osr
    assert idx.replays(beatmap="song") and not idx.replays(beatmap="otro")
    assert idx.update() == dict(new=0, removed=0, osu=0, osr=0)


def test_removed_files_leave_the_index(store):
    root, db, md5, s_osu, s_osr = store
    idx = LazerIndex(root, db)
    idx.update()
    (root / "files" / s_osr[0] / s_osr[:2] / s_osr).unlink()
    assert idx.update()["removed"] == 1
    assert idx.replays() == []


def test_bad_ids(store):
    root, db, *_ = store
    idx = LazerIndex(root, db)
    idx.update()
    with pytest.raises(LazerError):
        idx.replay_path("lazer:abc")
    with pytest.raises(LazerError):
        idx.replay_path("lazer:" + "0" * 12)


def test_missing_store(tmp_path):
    with pytest.raises(LazerError, match="OSU_LAZER_DIR"):
        LazerIndex(tmp_path / "nada", tmp_path / "i.sqlite").update()


def test_parse_since():
    assert parse_since(None) is None
    assert parse_since("24h") < parse_since("1h")
    assert parse_since("2026-11-20").endswith("+00:00")
    with pytest.raises(LazerError):
        parse_since("ayer")


def test_update_refuses_big_batches(store):
    root, db, *_ = store
    idx = LazerIndex(root, db)
    with pytest.raises(LazerError, match="osu-mcp index"):
        idx.update(max_new=2)
    assert idx.replays() == []  # no procesó nada
    assert idx.update(max_new=3)["new"] == 3


def test_replays_use_lazer_accuracy_and_rank(tmp_path):
    root = tmp_path / "osu"
    lz = {"rank": "A", "statistics": {"great": 9, "ok": 1, "slider_tail_hit": 2},
          "maximum_statistics": {"great": 10, "slider_tail_hit": 2}}
    put(root, build_osr([(0, 1, 1, 0)], player="Tester", counts=(9, 1, 0, 0, 0, 0), lazer=lz))
    idx = LazerIndex(root, tmp_path / "i.sqlite")
    idx.update()
    row = idx.replays()[0]
    assert row["rank"] == "A"
    assert row["accuracy"] == round(100 * (9 * 300 + 100 + 2 * 150) / (10 * 300 + 2 * 150), 2)


def test_replays_filters_and_extras(tmp_path):
    root = tmp_path / "osu"
    md5 = hashlib.md5(OSU).hexdigest()
    put(root, OSU)
    put(root, build_osr([(0, 1, 1, 0)], md5=md5, lazer={"online_id": 9, "mods": [
        {"acronym": "DC", "settings": {"speed_change": 0.9}}]}))
    put(root, build_osr([(0, 1, 1, 0)], md5="e" * 32))
    idx = LazerIndex(root, tmp_path / "i.sqlite")
    idx.update()
    rows = idx.replays(md5s=[md5])
    assert len(rows) == 1 and rows[0]["online_id"] == 9 and rows[0]["mods"] == "DC(0.9)"
    assert idx.replays(md5s=[]) == []
    assert idx.find_maps(beatmap_id=123)[0]["md5"] == md5
    assert idx.find_maps(text="song")[0]["title"] == "Song" and idx.find_maps(md5="f" * 32) == []
