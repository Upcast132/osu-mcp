"""Patrones de un mapa de osu!standard y su cruce con el juicio de un replay."""
from __future__ import annotations

import math
from collections import Counter

import numpy as np

from . import beatmap as bmod
from .analysis import _ur

JUMP_PX = 150
SHARP_TURN = 120
STACK_PX = 3
SECTION_S = 15
RUN_PATTERNS = ("jump_to_stream", "zigzag_stream", "stream", "slider_chain", "burst")
PATTERNS = RUN_PATTERNS + ("jump", "stack", "other")
LABELS = {
    "jump_to_stream": "primeras 3 notas de un stream al que se entra con un salto",
    "zigzag_stream": "nota de stream con giro brusco (más de 120°)",
    "stream": "stream de 5 o más notas a 1/4 o menos",
    "slider_chain": "slider dentro de una secuencia a 1/4 o menos",
    "burst": "ráfaga de 2 a 4 notas a 1/4 o menos",
    "jump": "salto de 150 px o más, a un beat o menos",
    "stack": "nota apilada sobre la anterior",
    "other": "resto: ritmo lento o spacing corto",
}


def load_map(path) -> bmod.Beatmap:
    bm = bmod.parse(path)
    bmod.finalize(bm)
    bmod.apply_stacking(bm, bm.diff.get("ApproachRate", 5))
    return bm


def note_features(bm: bmod.Beatmap) -> list[dict]:
    """Una entrada por objeto juzgable (sin spinners); 'top' es su índice en bm.objects."""
    objs = [(i, o) for i, o in enumerate(bm.objects) if o.kind != "spinner"]
    out = []
    for k, (i, o) in enumerate(objs):
        f = dict(top=i, t=o.t, kind=o.kind, gap=None, beat=bm.beat_at(o.t), dist=0.0, turn=None)
        if k:
            p = objs[k - 1][1]
            f["gap"] = o.t - p.t
            f["dist"] = math.hypot(o.x - p.end_x, o.y - p.end_y)
            if k >= 2:
                q = objs[k - 2][1]
                v1, v2 = (p.x - q.end_x, p.y - q.end_y), (o.x - p.end_x, o.y - p.end_y)
                n1, n2 = math.hypot(*v1), math.hypot(*v2)
                if n1 > 5 and n2 > 5:
                    c = (v1[0] * v2[0] + v1[1] * v2[1]) / (n1 * n2)
                    f["turn"] = math.degrees(math.acos(max(-1.0, min(1.0, c))))
        out.append(f)
    return out


def _runs(feats: list[dict]) -> list[list[int]]:
    """Índices de notas consecutivas separadas por 1/4 de beat o menos (grupos de 2 o más)."""
    runs, cur = [], [0] if feats else []
    for k in range(1, len(feats)):
        f = feats[k]
        if f["gap"] <= f["beat"] / 4 + 5:
            cur.append(k)
        else:
            runs.append(cur)
            cur = [k]
    if cur:
        runs.append(cur)
    return [r for r in runs if len(r) >= 2]


def classify(feats: list[dict]) -> list[str]:
    pat = ["other"] * len(feats)
    member = {}
    for r in _runs(feats):
        for pos, k in enumerate(r):
            member[k] = (r, pos)
    for k, f in enumerate(feats):
        if k in member:
            r, pos = member[k]
            first = feats[r[0]]
            entry = first["gap"] is not None and first["dist"] >= JUMP_PX and first["gap"] >= first["beat"] / 2 - 5
            if f["kind"] == "slider":
                pat[k] = "slider_chain"
            elif len(r) < 5:
                pat[k] = "burst"
            elif entry and pos < 3:
                pat[k] = "jump_to_stream"
            elif f["turn"] is not None and f["turn"] > SHARP_TURN:
                pat[k] = "zigzag_stream"
            else:
                pat[k] = "stream"
        elif f["gap"] is not None and f["dist"] < STACK_PX:
            pat[k] = "stack"
        elif f["gap"] is not None and f["dist"] >= JUMP_PX and f["gap"] <= f["beat"] * 1.05:
            pat[k] = "jump"
    return pat


def sections(feats: list[dict], pats: list[str], size_s: float = SECTION_S) -> list[dict]:
    out = []
    if not feats:
        return out
    a, end, step = feats[0]["t"], feats[-1]["t"], size_s * 1000
    while a <= end:
        idx = [k for k, f in enumerate(feats) if a <= f["t"] < a + step]
        if idx:
            sel = [feats[k] for k in idx if feats[k]["gap"]]
            d = [f["dist"] for f in sel]
            v = [f["dist"] / f["gap"] * 1000 for f in sel]
            turns = [f["turn"] for f in sel if f["turn"] is not None]
            out.append(dict(
                start_s=round(a / 1000, 1), notes=len(idx),
                quarter_pct=int(round(100 * sum(pats[k] in RUN_PATTERNS for k in idx) / len(idx))),
                spacing_px=int(round(float(np.median(d)))) if d else None,
                speed_px_s=int(round(float(np.median(v)))) if v else None,
                jumps_pct=int(round(100 * float(np.mean([x >= JUMP_PX for x in d])))) if d else 0,
                sharp_turns_pct=int(round(100 * float(np.mean([x > SHARP_TURN for x in turns])))) if turns else 0,
                main=Counter(pats[k] for k in idx).most_common(1)[0][0]))
        a += step
    return out


def by_pattern(feats: list[dict], pats: list[str], hit: list[dict]) -> dict:
    pat_of = {f["top"]: p for f, p in zip(feats, pats)}
    acc: dict = {}
    for h in hit:
        a = acc.setdefault(pat_of.get(h["top"], "other"), dict(notes=0, misses=0, non300=0, errs=[]))
        a["notes"] += 1
        if h["res"] == "miss":
            a["misses"] += 1
        elif h["res"] in ("100", "50"):
            a["non300"] += 1
        if h["err"] is not None:
            a["errs"].append(h["err"])
    out = {}
    for p in sorted(acc, key=lambda p: -acc[p]["misses"] / acc[p]["notes"]):
        a = acc[p]
        out[p] = dict(notes=a["notes"], misses=a["misses"], miss_pct=round(100 * a["misses"] / a["notes"], 1),
                      non300_pct=round(100 * a["non300"] / a["notes"], 1), ur=_ur(a["errs"]))
    return out


def overview(bm: bmod.Beatmap, feats: list[dict], pats: list[str]) -> dict:
    if not feats:
        return dict(notes=0)
    mid = feats[len(feats) // 2]["t"]
    return dict(notes=len(feats), sliders_pct=int(round(100 * sum(f["kind"] == "slider" for f in feats) / len(feats))),
                bpm=int(round(60000 / bm.beat_at(mid))), length_s=int(round((feats[-1]["t"] - feats[0]["t"]) / 1000)),
                patterns=dict(Counter(pats).most_common()))


def pattern_report(bm: bmod.Beatmap, hit: list | None = None, detail: str = "summary") -> dict:
    feats = note_features(bm)
    pats = classify(feats)
    out = dict(overview=overview(bm, feats, pats), legend={p: LABELS[p] for p in PATTERNS if p in set(pats)},
               sections=sections(feats, pats))
    if hit is not None:
        out["by_pattern"] = by_pattern(feats, pats, hit)
        if detail == "full":
            pat_of = {f["top"]: p for f, p in zip(feats, pats)}
            out["misses"] = [dict(t_s=round(h["t"] / 1000, 2), pattern=pat_of.get(h["top"], "other"))
                             for h in hit if h["res"] == "miss"]
    return out
