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
