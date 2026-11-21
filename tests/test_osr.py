from datetime import timezone

import pytest
from factories import build_osr

from osu_mcp.osr import ReplayError, read_replay

LAZER = {"client_version": "2026.1117.0-lazer", "mods": [{"acronym": "HD"}], "statistics": {"great": 10}}


def test_decimal_frames_life_bar_and_lazer_block(tmp_path):
    frames = [(0, 256, -500, 0), (1392.92, 256, -500, 0), (10.5, 100, 100, 0), (16.25, 101, 102, 1),
              (-3, 0, 0, 0), (-12345, 0, 0, 7)]
    p = tmp_path / "r.osr"
    p.write_bytes(build_osr(frames, md5="a" * 32, lazer=LAZER))
    r = read_replay(p)
    assert r.mode == 0 and r.beatmap_md5 == "a" * 32 and r.player == "Tester"
    assert (r.n300, r.n100, r.n50, r.nmiss, r.max_combo) == (10, 2, 1, 3, 99)
    assert r.life_bar == [(0.0, 1.0), (898.42, 0.5)]
    assert r.lazer == LAZER
    assert r.frames[:, 0] == pytest.approx([1403.42, 1419.67])
    assert r.frames[:, 1:].tolist() == [[100, 100, 0], [101, 102, 1]]
    assert r.timestamp.tzinfo == timezone.utc and r.timestamp.year > 2000


def test_stable_replay_has_no_lazer_block(tmp_path):
    p = tmp_path / "s.osr"
    p.write_bytes(build_osr([(5, 1, 2, 0), (7, 3, 4, 1)], version=20230101))
    r = read_replay(p)
    assert r.lazer is None
    assert r.frames.tolist() == [[5, 1, 2, 0], [12, 3, 4, 1]]


def test_frames_false_skips_decompression(tmp_path):
    p = tmp_path / "r.osr"
    p.write_bytes(build_osr([(5, 1, 2, 0)], lazer=LAZER))
    r = read_replay(p, frames=False)
    assert r.frames.shape == (0, 4) and r.lazer == LAZER


def test_truncated_file_raises(tmp_path):
    p = tmp_path / "t.osr"
    p.write_bytes(build_osr([(5, 1, 2, 0)])[:20])
    with pytest.raises(ReplayError):
        read_replay(p)


def test_lazer_accuracy_matches_the_game():
    from osu_mcp.osr import lazer_accuracy
    jump_pack = {"statistics": {"miss": 75, "meh": 2, "ok": 78, "great": 412, "large_tick_hit": 32, "ignore_miss": 26,
                                "ignore_hit": 189, "slider_tail_hit": 185},
                 "maximum_statistics": {"great": 567, "large_tick_hit": 32, "ignore_hit": 200, "slider_tail_hit": 200}}
    assert round(lazer_accuracy(jump_pack), 2) == 79.68
    assert lazer_accuracy({"statistics": {}}) is None


def test_lazer_accuracy_on_fail_uses_only_judged_objects():
    from osu_mcp.osr import lazer_accuracy
    rubiks = {"rank": "F",
              "statistics": {"miss": 72, "meh": 3, "ok": 48, "great": 665, "large_tick_miss": 3, "large_tick_hit": 252,
                             "small_bonus": 7, "large_bonus": 3, "ignore_miss": 24, "ignore_hit": 386,
                             "slider_tail_hit": 378},
              "maximum_statistics": {"great": 813, "large_tick_hit": 265, "small_bonus": 7, "large_bonus": 5,
                                     "ignore_hit": 403, "slider_tail_hit": 403}}
    # 788 notas juzgadas, 255 ticks, 402 finales de slider (378 + 24 ignore_miss)
    expected = 100 * (665 * 300 + 48 * 100 + 3 * 50 + 252 * 30 + 378 * 150) / (788 * 300 + 255 * 30 + 402 * 150)
    assert lazer_accuracy(rubiks) == pytest.approx(expected)


def test_mods_label():
    from osu_mcp.osr import mods_label
    assert mods_label([{"acronym": "DC", "settings": {"speed_change": 0.85}}, {"acronym": "HD"}]) == "DC(0.85)HD"
    assert mods_label(["HD", "DT"]) == "HDDT" and mods_label(None) == ""
