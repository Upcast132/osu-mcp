"""Skins de osu! (.osk o carpeta): sprites de los círculos, dígitos y colores de combo.

Solo se leen los archivos necesarios para dibujar un mapa. No hace falta Pillow: las dimensiones de cada
PNG se leen de su encabezado.
"""
from __future__ import annotations

import json
import os
import re
import struct
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .api import CONFIG_DIR, OsuError
from .lazer import lazer_dir

SETTINGS = CONFIG_DIR / "settings.json"
DEFAULT_COMBOS = [(255, 192, 0), (0, 202, 0), (18, 124, 255), (242, 24, 57)]
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


class SkinError(OsuError):
    pass


@dataclass
class Sprite:
    data: bytes  # PNG tal cual está en la skin
    w: int
    h: int
    scale_adjust: int  # 2 si viene de un archivo @2x


@dataclass
class Skin:
    name: str
    combos: list = field(default_factory=list)
    slider_border: tuple | None = None
    slider_track: tuple | None = None
    hit_prefix: str = "default"
    overlap: int = 0
    sprites: dict = field(default_factory=dict)

    def combo_color(self, i: int) -> tuple:
        colors = self.combos or DEFAULT_COMBOS
        return colors[i % len(colors)]


def skin_dirs() -> list[Path]:
    dirs = [Path(os.environ["OSU_SKINS_DIR"]).expanduser()] if os.environ.get("OSU_SKINS_DIR") else []
    return dirs + [lazer_dir() / "exports"]


def default_skin_spec() -> str | None:
    if os.environ.get("OSU_SKIN"):
        return os.environ["OSU_SKIN"]
    try:
        return json.loads(SETTINGS.read_text(encoding="utf-8")).get("skin") or None
    except (OSError, ValueError):
        return None


def save_default_skin(spec: str) -> None:
    try:
        data = json.loads(SETTINGS.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    data["skin"] = spec
    SETTINGS.parent.mkdir(parents=True, exist_ok=True)
    SETTINGS.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


def find_skin(spec, dirs=None) -> Path:
    """Ruta exacta de un .osk o carpeta, o nombre (subcadena sin mayúsculas) buscado en `dirs`."""
    p = Path(str(spec)).expanduser()
    if p.exists():
        return p
    q = str(spec).lower()
    found = []
    for d in (dirs if dirs is not None else skin_dirs()):
        d = Path(d)
        if d.is_dir():
            found += [e for e in sorted(d.iterdir()) if q in e.name.lower() and (e.is_dir() or e.suffix.lower() == ".osk")]
    exact = [e for e in found if e.stem.lower() == q or e.name.lower() == q]
    if len(exact) == 1:
        return exact[0]
    if not found:
        raise SkinError(f"No encontré ninguna skin que coincida con {spec!r}. Pasa la ruta de un .osk o carpeta, "
                        "o define OSU_SKINS_DIR.")
    if len(found) > 1:
        raise SkinError(f"Varias skins coinciden con {spec!r}: " + ", ".join(e.name for e in found[:6])
                        + ". Usa un nombre más específico.")
    return found[0]


def _reader(path: Path):
    """→ (nombres en minúscula → lector de bytes). Soporta .osk (zip) y carpetas."""
    if path.is_dir():
        files = {str(f.relative_to(path)).replace("\\", "/").lower(): f for f in path.rglob("*") if f.is_file()}
        return {k: (lambda f=f: f.read_bytes()) for k, f in files.items()}
    try:
        z = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise SkinError(f"No pude abrir la skin {path.name}: {e}") from e
    return {n.replace("\\", "/").lower(): (lambda n=n: z.read(n)) for n in z.namelist() if not n.endswith("/")}


def _ini(text: str) -> dict:
    out = {}
    for raw in text.splitlines():
        line = raw.split("//")[0].strip()
        if ":" in line and not line.startswith("["):
            k, v = line.split(":", 1)
            out[k.strip().lower()] = v.strip()
    return out


def _rgb(v: str | None):
    m = re.fullmatch(r"\s*(\d+)\s*,\s*(\d+)\s*,\s*(\d+).*", v or "")
    return tuple(min(255, int(x)) for x in m.groups()) if m else None


def _sprite(files: dict, base: str) -> Sprite | None:
    for name, adj in ((f"{base}@2x.png".lower(), 2), (f"{base}.png".lower(), 1)):
        if name in files:
            data = files[name]()
            if data[:8] == PNG_SIGNATURE and len(data) >= 24:
                w, h = struct.unpack(">II", data[16:24])
                return Sprite(data, w, h, adj)
    return None


def load_skin(spec, search_dirs=None) -> Skin:
    path = find_skin(spec, search_dirs)
    files = _reader(path)
    ini = _ini(files["skin.ini"]().decode("utf-8-sig", "replace")) if "skin.ini" in files else {}
    combos = [c for _, c in sorted((int(k[5:]), _rgb(v)) for k, v in ini.items() if re.fullmatch(r"combo\d", k)) if c]
    prefix = (ini.get("hitcircleprefix") or "default").replace("\\", "/")
    overlap = int(ini["hitcircleoverlap"]) if re.fullmatch(r"-?\d+", ini.get("hitcircleoverlap", "")) else 0
    sprites = {}
    for key in ("hitcircle", "hitcircleoverlay", "approachcircle"):
        sp = _sprite(files, key)
        if sp:
            sprites[key] = sp
    for i in range(10):
        sp = _sprite(files, f"{prefix}-{i}")
        if sp:
            sprites[str(i)] = sp
    if "hitcircle" not in sprites:
        raise SkinError(f"La skin {path.name} no tiene hitcircle.png: no sirve para dibujar notas.")
    return Skin(name=path.stem if path.is_file() else path.name, combos=combos, slider_border=_rgb(ini.get("sliderborder")),
                slider_track=_rgb(ini.get("slidertrackoverride")), hit_prefix=prefix, overlap=overlap, sprites=sprites)
