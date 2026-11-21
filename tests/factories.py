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


def make_osu(objects, beat=500.0, sv=1.4, new_combo=(), skip=None) -> bytes:
    """objects: (x, y, t) círculo o (x, y, t, 's') slider recto de 30 px hacia la derecha."""
    lines = ["osu file format v14", "", "[General]", "Mode: 0", "StackLeniency: 0.7", "", "[Metadata]",
             "Title:Test", "Artist:A", "Creator:C", "Version:V", "BeatmapID:1", "", "[Difficulty]",
             "HPDrainRate:5", "CircleSize:4", "OverallDifficulty:8", "ApproachRate:9", f"SliderMultiplier:{sv}",
             "SliderTickRate:1", "", "[TimingPoints]", f"0,{beat},4,2,0,50,1,0", "", "[HitObjects]"]
    skip = skip or {}
    for i, o in enumerate(objects):
        x, y, t = o[:3]
        flag = (4 if i in new_combo else 0) | (skip.get(i, 0) << 4)
        if len(o) > 3 and o[3] == "s":
            lines.append(f"{x},{y},{t},{2 | flag},0,L|{x + 30}:{y},1,30")
        else:
            lines.append(f"{x},{y},{t},{1 | flag},0,0:0:0:0:")
    return ("\r\n".join(lines) + "\r\n").encode()


def png(w=4, h=4, rgba=(255, 255, 255, 255)) -> bytes:
    """PNG mínimo válido de un solo color (sin Pillow)."""
    import struct
    import zlib

    def chunk(kind, data):
        c = kind + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + bytes(rgba) * w for _ in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def make_osk(path, files: dict, ini: str | None = None):
    """Escribe un .osk (zip) con los archivos dados ({'Hitcircle.png': bytes, ...}) y un skin.ini opcional."""
    import zipfile
    with zipfile.ZipFile(path, "w") as z:
        for name, data in files.items():
            z.writestr(name, data)
        if ini is not None:
            z.writestr("skin.ini", ini.encode("utf-8-sig"))
    return path
