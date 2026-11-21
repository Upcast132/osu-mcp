"""Parser de .osu, paths de slider y stacking (portado de osu!lazer, MIT)."""
from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

STACK_DISTANCE = 3


def difficulty_range(d: float, lo: float, mid: float, hi: float) -> float:
    """lo = valor en 0, mid = valor en 5, hi = valor en 10."""
    if d > 5:
        return mid + (hi - mid) * (d - 5) / 5
    if d < 5:
        return mid + (mid - lo) * (d - 5) / 5
    return mid


def preempt(ar: float) -> float:
    return difficulty_range(ar, 1800, 1200, 450)


@dataclass
class HitObject:
    x: float
    y: float
    t: float
    kind: str  # circle, slider, spinner
    end_t: float = 0.0
    curve: str = "B"
    points: list = field(default_factory=list)  # puntos de control absolutos, incluye el inicial
    slides: int = 1
    length: float = 0.0
    end_x: float = 0.0
    end_y: float = 0.0
    stack: int = 0
    new_combo: bool = False
    combo_skip: int = 0
    combo: int = 0  # índice de combo (colores de la skin)


@dataclass
class Beatmap:
    title: str
    version: str
    format_version: int
    diff: dict
    stack_leniency: float
    timing: list  # (tiempo, beat_length, uninherited)
    objects: list

    def beat_at(self, t: float) -> float:
        b = next((v for tt, v, u in self.timing if u), 500.0)
        for tt, v, u in self.timing:
            if tt > t:
                break
            if u:
                b = v
        return b

    def sv_at(self, t: float) -> float:
        sv = 1.0
        for tt, v, u in self.timing:
            if tt > t:
                break
            sv = 1.0 if u else min(max(100.0 / -v, 0.1), 10.0)
        return sv


def parse(path: str | Path) -> Beatmap:
    text = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    fmt = 14
    if text and "file format v" in text[0]:
        try:
            fmt = int(text[0].split("file format v")[1].strip())
        except ValueError:
            pass
    sec = None
    meta, diff, general, timing, objs = {}, {}, {}, [], []
    for raw in text:
        line = raw.strip()
        if not line or line.startswith("//"):
            continue
        if line.startswith("[") and line.endswith("]"):
            sec = line
            continue
        if sec in ("[Metadata]", "[General]", "[Difficulty]") and ":" in line:
            k, v = (s.strip() for s in line.split(":", 1))
            {"[Metadata]": meta, "[General]": general, "[Difficulty]": diff}[sec][k] = v
        elif sec == "[TimingPoints]":
            p = line.split(",")
            if len(p) < 2:
                continue
            bl = float(p[1])
            unin = (p[6].strip() == "1") if len(p) > 6 else bl > 0
            timing.append((float(p[0]), bl, unin))
        elif sec == "[HitObjects]":
            p = line.split(",")
            x, y, t, typ = float(p[0]), float(p[1]), float(p[2]), int(p[3])
            if typ & 8:
                objs.append(HitObject(x, y, t, "spinner", end_t=float(p[5])))
            elif typ & 2:
                parts = p[5].split("|")
                pts = [(x, y)] + [tuple(map(float, q.split(":"))) for q in parts[1:]]
                objs.append(HitObject(x, y, t, "slider", curve=parts[0], points=pts,
                                      slides=int(p[6]), length=float(p[7])))
            else:
                objs.append(HitObject(x, y, t, "circle", end_t=t))
            objs[-1].new_combo, objs[-1].combo_skip = bool(typ & 4), (typ >> 4) & 7
    idx = 0
    for i, o in enumerate(objs):  # como lazer: el primero es el combo 0; luego cada nuevo combo suma 1 + salto
        idx += (1 + o.combo_skip) if (o.new_combo and i > 0) else (o.combo_skip if (o.new_combo and i == 0) else 0)
        o.combo = idx
    timing.sort(key=lambda r: r[0])  # sort estable: conserva el orden del archivo
    d = {k: float(v) for k, v in diff.items()}
    d.setdefault("ApproachRate", d.get("OverallDifficulty", 5))
    return Beatmap(meta.get("Title", "?"), meta.get("Version", "?"), fmt, d,
                   float(general.get("StackLeniency", 0.7)), timing, objs)


# ---------------- paths de slider ----------------

def _bezier(pts: list, n: int = 0) -> list:
    pts = np.array(pts, dtype=float)
    n = n or max(50, 20 * len(pts))
    out = []
    for t in np.linspace(0, 1, n):
        q = pts.copy()
        for k in range(1, len(q)):
            q[: len(q) - k] = q[: len(q) - k] * (1 - t) + q[1: len(q) - k + 1] * t
        out.append(tuple(q[0]))
    return out


def _arc(a, b, c) -> list | None:
    (ax, ay), (bx, by), (cx, cy) = a, b, c
    d = 2 * (ax * (by - cy) + bx * (cy - ay) + cx * (ay - by))
    if abs(d) < 1e-3:
        return None
    ua = (ax * ax + ay * ay) * (by - cy) + (bx * bx + by * by) * (cy - ay) + (cx * cx + cy * cy) * (ay - by)
    ub = (ax * ax + ay * ay) * (cx - bx) + (bx * bx + by * by) * (ax - cx) + (cx * cx + cy * cy) * (bx - ax)
    ox, oy = ua / d, ub / d
    r = math.hypot(ax - ox, ay - oy)
    t0 = math.atan2(ay - oy, ax - ox)
    t1 = math.atan2(cy - oy, cx - ox)
    while t1 < t0:
        t1 += 2 * math.pi
    # sentido: si b no queda dentro del barrido, va al revés
    cross = (bx - ax) * (cy - ay) - (by - ay) * (cx - ax)
    if cross < 0:
        t1 -= 2 * math.pi
    n = max(10, int(abs(t1 - t0) * r / 2))
    return [(ox + r * math.cos(t0 + (t1 - t0) * i / n), oy + r * math.sin(t0 + (t1 - t0) * i / n))
            for i in range(n + 1)]


def _catmull(pts: list) -> list:
    out = []
    p = [pts[0]] + list(pts) + [pts[-1]]
    for i in range(1, len(p) - 2):
        p0, p1, p2, p3 = (np.array(p[j], dtype=float) for j in (i - 1, i, i + 1, i + 2))
        for t in np.linspace(0, 1, 50):
            t2, t3 = t * t, t * t * t
            v = 0.5 * (2 * p1 + (-p0 + p2) * t + (2 * p0 - 5 * p1 + 4 * p2 - p3) * t2 + (-p0 + 3 * p1 - 3 * p2 + p3) * t3)
            out.append(tuple(v))
    return out


def slider_polyline(o: HitObject) -> list:
    pts = o.points
    if o.curve == "L":
        return list(pts)
    if o.curve == "P" and len(pts) == 3:
        arc = _arc(*pts)
        if arc:
            return arc
    if o.curve == "C":
        return _catmull(pts)
    # Bezier: se parte en segmentos donde se repite un punto (ancla roja)
    out, seg = [], [pts[0]]
    for q in pts[1:]:
        if q == seg[-1]:
            out += _bezier(seg)
            seg = [q]
        else:
            seg.append(q)
    out += _bezier(seg) if len(seg) > 1 else [seg[0]]
    return out


def position_at_length(poly: list, length: float) -> tuple:
    acc = 0.0
    for i in range(1, len(poly)):
        (x0, y0), (x1, y1) = poly[i - 1], poly[i]
        seg = math.hypot(x1 - x0, y1 - y0)
        if acc + seg >= length and seg > 0:
            f = (length - acc) / seg
            return x0 + (x1 - x0) * f, y0 + (y1 - y0) * f
        acc += seg
    if len(poly) >= 2:  # el path es más corto: se extiende en línea recta
        (x0, y0), (x1, y1) = poly[-2], poly[-1]
        seg = math.hypot(x1 - x0, y1 - y0)
        if seg > 0:
            f = (length - acc) / seg
            return x1 + (x1 - x0) * f, y1 + (y1 - y0) * f
    return poly[-1]


def finalize(bm: Beatmap) -> None:
    """Calcula tiempo y posición final de los sliders."""
    mult = bm.diff.get("SliderMultiplier", 1.4)
    for o in bm.objects:
        if o.kind == "slider":
            vel = 100 * mult * bm.sv_at(o.t) / bm.beat_at(o.t)
            o.end_t = o.t + o.slides * o.length / vel
            if o.slides % 2 == 1:
                o.end_x, o.end_y = position_at_length(slider_polyline(o), o.length)
            else:
                o.end_x, o.end_y = o.x, o.y
        elif o.kind == "circle":
            o.end_t, o.end_x, o.end_y = o.t, o.x, o.y
        else:
            o.end_x, o.end_y = o.x, o.y


def reflect(bm: Beatmap, flip_x: bool, flip_y: bool) -> None:
    for o in bm.objects:
        if flip_x:
            o.x = 512 - o.x
            o.points = [(512 - px, py) for px, py in o.points]
        if flip_y:
            o.y = 384 - o.y
            o.points = [(px, 384 - py) for px, py in o.points]


def apply_stacking(bm: Beatmap, ar: float) -> None:
    """Port de OsuBeatmapProcessor.applyStacking (formato >= 6)."""
    h = bm.objects
    for o in h:
        o.stack = 0
    if not h:
        return
    thr = int(preempt(ar)) * bm.stack_leniency
    dist = lambda ax, ay, bx, by: math.hypot(ax - bx, ay - by)  # noqa: E731
    start, end = 0, len(h) - 1
    ext_start = start
    for i in range(end, start, -1):
        n = i
        oi = h[i]
        if oi.stack != 0 or oi.kind == "spinner":
            continue
        if oi.kind == "circle":
            while n - 1 >= 0:
                n -= 1
                on = h[n]
                if on.kind == "spinner":
                    continue
                if int(oi.t) - int(on.end_t) > thr:
                    break
                if n < ext_start:
                    on.stack = 0
                    ext_start = n
                if on.kind == "slider" and dist(on.end_x, on.end_y, oi.x, oi.y) < STACK_DISTANCE:
                    off = oi.stack - on.stack + 1
                    for j in range(n + 1, i + 1):
                        if dist(on.end_x, on.end_y, h[j].x, h[j].y) < STACK_DISTANCE:
                            h[j].stack -= off
                    break
                if dist(on.x, on.y, oi.x, oi.y) < STACK_DISTANCE:
                    on.stack = oi.stack + 1
                    oi = on
        elif oi.kind == "slider":
            while n - 1 >= start:
                n -= 1
                on = h[n]
                if on.kind == "spinner":
                    continue
                if oi.t - on.t > thr:
                    break
                if dist(on.end_x, on.end_y, oi.x, oi.y) < STACK_DISTANCE:
                    on.stack = oi.stack + 1
                    oi = on
