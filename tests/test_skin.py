import pytest
from factories import make_osk, png

from osu_mcp import skin as skinmod
from osu_mcp.skin import DEFAULT_COMBOS, SkinError, find_skin, load_skin

INI = """[General]
Name: Test
HitCircleOverlap: 3
HitCirclePrefix: font/num

[Colours]
Combo1: 10, 20, 30
Combo2 : 40,50,60
SliderBorder: 200,200,200
SliderTrackOverride: 1,2,3
"""


def files(**extra):
    base = {"HitCircle.PNG": png(128, 128), "hitcircleoverlay@2x.png": png(256, 256), "hitcircleoverlay.png": png(128, 128),
            "approachcircle.png": png(128, 128)}
    base.update({f"font/num-{i}.png": png(20, 30) for i in range(10)})
    base.update(extra)
    return base


def test_loads_osk_with_ini_and_prefers_2x(tmp_path):
    s = load_skin(make_osk(tmp_path / "Test Skin.osk", files(), INI))
    assert s.name == "Test Skin"
    assert s.combos == [(10, 20, 30), (40, 50, 60)] and s.slider_border == (200, 200, 200) and s.slider_track == (1, 2, 3)
    assert s.overlap == 3 and s.hit_prefix == "font/num"
    hc, ov = s.sprites["hitcircle"], s.sprites["hitcircleoverlay"]
    assert (hc.w, hc.h, hc.scale_adjust) == (128, 128, 1) and (ov.w, ov.scale_adjust) == (256, 2)  # eligió @2x
    assert sorted(k for k in s.sprites if k.isdigit()) == [str(i) for i in range(10)]
    assert s.sprites["3"].w == 20 and s.sprites["3"].data[:4] == b"\x89PNG"


def test_defaults_without_ini_and_folder_skin(tmp_path):
    d = tmp_path / "MiSkin"
    d.mkdir()
    for n, data in {"hitcircle.png": png(128, 128), "default-1.png": png(10, 10)}.items():
        (d / n).write_bytes(data)
    s = load_skin(d)
    assert s.combo_color(0) == DEFAULT_COMBOS[0] and s.combo_color(5) == DEFAULT_COMBOS[1]  # cicla
    assert s.hit_prefix == "default" and "hitcircleoverlay" not in s.sprites and "1" in s.sprites


def test_combo_color_cycles(tmp_path):
    s = load_skin(make_osk(tmp_path / "a.osk", files(), INI))
    assert [s.combo_color(i) for i in range(4)] == [(10, 20, 30), (40, 50, 60), (10, 20, 30), (40, 50, 60)]


def test_find_by_name_and_errors(tmp_path):
    make_osk(tmp_path / "Yugen+owoTuna Chispa (x).osk", files(), INI)
    make_osk(tmp_path / "Seoul v9 (a).osk", files(), INI)
    make_osk(tmp_path / "Seoul v9 (b).osk", files(), INI)
    assert find_skin("yugen", [tmp_path]).name.startswith("Yugen")
    with pytest.raises(SkinError, match="Varias skins"):
        find_skin("seoul", [tmp_path])
    with pytest.raises(SkinError, match="No encontré"):
        find_skin("nada", [tmp_path])
    with pytest.raises(SkinError, match="hitcircle"):
        load_skin(make_osk(tmp_path / "vacia.osk", {"x.txt": b"hola"}))
    assert find_skin(str(tmp_path / "Seoul v9 (a).osk"), []).name == "Seoul v9 (a).osk"  # ruta exacta


def test_default_spec_from_env_then_settings(tmp_path, monkeypatch):
    monkeypatch.setattr(skinmod, "SETTINGS", tmp_path / "settings.json")
    monkeypatch.delenv("OSU_SKIN", raising=False)
    assert skinmod.default_skin_spec() is None
    skinmod.save_default_skin("yugen")
    assert skinmod.default_skin_spec() == "yugen"
    monkeypatch.setenv("OSU_SKIN", "otra")
    assert skinmod.default_skin_spec() == "otra"


def test_default_skin_con_nombre_no_ascii(tmp_path, monkeypatch):
    monkeypatch.setattr(skinmod, "SETTINGS", tmp_path / "settings.json")
    skinmod.save_default_skin("Yügen 日本")
    assert skinmod.default_skin_spec() == "Yügen 日本"
