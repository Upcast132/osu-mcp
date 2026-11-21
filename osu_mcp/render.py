"""Dibujo de tramos de un mapa (con los resultados de un replay) en SVG, y PNG si hay Pillow.

El dibujo se describe con primitivas neutrales (`path`, `circle`, `line`, `gap`) y dos backends las pintan.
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
TITLE_H = 36
LEGEND_H = 34
MAX_GAP_LABELS = 8   # más notas que esto en un tramo: sin tiempos entre notas (se pisarían)
DENSE_NOTES = 8      # más notas que esto: el error de timing solo se muestra en las notas que no fueron 300
OUTLINE_PX = 1.5     # contorno oscuro de los dígitos de la skin (los blancos no se ven sobre círculos pastel)
OK, WARN, MISS = "#222222", "#e69500", "#d40000"
EARLY, LATE = "#2a6fdb", "#d4660a"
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
    return "#%02x%02x%02x" % tuple(c)


def _err_color(err: float) -> str:
    return EARLY if err < 0 else LATE


DIGIT_SCALE = 0.8  # los números de los círculos van al 80 % del tamaño del círculo (aproximación de lazer)


def _track_color(skin, combo: int) -> tuple:
    return skin.slider_track or skin.combo_color(combo)  # sin oscurecer: así se leen las notas que hay debajo


def _digits_ok(skin, panels) -> bool:
    used = {ch for p in panels for it in p.items if it["type"] == "circle" for ch in it["label"]}
    return skin is not None and all(ch in skin.sprites for ch in used)


def _digit_layout(skin, label: str, r: float):
    """→ [(dígito, x relativo al centro, escala)] centrado, con HitCircleOverlap entre dígitos."""
    k = r / 64 * DIGIT_SCALE
    ov = skin.overlap * k
    widths = [skin.sprites[ch].w / skin.sprites[ch].scale_adjust * k for ch in label]
    total = sum(widths) - ov * (len(label) - 1)
    out, x = [], -total / 2
    for ch, w in zip(label, widths):
        out.append((ch, x, k / skin.sprites[ch].scale_adjust))
        x += w - ov
    return out


def default_radius(bm: bmod.Beatmap) -> float:
    cs = bm.diff.get("CircleSize", 5)
    return 64 * (1 - 0.7 * (cs - 5) / 5) / 2 * 1.00041


def _title(c: float, n: int, results: Counter, pats: Counter, with_results: bool) -> str:
    parts = [f"{c:.2f} s", f"{n} notas"]
    if with_results:
        if results.get("miss"):
            parts.append(f"{results['miss']} miss")
        for r in ("100", "50"):
            if results.get(r):
                parts.append(f"{results[r]} de {r}")
    if pats:
        p, k = pats.most_common(1)[0]
        parts.append(f"{p} ({k})")
    return " · ".join(parts)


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
        p = Panel(title="")
        n, results, pts = len(idx), Counter(), []
        for k, i in enumerate(idx):
            o = bm.objects[i]
            h = hit_of.get(i)
            off = o.stack * off_unit
            x, y = (h["x"], h["y"]) if h else (o.x + off, o.y + off)
            col = _rgb(k, n)
            if o.kind == "slider":
                p.items.append(dict(type="path", pts=[(a + off, b + off) for a, b in bmod.slider_polyline(o)],
                                    color=col, width=radius * 1.1, combo=o.combo))
            res = h["res"] if h else None
            if res:
                results[res] += 1
            stroke = MISS if res == "miss" else WARN if res in ("100", "50") else OK
            p.items.append(dict(type="circle", x=x, y=y, r=radius, color=col, stroke=stroke, label=str(k + 1),
                                res=res, err=h.get("err") if h else None, combo=o.combo,
                                show_err=n <= DENSE_NOTES or res in ("100", "50")))
            pts.append((x, y))
        if len(pts) > 1:
            p.items.insert(0, dict(type="line", pts=pts, style="order"))
            if n <= MAX_GAP_LABELS:
                for (a, b), (ia, ib) in zip(zip(pts, pts[1:]), zip(idx, idx[1:])):
                    p.items.append(dict(type="gap", x=(a[0] + b[0]) / 2, y=(a[1] + b[1]) / 2,
                                        text=str(int(bm.objects[ib].t - bm.objects[ia].t))))
        if cursor and frames is not None and len(frames):
            sel = frames[(frames[:, 0] >= ms - half) & (frames[:, 0] <= ms + half)]
            if len(sel) > 1:
                p.items.append(dict(type="line", pts=[(float(a), float(b)) for a, b in sel[:, 1:3]], style="cursor"))
        for it in [i for i in p.items if i["type"] == "circle"]:  # al final: encima de las notas vecinas
            if it["res"] != "miss" and it["err"] is not None and it["show_err"]:
                p.items.append(dict(type="errlabel", x=it["x"], y=it["y"] + it["r"] + 20 / 1.0, err=it["err"]))
        gaps = [int(bm.objects[b].t - bm.objects[a].t) for a, b in zip(idx, idx[1:])]
        pats = Counter(pat_of.get(i, "other") for i in idx)
        p.title = _title(c, n, results, pats, bool(hit))
        p.summary = dict(center_s=round(c, 2), notes=n, gaps_ms=gaps,
                         results={r: results.get(r, 0) for r in ("300", "100", "50", "miss")} if hit else {},
                         patterns=dict(pats))
        panels.append(p)
    return panels


def _svg_defs(skin, panels, digits_ok: bool) -> list[str]:
    import base64
    keys = ["hitcircle", "hitcircleoverlay"] + ([str(i) for i in range(10) if str(i) in skin.sprites] if digits_ok else [])
    ids = {"hitcircle": "hc", "hitcircleoverlay": "hco"}
    out = ["<defs>"]
    for k in keys:
        sp = skin.sprites.get(k)
        if sp is not None:
            out.append(f'<image id="s-{ids.get(k, "d" + k)}" width="{sp.w}" height="{sp.h}" '
                       f'href="data:image/png;base64,{base64.b64encode(sp.data).decode()}"/>')
    colors = sorted({skin.combo_color(it["combo"]) for p in panels for it in p.items if it["type"] == "circle"})
    for c in colors:
        m = " ".join(f"{v:.4f}" for v in (c[0] / 255, 0, 0, 0, 0, 0, c[1] / 255, 0, 0, 0, 0, 0, c[2] / 255, 0, 0, 0, 0, 0, 1, 0))
        out.append(f'<filter id="tint-{_hex(c)[1:]}" color-interpolation-filters="sRGB">'
                   f'<feColorMatrix type="matrix" values="{m}"/></filter>')
    if digits_ok:  # filtro negro para el contorno de los dígitos
        out.insert(1 + sum(1 for o in out if o.startswith("<image")), '<filter id="tint-000000" '
                   'color-interpolation-filters="sRGB"><feColorMatrix type="matrix" '
                   'values="0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 0 1 0"/></filter>')
    out.append("</defs>")
    return out


def _svg_skin_circle(skin, it, digits_ok: bool) -> list[str]:
    x, y, r = it["x"], it["y"], it["r"]
    out = []
    for key, sid, tint in (("hitcircle", "s-hc", True), ("hitcircleoverlay", "s-hco", False)):
        sp = skin.sprites.get(key)
        if sp is None:
            continue
        f = f' filter="url(#tint-{_hex(skin.combo_color(it["combo"]))[1:]})"' if tint else ""
        out.append(f'<use href="#{sid}"{f} transform="translate({x:.1f},{y:.1f}) scale({r / 64 / sp.scale_adjust:.4f}) '
                   f'translate({-sp.w / 2:.1f},{-sp.h / 2:.1f})"/>')
    if digits_ok:
        for ch, dx, k in _digit_layout(skin, it["label"], r):
            sp = skin.sprites[ch]
            for ox, oy in ((-OUTLINE_PX, -OUTLINE_PX), (OUTLINE_PX, -OUTLINE_PX), (-OUTLINE_PX, OUTLINE_PX),
                           (OUTLINE_PX, OUTLINE_PX)):
                out.append(f'<use class="dshadow" href="#s-d{ch}" filter="url(#tint-000000)" '
                           f'transform="translate({x + dx + ox:.1f},{y + oy:.1f}) scale({k:.4f}) '
                           f'translate(0,{-sp.h / 2:.1f})"/>')
            out.append(f'<use href="#s-d{ch}" transform="translate({x + dx:.1f},{y:.1f}) scale({k:.4f}) '
                       f'translate(0,{-sp.h / 2:.1f})"/>')
    return out


LEGEND = [("ring", OK, "300"), ("ring", WARN, "100 / 50"), ("ring", MISS, "miss"),
          ("text", EARLY, "temprano (-ms)"), ("text", LATE, "tarde (+ms)")]


def _grid(panels, columns, scale):
    cols = max(1, min(columns, len(panels)))
    rows = -(-len(panels) // cols)
    return cols, rows, FIELD_W * scale, FIELD_H * scale + TITLE_H


def to_svg(panels: list[Panel], columns: int = 2, scale: float = 1.0, skin=None) -> str:
    cols, rows, pw, ph = _grid(panels, columns, scale)
    W, H = cols * pw, rows * ph + LEGEND_H
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}" '
           'font-family="sans-serif">', '<rect width="100%" height="100%" fill="#ffffff"/>']
    digits_ok = _digits_ok(skin, panels)
    if skin is not None:
        out += _svg_defs(skin, panels, digits_ok)
    for n, p in enumerate(panels):
        ox, oy = (n % cols) * pw, (n // cols) * ph
        out.append(f'<g transform="translate({ox:.1f},{oy:.1f})">')
        out.append(f'<rect x="2" y="2" width="{pw - 4:.1f}" height="{ph - 4:.1f}" fill="#fafafa" stroke="#bbbbbb"/>')
        out.append(f'<text x="12" y="24" font-size="16" fill="#222222">{escape(p.title)}</text>')
        out.append(f'<g transform="translate(0,{TITLE_H}) scale({scale}) translate({MARGIN},{MARGIN})">')
        for it in p.items:
            t = it["type"]
            if t == "line":
                pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in it["pts"])
                style = ('stroke="%s" stroke-width="3" stroke-opacity="0.8"' % CURSOR if it.get("style") == "cursor"
                         else 'stroke="#888888" stroke-width="1.5" stroke-dasharray="5,4"')
                out.append(f'<polyline points="{pts}" fill="none" {style}/>')
            elif t == "path" and skin is not None:
                pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in it["pts"])
                rr = it["width"] / 1.1
                for color, width, op in ((skin.slider_border or (255, 255, 255), 2 * rr, 0.85),
                                         (_track_color(skin, it["combo"]), 2 * rr * 0.84, 0.5)):
                    out.append(f'<polyline points="{pts}" fill="none" stroke="{_hex(color)}" stroke-opacity="{op}" '
                               f'stroke-width="{width:.1f}" stroke-linecap="round" stroke-linejoin="round"/>')
            elif t == "path":
                pts = " ".join(f"{a:.1f},{b:.1f}" for a, b in it["pts"])
                out.append(f'<polyline points="{pts}" fill="none" stroke="{_hex(it["color"])}" stroke-opacity="0.35" '
                           f'stroke-width="{it["width"]:.1f}" stroke-linecap="round" stroke-linejoin="round"/>')
            elif t == "errlabel":
                out.append(f'<text x="{it["x"]:.1f}" y="{it["y"]:.1f}" font-size="17" font-weight="bold" '
                           f'fill="{_err_color(it["err"])}" text-anchor="middle" stroke="#fafafa" '
                           f'stroke-width="3" paint-order="stroke">{it["err"]:+.0f}</text>')
            elif t == "gap":
                out.append(f'<text x="{it["x"]:.1f}" y="{it["y"] + 4:.1f}" font-size="13" fill="#666666" '
                           f'text-anchor="middle" stroke="#fafafa" stroke-width="3" paint-order="stroke">'
                           f'{escape(it["text"])}</text>')
            else:
                x, y, r = it["x"], it["y"], it["r"]
                sw = 5 if it["stroke"] != OK else 1.5
                if skin is not None:
                    out += _svg_skin_circle(skin, it, digits_ok)
                    if it["stroke"] != OK:  # el resultado se marca encima de la skin
                        out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="none" stroke="{it["stroke"]}" '
                                   f'stroke-width="{sw}"/>')
                else:
                    out.append(f'<circle cx="{x:.1f}" cy="{y:.1f}" r="{r:.1f}" fill="{_hex(it["color"])}" '
                               f'fill-opacity="0.85" stroke="{it["stroke"]}" stroke-width="{sw}"/>')
                if skin is None or not digits_ok:
                    out.append(f'<text x="{x:.1f}" y="{y + 6:.1f}" font-size="18" font-weight="bold" '
                               f'fill="#ffffff" text-anchor="middle">{escape(it["label"])}</text>')
                if it.get("res") == "miss":
                    d = r * 0.55
                    out.append(f'<g class="miss-x" stroke="{MISS}" stroke-width="7" stroke-linecap="round">'
                               f'<line x1="{x - d:.1f}" y1="{y - d:.1f}" x2="{x + d:.1f}" y2="{y + d:.1f}"/>'
                               f'<line x1="{x - d:.1f}" y1="{y + d:.1f}" x2="{x + d:.1f}" y2="{y - d:.1f}"/></g>')

        out.append("</g></g>")
    x = 14
    for kind, color, label in LEGEND:
        y = rows * ph + 22
        if kind == "ring":
            out.append(f'<circle cx="{x + 8}" cy="{y - 5}" r="8" fill="#dddddd" stroke="{color}" stroke-width="3"/>')
            x += 22
        out.append(f'<text x="{x}" y="{y}" font-size="14" fill="{color if kind == "text" else "#333333"}">'
                   f'{escape(label)}</text>')
        x += 14 + 8 * len(label)
    out.append("</svg>")
    return "\n".join(out)


def _pil():
    try:
        import PIL
        return PIL
    except ImportError:
        return None


def to_png(panels: list[Panel], path, columns: int = 2, scale: float = 0.8, skin=None) -> bool:
    """Escribe un PNG con Pillow. Devuelve False (y no escribe nada) si Pillow no está instalado."""
    if _pil() is None:
        return False
    from PIL import Image, ImageDraw, ImageFont
    cols, rows, pw, ph = _grid(panels, columns, scale)
    pw, ph = int(pw), int(ph)
    img = Image.new("RGB", (cols * pw, rows * ph + LEGEND_H), "white")
    d = ImageDraw.Draw(img, "RGBA")

    def font(size):
        try:
            return ImageFont.load_default(size=size)
        except TypeError:  # Pillow viejo sin tamaño
            return ImageFont.load_default()
    f_title, f_num, f_err, f_gap, f_leg = font(16), font(max(10, int(18 * scale))), font(max(11, int(17 * scale))), \
        font(11), font(14)

    def pt(ox, oy, x, y):
        return (ox + (x + MARGIN) * scale, oy + TITLE_H + (y + MARGIN) * scale)

    def rgb(hexcolor):
        return tuple(int(hexcolor[i:i + 2], 16) for i in (1, 3, 5))

    import io
    cache = {}

    def sprite(key, size_k, tint=None):
        """Sprite de la skin escalado a size_k px por px de textura, teñido (multiplicado) si hay color."""
        ck = (key, round(size_k, 4), tint)
        if ck not in cache:
            sp = skin.sprites[key]
            im = Image.open(io.BytesIO(sp.data)).convert("RGBA")
            im = im.resize((max(1, round(sp.w * size_k)), max(1, round(sp.h * size_k))), Image.LANCZOS)
            if tint:
                r, g, b, a = im.split()
                im = Image.merge("RGBA", (r.point(lambda v: v * tint[0] // 255), g.point(lambda v: v * tint[1] // 255),
                                          b.point(lambda v: v * tint[2] // 255), a))
            cache[ck] = im
        return cache[ck]

    def put_sprite(im, cx, cy):
        img.paste(im, (round(cx - im.width / 2), round(cy - im.height / 2)), im)

    digits_ok = _digits_ok(skin, panels)

    for n, p in enumerate(panels):
        ox, oy = (n % cols) * pw, (n // cols) * ph
        d.rectangle([ox + 2, oy + 2, ox + pw - 3, oy + ph - 3], fill=(250, 250, 250), outline=(187, 187, 187))
        d.text((ox + 12, oy + 10), p.title, fill=(34, 34, 34), font=f_title)
        for it in p.items:
            t = it["type"]
            if t == "line":
                xy = [pt(ox, oy, a, b) for a, b in it["pts"]]
                if it.get("style") == "cursor":
                    d.line(xy, fill=rgb(CURSOR) + (205,), width=3)
                else:
                    d.line(xy, fill=(136, 136, 136, 200), width=1)
            elif t == "path":
                xy = [pt(ox, oy, a, b) for a, b in it["pts"]]
                layers = ([(skin.slider_border or (255, 255, 255), it["width"] / 1.1 * 2, 217),
                           (_track_color(skin, it["combo"]), it["width"] / 1.1 * 2 * 0.84, 128)]
                          if skin is not None else [(it["color"], it["width"], 90)])
                for color, width, alpha in layers:
                    mask = Image.new("L", img.size, 0)  # discos a lo largo del camino: cuerpo suave, sin peine
                    md, rad = ImageDraw.Draw(mask), max(1.0, width * scale / 2)
                    for (x0, y0), (x1, y1) in zip(xy, xy[1:]):
                        steps = max(1, int(((x1 - x0) ** 2 + (y1 - y0) ** 2) ** 0.5 / max(1.0, rad / 3)))
                        for q in range(steps + 1):
                            cx2, cy2 = x0 + (x1 - x0) * q / steps, y0 + (y1 - y0) * q / steps
                            md.ellipse([cx2 - rad, cy2 - rad, cx2 + rad, cy2 + rad], fill=255)
                    img.paste(color, mask=mask.point(lambda v, a=alpha: v * a // 255))
            elif t == "errlabel":
                cx, cy = pt(ox, oy, it["x"], it["y"] - 8)
                d.text((cx, cy), f"{it['err']:+.0f}", fill=rgb(_err_color(it["err"])), font=f_err, anchor="mm",
                       stroke_width=2, stroke_fill=(250, 250, 250))
            elif t == "gap":
                cx, cy = pt(ox, oy, it["x"], it["y"])
                d.text((cx, cy), it["text"], fill=(102, 102, 102), font=f_gap, anchor="mm", stroke_width=2,
                       stroke_fill=(250, 250, 250))
            else:
                cx, cy = pt(ox, oy, it["x"], it["y"])
                r = it["r"] * scale
                if skin is not None:
                    tint = skin.combo_color(it["combo"])
                    for key, tinted in (("hitcircle", True), ("hitcircleoverlay", False)):
                        if key in skin.sprites:
                            sp = skin.sprites[key]
                            put_sprite(sprite(key, it["r"] / 64 / sp.scale_adjust * scale, tint if tinted else None), cx, cy)
                    if digits_ok:
                        for ch, dx, k in _digit_layout(skin, it["label"], it["r"]):
                            im, shadow = sprite(ch, k * scale), sprite(ch, k * scale, (0, 0, 0))
                            px, py = round(cx + dx * scale), round(cy - im.height / 2)
                            for ox2, oy2 in ((-1, -1), (1, -1), (-1, 1), (1, 1)):
                                img.paste(shadow, (px + ox2, py + oy2), shadow)
                            img.paste(im, (px, py), im)
                    if it["stroke"] != OK:
                        d.ellipse([cx - r, cy - r, cx + r, cy + r], outline=rgb(it["stroke"]), width=3)
                else:
                    d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=it["color"] + (215,), outline=rgb(it["stroke"]),
                              width=3 if it["stroke"] != OK else 1)
                if skin is None or not digits_ok:
                    d.text((cx, cy), it["label"], fill=(255, 255, 255), font=f_num, anchor="mm")
                if it.get("res") == "miss":
                    k = r * 0.55
                    for a, b in (((-k, -k), (k, k)), ((-k, k), (k, -k))):
                        d.line([(cx + a[0], cy + a[1]), (cx + b[0], cy + b[1])], fill=rgb(MISS), width=5)

    x, y = 14, rows * ph + 17
    for kind, color, label in LEGEND:
        if kind == "ring":
            d.ellipse([x, y - 8, x + 16, y + 8], fill=(221, 221, 221), outline=rgb(color), width=3)
            x += 22
        d.text((x, y), label, fill=rgb(color) if kind == "text" else (51, 51, 51), font=f_leg, anchor="lm")
        x += 14 + 8 * len(label)
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")
    return True
