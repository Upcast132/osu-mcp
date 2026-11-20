from factories import build_osr

from osu_mcp import server


def test_replay_info_reads_lazer_export(tmp_path):
    p = tmp_path / "export.osr"
    p.write_bytes(build_osr([(898.42, 1, 1, 0)], lazer={"client_version": "2026.1117.0-lazer",
                                                        "mods": [{"acronym": "HD"}]}))
    out = server.osu_replay_info(str(p))
    assert out["player"] == "Tester" and out["client"] == "2026.1117.0-lazer"
    assert out["mods"] == [{"acronym": "HD"}]


def test_bad_detail_is_an_error(tmp_path):
    p, m = tmp_path / "r.osr", tmp_path / "m.osu"
    p.write_bytes(build_osr([(1, 1, 1, 0)]))
    m.write_bytes(b"osu file format v14\n")
    out = server.osu_analyze_replay(str(p), beatmap_path=str(m), detail="mucho")
    assert "detail" in out["error"]


def test_local_replays_without_index(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "LazerIndex", lambda: server.LazerIndexCls(tmp_path / "osu", tmp_path / "i.sqlite"))
    out = server.osu_local_replays()
    assert "osu-mcp index" in out["error"]
