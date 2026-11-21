"""Buscador de mapas de práctica: busca en la API, mide patrones en el .osu y ordena por el patrón pedido."""
from __future__ import annotations

import json
import math
import sqlite3
import time
from collections import Counter
from pathlib import Path

from .analysis import md5_file
from .api import DATA_DIR
from .patterns import PATTERNS, _runs, classify, load_map, note_features

MEASURE_VERSION = 2  # sube al cambiar qué guarda measure(): invalida la caché

QUERIES = {
    "stream": ["stream", "streams"],
    "zigzag_stream": ["zigzag", "stream"],
    "jump_to_stream": ["jump stream"],
    "jump": ["jump", "jumps"],
    "slider_chain": ["slider"],
    "burst": ["burst"],
    "stack": ["stack"],
    "other": ["normal"],
}


def suggest_rate(comfort_bpm: float | None, bpm: float) -> float | None:
    """Velocidad (0,5 a 0,95, en pasos de 0,05) que deja el BPM del mapa sin pasarse del cómodo del jugador,
    o None si ya cabe."""
    if not comfort_bpm or bpm <= comfort_bpm:
        return None
    rate = round(math.floor(comfort_bpm / bpm / 0.05 + 1e-9) * 0.05, 2)
    return max(0.5, min(rate, 0.95))


class PracticeCache:
    """Mediciones de patrones por (beatmap id, checksum); sirven para cualquier patrón objetivo."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else DATA_DIR / "practice.sqlite"
        self._con: sqlite3.Connection | None = None

    def con(self) -> sqlite3.Connection:
        if self._con is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._con = sqlite3.connect(self.path, timeout=30)
            self._con.execute("CREATE TABLE IF NOT EXISTS pm(beatmap_id INTEGER, checksum TEXT, data TEXT, "
                              "PRIMARY KEY(beatmap_id, checksum))")
        return self._con

    def get(self, bid: int, checksum: str) -> dict | None:
        row = self.con().execute("SELECT data FROM pm WHERE beatmap_id=? AND checksum=?", (bid, checksum)).fetchone()
        data = json.loads(row[0]) if row else None
        return data if data and data.get("v") == MEASURE_VERSION else None

    def put(self, bid: int, checksum: str, data: dict) -> None:
        self.con().execute("INSERT OR REPLACE INTO pm VALUES (?,?,?)",
                           (bid, checksum, json.dumps(dict(data, v=MEASURE_VERSION))))
        self.con().commit()


def measure(path) -> dict:
    """Notas por patrón y, por patrón, la secuencia continua más larga: para los patrones que viven dentro de
    secuencias a 1/4 es el grupo completo que los contiene; para el resto, etiquetas iguales seguidas."""
    feats = note_features(load_map(path))
    pats = classify(feats)
    longest: dict = {}
    in_group = set()
    for r in _runs(feats):
        in_group.update(r)
        for p in {pats[k] for k in r}:
            longest[p] = max(longest.get(p, 0), len(r))
    run, prev = 0, None
    for k, p in enumerate(pats + [None]):
        if p == prev and k - 1 not in in_group:
            run += 1
        else:
            if prev is not None and (k - 1) not in in_group:
                longest[prev] = max(longest.get(prev, 0), run)
            run, prev = 1, p
    return dict(notes=len(pats), counts=dict(Counter(pats)), longest=longest)


def _candidates(client, pattern, stars, bpm, exclude_checksums, exclude_ids, pages) -> dict:
    out = {}
    for q in QUERIES.get(pattern, [pattern]):
        cursor = None
        for _ in range(pages):
            params = dict(q=q, m=0, s="ranked", sort="plays_desc")
            if cursor:
                params["cursor_string"] = cursor
            data = client.get("/beatmapsets/search", **params).json()
            for bs in data.get("beatmapsets", []):
                for b in bs.get("beatmaps", []):
                    if b.get("mode") != "osu" or b["id"] in exclude_ids or b.get("checksum") in exclude_checksums:
                        continue
                    if not (stars[0] <= b["difficulty_rating"] <= stars[1]):
                        continue
                    if (bpm[0] and b["bpm"] < bpm[0]) or (bpm[1] and b["bpm"] > bpm[1]):
                        continue
                    out[b["id"]] = dict(id=b["id"], checksum=b.get("checksum") or "", stars=b["difficulty_rating"],
                                        bpm=b["bpm"], length=b.get("total_length"), playcount=b.get("playcount") or 0,
                                        map=f"{bs.get('artist', '?')} - {bs.get('title', '?')} [{b.get('version', '?')}]")
            cursor = data.get("cursor_string")
            if not cursor:
                break
    return out


def find_practice(client, pattern: str, stars: tuple, bpm: tuple, comfort_bpm: float | None, limit: int,
                  exclude_checksums: set, exclude_ids: set, cache: PracticeCache | None = None,
                  sleep=time.sleep, pages: int = 3, max_measure: int = 80, clock=time.monotonic,
                  time_budget_s: float = 40.0) -> dict:
    if pattern not in PATTERNS:
        raise ValueError(f"Patrón desconocido: {pattern!r}. Opciones: {', '.join(PATTERNS)}")
    cache = cache or PracticeCache()
    cands = _candidates(client, pattern, stars, bpm, exclude_checksums, exclude_ids, pages)
    ordered = sorted(cands.values(), key=lambda c: -c["playcount"])[:max_measure]
    results, measured, failed, pending, t0 = [], 0, 0, 0, clock()
    for c in ordered:
        m = cache.get(c["id"], c["checksum"])
        if m is None:
            if clock() - t0 > time_budget_s:  # que una sola llamada no se pase del tiempo del cliente MCP
                pending += 1
                continue
            try:
                path = client.download_osu(c["id"])
                if c["checksum"] and md5_file(path) != c["checksum"]:
                    path = client.download_osu(c["id"], force=True)
                m = measure(path)
                cache.put(c["id"], c["checksum"], m)
                measured += 1
                sleep(0.3)
            except Exception:  # noqa: BLE001
                failed += 1
                continue
        n = m["counts"].get(pattern, 0)
        if not n:
            continue
        results.append(dict(
            beatmap_id=c["id"], map=c["map"], stars=round(c["stars"], 2), bpm=round(c["bpm"]), length_s=c["length"],
            share_pct=round(100 * n / m["notes"], 1), notes=n, longest_group=m["longest"].get(pattern, 0),
            suggested_rate=suggest_rate(comfort_bpm, c["bpm"]), url=f"https://osu.ppy.sh/b/{c['id']}"))
    results.sort(key=lambda r: (-r["share_pct"], -r["longest_group"], r["beatmap_id"]))
    out = dict(pattern=pattern, results=results[:limit], searched=len(cands), measured=measured, failed=failed,
               pending=pending)
    if pending:
        out["note"] = (f"Quedan {pending} mapas por medir (límite de tiempo por llamada). Los resultados son "
                       "parciales: vuelve a llamar para seguir; lo ya medido se guarda en caché.")
    return out
