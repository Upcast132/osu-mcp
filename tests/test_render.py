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
    assert root.tag.endswith("svg") and len(root.findall(".//s:circle", ns)) == 6  # 5 notas + 1
    assert any("0.30" in (t.text or "") for t in root.findall(".//s:text", ns))


def test_png_written_or_false(bm, tmp_path, monkeypatch):
    panels = render.build_panels(bm, None, [0.3], window_s=1.0)
    monkeypatch.setattr(render, "_pil", lambda: None)
    assert render.to_png(panels, tmp_path / "x.png") is False
    monkeypatch.undo()
    pytest.importorskip("PIL")
    out = tmp_path / "x.png"
    assert render.to_png(panels, out) is True and out.read_bytes()[:8] == b"\x89PNG\r\n\x1a\n"
