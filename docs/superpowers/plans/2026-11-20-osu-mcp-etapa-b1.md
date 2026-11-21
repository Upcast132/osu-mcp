# osu-mcp Etapa B1 (patrones, comparar plays, historial) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Tres tools nuevas (`osu_map_patterns`, `osu_compare_plays`, `osu_map_history`) más refs `score:<id>`.

**Architecture:** `analysis.judge()` expone el juicio nota a nota; `patterns.py` clasifica notas y cruza con el
juicio; `compare.py` y `history.py` reutilizan `judge`, `patterns` y el índice de lazer; `server.py` las expone.

**Tech Stack:** Python 3.13, numpy, sqlite3, pytest. Spec: `docs/superpowers/specs/2026-11-20-osu-mcp-etapa-b1-design.md`.

Comandos desde `~/mcp-servers/osu-mcp-v2/osu-mcp`; tests con `.venv/bin/pytest -q`.

---

### Task 1: `judge()` y `analyze_judged()` en `analysis.py`

**Files:** Modify `osu_mcp/analysis.py`.

- [ ] **Step 1:** Agregar `from dataclasses import dataclass` a los imports.
- [ ] **Step 2:** Reemplazar el inicio de `analyze` (desde `def analyze(` hasta el bucle `h["stream"] = ...`
  inclusive) por:

```python
@dataclass
class Judged:
    replay: ReplayFile
    bm: bmod.Beatmap
    rules: dict
    frames: np.ndarray
    presses: np.ndarray
    hit: list
    windows: dict


def judge(replay_path: str | Path, beatmap_path: str | Path) -> Judged:
    """Lee el replay, prepara el mapa con las reglas de sus mods y simula el juicio nota a nota."""
    replay = read_replay(replay_path)
    if replay.mode != 0:
        raise ValueError("Solo se analiza osu!standard")
    if replay.beatmap_md5 != md5_file(beatmap_path):
        raise ValueError("El .osu no corresponde a este replay (hash distinto)")
    if len(replay.frames) == 0:
        raise ValueError("El replay no tiene frames")
    bm = bmod.parse(beatmap_path)
    rules = resolve_rules(replay, replay.lazer, bm.diff)
    bmod.reflect(bm, rules["flip_x"], rules["flip_y"])
    bmod.finalize(bm)
    bmod.apply_stacking(bm, rules["ar"])
    fr = replay.frames
    t_end = float(fr[-1, 0])
    dead = [t for t, hp in replay.life_bar if hp <= 0]
    if dead and dead[0] < t_end:  # fail: lazer sigue grabando durante la animación; cortar donde la vida llega a 0
        t_end = dead[0]
        fr = fr[fr[:, 0] <= t_end]
    cut = [o for o in bm.objects if o.t > t_end]
    if cut:  # fail o salida: lo que viene después del último frame nunca se juzgó
        bm.objects = [o for o in bm.objects if o.t <= t_end]
        rules["warnings"].append(f"El replay termina en {t_end / 1000:.1f} s (fail o salida): se analizan las "
                                 f"{len(bm.objects)} notas hasta ahí; {len(cut)} quedan sin juzgar.")
    pr = _presses(fr)
    hit, windows = simulate(bm, fr, pr, rules, t_end=t_end if cut else None)
    if cut:
        hit = [h for h in hit if h["judged"]]
    for i, h in enumerate(hit):  # notas a 1/4 o menos de la anterior o la siguiente
        thr = bm.beat_at(h["t"]) / 4 + 5
        gp = h["t"] - hit[i - 1]["t"] if i else 1e9
        gn = hit[i + 1]["t"] - h["t"] if i + 1 < len(hit) else 1e9
        h["stream"] = min(gp, gn) <= thr
    return Judged(replay, bm, rules, fr, pr, hit, windows)


def analyze(replay_path: str | Path, beatmap_path: str | Path, bin_seconds: float = 3.0,
            detail: str = "full") -> dict:
    if detail not in ("summary", "full"):
        raise ValueError("detail debe ser 'summary' o 'full'")
    return analyze_judged(judge(replay_path, beatmap_path), bin_seconds, detail)


def analyze_judged(j: Judged, bin_seconds: float = 3.0, detail: str = "full") -> dict:
    if detail not in ("summary", "full"):
        raise ValueError("detail debe ser 'summary' o 'full'")
    replay, bm, rules, fr, pr, hit, windows = j.replay, j.bm, j.rules, j.frames, j.presses, j.hit, j.windows
    lazer = replay.lazer
    rate = rules["rate"]
```

- [ ] **Step 3:** `.venv/bin/pytest -q` → todo pasa (33). Commit `"analysis: judge() y analyze_judged()"`.

---

### Task 2: `patterns.py`

**Files:** Create `osu_mcp/patterns.py`, `tests/test_patterns.py`; modify `tests/factories.py`.

- [ ] **Step 1:** Agregar a `tests/factories.py`:

```python
def make_osu(objects, beat=500.0, sv=1.4) -> bytes:
    """objects: (x, y, t) círculo o (x, y, t, 's') slider recto de 30 px hacia la derecha."""
    lines = ["osu file format v14", "", "[General]", "Mode: 0", "StackLeniency: 0.7", "", "[Metadata]",
             "Title:Test", "Artist:A", "Creator:C", "Version:V", "BeatmapID:1", "", "[Difficulty]",
             "HPDrainRate:5", "CircleSize:4", "OverallDifficulty:8", "ApproachRate:9", f"SliderMultiplier:{sv}",
             "SliderTickRate:1", "", "[TimingPoints]", f"0,{beat},4,2,0,50,1,0", "", "[HitObjects]"]
    for o in objects:
        x, y, t = o[:3]
        if len(o) > 3 and o[3] == "s":
            lines.append(f"{x},{y},{t},2,0,L|{x + 30}:{y},1,30")
        else:
            lines.append(f"{x},{y},{t},1,0,0:0:0:0:")
    return ("\r\n".join(lines) + "\r\n").encode()
```

- [ ] **Step 2:** `tests/test_patterns.py`:

```python
from factories import make_osu

from osu_mcp.patterns import by_pattern, classify, load_map, note_features, pattern_report, sections

OBJS = [(100, 100, 0), (400, 300, 500), (420, 300, 625), (440, 300, 750), (460, 300, 875), (480, 300, 1000),
        (480, 300, 2000), (100, 300, 2250),
        (150, 250, 3000), (210, 280, 3125), (150, 310, 3250), (210, 340, 3375), (150, 370, 3500),
        (300, 100, 4500), (320, 100, 4625), (340, 100, 4750),
        (100, 100, 5500, "s"), (160, 100, 5625, "s"), (220, 100, 5750, "s")]
EXPECTED = (["other"] + ["jump_to_stream"] * 3 + ["stream"] * 2 + ["stack", "jump", "zigzag_stream", "stream"]
            + ["zigzag_stream"] * 3 + ["burst"] * 3 + ["slider_chain"] * 3)


def _bm(tmp_path):
    p = tmp_path / "m.osu"
    p.write_bytes(make_osu(OBJS))
    return load_map(p)


def test_classify(tmp_path):
    assert classify(note_features(_bm(tmp_path))) == EXPECTED


def test_sections(tmp_path):
    f = note_features(_bm(tmp_path))
    s = sections(f, classify(f))
    assert len(s) == 1 and s[0]["notes"] == 19 and s[0]["quarter_pct"] == 84 and s[0]["main"] == "zigzag_stream"


def test_by_pattern(tmp_path):
    f = note_features(_bm(tmp_path))
    p = classify(f)
    hit = [dict(top=x["top"], t=x["t"], res="miss" if k == "zigzag_stream" else "300",
                err=None if k == "zigzag_stream" else 0.0) for x, k in zip(f, p)]
    out = by_pattern(f, p, hit)
    assert list(out)[0] == "zigzag_stream"
    assert out["zigzag_stream"] == dict(notes=4, misses=4, miss_pct=100.0, non300_pct=0.0, ur=None)
    assert out["stream"]["misses"] == 0


def test_report_full_lists_misses(tmp_path):
    b = _bm(tmp_path)
    f = note_features(b)
    p = classify(f)
    hit = [dict(top=x["top"], t=x["t"], res="miss" if k == "jump" else "300", err=None) for x, k in zip(f, p)]
    r = pattern_report(b, hit, "full")
    assert r["misses"] == [dict(t_s=2.25, pattern="jump")]
    assert r["overview"]["notes"] == 19 and r["overview"]["bpm"] == 120 and "jump" in r["legend"]
```

- [ ] **Step 3:** Verificar que falla (`ModuleNotFoundError`).
- [ ] **Step 4:** `osu_mcp/patterns.py`:

```python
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
```

- [ ] **Step 5:** Tests pasan. Commit `"patterns: clasificación de notas, secciones y misses por patrón"`.

---

### Task 3: `mods_label`, `online_id`, `md5s`, `find_maps`

**Files:** Modify `osu_mcp/osr.py`, `osu_mcp/lazer.py`; tests en `tests/test_osr.py`, `tests/test_lazer.py`.

- [ ] **Step 1:** Tests:

```python
# tests/test_osr.py
def test_mods_label():
    from osu_mcp.osr import mods_label
    assert mods_label([{"acronym": "DC", "settings": {"speed_change": 0.85}}, {"acronym": "HD"}]) == "DC(0.85)HD"
    assert mods_label(["HD", "DT"]) == "HDDT" and mods_label(None) == ""

# tests/test_lazer.py
def test_replays_filters_and_extras(tmp_path):
    root = tmp_path / "osu"
    md5 = hashlib.md5(OSU).hexdigest()
    put(root, OSU)
    put(root, build_osr([(0, 1, 1, 0)], md5=md5, lazer={"online_id": 9, "mods": [
        {"acronym": "DC", "settings": {"speed_change": 0.9}}]}))
    put(root, build_osr([(0, 1, 1, 0)], md5="e" * 32))
    idx = LazerIndex(root, tmp_path / "i.sqlite")
    idx.update()
    rows = idx.replays(md5s=[md5])
    assert len(rows) == 1 and rows[0]["online_id"] == 9 and rows[0]["mods"] == "DC(0.9)"
    assert idx.replays(md5s=[]) == []
    assert idx.find_maps(beatmap_id=123)[0]["md5"] == md5
    assert idx.find_maps(text="song")[0]["title"] == "Song" and idx.find_maps(md5="f" * 32) == []
```

- [ ] **Step 2:** Verificar que fallan.
- [ ] **Step 3:** En `osu_mcp/osr.py`, después de `lazer_accuracy`:

```python
def mods_label(mods) -> str:
    """[{'acronym': 'DC', 'settings': {'speed_change': 0.85}}, {'acronym': 'HD'}] → 'DC(0.85)HD'."""
    out = []
    for m in mods or []:
        if isinstance(m, str):
            out.append(m)
            continue
        sp = (m.get("settings") or {}).get("speed_change")
        out.append(m.get("acronym", "") + (f"({sp:g})" if sp is not None else ""))
    return "".join(out)
```

- [ ] **Step 4:** En `osu_mcp/lazer.py`: importar `mods_label`; en `replays()` agregar el parámetro
  `md5s: list[str] | None = None` con

```python
        if md5s is not None:
            if not md5s:
                return []
            q += f" AND r.beatmap_md5 IN ({','.join('?' * len(md5s))})"
            args.extend(md5s)
```

  (antes de `ORDER BY`); en el bucle reemplazar `lz_mods = "".join(...) or None` por
  `lz_mods = mods_label(lz.get("mods")) or None`, inicializar `online_id = None`, asignar
  `online_id = lz.get("online_id")` y agregar `online_id=online_id` a la fila. Y el método:

```python
    def find_maps(self, text: str | None = None, beatmap_id: int | None = None, md5: str | None = None,
                  limit: int = 20) -> list[dict]:
        q, args = "SELECT md5, artist, title, version, creator, beatmap_id FROM maps WHERE 1=1", []
        if md5:
            q += " AND md5 = ?"
            args.append(md5)
        if beatmap_id is not None:
            q += " AND beatmap_id = ?"
            args.append(int(beatmap_id))
        if text:
            q += " AND lower(artist || ' ' || title || ' ' || version) LIKE ?"
            args.append(f"%{text.lower()}%")
        q += " LIMIT ?"
        args.append(int(limit))
        return [dict(md5=a, artist=b, title=c, version=d, creator=e, beatmap_id=f)
                for a, b, c, d, e, f in self.con().execute(q, args)]
```

- [ ] **Step 5:** Tests pasan. Commit `"mods con velocidad, online_id y filtros por mapa en el índice"`.

---

### Task 4: `compare.py`

**Files:** Create `osu_mcp/compare.py`, `tests/test_compare.py`.

- [ ] **Step 1:** `tests/test_compare.py`:

```python
from pathlib import Path

import pytest
from test_regression import EXPORTS, NEW_MAP, OLD_MAP, STORE_REPLAY

from osu_mcp.compare import compare_plays

ALWAYS = [87.12, 96.78, 153.32, 195.65, 195.75, 206.5, 213.01, 219.52]


def test_needs_two_plays():
    with pytest.raises(ValueError):
        compare_plays([("a", Path("x"), Path("y"))])


def test_angels_crying_recurring_misses():
    exp = [sorted(EXPORTS.glob(f"*Angels Crying*({s}).osr")) for s in ("2026-11-10_18-05", "2026-11-20_15-02")]
    if not all(exp) or not all(p.exists() for p in (OLD_MAP, NEW_MAP, STORE_REPLAY)):
        pytest.skip("faltan archivos locales")
    out = compare_plays([("10-nov", exp[0][0], OLD_MAP), ("20-nov", exp[1][0], OLD_MAP),
                         ("store", STORE_REPLAY, NEW_MAP)])
    assert sorted(m["t_s"] for m in out["recurring_misses"] if m["missed_in"] == "3/3") == ALWAYS
    assert out["same_notes"] is True and len(out["plays"]) == 3 and out["plays"][2]["misses"] == 54
```

- [ ] **Step 2:** Verificar que falla.
- [ ] **Step 3:** `osu_mcp/compare.py`:

```python
"""Compara varios plays del mismo mapa: métricas lado a lado y notas que se fallan una y otra vez."""
from __future__ import annotations

import math
from collections import Counter

from . import beatmap as bmod
from .analysis import analyze_judged, judge
from .osr import lazer_accuracy, mods_label
from .patterns import classify, load_map, note_features


def _accuracy(rep) -> float | None:
    if rep.lazer:
        a = lazer_accuracy(rep.lazer)
        if a is not None:
            return round(a, 2)
    tot = rep.n300 + rep.n100 + rep.n50 + rep.nmiss
    return round(100 * (300 * rep.n300 + 100 * rep.n100 + 50 * rep.n50) / (300 * tot), 2) if tot else None


def compare_plays(items, top: int = 25) -> dict:
    """items: [(etiqueta, ruta del replay, ruta del .osu), ...] con al menos 2 plays."""
    if len(items) < 2:
        raise ValueError("Pasa al menos 2 replays para comparar.")
    plays, counts, note_sets, pat_at = [], Counter(), set(), None
    for label, rp, mp in items:
        j = judge(rp, mp)
        s = analyze_judged(j, detail="summary")
        rate, rep = j.rules["rate"], j.replay
        plays.append(dict(
            play=label, played_at=rep.timestamp.isoformat(timespec="seconds"),
            mods=mods_label((rep.lazer or {}).get("mods")) or j.rules["mods"], rate=rate,
            accuracy=_accuracy(rep), misses=rep.nmiss, ur=s["ur"],
            ur_real=round(s["ur"] / rate, 1) if s["ur"] else None, ur_streams=s["ur_streams"],
            ur_non_streams=s["ur_non_streams"], mean_error_ms=s["mean_error_ms"],
            ur_by_quarter=[q["ur"] for q in s["by_quarter"]]))
        counts.update({int(round(h["t"])) for h in j.hit if h["res"] == "miss"})
        note_sets.add(tuple(int(o.t) for o in bmod.parse(mp).objects))
        if pat_at is None:
            feats = note_features(load_map(mp))
            pat_at = {int(round(f["t"])): p for f, p in zip(feats, classify(feats))}
    n = len(items)
    need = max(2, math.ceil(n / 2))
    rec = sorted(((t, c) for t, c in counts.items() if c >= need), key=lambda x: (-x[1], x[0]))[:top]
    warnings = [] if len(note_sets) == 1 else [
        "Los replays no son del mismo mapa (notas distintas): los misses repetidos se comparan por tiempo."]
    return dict(plays=plays, same_notes=len(note_sets) == 1,
                recurring_misses=[dict(t_s=round(t / 1000, 2), missed_in=f"{c}/{n}", pattern=pat_at.get(t, "other"))
                                  for t, c in rec],
                warnings=warnings)
```

- [ ] **Step 4:** Tests pasan. Commit `"compare: plays lado a lado y misses repetidos"`.

---

### Task 5: `history.py`

**Files:** Create `osu_mcp/history.py`, `tests/test_history.py`.

- [ ] **Step 1:** `tests/test_history.py`:

```python
import hashlib

from factories import OSU, build_osr, put

from osu_mcp.history import map_history
from osu_mcp.lazer import LazerIndex


class Resp:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class FakeClient:
    def __init__(self, md5):
        self.md5 = md5

    def user(self, name):
        return {"id": 7, "username": "Upcast"}

    def lookup_checksum(self, md5):
        return {"id": 123}

    def get(self, path, **kw):
        if path == "/beatmaps/123":
            return Resp({"checksum": self.md5, "version": "Hard", "beatmapset": {"artist": "Art", "title": "Song"}})
        if path == "/beatmaps/123/scores/users/7/all":
            return Resp({"scores": [
                dict(id=555, ended_at="2026-11-19T10:00:00Z", mods=[{"acronym": "HD"}], accuracy=0.95, rank="A",
                     pp=100.0, statistics={"miss": 2}, has_replay=True),
                dict(id=556, ended_at="2026-11-18T10:00:00Z", mods=[{"acronym": "DT", "settings": {"speed_change": 1.2}}],
                     accuracy=0.9, rank="B", pp=80.0, statistics={"miss": 5}, has_replay=False)]})
        raise AssertionError(path)


def make_index(tmp_path):
    root, md5 = tmp_path / "osu", hashlib.md5(OSU).hexdigest()
    put(root, OSU)
    put(root, build_osr([(0, 1, 1, 0)], md5=md5, player="Upcast",
                        lazer={"online_id": 555, "rank": "A", "mods": [{"acronym": "HD"}]}))
    put(root, build_osr([(0, 1, 1, 0)], md5=md5, player="Upcast",
                        lazer={"online_id": -1, "rank": "F", "mods": [
                            {"acronym": "DC", "settings": {"speed_change": 0.85}}, {"acronym": "HD"}]}))
    idx = LazerIndex(root, tmp_path / "i.sqlite")
    idx.update()
    return idx, md5


def test_history_merges_api_and_local(tmp_path):
    idx, md5 = make_index(tmp_path)
    out = map_history("123", FakeClient(md5), idx, player="Upcast")
    assert out["map"] == "Art - Song [Hard]" and out["beatmap_id"] == 123
    assert sorted((r["source"], r["mods"]) for r in out["plays"]) == [
        ("api", "DT(1.2)"), ("api+lazer", "HD"), ("lazer", "DC(0.85)HD")]
    merged = next(r for r in out["plays"] if r["source"] == "api+lazer")
    assert merged["refs"][0] == "score:555" and merged["refs"][1].startswith("lazer:")


def test_history_by_text_and_md5_without_api(tmp_path):
    idx, md5 = make_index(tmp_path)
    assert map_history("song", None, idx)["total"] == 2
    assert map_history(md5, None, idx)["total"] == 2
```

- [ ] **Step 2:** Verificar que falla.
- [ ] **Step 3:** `osu_mcp/history.py`:

```python
"""Cronología de los plays del usuario en un mapa: scores de la API + replays locales de lazer."""
from __future__ import annotations

import re
from datetime import datetime

from .api import OsuError
from .lazer import _iso
from .osr import mods_label


def _name(m: dict) -> str:
    return f"{m['artist']} - {m['title']} [{m['version']}]"


def _resolve(query: str, client, index):
    """→ (beatmap_id o None, md5s, nombre o None), o {'candidates': [...]} si el texto es ambiguo."""
    q = str(query).strip()
    if q.isdigit():
        bid = int(q)
        maps = index.find_maps(beatmap_id=bid) if index else []
        md5s, name = {m["md5"] for m in maps}, (_name(maps[0]) if maps else None)
        if client is not None:
            try:
                b = client.get(f"/beatmaps/{bid}").json()
                md5s.add(b["checksum"])
                name = name or f"{b['beatmapset']['artist']} - {b['beatmapset']['title']} [{b['version']}]"
            except (OsuError, KeyError):
                pass
        return bid, md5s, name
    if re.fullmatch(r"[0-9a-fA-F]{32}", q):
        md5 = q.lower()
        maps = index.find_maps(md5=md5) if index else []
        bid = maps[0]["beatmap_id"] if maps else None
        if bid is None and client is not None:
            try:
                bid = int(client.lookup_checksum(md5)["id"])
            except (OsuError, KeyError, TypeError):
                bid = None
        md5s = {md5} | ({m["md5"] for m in index.find_maps(beatmap_id=bid)} if bid is not None and index else set())
        return bid, md5s, (_name(maps[0]) if maps else None)
    if index is None:
        raise OsuError("Para buscar por texto hace falta el índice de lazer (`osu-mcp index`); usa el id o el md5.")
    groups: dict = {}
    for m in index.find_maps(text=q, limit=50):
        groups.setdefault(m["beatmap_id"] or m["md5"], []).append(m)
    if not groups:
        raise OsuError(f"No encontré ningún mapa que coincida con {q!r} en tu lazer.")
    if len(groups) > 1:
        return dict(candidates=[dict(beatmap=str(k), map=_name(v[0])) for k, v in list(groups.items())[:20]],
                    note="Hay varias dificultades; repite con el beatmap id o el md5 de la que quieres.")
    ms = next(iter(groups.values()))
    bid = ms[0]["beatmap_id"]
    md5s = {m["md5"] for m in ms} | ({m["md5"] for m in index.find_maps(beatmap_id=bid)} if bid is not None else set())
    return bid, md5s, _name(ms[0])


def map_history(query: str, client=None, index=None, limit: int = 30, player: str | None = None) -> dict:
    res = _resolve(query, client, index)
    if isinstance(res, dict):
        return res
    bid, md5s, name = res
    notes, api = [], {}
    if bid is not None and client is not None:
        try:
            uid = client.user(None)["id"]
            for s in client.get(f"/beatmaps/{bid}/scores/users/{uid}/all").json().get("scores", []):
                when = (s.get("ended_at") or s.get("created_at") or "").replace("Z", "+00:00")
                api[s["id"]] = dict(
                    played_at=_iso(datetime.fromisoformat(when)), mods=mods_label(s.get("mods")) or "NM",
                    accuracy=round(100 * s.get("accuracy", 0), 2), misses=(s.get("statistics") or {}).get("miss", 0),
                    rank=s.get("rank"), pp=s.get("pp"), source="api",
                    refs=[f"score:{s['id']}"] if s.get("has_replay") else [])
        except OsuError as e:
            notes.append(f"Sin scores de la API: {e}")
    elif bid is None:
        notes.append("El mapa no tiene id en la API: solo replays locales.")
    rows = []
    if index is not None and index.exists():
        for r in index.replays(md5s=sorted(md5s), player=player, limit=500):
            row = api.get(r.get("online_id"))
            if row is not None:
                row["source"] = "api+lazer"
                row["refs"].append(r["id"])
            else:
                rows.append(dict(played_at=r["played_at"], mods=r["mods"], accuracy=r["accuracy"],
                                 misses=r["misses"], rank=r["rank"], pp=None, source="lazer", refs=[r["id"]]))
    else:
        notes.append("Sin índice de lazer: solo scores de la API.")
    rows += list(api.values())
    rows.sort(key=lambda r: r["played_at"], reverse=True)
    return dict(map=name, beatmap_id=bid, md5s=sorted(md5s), total=len(rows), plays=rows[:limit], notes=notes)
```

- [ ] **Step 4:** Tests pasan. Commit `"history: plays de un mapa uniendo API y lazer"`.

---

### Task 6: Tools en `server.py`

**Files:** Modify `osu_mcp/server.py`, `tests/test_server.py`.

- [ ] **Step 1:** Test:

```python
def test_score_refs_download_from_api(monkeypatch, tmp_path):
    p = tmp_path / "s.osr"
    p.write_bytes(build_osr([(1, 1, 1, 0)]))

    class C:
        def download_replay(self, sid):
            assert sid == 42
            return p
    monkeypatch.setattr(server, "client", lambda: C())
    assert server._replay_path("score:42") == p
```

- [ ] **Step 2:** Verificar que falla.
- [ ] **Step 3:** En `server.py`: imports `from .analysis import analyze, judge, mods_str`,
  `from .compare import compare_plays`, `from .history import map_history`,
  `from .patterns import load_map, pattern_report`; en `_replay_path`, al inicio:

```python
    if s.strip().lower().startswith("score:"):
        return client().download_replay(int(s.split(":", 1)[1]))
```

  `_index_if_any` actualiza incrementalmente si existe:

```python
def _index_if_any():
    idx = LazerIndex()
    if not idx.exists():
        return None
    try:
        idx.update(max_new=MAX_NEW_IN_TOOL)
    except LazerError:
        pass
    return idx
```

  y las tools:

```python
@mcp.tool()
def osu_map_patterns(beatmap: str | None = None, replay: str | None = None, detail: str = "summary") -> dict:
    """Patrones del mapa (streams, entradas salto→stream, zigzag, saltos, pilas, cadenas de sliders) por tramos
    de 15 s. beatmap: id o md5. Con replay (ruta, 'lazer:<id>' o 'score:<id>') agrega misses y 100s por tipo
    de patrón, para saber qué patrón le cuesta al jugador. detail='full' lista cada miss con su patrón."""
    try:
        if detail not in ("summary", "full"):
            raise ValueError("detail debe ser 'summary' o 'full'")
        if replay:
            rp = _replay_path(replay)
            j = judge(rp, _map_for(rp))
            out = dict(beatmap=f"{j.bm.title} [{j.bm.version}]", player=j.replay.player, mods=j.rules["mods"])
            out.update(pattern_report(j.bm, j.hit, detail))
            return out
        if not beatmap:
            raise ValueError("Pasa beatmap (id o md5) o replay.")
        b = beatmap.strip()
        path = client().download_osu(int(b)) if b.isdigit() else find_beatmap(b.lower(), "", client(), _index_if_any())
        bm = load_map(path)
        return dict(beatmap=f"{bm.title} [{bm.version}]", **pattern_report(bm, None, detail))
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_compare_plays(replays: list[str]) -> dict:
    """Compara 2 o más plays del mismo mapa (rutas, 'lazer:<id>' o 'score:<id>'): velocidad, precisión, misses,
    UR del mapa y real, streams, error medio y cuartos, más las notas que se fallan en la mayoría de los plays."""
    try:
        items = []
        for ref in replays:
            rp = _replay_path(ref)
            items.append((ref, rp, _map_for(rp)))
        return compare_plays(items)
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_map_history(beatmap: str, limit: int = 30) -> dict:
    """Todos tus plays en un mapa (beatmap id, md5 o texto del título): scores de la API y replays locales de
    lazer (fails, graveyard, velocidades distintas), de más nuevo a más viejo, con refs para analizar o comparar."""
    try:
        return map_history(beatmap, client(), _index_if_any(), max(1, min(limit, 200)), player=_my_name())
    except Exception as e:  # noqa: BLE001
        return _err(e)
```

  Instrucciones del servidor: agregar "Para saber qué patrón falla usa osu_map_patterns(replay=...); para ver
  progreso en un mapa usa osu_map_history y osu_compare_plays (acepta 'score:<id>')."

- [ ] **Step 4:** Tests pasan. Commit `"Tools osu_map_patterns, osu_compare_plays, osu_map_history y refs score:"`.

---

### Task 7: README, instalación y prueba real

- [ ] Tabla del README con las 3 tools nuevas y refs `score:<id>`; commit.
- [ ] `uv tool install --reinstall .`
- [ ] Prueba real: `osu_map_patterns(replay="lazer:523e78320296")` (Happppy song) y
  `osu_compare_plays` con los plays de la rampa de Angels Crying.
- [ ] El usuario reconecta el MCP (`/mcp` → osu → Reconnect).
