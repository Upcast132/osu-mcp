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


# Valor de cada resultado para la precisión de lazer (los bonus y los ignore_* no cuentan)
ACC_VALUES = {"great": 300, "ok": 100, "meh": 50, "miss": 0, "large_tick_hit": 30, "small_tick_hit": 10,
              "slider_tail_hit": 150}


def lazer_accuracy(lazer: dict) -> float | None:
    """Precisión (%) como la calcula lazer: lo logrado sobre el máximo de maximum_statistics.
    En fails (rank F) el máximo sería el mapa entero; se usa solo lo juzgado hasta el fail
    (aproximado: los finales de slider fallados se cuentan desde ignore_miss)."""
    st, mx = lazer.get("statistics") or {}, lazer.get("maximum_statistics") or {}
    if lazer.get("rank") == "F":
        g = lambda k: st.get(k, 0)  # noqa: E731
        tails = min(mx.get("slider_tail_hit", 0), g("slider_tail_hit") + g("ignore_miss"))
        mx = dict(great=g("great") + g("ok") + g("meh") + g("miss"),
                  large_tick_hit=g("large_tick_hit") + g("large_tick_miss"),
                  small_tick_hit=g("small_tick_hit") + g("small_tick_miss"), slider_tail_hit=tails)
    den = sum(v * mx.get(k, 0) for k, v in ACC_VALUES.items())
    if not den:
        return None
    return 100 * sum(v * st.get(k, 0) for k, v in ACC_VALUES.items()) / den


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
