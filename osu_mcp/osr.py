"""Lectura de los datos extra que osu!lazer guarda dentro del .osr.

Desde la versión 30000001 lazer agrega, después del replay legacy, un JSON
comprimido con LZMA con mods (y sus ajustes), estadísticas completas,
versión del cliente y pausas.
"""
from __future__ import annotations

import json
import lzma
import struct
from pathlib import Path

FIRST_LAZER_VERSION = 30000001


def read_lazer_info(path: str | Path) -> tuple[int, dict | None]:
    b = Path(path).read_bytes()
    i = 0

    def take(fmt: str):
        nonlocal i
        v = struct.unpack_from(fmt, b, i)[0]
        i += struct.calcsize(fmt)
        return v

    def string():
        nonlocal i
        if take("<B") == 0:
            return None
        n = shift = 0
        while True:
            c = take("<B")
            n |= (c & 0x7F) << shift
            shift += 7
            if not c & 0x80:
                break
        i += n

    take("<B")  # modo
    version = take("<i")
    string(); string(); string()
    for _ in range(6):
        take("<h")
    take("<i"); take("<h"); take("<B"); take("<i")
    string()
    take("<q")
    n = take("<i")  # datos de replay
    i += n
    take("<q")  # id online
    if version < FIRST_LAZER_VERSION or i + 4 > len(b):
        return version, None
    n = take("<i")
    if n <= 0:
        return version, None
    try:
        return version, json.loads(lzma.decompress(b[i:i + n], format=lzma.FORMAT_ALONE))
    except (lzma.LZMAError, ValueError):
        return version, None
