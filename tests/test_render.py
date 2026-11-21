import xml.etree.ElementTree as ET

import numpy as np
import pytest
from factories import make_osu

from osu_mcp import render
from osu_mcp.patterns import load_map

OBJS = [(100, 100, 0), (160, 100, 125), (220, 100, 250, "s"), (300, 200, 500), (320, 200, 625), (50, 300, 5000)]


@pytest.fixture
def bm(tmp_path):
    p = tmp_path / "m.osu"
    p.write_bytes(make_osu(OBJS))
    return load_map(p)


def _hit(bm, results):
    return [dict(top=i, t=o.t, x=o.x, y=o.y, res=results.get(i, "300")) for i, o in enumerate(bm.objects)]


def test_panel_selects_window_and_styles(bm):
    hit = _hit(bm, {1: "miss", 3: "100"})
    (panel,) = render.build_panels(bm, hit, [0.4], window_s=0.7, radius=36)  # 50 ms a 750 ms: objetos 1 a 4
    circles = [i for i in panel.items if i["type"] == "circle"]
    assert [c["label"] for c in circles] == ["1", "2", "3", "4"]  # la nota de 0 ms y la de 5 s quedan fuera
    assert [c["stroke"] for c in circles] == [render.MISS, render.OK, render.WARN, render.OK]
    assert sum(i["type"] == "path" for i in panel.items) == 1  # el slider
    s = panel.summary
    assert s["notes"] == 4 and s["results"] == {"300": 2, "100": 1, "50": 0, "miss": 1}
    assert s["gaps_ms"] == [125, 250, 125] and sum(s["patterns"].values()) == 4


def test_map_only_has_no_results(bm):
    (panel,) = render.build_panels(bm, None, [5.0], window_s=1.0)
    assert [c["stroke"] for c in panel.items if c["type"] == "circle"] == [render.OK]  # solo la nota de 5 s
    assert panel.summary["results"] == {}


def test_cursor_trace(bm):
    frames = np.array([[100.0, 10, 10, 0], [200.0, 20, 20, 1], [9000.0, 0, 0, 0]])
    (panel,) = render.build_panels(bm, None, [0.2], window_s=1.0, frames=frames, cursor=True)
    cur = [i for i in panel.items if i["type"] == "line" and i.get("style") == "cursor"]
    assert len(cur) == 1 and len(cur[0]["pts"]) == 2


def test_svg_is_valid_xml(bm):
    panels = render.build_panels(bm, _hit(bm, {1: "miss"}), [0.3, 5.0], window_s=1.0, radius=36)
    root = ET.fromstring(render.to_svg(panels, columns=2))
    ns = {"s": "http://www.w3.org/2000/svg"}
    assert root.tag.endswith("svg") and len([c for c in root.findall(".//s:circle", ns) if c.get("fill-opacity")]) == 6  # 5 + 1 notas; la leyenda no cuenta
    assert any("0.30" in (t.text or "") for t in root.findall(".//s:text", ns))


def test_png_written_or_false(bm, tmp_path, monkeypatch):
    panels = render.build_panels(bm, None, [0.3], window_s=1.0)
    monkeypatch.setattr(render, "_pil", lambda: None)
    assert render.to_png(panels, tmp_path / "x.png") is False
    monkeypatch.undo()
    pytest.importorskip("PIL")
    out = tmp_path / "x.png"
    assert render.to_png(panels, out) is True and out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"


def _hit_err(bm, spec):
    """spec: {índice: (resultado, error_ms)}"""
    return [dict(top=i, t=o.t, x=o.x, y=o.y, res=spec.get(i, ("300", 0.0))[0], err=spec.get(i, ("300", 0.0))[1])
            for i, o in enumerate(bm.objects)]


def test_title_summarises_the_section(bm):
    hit = _hit_err(bm, {1: ("miss", None), 3: ("100", 40.0)})
    (panel,) = render.build_panels(bm, hit, [0.4], window_s=0.7, radius=36)
    assert panel.title.startswith("0.40 s · 4 notas · 1 miss · 1 de 100 · ") and "×" not in panel.title


def test_notes_carry_error_and_gap_labels_only_in_short_sections(bm, tmp_path):
    hit = _hit_err(bm, {3: ("100", -17.6)})
    (panel,) = render.build_panels(bm, hit, [0.4], window_s=0.7, radius=36)
    circles = [i for i in panel.items if i["type"] == "circle"]
    assert [(c["res"], c["err"]) for c in circles][2] == ("100", -17.6)
    assert [g["text"] for g in panel.items if g["type"] == "gap"] == ["125", "250", "125"]
    p = tmp_path / "long.osu"
    p.write_bytes(make_osu([(100 + 5 * i, 100, 125 * i) for i in range(14)]))
    (long_panel,) = render.build_panels(load_map(p), None, [0.9], window_s=3.0)
    assert not [i for i in long_panel.items if i["type"] == "gap"]  # más de 12 notas: sin tiempos entre notas


def test_svg_marks_misses_errors_and_legend(bm):
    hit = _hit_err(bm, {1: ("miss", None), 3: ("100", 40.0), 2: ("300", -12.4)})
    svg = render.to_svg(render.build_panels(bm, hit, [0.4], window_s=0.7, radius=36), columns=1)
    root = ET.fromstring(svg)
    ns = {"s": "http://www.w3.org/2000/svg"}
    texts = [t.text for t in root.findall(".//s:text", ns)]
    assert "+40" in texts and "-12" in texts  # error de timing bajo la nota
    assert len(root.findall(".//s:g[@class='miss-x']", ns)) == 1
    assert any("miss" == (t or "") for t in texts) and any("tarde" in (t or "") for t in texts)  # leyenda


# ---------------- con skin ----------------
from factories import make_osk, png  # noqa: E402

from osu_mcp.skin import load_skin  # noqa: E402

SKIN_INI = "[Colours]\nCombo1: 10,20,30\nCombo2: 200,100,50\nSliderBorder: 250,250,250\n[Fonts]\nHitCircleOverlap: 4\n"


def skin(tmp_path, digits=True):
    files = {"hitcircle.png": png(128, 128), "hitcircleoverlay.png": png(128, 128, (255, 255, 255, 0)),
             "approachcircle.png": png(128, 128)}
    if digits:
        files.update({f"default-{i}.png": png(20, 30) for i in range(10)})
    return load_skin(make_osk(tmp_path / "S.osk", files, SKIN_INI))


def test_svg_uses_skin_sprites_tint_and_scale(bm, tmp_path):
    s = skin(tmp_path)
    hit = _hit_err(bm, {1: ("miss", None)})
    panels = render.build_panels(bm, hit, [0.4], window_s=0.7, radius=36)  # objetos 1 a 4: combo 0 (los 4)
    svg = render.to_svg(panels, columns=1, skin=s)
    root = ET.fromstring(svg)
    ns = {"s": "http://www.w3.org/2000/svg", "x": "http://www.w3.org/1999/xlink"}
    imgs = root.findall(".//s:defs/s:image", ns)
    assert {i.get("id") for i in imgs} >= {"s-hc", "s-hco", "s-d1", "s-d2", "s-d3", "s-d4"}
    assert all(i.get("href", "").startswith("data:image/png;base64,") for i in imgs)
    filters = root.findall(".//s:filter", ns)
    assert [f.get("id") for f in filters] == ["tint-000000", "tint-0a141e"]  # contorno negro y combo 0 (10,20,30)
    tinted = [u for u in root.findall(".//s:use[@filter]", ns) if u.get("class") != "dshadow"]
    assert len(tinted) == 4  # un hitcircle teñido por nota (los contornos de los dígitos llevan class=dshadow)
    assert len(root.findall(".//s:use[@class='dshadow']", ns)) == 4 * 4  # 4 dígitos × 4 copias oscuras de contorno
    assert "scale(0.5625)" in svg  # 36/64 px de radio, sprite 1x
    assert len(root.findall(".//s:g[@class='miss-x']", ns)) == 1  # el resultado se sigue marcando encima


def test_svg_skin_without_digits_falls_back_to_text(bm, tmp_path):
    s = skin(tmp_path, digits=False)
    svg = render.to_svg(render.build_panels(bm, None, [0.4], window_s=0.7, radius=36), columns=1, skin=s)
    root = ET.fromstring(svg)
    ns = {"s": "http://www.w3.org/2000/svg"}
    assert "s-d1" not in svg and "1" in [t.text for t in root.findall(".//s:text", ns)]


def test_png_with_skin_tints_the_hitcircle(tmp_path):
    pytest.importorskip("PIL")
    from PIL import Image
    p = tmp_path / "one.osu"
    p.write_bytes(make_osu([(256, 192, 0)]))
    panels = render.build_panels(load_map(p), None, [0.0], window_s=1.0, radius=36)
    out = tmp_path / "s.png"
    assert render.to_png(panels, out, columns=1, scale=1.0, skin=skin(tmp_path)) is True
    px = Image.open(out).convert("RGB").getpixel((int(256 + render.MARGIN - 18), int(render.TITLE_H + 192 + render.MARGIN - 18)))
    assert px == (10, 20, 30)  # hitcircle blanco × color de combo 0


def test_dense_sections_show_error_only_on_non_300_and_no_gap_labels(tmp_path):
    p = tmp_path / "d.osu"
    p.write_bytes(make_osu([(100 + 10 * i, 100, 125 * i) for i in range(10)]))
    b = load_map(p)
    hit = [dict(top=i, t=o.t, x=o.x, y=o.y, res="100" if i == 4 else "300", err=40.0 if i == 4 else 5.0)
           for i, o in enumerate(b.objects)]
    (panel,) = render.build_panels(b, hit, [0.5], window_s=1.5, radius=36)
    shown = [c["label"] for c in panel.items if c["type"] == "circle" and c["show_err"]]
    assert shown == ["5"]  # 10 notas (> 8): solo la que no fue 300
    assert not [i for i in panel.items if i["type"] == "gap"]  # más de 8 notas: sin tiempos entre notas


def test_error_labels_are_drawn_after_every_circle(bm):
    hit = _hit_err(bm, {3: ("100", 40.0)})
    svg = render.to_svg(render.build_panels(bm, hit, [0.4], window_s=0.7, radius=36), columns=1)
    assert svg.index("+40") > svg.rindex('fill-opacity="0.85"')  # el texto va encima de las notas vecinas
