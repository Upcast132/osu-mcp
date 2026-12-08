import pytest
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


def test_local_replays_with_unfinished_index_returns_note(monkeypatch, tmp_path):
    from factories import build_osr as b, put
    root = tmp_path / "osu"
    for i in range(3):
        put(root, b([(i, 1, 1, 0)], player="Tester"))
    idx_cls = lambda: server.LazerIndexCls(root, tmp_path / "i.sqlite")  # noqa: E731
    idx_cls().con()  # índice creado pero vacío
    monkeypatch.setattr(server, "LazerIndex", idx_cls)
    monkeypatch.setattr(server, "MAX_NEW_IN_TOOL", 2)
    out = server.osu_local_replays(since=None, player="Tester")
    assert out["replays"] == [] and "osu-mcp index" in out["note"]


def test_score_refs_download_from_api(monkeypatch, tmp_path):
    p = tmp_path / "s.osr"
    p.write_bytes(build_osr([(1, 1, 1, 0)]))

    class C:
        def download_replay(self, sid):
            assert sid == 42
            return p
    monkeypatch.setattr(server, "client", lambda: C())
    assert server._replay_path("score:42") == p


def test_render_requires_input():
    assert "error" in server.osu_render_map()
    assert "at" in server.osu_render_map(beatmap="123")["error"]


def test_render_writes_files(monkeypatch, tmp_path):
    from factories import make_osu
    p = tmp_path / "m.osu"
    p.write_bytes(make_osu([(100, 100, 0), (160, 100, 125), (220, 100, 250)]))
    monkeypatch.setattr(server, "RENDER_DIR", tmp_path / "out")
    monkeypatch.setattr(server, "_beatmap_path", lambda b: p)
    out = server.osu_render_map(beatmap="1", at=[0.1])
    assert out["files"]["svg"].endswith(".svg") and open(out["files"]["svg"], encoding="utf-8").read().startswith("<svg")
    assert out["panels"][0]["notes"] == 3


def test_practice_rejects_bad_pattern():
    assert "Patrón desconocido" in server.osu_find_practice(pattern="nada")["error"]


@pytest.fixture(autouse=True)
def no_default_skin(monkeypatch):
    monkeypatch.setattr(server, "default_skin_spec", lambda: None)  # que los tests no lean tu skin real


def _render_setup(monkeypatch, tmp_path):
    from factories import make_osu
    p = tmp_path / "m.osu"
    p.write_bytes(make_osu([(100, 100, 0), (160, 100, 125), (220, 100, 250)]))
    monkeypatch.setattr(server, "RENDER_DIR", tmp_path / "out")
    monkeypatch.setattr(server, "_beatmap_path", lambda b: p)


def test_render_with_skin_embeds_sprites(monkeypatch, tmp_path):
    from factories import make_osk, png
    _render_setup(monkeypatch, tmp_path)
    make_osk(tmp_path / "Mi Skin.osk", {"hitcircle.png": png(128, 128)}, None)
    out = server.osu_render_map(beatmap="1", at=[0.1], skin=str(tmp_path / "Mi Skin.osk"))
    assert out["skin"] == "Mi Skin" and "<image" in open(out["files"]["svg"], encoding="utf-8").read()


def test_render_falls_back_when_skin_is_missing(monkeypatch, tmp_path):
    _render_setup(monkeypatch, tmp_path)
    out = server.osu_render_map(beatmap="1", at=[0.1], skin="no-existe-esta-skin")
    assert out["skin"] is None and "dibujo básico" in out["note"] and "<image" not in open(out["files"]["svg"], encoding="utf-8").read()
