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
