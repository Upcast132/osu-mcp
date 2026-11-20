# osu-mcp Etapa 1 (robustez + salida compacta) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Que osu-mcp lea exports y replays guardados por lazer, encuentre `.osu` viejos en el almacén de lazer, aguante el 429 de la API y devuelva un análisis compacto por defecto.

**Architecture:** Parser `.osr` propio (`osr.py`) que reemplaza a `osrparse`; índice SQLite de solo lectura del almacén de lazer (`lazer.py`); resolución del `.osu` en un módulo propio (`maps.py`, caché → lazer → API); reintentos en `api.py`; `analysis.py` gana `detail` y agrupación de misses; `server.py` y `__main__.py` exponen la tool `osu_local_replays`, ids `lazer:` y el comando `index`.

**Tech Stack:** Python ≥ 3.10, numpy, httpx, mcp (FastMCP), sqlite3/lzma/struct de la stdlib, pytest (dev).

Spec: `docs/superpowers/specs/2026-11-20-osu-mcp-etapa1-design.md`.

Todos los comandos se corren desde la raíz del repo: `~/mcp-servers/osu-mcp-v2/osu-mcp`.

## Mapa de archivos

| Archivo | Acción | Responsabilidad |
|---|---|---|
| `pyproject.toml` | Modificar | quitar `osrparse`, extra `dev` con pytest, config de pytest, versión 0.2.0 |
| `osu_mcp/osr.py` | Reescribir | leer `.osr` completo (`read_replay`, `parse_frames`, `ReplayFile`, `ReplayError`) |
| `osu_mcp/analysis.py` | Modificar | usar `read_replay`; `detail`; `cluster_misses`; `summarize` |
| `osu_mcp/api.py` | Modificar | `_request` con reintentos 429; `http`/`sleep` inyectables; `download_osu(force=)` |
| `osu_mcp/lazer.py` | Crear | índice SQLite del almacén de lazer, consultas, `parse_since` |
| `osu_mcp/maps.py` | Crear | `find_beatmap(md5, …)`: caché → lazer → API |
| `osu_mcp/server.py` | Modificar | tools nuevas/cambiadas, instrucciones |
| `osu_mcp/__main__.py` | Modificar | `index`, `analyze` con `lazer:` y `--full` |
| `README.md` | Modificar | documentar lo nuevo |
| `tests/factories.py` | Crear | `build_osr`, `OSU`, `put` para tests |
| `tests/test_osr.py`, `test_analysis.py`, `test_api.py`, `test_lazer.py`, `test_maps.py`, `test_server.py`, `test_regression.py` | Crear | tests |

---

### Task 0: Entorno de desarrollo

**Files:**
- Modify: `pyproject.toml`

- [ ] **Step 1: Reemplazar `pyproject.toml`**

```toml
[project]
name = "osu-mcp"
version = "0.2.0"
description = "Server MCP para revisar perfil, scores y replays de osu!"
requires-python = ">=3.10"
dependencies = ["mcp>=1.2", "numpy", "httpx"]

[project.optional-dependencies]
dev = ["pytest>=8"]

[project.scripts]
osu-mcp = "osu_mcp.__main__:main"

[build-system]
requires = ["setuptools>=61"]
build-backend = "setuptools.build_meta"

[tool.setuptools]
packages = ["osu_mcp"]

[tool.pytest.ini_options]
testpaths = ["tests"]
pythonpath = ["tests"]
```

(`osrparse` se quita aquí; el código que lo importa se cambia en las Tasks 1–2 antes de instalar en el entorno de la tool.)

- [ ] **Step 2: Crear venv de desarrollo**

Run: `uv venv --python 3.13 .venv && uv pip install --python .venv/bin/python -e '.[dev]' osrparse`
Expected: instala osu-mcp editable, pytest y osrparse (osrparse solo hasta terminar la Task 2).

- [ ] **Step 3: Comprobar pytest**

Run: `mkdir -p tests && .venv/bin/pytest -q`
Expected: `no tests ran`.

- [ ] **Step 4: Commit**

```bash
git add pyproject.toml
git commit -m "Entorno de desarrollo: pytest, sin osrparse en dependencias"
```

---

### Task 1: Parser `.osr` propio

**Files:**
- Create: `tests/factories.py`, `tests/test_osr.py`
- Rewrite: `osu_mcp/osr.py`

- [ ] **Step 1: Helpers de test** — `tests/factories.py`

```python
"""Generadores de archivos de prueba (.osr y .osu sintéticos)."""
import hashlib
import json
import lzma
import struct

OSU = (b"osu file format v14\r\n\r\n[General]\r\nMode: 0\r\n\r\n[Metadata]\r\nTitle:Song\r\nArtist:Art\r\n"
       b"Creator:Me\r\nVersion:Hard\r\nBeatmapID:123\r\n\r\n[HitObjects]\r\n256,192,1000,1,0\r\n")


def _s(v):
    if v is None:
        return b"\x00"
    b = v.encode()
    n, out = len(b), bytearray(b"\x0b")
    while True:
        c, n = n & 0x7F, n >> 7
        out.append(c | (0x80 if n else 0))
        if not n:
            break
    return bytes(out) + b


def build_osr(frames, *, md5="0" * 32, player="Tester", counts=(10, 2, 1, 0, 0, 3), mods=0,
              version=30000016, life_bar="0|1,898.42|0.5,", ticks=638_000_000_000_000_000,
              lazer=None, online_id=0) -> bytes:
    data = ",".join(f"{w}|{x}|{y}|{k}" for w, x, y, k in frames) + ","
    comp = lzma.compress(data.encode(), format=lzma.FORMAT_ALONE)
    b = struct.pack("<Bi", 0, version) + _s(md5) + _s(player) + _s("f" * 32)
    b += struct.pack("<6h", *counts) + struct.pack("<ihBi", 12345, 99, 0, mods)
    b += _s(life_bar) + struct.pack("<q", ticks) + struct.pack("<i", len(comp)) + comp
    b += struct.pack("<q", online_id)
    if lazer is not None:
        lz = lzma.compress(json.dumps(lazer).encode(), format=lzma.FORMAT_ALONE)
        b += struct.pack("<i", len(lz)) + lz
    return b


def put(root, data: bytes) -> str:
    """Guarda `data` en un almacén falso de lazer (files/<h0>/<h0h1>/<sha256>)."""
    sha = hashlib.sha256(data).hexdigest()
    p = root / "files" / sha[0] / sha[:2] / sha
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return sha
```

- [ ] **Step 2: Tests que fallan** — `tests/test_osr.py`

```python
from datetime import timezone

import pytest
from factories import build_osr

from osu_mcp.osr import ReplayError, read_replay

LAZER = {"client_version": "2026.1117.0-lazer", "mods": [{"acronym": "HD"}], "statistics": {"great": 10}}


def test_decimal_frames_life_bar_and_lazer_block(tmp_path):
    frames = [(0, 256, -500, 0), (1392.92, 256, -500, 0), (10.5, 100, 100, 0), (16.25, 101, 102, 1),
              (-3, 0, 0, 0), (-12345, 0, 0, 7)]
    p = tmp_path / "r.osr"
    p.write_bytes(build_osr(frames, md5="a" * 32, lazer=LAZER))
    r = read_replay(p)
    assert r.mode == 0 and r.beatmap_md5 == "a" * 32 and r.player == "Tester"
    assert (r.n300, r.n100, r.n50, r.nmiss, r.max_combo) == (10, 2, 1, 3, 99)
    assert r.life_bar == [(0.0, 1.0), (898.42, 0.5)]
    assert r.lazer == LAZER
    assert r.frames[:, 0] == pytest.approx([1403.42, 1419.67])
    assert r.frames[:, 1:].tolist() == [[100, 100, 0], [101, 102, 1]]
    assert r.timestamp.tzinfo == timezone.utc and r.timestamp.year > 2000


def test_stable_replay_has_no_lazer_block(tmp_path):
    p = tmp_path / "s.osr"
    p.write_bytes(build_osr([(5, 1, 2, 0), (7, 3, 4, 1)], version=20230101))
    r = read_replay(p)
    assert r.lazer is None
    assert r.frames.tolist() == [[5, 1, 2, 0], [12, 3, 4, 1]]


def test_frames_false_skips_decompression(tmp_path):
    p = tmp_path / "r.osr"
    p.write_bytes(build_osr([(5, 1, 2, 0)], lazer=LAZER))
    r = read_replay(p, frames=False)
    assert r.frames.shape == (0, 4) and r.lazer == LAZER


def test_truncated_file_raises(tmp_path):
    p = tmp_path / "t.osr"
    p.write_bytes(build_osr([(5, 1, 2, 0)])[:20])
    with pytest.raises(ReplayError):
        read_replay(p)
```

- [ ] **Step 3: Verificar que fallan**

Run: `.venv/bin/pytest tests/test_osr.py -q`
Expected: FAIL (`ImportError: cannot import name 'ReplayError'`).

- [ ] **Step 4: Implementar** — reemplazar `osu_mcp/osr.py` completo

```python
"""Lector de replays .osr de osu!stable y osu!lazer.

Lee tiempos con decimales (lazer los guarda así en exports y en su almacén) y el bloque extra de
lazer (JSON comprimido con LZMA con mods y ajustes, estadísticas, versión del cliente y pausas).
"""
from __future__ import annotations

import json
import lzma
import struct
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

import numpy as np

FIRST_LAZER_VERSION = 30000001
TARGET_PRACTICE = 1 << 23
_EPOCH = datetime(1, 1, 1, tzinfo=timezone.utc)


class ReplayError(ValueError):
    pass


@dataclass
class ReplayFile:
    mode: int
    version: int
    beatmap_md5: str
    player: str
    replay_md5: str
    n300: int
    n100: int
    n50: int
    ngeki: int
    nkatu: int
    nmiss: int
    score: int
    max_combo: int
    perfect: bool
    mods: int
    life_bar: list
    timestamp: datetime
    online_id: int
    lazer: dict | None = None
    frames: np.ndarray = field(default_factory=lambda: np.zeros((0, 4)))


class _Reader:
    def __init__(self, b: bytes):
        self.b, self.i = b, 0

    def take(self, fmt: str):
        try:
            v = struct.unpack_from(fmt, self.b, self.i)[0]
        except struct.error as e:
            raise ReplayError("El .osr está truncado o dañado.") from e
        self.i += struct.calcsize(fmt)
        return v

    def raw(self, n: int) -> bytes:
        if n < 0 or self.i + n > len(self.b):
            raise ReplayError("El .osr está truncado o dañado.")
        s = self.b[self.i:self.i + n]
        self.i += n
        return s

    def string(self) -> str | None:
        flag = self.take("<B")
        if flag == 0:
            return None
        if flag != 0x0B:
            raise ReplayError("El .osr está dañado (cadena inválida).")
        n = shift = 0
        while True:
            c = self.take("<B")
            n |= (c & 0x7F) << shift
            shift += 7
            if not c & 0x80:
                break
        return self.raw(n).decode("utf-8", "replace")


def _life_bar(s: str | None) -> list:
    out = []
    for part in (s or "").split(","):
        if "|" in part:
            t, hp = part.split("|", 1)
            out.append((float(t), float(hp)))
    return out


def parse_frames(data: str) -> np.ndarray:
    """'delta|x|y|teclas,...' → array (tiempo acumulado, x, y, teclas), con las reglas de lazer:
    los frames de relleno (256, -500) y los de delta negativo suman tiempo pero no se guardan,
    y el frame final -12345 es la semilla del RNG."""
    events = [e for e in data.split(",") if e]
    out, t = [], 0.0
    for i, e in enumerate(events):
        p = e.split("|")
        if len(p) < 4:
            continue
        diff, x, y, keys = float(p[0]), float(p[1]), float(p[2]), int(float(p[3]))
        if diff == -12345 and i == len(events) - 1:
            continue
        t += diff
        if i < 2 and x == 256 and y == -500:
            continue
        if diff < 0:
            continue
        out.append((t, x, y, keys))
    fr = np.array(out, dtype=float).reshape(-1, 4)
    return fr[np.argsort(fr[:, 0], kind="stable")]


def _timestamp(ticks: int) -> datetime:
    try:
        return _EPOCH + timedelta(microseconds=ticks // 10)
    except OverflowError:
        return _EPOCH


def read_replay(path: str | Path, frames: bool = True) -> ReplayFile:
    r = _Reader(Path(path).read_bytes())
    mode, version = r.take("<B"), r.take("<i")
    md5, player, rmd5 = r.string(), r.string(), r.string()
    n300, n100, n50, ngeki, nkatu, nmiss = [r.take("<h") for _ in range(6)]
    score, combo, perfect, mods = r.take("<i"), r.take("<h"), r.take("<B"), r.take("<i")
    life = r.string()
    ticks = r.take("<q")
    data = r.raw(r.take("<i"))
    online_id = r.take("<q")
    if mods & TARGET_PRACTICE:
        r.take("<d")
    lazer = None
    if version >= FIRST_LAZER_VERSION and r.i + 4 <= len(r.b):
        n = r.take("<i")
        if n > 0:
            try:
                lazer = json.loads(lzma.decompress(r.raw(n), format=lzma.FORMAT_ALONE))
            except (lzma.LZMAError, ValueError):
                lazer = None
    fr = np.zeros((0, 4))
    if frames and data:
        try:
            fr = parse_frames(lzma.decompress(data, format=lzma.FORMAT_AUTO).decode("ascii", "replace"))
        except lzma.LZMAError as e:
            raise ReplayError("No pude descomprimir los frames del replay.") from e
    return ReplayFile(mode=mode, version=version, beatmap_md5=md5 or "", player=player or "",
                      replay_md5=rmd5 or "", n300=n300, n100=n100, n50=n50, ngeki=ngeki, nkatu=nkatu,
                      nmiss=nmiss, score=score, max_combo=combo, perfect=bool(perfect), mods=mods,
                      life_bar=_life_bar(life), timestamp=_timestamp(ticks), online_id=online_id,
                      lazer=lazer, frames=fr)
```

- [ ] **Step 5: Verificar que pasan**

Run: `.venv/bin/pytest tests/test_osr.py -q`
Expected: `4 passed`.

- [ ] **Step 6: Commit**

```bash
git add osu_mcp/osr.py tests/factories.py tests/test_osr.py
git commit -m "Parser .osr propio: tiempos decimales, barra de vida y bloque de lazer"
```

---

### Task 2: `analysis.py` con el parser nuevo, `detail` y misses agrupados

**Files:**
- Modify: `osu_mcp/analysis.py`
- Create: `tests/test_analysis.py`, `tests/test_regression.py`

- [ ] **Step 1: Tests que fallan** — `tests/test_analysis.py`

```python
from osu_mcp.analysis import cluster_misses, summarize


def test_cluster_misses():
    times = [10.0, 11.5, 14.0, 30.0, 100.0, 101.0, 102.5, 103.0]
    assert cluster_misses(times) == [dict(start_s=10.0, end_s=14.0, count=3),
                                     dict(start_s=30.0, end_s=30.0, count=1),
                                     dict(start_s=100.0, end_s=103.0, count=4)]
    assert cluster_misses(times, top=1) == [dict(start_s=100.0, end_s=103.0, count=4)]
    assert cluster_misses([]) == []


def _stream(start, notes, ur):
    return dict(start_s=start, notes=notes, duration_s=1, bpm_equiv=138, required_interval_ms=108.5,
                tap_interval_ms=110.0, presses=notes, misses=0, mean_error_ms=0,
                mean_error_first_half_ms=0, mean_error_second_half_ms=0, ur=ur, cursor_to_note_px=10,
                bins=[])


def _full():
    return dict(beatmap="M", player="P", rules={}, warnings=[], hit_windows_ms={}, circle_radius_px=1,
                validation={}, max_combo=5, ur=150, ur_converted=None, mean_error_ms=1.0, ur_streams=200,
                ur_non_streams=140, by_quarter=[], key_alternation_pct=99,
                tremor_px=dict(outside_streams=2.0, note="x"),
                streams=[_stream(1, 5, 500), _stream(2, 9, 100), _stream(3, 17, 300), _stream(4, 8, None),
                         _stream(5, 12, 250)],
                misses=[dict(t_s=1, kind="circle", in_stream=False)],
                miss_clusters=[dict(start_s=1, end_s=1, count=1)])


def test_summary_is_compact():
    out = summarize(_full())
    assert "streams" not in out and "misses" not in out
    assert out["streams_summary"]["count"] == 5 and out["streams_summary"]["notes"] == 51
    assert [w["start_s"] for w in out["streams_summary"]["worst"]] == [3, 5, 2]
    assert out["tremor_px_outside_streams"] == 2.0
    assert out["miss_clusters"] == [dict(start_s=1, end_s=1, count=1)]
```

- [ ] **Step 2: Tests de regresión** — `tests/test_regression.py`

```python
"""Regresión con replays reales del usuario. Se saltan si los archivos no existen (no van al repo)."""
from pathlib import Path

import pytest

from osu_mcp.analysis import analyze

H = Path.home()
FOOL_REPLAY = H / ".local/share/osu-mcp/replays/7918862613.osr"
FOOL_MAP = H / ".local/share/osu-mcp/maps/3010441.osu"
STORE = H / ".local/share/osu/files"
OLD_MAP = STORE / "0/08/0811ce933fbdcba63334e81be34569058d7e560b66b1e64750ef3ee3f84b9cc6"
NEW_MAP = STORE / "f/f5/f5a5ab4573c42cf08c5057618ae24c052ef6311c44a364274b5665aa799fdbe6"
STORE_REPLAY = STORE / "f/f9/f90a1994e769edf46ba9ec1cf14352ac547215aa2517b7084f2eedcdcd778755"
EXPORTS = H / ".local/share/osu/exports"


def need(*paths):
    for p in paths:
        if not p.exists():
            pytest.skip(f"falta archivo local: {p}")


def check(r, counts, ur):
    real = r["validation"]["real"]
    assert (real["great"], real["ok"], real["meh"], real["miss"]) == counts
    assert r["validation"]["simulated"] == real
    assert r["ur"] == ur


def test_fool_moon_api_replay():
    need(FOOL_REPLAY, FOOL_MAP)
    check(analyze(FOOL_REPLAY, FOOL_MAP), (848, 95, 8, 10), 214.3)


@pytest.mark.parametrize("stamp,counts,ur", [
    ("2026-11-10_18-05", (790, 138, 10, 53), 195.3),
    ("2026-11-20_15-02", (787, 144, 11, 49), 196.5),
])
def test_angels_crying_exports(stamp, counts, ur):
    files = sorted(EXPORTS.glob(f"*Angels Crying*({stamp}).osr"))
    if not files:
        pytest.skip("falta el export")
    need(OLD_MAP)
    check(analyze(files[0], OLD_MAP), counts, ur)


def test_angels_crying_store_replay():
    need(STORE_REPLAY, NEW_MAP)
    check(analyze(STORE_REPLAY, NEW_MAP), (800, 120, 17, 54), 197.0)


def test_summary_is_default_only_when_asked():
    need(FOOL_REPLAY, FOOL_MAP)
    s = analyze(FOOL_REPLAY, FOOL_MAP, detail="summary")
    assert "streams_summary" in s and "streams" not in s and s["ur"] == 214.3
```

- [ ] **Step 3: Verificar que fallan**

Run: `.venv/bin/pytest tests/test_analysis.py tests/test_regression.py -q`
Expected: FAIL (`ImportError: cannot import name 'cluster_misses'`).

- [ ] **Step 4: Cambiar imports en `osu_mcp/analysis.py`**

Reemplazar:
```python
import numpy as np
from osrparse import Replay

from . import beatmap as bmod
from .osr import read_lazer_info
```
por:
```python
import numpy as np

from . import beatmap as bmod
from .osr import ReplayFile, read_replay
```

y en `resolve_rules` la firma `def resolve_rules(replay: Replay, lazer: dict | None, diff: dict) -> dict:` por `def resolve_rules(replay: ReplayFile, lazer: dict | None, diff: dict) -> dict:` (el cuerpo usa `int(replay.mods)`, que sigue sirviendo).

- [ ] **Step 5: Reemplazar `_frames` por las funciones nuevas**

Borrar la función `_frames(replay: Replay)` completa y poner en su lugar:

```python
def cluster_misses(times, gap: float = 3.0, top: int = 8) -> list[dict]:
    """Agrupa misses separados por ≤ gap segundos; devuelve los `top` grupos más grandes, por tiempo."""
    groups = []
    for t in sorted(times):
        if groups and t - groups[-1][-1] <= gap:
            groups[-1].append(t)
        else:
            groups.append([t])
    best = sorted(groups, key=len, reverse=True)[:top]
    return [dict(start_s=round(g[0], 2), end_s=round(g[-1], 2), count=len(g)) for g in sorted(best, key=lambda g: g[0])]


SUMMARY_KEYS = ("beatmap", "player", "rules", "warnings", "validation", "max_combo", "ur", "ur_converted",
                "mean_error_ms", "ur_streams", "ur_non_streams", "by_quarter", "key_alternation_pct")
STREAM_KEYS = ("start_s", "notes", "required_interval_ms", "tap_interval_ms", "ur", "misses")


def summarize(full: dict) -> dict:
    out = {k: full[k] for k in SUMMARY_KEYS}
    out["tremor_px_outside_streams"] = full["tremor_px"]["outside_streams"]
    streams = full["streams"]
    long = [s for s in streams if s["notes"] >= 8]
    worst = sorted(long, key=lambda s: s["ur"] if s["ur"] is not None else -1, reverse=True)[:3]
    out["streams_summary"] = dict(count=len(streams), notes=sum(s["notes"] for s in streams),
                                  worst=[{k: s[k] for k in STREAM_KEYS} for s in worst])
    out["miss_clusters"] = full["miss_clusters"]
    out["detail"] = "resumen; usa detail='full' para ver cada stream, bins y la lista de misses"
    return out
```

- [ ] **Step 6: Cambiar el inicio de `analyze`**

Reemplazar:
```python
def analyze(replay_path: str | Path, beatmap_path: str | Path, bin_seconds: float = 3.0) -> dict:
    replay = Replay.from_path(str(replay_path))
    if replay.mode.value != 0:
        raise ValueError("Solo se analiza osu!standard")
    if replay.beatmap_hash != md5_file(beatmap_path):
        raise ValueError("El .osu no corresponde a este replay (hash distinto)")
    _, lazer = read_lazer_info(replay_path)
```
por:
```python
def analyze(replay_path: str | Path, beatmap_path: str | Path, bin_seconds: float = 3.0,
            detail: str = "full") -> dict:
    if detail not in ("summary", "full"):
        raise ValueError("detail debe ser 'summary' o 'full'")
    replay = read_replay(replay_path)
    if replay.mode != 0:
        raise ValueError("Solo se analiza osu!standard")
    if replay.beatmap_md5 != md5_file(beatmap_path):
        raise ValueError("El .osu no corresponde a este replay (hash distinto)")
    if len(replay.frames) == 0:
        raise ValueError("El replay no tiene frames")
    lazer = replay.lazer
```

y `fr = _frames(replay)` por `fr = replay.frames`.

- [ ] **Step 7: Validación real y salida**

Reemplazar:
```python
        real = dict(great=replay.count_300, ok=replay.count_100, meh=replay.count_50, miss=replay.count_miss)
```
por:
```python
        real = dict(great=replay.n300, ok=replay.n100, meh=replay.n50, miss=replay.nmiss)
```

Reemplazar `    return dict(` (el return final de `analyze`) por `    out = dict(`, y en ese dict:
- `player=replay.username,` → `player=replay.player,`
- después de la clave `misses=[...][:80],` agregar `miss_clusters=cluster_misses([h["t"] / 1000 for h in hit if h["res"] == "miss"]),`

y al final de la función:
```python
    )
    return summarize(out) if detail == "summary" else out
```

- [ ] **Step 8: Verificar**

Run: `.venv/bin/pytest -q`
Expected: todo pasa (`test_osr` 4, `test_analysis` 2, `test_regression` 5). Si un test de regresión difiere, revisar `parse_frames` contra `osrparse` (que sigue instalado en el venv) antes de tocar los números esperados.

- [ ] **Step 9: Commit**

```bash
git add osu_mcp/analysis.py tests/test_analysis.py tests/test_regression.py
git commit -m "Análisis con el parser propio, detail summary/full y misses agrupados"
```

---

### Task 3: Reintentos ante 429 en `api.py`

**Files:**
- Modify: `osu_mcp/api.py`
- Create: `tests/test_api.py`

- [ ] **Step 1: Tests que fallan** — `tests/test_api.py`

```python
import httpx
import pytest

from osu_mcp import api
from osu_mcp.api import OsuClient, OsuError


@pytest.fixture(autouse=True)
def creds(monkeypatch, tmp_path):
    monkeypatch.setenv("OSU_CLIENT_ID", "1")
    monkeypatch.setenv("OSU_CLIENT_SECRET", "s")
    monkeypatch.setattr(api, "TOKENS", tmp_path / "tokens.json")


def make(responses):
    def handler(req):
        if req.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return responses.pop(0)
    slept = []
    return OsuClient(http=httpx.Client(transport=httpx.MockTransport(handler)), sleep=slept.append), slept


def test_retries_after_429():
    c, slept = make([httpx.Response(429, headers={"Retry-After": "2"}), httpx.Response(429),
                     httpx.Response(200, json={"id": 1})])
    assert c.get("/users/1").json() == {"id": 1}
    assert slept == [2.0, 10]


def test_gives_up_after_about_a_minute():
    c, slept = make([httpx.Response(429) for _ in range(10)])
    with pytest.raises(OsuError, match="429"):
        c.get("/users/1")
    assert sum(slept) <= 60
```

- [ ] **Step 2: Verificar que fallan**

Run: `.venv/bin/pytest tests/test_api.py -q`
Expected: FAIL (`TypeError: OsuClient.__init__() got an unexpected keyword argument 'http'`).

- [ ] **Step 3: Implementar en `osu_mcp/api.py`**

Después de `REDIRECT = ...` agregar:
```python
RETRY_SCHEDULE = (5, 10, 20, 25)
MAX_WAIT = 60
```

Reemplazar el `__init__`:
```python
    def __init__(self, http: httpx.Client | None = None, sleep=time.sleep) -> None:
        self.http = http or httpx.Client(timeout=30, headers={"User-Agent": "osu-mcp/0.2"})
        self._sleep = sleep
        self._app_token: tuple[str, float] | None = None

    def _request(self, method: str, url: str, **kw) -> httpx.Response:
        """Hace la petición y reintenta si la API responde 429 (máximo ~60 s de espera)."""
        waited = 0.0
        for delay in RETRY_SCHEDULE + (None,):
            r = self.http.request(method, url, **kw)
            if r.status_code != 429:
                return r
            try:
                wait = float(r.headers["Retry-After"]) if "Retry-After" in r.headers else delay
            except ValueError:
                wait = delay
            if delay is None or wait is None or waited + wait > MAX_WAIT:
                break
            self._sleep(wait)
            waited += wait
        raise OsuError("La API de osu! sigue limitando las peticiones (429). Espera un minuto y vuelve a intentar.")
```

Cambiar cada llamada directa (líneas 59, 74, 91, 127, 167 del archivo original):
- `self.http.post(` → `self._request("POST", ` (tres veces: `_app`, `_user`, `login`).
- `self.http.get(f"{API}{path}", ` → `self._request("GET", f"{API}{path}", ` (en `get`).
- en `download_osu`: `self.http.get(f"{BASE}/osu/{beatmap_id}")` → `self._request("GET", f"{BASE}/osu/{beatmap_id}")`.

Y cambiar `download_osu` para permitir forzar la descarga:
```python
    def download_osu(self, beatmap_id: int, force: bool = False) -> Path:
        out = DATA_DIR / "maps" / f"{beatmap_id}.osu"
        if out.exists() and out.stat().st_size > 0 and not force:
            return out
```
(el resto de la función queda igual).

- [ ] **Step 4: Verificar**

Run: `.venv/bin/pytest -q`
Expected: todo pasa.

- [ ] **Step 5: Commit**

```bash
git add osu_mcp/api.py tests/test_api.py
git commit -m "API: reintentos ante 429 y descarga forzada de .osu"
```

---

### Task 4: Índice del almacén de lazer

**Files:**
- Create: `osu_mcp/lazer.py`, `tests/test_lazer.py`

- [ ] **Step 1: Tests que fallan** — `tests/test_lazer.py`

```python
import hashlib

import pytest
from factories import OSU, build_osr, put

from osu_mcp.lazer import LazerError, LazerIndex, classify, parse_since


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "osu"
    md5 = hashlib.md5(OSU).hexdigest()
    s_osu = put(root, OSU)
    s_osr = put(root, build_osr([(0, 1, 1, 0), (10, 2, 2, 1)], md5=md5, player="Upcast", counts=(8, 1, 0, 0, 0, 1)))
    put(root, b"\x89PNG\r\n\x1a\n" + b"x" * 100)
    return root, tmp_path / "idx.sqlite", md5, s_osu, s_osr


def test_classify():
    assert classify(OSU[:64]) == "osu"
    assert classify(b"\xef\xbb\xbf" + OSU[:61]) == "osu"
    assert classify(build_osr([(0, 1, 1, 0)])[:64]) == "osr"
    assert classify(b"\x89PNG" + b"0" * 60) == "other"


def test_update_and_queries(store):
    root, db, md5, s_osu, s_osr = store
    idx = LazerIndex(root, db)
    assert not idx.exists()
    with pytest.raises(LazerError):
        idx.ensure()
    assert idx.update() == dict(new=3, removed=0, osu=1, osr=1)
    assert idx.map_path(md5) == root / "files" / s_osu[0] / s_osu[:2] / s_osu
    rows = idx.replays(player="upcast")
    assert len(rows) == 1
    row = rows[0]
    assert row["map"] == "Art - Song [Hard]" and row["beatmap_id"] == 123
    assert row["id"] == "lazer:" + s_osr[:12] and row["mods"] == "NM"
    assert row["accuracy"] == round(100 * (300 * 8 + 100) / (300 * 10), 2)
    assert idx.replay_path(row["id"]).name == s_osr
    assert idx.replays(beatmap="song") and not idx.replays(beatmap="otro")
    assert idx.update() == dict(new=0, removed=0, osu=0, osr=0)


def test_removed_files_leave_the_index(store):
    root, db, md5, s_osu, s_osr = store
    idx = LazerIndex(root, db)
    idx.update()
    (root / "files" / s_osr[0] / s_osr[:2] / s_osr).unlink()
    assert idx.update()["removed"] == 1
    assert idx.replays() == []


def test_bad_ids(store):
    root, db, *_ = store
    idx = LazerIndex(root, db)
    idx.update()
    with pytest.raises(LazerError):
        idx.replay_path("lazer:abc")
    with pytest.raises(LazerError):
        idx.replay_path("lazer:" + "0" * 12)


def test_missing_store(tmp_path):
    with pytest.raises(LazerError, match="OSU_LAZER_DIR"):
        LazerIndex(tmp_path / "nada", tmp_path / "i.sqlite").update()


def test_parse_since():
    assert parse_since(None) is None
    assert parse_since("24h") < parse_since("1h")
    assert parse_since("2026-11-20").endswith("+00:00")
    with pytest.raises(LazerError):
        parse_since("ayer")
```

- [ ] **Step 2: Verificar que fallan**

Run: `.venv/bin/pytest tests/test_lazer.py -q`
Expected: FAIL (`ModuleNotFoundError: No module named 'osu_mcp.lazer'`).

- [ ] **Step 3: Implementar** — `osu_mcp/lazer.py`

```python
"""Índice de solo lectura del almacén de archivos de osu!lazer.

Lazer guarda cada archivo en files/<h0>/<h0h1>/<sha256 del contenido> y sus metadatos en
client.realm. Aquí no se abre el realm: los archivos se clasifican por su cabecera y lo necesario
para encontrar mapas por md5 y listar replays se guarda en SQLite. Como el nombre de cada archivo es
el hash de su contenido, un archivo indexado nunca cambia: cada actualización solo procesa lo nuevo.
"""
from __future__ import annotations

import hashlib
import os
import re
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .analysis import mods_str
from .api import DATA_DIR, OsuError
from .osr import ReplayError, read_replay

MAX_SIZE = 20 * 1024 * 1024
_HEX32 = re.compile(rb"[0-9a-f]{32}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS files(sha TEXT PRIMARY KEY, size INTEGER, kind TEXT);
CREATE TABLE IF NOT EXISTS maps(md5 TEXT PRIMARY KEY, sha TEXT, artist TEXT, title TEXT, version TEXT,
                                creator TEXT, beatmap_id INTEGER);
CREATE TABLE IF NOT EXISTS replays(sha TEXT PRIMARY KEY, player TEXT, beatmap_md5 TEXT, played_at TEXT,
                                   mode INTEGER, mods INTEGER, n300 INTEGER, n100 INTEGER, n50 INTEGER,
                                   nmiss INTEGER, max_combo INTEGER, client TEXT);
CREATE INDEX IF NOT EXISTS replays_played ON replays(played_at);
"""


class LazerError(OsuError):
    pass


def lazer_dir() -> Path:
    return Path(os.environ.get("OSU_LAZER_DIR", Path.home() / ".local" / "share" / "osu")).expanduser()


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_since(s: str | None) -> str | None:
    """'24h', '7d' o fecha ISO (sin zona = hora local) → ISO UTC comparable con played_at."""
    if not s:
        return None
    m = re.fullmatch(r"(\d+)\s*([hd])", s.strip().lower())
    if m:
        n = int(m.group(1))
        delta = timedelta(hours=n) if m.group(2) == "h" else timedelta(days=n)
        return _iso(datetime.now(timezone.utc) - delta)
    try:
        dt = datetime.fromisoformat(s.strip())
    except ValueError as e:
        raise LazerError(f"No entiendo since={s!r}. Usa '24h', '7d' o una fecha como 2026-11-20.") from e
    return _iso(dt if dt.tzinfo else dt.astimezone())


def classify(head: bytes) -> str:
    h = head[3:] if head.startswith(b"\xef\xbb\xbf") else head
    if h.startswith(b"osu file format"):
        return "osu"
    if (len(head) >= 39 and head[0] <= 3 and head[5] == 0x0B and head[6] == 32
            and _HEX32.fullmatch(head[7:39])
            and 20_000_000 <= int.from_bytes(head[1:5], "little", signed=True) <= 40_000_000):
        return "osr"
    return "other"


def _osu_meta(data: bytes) -> dict:
    meta, sec = {}, None
    for raw in data.decode("utf-8", "replace").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            sec = line
            if sec in ("[TimingPoints]", "[HitObjects]"):
                break
            continue
        if sec == "[Metadata]" and ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    bid = meta.get("BeatmapID", "")
    return dict(artist=meta.get("Artist", ""), title=meta.get("Title", ""), version=meta.get("Version", ""),
                creator=meta.get("Creator", ""), beatmap_id=int(bid) if bid.lstrip("-").isdigit() else None)


class LazerIndex:
    def __init__(self, root: Path | None = None, db: Path | None = None):
        self.root = Path(root) if root else lazer_dir()
        self.db = Path(db) if db else DATA_DIR / "lazer.sqlite"
        self._con: sqlite3.Connection | None = None

    @property
    def store(self) -> Path:
        return self.root / "files"

    def exists(self) -> bool:
        return self.db.exists()

    def ensure(self) -> None:
        if not self.exists():
            raise LazerError("No hay índice de lazer. Corre `osu-mcp index` en una terminal "
                             "(la primera vez tarda unos minutos).")

    def con(self) -> sqlite3.Connection:
        if self._con is None:
            self.db.parent.mkdir(parents=True, exist_ok=True)
            self._con = sqlite3.connect(self.db)
            self._con.executescript(SCHEMA)
        return self._con

    def path_of(self, sha: str) -> Path:
        return self.store / sha[0] / sha[:2] / sha

    def _scan(self) -> set[str]:
        if not self.store.is_dir():
            raise LazerError(f"No encontré el almacén de lazer en {self.store}. "
                             "Define OSU_LAZER_DIR con la carpeta de datos de lazer.")
        found = set()
        for a in os.scandir(self.store):
            if not a.is_dir():
                continue
            for b in os.scandir(a.path):
                if not b.is_dir():
                    continue
                found.update(f.name for f in os.scandir(b.path) if f.is_file(follow_symlinks=False))
        return found

    def update(self, progress=None) -> dict:
        con = self.con()
        present = self._scan()
        known = {r[0] for r in con.execute("SELECT sha FROM files")}
        gone, new = known - present, sorted(present - known)
        for sha in gone:
            for table in ("files", "maps", "replays"):
                con.execute(f"DELETE FROM {table} WHERE sha=?", (sha,))
        counts = dict(new=len(new), removed=len(gone), osu=0, osr=0)
        for i, sha in enumerate(new, 1):
            kind = self._add(con, sha)
            if kind in counts:
                counts[kind] += 1
            if i % 500 == 0:
                con.commit()
                if progress:
                    progress(i, len(new))
        con.commit()
        if progress and new:
            progress(len(new), len(new))
        return counts

    def _add(self, con: sqlite3.Connection, sha: str) -> str:
        p, size, kind = self.path_of(sha), 0, "other"
        try:
            size = p.stat().st_size
            if size <= MAX_SIZE:
                with open(p, "rb") as fh:
                    kind = classify(fh.read(64))
            if kind == "osu":
                data = p.read_bytes()
                m = _osu_meta(data)
                con.execute("INSERT OR REPLACE INTO maps VALUES (?,?,?,?,?,?,?)",
                            (hashlib.md5(data).hexdigest(), sha, m["artist"], m["title"], m["version"],
                             m["creator"], m["beatmap_id"]))
            elif kind == "osr":
                r = read_replay(p, frames=False)
                con.execute("INSERT OR REPLACE INTO replays VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (sha, r.player, r.beatmap_md5, _iso(r.timestamp), r.mode, r.mods, r.n300, r.n100,
                             r.n50, r.nmiss, r.max_combo, (r.lazer or {}).get("client_version", "osu!stable")))
        except (OSError, ReplayError, ValueError):
            kind = "other"
        con.execute("INSERT OR REPLACE INTO files VALUES (?,?,?)", (sha, size, kind))
        return kind

    def map_path(self, md5: str) -> Path | None:
        row = self.con().execute("SELECT sha FROM maps WHERE md5=?", (md5,)).fetchone()
        if row and self.path_of(row[0]).exists():
            return self.path_of(row[0])
        return None

    def replay_path(self, rid: str) -> Path:
        pre = rid.strip().lower().removeprefix("lazer:")
        if len(pre) < 12 or not re.fullmatch(r"[0-9a-f]+", pre):
            raise LazerError("Id local inválido: usa 'lazer:' y al menos 12 caracteres del hash "
                             "(salen en osu_local_replays).")
        rows = self.con().execute("SELECT sha FROM files WHERE kind='osr' AND sha LIKE ?", (pre + "%",)).fetchall()
        if not rows:
            raise LazerError(f"No encontré el replay {rid} en el índice de lazer.")
        if len(rows) > 1:
            raise LazerError(f"El id {rid} es ambiguo; usa más caracteres del hash.")
        return self.path_of(rows[0][0])

    def replays(self, since: str | None = None, beatmap: str | None = None, player: str | None = None,
                limit: int = 20) -> list[dict]:
        q = ("SELECT r.sha, r.played_at, r.player, r.beatmap_md5, r.mods, r.n300, r.n100, r.n50, r.nmiss, "
             "r.max_combo, r.client, m.artist, m.title, m.version, m.beatmap_id "
             "FROM replays r LEFT JOIN maps m ON m.md5 = r.beatmap_md5 WHERE r.mode = 0")
        args: list = []
        if since:
            q += " AND r.played_at >= ?"
            args.append(since)
        if player:
            q += " AND lower(r.player) = lower(?)"
            args.append(player)
        if beatmap:
            q += (" AND lower(coalesce(m.artist,'') || ' ' || coalesce(m.title,'') || ' ' || "
                  "coalesce(m.version,'')) LIKE ?")
            args.append(f"%{beatmap.lower()}%")
        q += " ORDER BY r.played_at DESC LIMIT ?"
        args.append(int(limit))
        out = []
        for (sha, at, pl, md5, mods, a, b, c, miss, combo, client, artist, title, version, bid) in \
                self.con().execute(q, args):
            total = a + b + c + miss
            out.append(dict(
                id=f"lazer:{sha[:12]}", played_at=at, player=pl,
                map=f"{artist} - {title} [{version}]" if title else None, beatmap_id=bid, beatmap_md5=md5,
                mods=mods_str(mods), n300=a, n100=b, n50=c, misses=miss,
                accuracy=round(100 * (300 * a + 100 * b + 50 * c) / (300 * total), 2) if total else None,
                max_combo=combo, client=client))
        return out
```

- [ ] **Step 4: Verificar**

Run: `.venv/bin/pytest -q`
Expected: todo pasa.

- [ ] **Step 5: Commit**

```bash
git add osu_mcp/lazer.py tests/test_lazer.py
git commit -m "Índice SQLite de solo lectura del almacén de lazer"
```

---

### Task 5: Resolución del `.osu` (`maps.py`)

**Files:**
- Create: `osu_mcp/maps.py`, `tests/test_maps.py`

- [ ] **Step 1: Tests que fallan** — `tests/test_maps.py`

```python
import hashlib

import pytest
from factories import OSU, put

from osu_mcp import maps
from osu_mcp.api import OsuError
from osu_mcp.lazer import LazerIndex


class FakeClient:
    def __init__(self, files, lookup=None):
        self.files, self.lookup, self.calls = files, lookup, []

    def download_osu(self, bid, force=False):
        self.calls.append((bid, force))
        return self.files[(bid, force)]

    def lookup_checksum(self, md5):
        if self.lookup is None:
            raise OsuError("API /beatmaps/lookup: 404")
        return {"id": self.lookup}


@pytest.fixture(autouse=True)
def data_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(maps, "DATA_DIR", tmp_path / "data")


def test_lazer_then_cache(tmp_path):
    md5 = hashlib.md5(OSU).hexdigest()
    root = tmp_path / "osu"
    put(root, OSU)
    idx = LazerIndex(root, tmp_path / "i.sqlite")
    idx.update()
    p = maps.find_beatmap(md5, index=idx)
    assert p == maps.cache_path(md5) and p.read_bytes() == OSU
    assert maps.find_beatmap(md5) == p  # segunda vez sale de la caché, sin índice ni API


def test_api_with_stale_cached_id_forces_download(tmp_path):
    md5 = hashlib.md5(OSU).hexdigest()
    stale, fresh = tmp_path / "stale.osu", tmp_path / "fresh.osu"
    stale.write_bytes(b"osu file format v14\nviejo")
    fresh.write_bytes(OSU)
    c = FakeClient({(7, False): stale, (7, True): fresh}, lookup=7)
    assert maps.find_beatmap(md5, client=c).read_bytes() == OSU
    assert c.calls == [(7, False), (7, True)]


def test_not_found_mentions_md5(tmp_path):
    with pytest.raises(OsuError, match="f" * 32):
        maps.find_beatmap("f" * 32, client=FakeClient({}))
```

- [ ] **Step 2: Verificar que fallan**

Run: `.venv/bin/pytest tests/test_maps.py -q`
Expected: FAIL (`ImportError: cannot import name 'maps'`).

- [ ] **Step 3: Implementar** — `osu_mcp/maps.py`

```python
"""Encuentra el .osu exacto (por md5) de un replay: caché → almacén de lazer → API."""
from __future__ import annotations

import re
import shutil
from pathlib import Path

from .analysis import md5_file
from .api import DATA_DIR, OsuError


def cache_path(md5: str) -> Path:
    return DATA_DIR / "maps" / f"{md5}.osu"


def _keep(p: Path, md5: str) -> Path:
    dst = cache_path(md5)
    if p != dst:
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(p, dst)
    return dst


def _by_id(client, bid: int, md5: str) -> Path | None:
    for force in (False, True):
        p = client.download_osu(bid, force=force)
        if md5_file(p) == md5:
            return _keep(p, md5)
    return None


def find_beatmap(md5: str, replay_name: str = "", client=None, index=None) -> Path:
    c = cache_path(md5)
    if c.exists() and md5_file(c) == md5:
        return c
    if index is not None and index.exists():
        p = index.map_path(md5)
        if p is not None and md5_file(p) == md5:
            return _keep(p, md5)
    if client is not None:
        m = re.search(r"osu_(\d+)_\d+", replay_name)
        if m and (p := _by_id(client, int(m.group(1)), md5)):
            return p
        try:
            info = client.lookup_checksum(md5)
        except OsuError:
            info = None
        if info and info.get("id") and (p := _by_id(client, int(info["id"]), md5)):
            return p
    raise OsuError(f"No encontré el .osu con md5 {md5} (ni en caché, ni en lazer, ni en la API). "
                   "Si el mapa está en tu lazer, corre `osu-mcp index` y vuelve a intentar.")
```

- [ ] **Step 4: Verificar**

Run: `.venv/bin/pytest -q`
Expected: todo pasa.

- [ ] **Step 5: Commit**

```bash
git add osu_mcp/maps.py tests/test_maps.py
git commit -m "Resolución del .osu por md5: caché, lazer y API"
```

---

### Task 6: Tools del servidor y CLI

**Files:**
- Modify: `osu_mcp/server.py`, `osu_mcp/__main__.py`
- Create: `tests/test_server.py`

- [ ] **Step 1: Tests que fallan** — `tests/test_server.py`

```python
from factories import build_osr

from osu_mcp import server


def test_replay_info_reads_lazer_export(tmp_path):
    p = tmp_path / "export.osr"
    p.write_bytes(build_osr([(898.42, 1, 1, 0)], lazer={"client_version": "2026.1117.0-lazer",
                                                        "mods": [{"acronym": "HD"}]}))
    out = server.osu_replay_info(str(p))
    assert out["player"] == "Tester" and out["client"] == "2026.1117.0-lazer"
    assert out["mods"] == [{"acronym": "HD"}]


def test_bad_detail_is_an_error(tmp_path):
    p, m = tmp_path / "r.osr", tmp_path / "m.osu"
    p.write_bytes(build_osr([(1, 1, 1, 0)]))
    m.write_bytes(b"osu file format v14\n")
    out = server.osu_analyze_replay(str(p), beatmap_path=str(m), detail="mucho")
    assert "detail" in out["error"]


def test_local_replays_without_index(monkeypatch, tmp_path):
    monkeypatch.setattr(server, "LazerIndex", lambda: server.LazerIndexCls(tmp_path / "osu", tmp_path / "i.sqlite"))
    out = server.osu_local_replays()
    assert "osu-mcp index" in out["error"]
```

- [ ] **Step 2: Verificar que fallan**

Run: `.venv/bin/pytest tests/test_server.py -q`
Expected: FAIL.

- [ ] **Step 3: Reescribir `osu_mcp/server.py`**

```python
"""Server MCP de osu!: perfil, scores, replays (API y lazer local) y análisis."""
from __future__ import annotations

from pathlib import Path

from .analysis import analyze, mods_str
from .api import OsuClient, OsuError
from .lazer import LazerError, parse_since
from .lazer import LazerIndex as LazerIndexCls
from .maps import find_beatmap
from .osr import ReplayFile, read_replay

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

LazerIndex = LazerIndexCls  # punto de inyección para tests

mcp = _Server(
    "osu",
    instructions=(
        "Herramientas para revisar el perfil, scores y replays de osu!standard. "
        "Para analizar usa osu_analyze_score (score id de la API) u osu_analyze_replay (ruta a un .osr o id "
        "'lazer:<hash>'). Los replays de mapas graveyard/loved no se suben al servidor: búscalos con "
        "osu_local_replays (lee el almacén de osu!lazer) y analízalos por su id 'lazer:'. "
        "El análisis devuelve un resumen por defecto; pide detail='full' solo si necesitas cada stream, "
        "bins o la lista completa de misses. El juicio se simula con las reglas de lazer o Classic/stable "
        "según los mods (ver 'rules'); revisa 'validation' y 'warnings' antes de confiar en los misses. "
        "tremor_px solo sirve para comparar entre cuartos o partidas."
    ),
)
_client: OsuClient | None = None
_me: str | None = None


def client() -> OsuClient:
    global _client
    if _client is None:
        _client = OsuClient()
    return _client


def _my_name() -> str | None:
    global _me
    if _me is None:
        try:
            _me = client().user(None)["username"]
        except Exception:  # noqa: BLE001
            _me = ""
    return _me or None


def _index_if_any():
    idx = LazerIndex()
    return idx if idx.exists() else None


def _replay_path(s: str) -> Path:
    if s.strip().lower().startswith("lazer:"):
        idx = LazerIndex()
        idx.ensure()
        try:
            return idx.replay_path(s)
        except LazerError:
            idx.update()
            return idx.replay_path(s)
    return Path(s).expanduser()


def _map_for(rp: Path, rep: ReplayFile | None = None) -> Path:
    rep = rep or read_replay(rp, frames=False)
    return find_beatmap(rep.beatmap_md5, rp.name, client(), _index_if_any())


def _compact_score(s: dict) -> dict:
    bm, bs, st = s.get("beatmap") or {}, s.get("beatmapset") or {}, s.get("statistics") or {}
    mods = s.get("mods") or []
    return dict(
        score_id=s.get("id"),
        beatmap_id=bm.get("id"),
        map=f"{bs.get('artist', '?')} - {bs.get('title', '?')} [{bm.get('version', '?')}]",
        stars=bm.get("difficulty_rating"),
        bpm=bm.get("bpm"),
        mods="".join(m["acronym"] if isinstance(m, dict) else m for m in mods) or "NM",
        accuracy=round(s.get("accuracy", 0) * 100, 2),
        rank=s.get("rank"),
        passed=s.get("passed"),
        pp=s.get("pp"),
        max_combo=s.get("max_combo"),
        misses=st.get("miss", st.get("count_miss", 0)),
        has_replay=s.get("has_replay", s.get("replay")),
        date=s.get("ended_at") or s.get("created_at"),
    )


def _err(e: Exception) -> dict:
    msg = str(e) if isinstance(e, (OsuError, ValueError, FileNotFoundError)) else f"{type(e).__name__}: {e}"
    return {"error": msg}


@mcp.tool()
def osu_get_user(username: str | None = None, mode: str = "osu") -> dict:
    """Estadísticas de un jugador. Sin username devuelve las tuyas (requiere login)."""
    try:
        u = client().user(username, mode)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    s = u.get("statistics") or {}
    return dict(
        id=u.get("id"), username=u.get("username"), country=(u.get("country") or {}).get("code"),
        pp=s.get("pp"), global_rank=s.get("global_rank"), country_rank=s.get("country_rank"),
        accuracy=s.get("hit_accuracy"), play_count=s.get("play_count"),
        play_time_h=round((s.get("play_time") or 0) / 3600, 1), max_combo=s.get("maximum_combo"),
        grades=s.get("grade_counts"), level=(s.get("level") or {}).get("current"),
    )


@mcp.tool()
def osu_get_scores(username: str | None = None, kind: str = "recent", limit: int = 10,
                   include_fails: bool = True, mode: str = "osu") -> list | dict:
    """Scores de un jugador. kind: recent, best o firsts. Sin username usa tu cuenta (requiere login)."""
    try:
        c = client()
        uid = c.user(username, mode)["id"]
        return [_compact_score(s) for s in c.scores(uid, kind, max(1, min(limit, 100)), include_fails, mode)]
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_download_replay(score_id: int) -> dict:
    """Baja el replay (.osr) de un score. Requiere login. Devuelve la ruta local."""
    try:
        return {"path": str(client().download_replay(score_id))}
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_get_beatmap_file(beatmap_id: int | None = None, checksum: str | None = None) -> dict:
    """Baja el .osu de una dificultad por id o por md5 (por md5 también busca en tu lazer). Devuelve la ruta."""
    try:
        if beatmap_id is not None:
            return {"path": str(client().download_osu(beatmap_id))}
        if not checksum:
            return _err(OsuError("Pasa beatmap_id o checksum."))
        return {"path": str(find_beatmap(checksum, "", client(), _index_if_any()))}
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_analyze_replay(replay: str, beatmap_path: str | None = None, detail: str = "summary") -> dict:
    """Analiza un replay: ruta a un .osr (también exports de lazer) o id 'lazer:<hash>' de osu_local_replays.
    Reglas de lazer o Classic según sus mods: UR, timing, streams, cursor, temblor y misses.
    detail: 'summary' (por defecto) o 'full'. Si no pasas beatmap_path, encuentra el mapa solo."""
    try:
        rp = _replay_path(replay)
        bp = Path(beatmap_path).expanduser() if beatmap_path else _map_for(rp)
        return analyze(rp, bp, detail=detail)
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_analyze_score(score_id: int, detail: str = "summary") -> dict:
    """Baja el replay de un score de la API, encuentra su mapa y lo analiza. Requiere login.
    detail: 'summary' (por defecto) o 'full'."""
    try:
        rp = client().download_replay(score_id)
        return analyze(rp, _map_for(rp), detail=detail)
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_local_replays(since: str = "24h", beatmap: str | None = None, player: str | None = None,
                      limit: int = 20) -> list | dict:
    """Replays guardados en tu osu!lazer, incluidos los de mapas graveyard/loved que no se suben al servidor
    y los de versiones viejas de un mapa. since: '24h', '7d' o fecha ISO; beatmap: texto del título;
    player: por defecto tu usuario. Analiza uno con osu_analyze_replay(replay='lazer:<id>')."""
    try:
        idx = LazerIndex()
        idx.ensure()
        idx.update()
        return idx.replays(parse_since(since), beatmap, player or _my_name(), max(1, min(limit, 200)))
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_replay_info(replay: str) -> dict:
    """Datos básicos de un replay (ruta o id 'lazer:') sin analizarlo: jugador, mods, conteos, hash del mapa."""
    try:
        r = read_replay(_replay_path(replay), frames=False)
    except Exception as e:  # noqa: BLE001
        return _err(e)
    out = dict(player=r.player, mods=mods_str(r.mods), n300=r.n300, n100=r.n100, n50=r.n50, misses=r.nmiss,
               max_combo=r.max_combo, beatmap_md5=r.beatmap_md5,
               played_at=r.timestamp.isoformat(timespec="seconds"), client="osu!stable")
    if r.lazer:
        out.update(client=r.lazer.get("client_version"), mods=r.lazer.get("mods"),
                   statistics=r.lazer.get("statistics"), pauses=r.lazer.get("pauses"))
    return out


def run() -> None:
    mcp.run()
```

- [ ] **Step 4: Reescribir `osu_mcp/__main__.py`**

```python
"""CLI: osu-mcp [serve|setup|login|index|analyze REPLAY|lazer:ID [MAPA] [--full]]"""
import getpass
import json
import sys
from pathlib import Path

from .api import CONFIG, OsuClient, OsuError, REDIRECT, _save_private


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
    try:
        if cmd == "serve":
            from .server import run
            run()
        elif cmd == "setup":
            print(f"Crea un cliente OAuth en https://osu.ppy.sh/home/account/edit#oauth\n"
                  f"Callback URL: {REDIRECT}\n")
            cid = input("Client ID: ").strip()
            sec = getpass.getpass("Client Secret: ").strip()
            _save_private(CONFIG, {"client_id": cid, "client_secret": sec})
            print(f"Guardado en {CONFIG}. Ahora corre: osu-mcp login")
        elif cmd == "login":
            print("Sesión iniciada como", OsuClient().login())
        elif cmd == "index":
            from .lazer import LazerIndex
            idx = LazerIndex()
            print(f"Indexando {idx.store} (solo se leen los archivos nuevos)…")
            res = idx.update(progress=lambda i, n: print(f"\r  {i}/{n} archivos nuevos", end="", flush=True))
            print(f"\nListo: {res['new']} nuevos ({res['osu']} mapas, {res['osr']} replays), "
                  f"{res['removed']} eliminados. Índice: {idx.db}")
        elif cmd == "analyze" and len(sys.argv) >= 3:
            from .analysis import analyze
            from .server import _map_for, _replay_path
            args = [a for a in sys.argv[2:] if a != "--full"]
            rp = _replay_path(args[0])
            bp = Path(args[1]).expanduser() if len(args) > 1 else _map_for(rp)
            detail = "full" if "--full" in sys.argv else "summary"
            print(json.dumps(analyze(rp, bp, detail=detail), indent=2, ensure_ascii=False))
        else:
            print(__doc__)
            sys.exit(1)
    except (OsuError, ValueError) as e:
        print("Error:", e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
```

- [ ] **Step 5: Verificar**

Run: `.venv/bin/pytest -q`
Expected: todo pasa.

- [ ] **Step 6: Commit**

```bash
git add osu_mcp/server.py osu_mcp/__main__.py tests/test_server.py
git commit -m "Tools: osu_local_replays, ids lazer:, detail; CLI index y analyze --full"
```

---

### Task 7: Sin osrparse, README, instalación y prueba real

**Files:**
- Modify: `README.md`

- [ ] **Step 1: Confirmar que nada importa osrparse**

Run: `grep -rn osrparse osu_mcp/ ; .venv/bin/python -m pip uninstall -y osrparse 2>/dev/null || uv pip uninstall --python .venv/bin/python osrparse; .venv/bin/pytest -q`
Expected: grep sin resultados; todos los tests pasan sin osrparse.

- [ ] **Step 2: README** — reemplazar la tabla de herramientas y agregar secciones

Tabla:

```markdown
| Tool | Qué hace | Necesita login |
|---|---|---|
| `osu_get_user` | Estadísticas de un jugador (sin nombre: las tuyas) | Solo para las tuyas sin nombre |
| `osu_get_scores` | Scores `recent`, `best` o `firsts` | No (con nombre) |
| `osu_download_replay` | Baja el `.osr` de un score | Sí |
| `osu_get_beatmap_file` | Baja el `.osu` por id o md5 (por md5 también busca en lazer) | md5 en la API sí |
| `osu_analyze_replay` | Analiza un `.osr` (también exports de lazer) o un id `lazer:` | No, si el mapa está en caché o en lazer |
| `osu_analyze_score` | Baja replay + mapa y analiza | Sí |
| `osu_local_replays` | Lista replays guardados en tu lazer (graveyard/loved incluidos) | No |
| `osu_replay_info` | Datos básicos de un `.osr` o id `lazer:` | No |
```

Nuevas secciones (después de "Temblor"):

```markdown
### Resumen o detalle

El análisis devuelve un resumen por defecto (UR, validación, cuartos, los 3 peores streams y los misses
agrupados por tramo). Con `detail="full"` (o `osu-mcp analyze ... --full`) devuelve cada stream con sus
bloques de 3 s y la lista de misses.

## Replays locales de lazer

Los replays de mapas graveyard o loved no se suben al servidor, pero lazer los guarda en su almacén
(`~/.local/share/osu/files`, cada archivo nombrado por su SHA-256). osu-mcp lo indexa en
`~/.local/share/osu-mcp/lazer.sqlite` sin modificar nada de lazer:

    osu-mcp index      # la primera vez tarda unos minutos; después solo procesa lo nuevo

Luego `osu_local_replays` lista tus replays (por defecto las últimas 24 h) con ids `lazer:<hash>` que
`osu_analyze_replay` acepta. El índice también sirve para encontrar el `.osu` de versiones viejas de un
mapa que la API ya no conoce. Si lazer está en otra carpeta, define `OSU_LAZER_DIR`.

La API limita las peticiones: si responde 429, osu-mcp espera y reintenta (hasta ~1 minuto).
```

Y en "Uso desde terminal" agregar:

```markdown
osu-mcp analyze lazer:f90a1994e769 --full
```

- [ ] **Step 3: Commit**

```bash
git add README.md
git commit -m "README: replays locales de lazer, índice, detail y reintentos"
```

- [ ] **Step 4: Reinstalar la tool**

Run: `uv tool install --reinstall .`
Expected: `Installed 1 executable: osu-mcp`, sin osrparse entre las dependencias.

- [ ] **Step 5: Construir el índice real**

Run: `osu-mcp index` (en segundo plano si tarda; puede ser varios minutos la primera vez)
Expected: `Listo: ~141000 nuevos (N mapas, M replays), 0 eliminados.`

- [ ] **Step 6: Prueba real**

Run: `osu-mcp analyze lazer:f90a1994e769 | head -40`
Expected: resumen de Angels Crying con `validation.real == simulated` (800/120/17/54) y `ur` 197.0.

Run: `osu-mcp analyze ~/.local/share/osu-mcp/replays/7918862613.osr | head -20`
Expected: `ur` 214.3.

- [ ] **Step 7: Reiniciar Claude Code** para que el servidor MCP cargue la versión nueva (lo hace el usuario).
