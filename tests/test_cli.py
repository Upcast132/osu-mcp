import sys

import pytest
from factories import make_osk, png

from osu_mcp import __main__ as cli
from osu_mcp import skin as skinmod


def run(monkeypatch, *args):
    monkeypatch.setattr(sys, "argv", ["osu-mcp", *args])
    cli.main()


@pytest.fixture(autouse=True)
def isolated(monkeypatch, tmp_path):
    monkeypatch.setattr(skinmod, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.delenv("OSU_SKIN", raising=False)
    monkeypatch.setenv("OSU_SKINS_DIR", str(tmp_path))
    monkeypatch.setenv("OSU_LAZER_DIR", str(tmp_path / "lazer"))  # no mirar tus exports reales
    make_osk(tmp_path / "Yugen Chispa.osk", {"hitcircle.png": png(128, 128)})


def test_skin_command_sets_shows_and_validates(monkeypatch, capsys):
    run(monkeypatch, "skin")
    assert "No hay skin por defecto" in capsys.readouterr().out
    run(monkeypatch, "skin", "yugen")
    assert "Yugen Chispa" in capsys.readouterr().out and skinmod.default_skin_spec() == "yugen"
    run(monkeypatch, "skin")
    assert "yugen" in capsys.readouterr().out
    with pytest.raises(SystemExit):
        run(monkeypatch, "skin", "no-existe")
    assert skinmod.default_skin_spec() == "yugen"  # una skin inválida no pisa la anterior
