"""Dibujo de tramos de un mapa (con los resultados de un replay) en SVG, y PNG si hay Pillow.

El dibujo se describe con primitivas neutrales (`path`, `circle`, `line`) y dos backends las pintan.
Coordenadas en el espacio de osu! (512×384); cada panel agrega un margen para los círculos del borde.
"""
from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

from . import beatmap as bmod
from .patterns import classify, note_features

MARGIN = 40
FIELD_W, FIELD_H = 512 + 2 * MARGIN, 384 + 2 * MARGIN
TITLE_H = 34
OK, WARN, MISS = "#222222", "#e69500", "#d40000"
CURSOR = "#2a6fdb"
_STOPS = [(68, 1, 84), (33, 145, 140), (253, 231, 37)]


@dataclass
class Panel:
    title: str
    items: list = field(default_factory=list)
    summary: dict = field(default_factory=dict)


def _rgb(k: int, n: int) -> tuple:
    f = 0.0 if n <= 1 else k / (n - 1)
    seg = min(int(f * 2), 1)
    t = f * 2 - seg
    a, b = _STOPS[seg], _STOPS[seg + 1]
    return tuple(int(round(a[i] + (b[i] - a[i]) * t)) for i in range(3))


def _hex(c: tuple) -> str:
    return "#%02x%02x%02x" % c


def default_radius(bm: bmod.Beatmap) -> float:
    cs = bm.diff.get("CircleSize", 5)
    return 64 * (1 - 0.7 * (cs - 5) / 5) / 2 * 1.00041


def build_panels(bm: bmod.Beatmap, hit: list | None, centers_s: list, window_s: float = 1.5,
                 radius: float | None = None, frames=None, cursor: bool = False) -> list[Panel]:
    radius = radius or default_radius(bm)
    off_unit = radius / 64 * -6.4  # desplazamiento por nivel de stacking
    feats = note_features(bm)
    pat_of = {f["top"]: p for f, p in zip(feats, classify(feats))}
    hit_of = {h["top"]: h for h in hit or []}
    half = window_s * 500.0
    panels = []
    for c in centers_s:
        ms = c * 1000.0
        idx = [i for i, o in enumerate(bm.objects) if o.kind != "spinner" and abs(o.t - ms) <= half]
        p = Panel(title=f"{c:.2f} s")
        n, results, pts = len(idx), Counter(), []
        for k, i in enumerate(idx):
            o = bm.objects[i]
            h = hit_of.get(i)
            off = o.stack * off_unit
            x, y = (h["x"], h["y"]) if h else (o.x + off, o.y + off)
            col = _rgb(k, n)
            if o.kind == "slider":
                p.items.append(dict(type="path", pts=[(a + off, b + off) for a, b in bmod.slider_polyline(o)],
                                    color=col, width=radius * 1.1))
            res = h["res"] if h else None
            if res:
                results[res] += 1
            stroke = MISS if res == "miss" else WARN if res in ("100", "50") else OK
            p.items.append(dict(type="circle", x=x, y=y, r=radius, color=col, stroke=stroke, label=str(k + 1)))
            pts.append((x, y))
        if len(pts) > 1:
            p.items.insert(0, dict(type="line", pts=pts, style="order"))
        if cursor and frames is not None and len(frames):
            sel = frames[(frames[:, 0] >= ms - half) & (frames[:, 0] <= ms + half)]
            if len(sel) > 1:
                p.items.append(dict(type="line", pts=[(float(a), float(b)) for a, b in sel[:, 1:3]], style="cursor"))
        gaps = [int(bm.objects[b].t - bm.objects[a].t) for a, b in zip(idx, idx[1:])]
        p.summary = dict(center_s=round(c, 2), notes=n, gaps_ms=gaps,
                         results={r: results.get(r, 0) for r in ("300", "100", "50", "miss")} if hit else {},
                         patterns=dict(Counter(pat_of.get(i, "other") for i in idx)))
        panels.append(p)
    return panels


def to_svg(panels: list[Panel], columns: int = 4, scale: float = 0.55) -> str:
    cols = max(1, min(columns, len(panels)))
    rows = -(-len(panels) // cols)
    pw, ph = FIELD_W * scale, FIELD_H * scale + TITLE_H
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{cols * pw:.0f}" height="{rows * ph:.0f}" '
           f'viewBox="0 0 {cols * pw:.0f} {rows * ph:.0f}" font-family="sans-serif">',
           '<rect width="100%" height="100%" fill="#ffffff"/>']
    for n, p in enumerate(panels):
        ox, oy = (n % cols) * pw, (n // cols) * ph
        out.append(f'<g transform="translate({ox:.1f},{oy:.1f})">')
        out.append(f'<rect x="2" y="2" width="{pw - 4:.1f}" height="{ph - 4:.1f}" fill="#fafafa" stroke="#bbbbbb"/>')
        out.append(f'<text x="10" y="22" font-size="14" fill="#222222">{escape(p.title)}</text>')
        out.append(f'<g transform="translate(0,{TITLE_H}) scale({scale}) translate({MARGIN},{MARGIN})">')
        for it in p.items:
            if it["type"] == "line":
                pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in it["pts"])
                style = ('stroke="%s" stroke-width="3" stroke-opacity="0.8"' % CURSOR if it.get("style") == "cursor"
                         else 'stroke="#888888" stroke-width="1.5" stroke-dasharray="5,4"')
                out.append(f'<polyline points="{pts}" fill="none" {style}/>')
            elif it["type"] == "path":
                pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in it["pts"])
                out.append(f'<polyline points="{pts}" fill="none" stroke="{_hex(it["color"])}" stroke-opacity="0.35" '
                           f'stroke-width="{it["width"]:.1f}" stroke-linecap="round" stroke-linejoin="round"/>')
            else:
                sw = 5 if it["stroke"] != OK else 1.5
                out.append(f'<circle cx="{it["x"]:.1f}" cy="{it["y"]:.1f}" r="{it["r"]:.1f}" fill="{_hex(it["color"])}" '
                           f'fill-opacity="0.85" stroke="{it["stroke"]}" stroke-width="{sw}"/>')
                out.append(f'<text x="{it["x"]:.1f}" y="{it["y"] + 6:.1f}" font-size="18" font-weight="bold" '
                           f'fill="#ffffff" text-anchor="middle">{escape(it["label"])}</text>')
        out.append("</g></g>")
    out.append("</svg>")
    return "\n".join(out)


def _pil():
    try:
        import PIL
        return PIL
    except ImportError:
        return None


def to_png(panels: list[Panel], path, columns: int = 4, scale: float = 0.6) -> bool:
    """Escribe un PNG con Pillow. Devuelve False (y no escribe nada) si Pillow no está instalado."""
    if _pil() is None:
        return False
    from PIL import Image, ImageDraw, ImageFont
    cols = max(1, min(columns, len(panels)))
    rows = -(-len(panels) // cols)
    pw, ph = int(FIELD_W * scale), int(FIELD_H * scale) + TITLE_H
    img = Image.new("RGB", (cols * pw, rows * ph), "white")
    d = ImageDraw.Draw(img, "RGBA")
    try:
        font, small = ImageFont.load_default(size=14), ImageFont.load_default(size=11)
    except TypeError:  # Pillow viejo sin tamaño
        font = small = ImageFont.load_default()

    def pt(ox, oy, x, y):
        return (ox + (x + MARGIN) * scale, oy + TITLE_H + (y + MARGIN) * scale)

    for n, p in enumerate(panels):
        ox, oy = (n % cols) * pw, (n // cols) * ph
        d.rectangle([ox + 2, oy + 2, ox + pw - 3, oy + ph - 3], fill=(250, 250, 250), outline=(187, 187, 187))
        d.text((ox + 10, oy + 8), p.title, fill=(34, 34, 34), font=font)
        for it in p.items:
            if it["type"] == "line":
                xy = [pt(ox, oy, a, b) for a, b in it["pts"]]
                if it.get("style") == "cursor":
                    d.line(xy, fill=(42, 111, 219, 205), width=3)
                else:
                    d.line(xy, fill=(136, 136, 136, 200), width=1)
            elif it["type"] == "path":
                xy = [pt(ox, oy, a, b) for a, b in it["pts"]]
                mask = Image.new("L", img.size, 0)  # una sola pasada opaca; sin rayas por superposición
                ImageDraw.Draw(mask).line(xy, fill=255, width=max(2, int(it["width"] * scale)), joint="curve")
                img.paste(it["color"], mask=mask.point(lambda v: v * 90 // 255))
            else:
                cx, cy = pt(ox, oy, it["x"], it["y"])
                r = it["r"] * scale
                stroke = tuple(int(it["stroke"][i:i + 2], 16) for i in (1, 3, 5))
                d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=it["color"] + (215,), outline=stroke,
                          width=3 if it["stroke"] != OK else 1)
                d.text((cx, cy), it["label"], fill=(255, 255, 255), font=small, anchor="mm")
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return True
