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
