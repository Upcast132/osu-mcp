from pathlib import Path

from osu_mcp import lazer


def test_lazer_dir_sigue_el_sistema(monkeypatch, tmp_path):
    monkeypatch.delenv("OSU_LAZER_DIR", raising=False)
    monkeypatch.delenv("XDG_DATA_HOME", raising=False)
    monkeypatch.setattr(lazer.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert lazer.lazer_dir() == tmp_path / "osu"
    monkeypatch.setattr(lazer.sys, "platform", "darwin")
    assert lazer.lazer_dir() == Path.home() / "Library" / "Application Support" / "osu"
    monkeypatch.setattr(lazer.sys, "platform", "linux")
    assert lazer.lazer_dir() == Path.home() / ".local" / "share" / "osu"


def test_lazer_dir_respeta_variables(monkeypatch, tmp_path):
    monkeypatch.setenv("OSU_LAZER_DIR", str(tmp_path / "mi-lazer"))
    assert lazer.lazer_dir() == tmp_path / "mi-lazer"
