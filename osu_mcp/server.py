"""Server MCP de osu!: perfil, scores, replays y análisis."""
from __future__ import annotations

import re
from pathlib import Path

from osrparse import Replay

from .analysis import analyze, md5_file, mods_str
from .api import OsuClient, OsuError
from .osr import read_lazer_info

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

mcp = _Server(
    "osu",
    instructions=(
        "Herramientas para revisar el perfil, scores y replays de osu!standard. "
        "Para analizar un replay usa osu_analyze_score (por score id) u osu_analyze_replay (archivo local). "
        "El juicio de notas se simula con las reglas de lazer o de Classic/stable según los mods del replay "
        "(ver 'rules'). Revisa 'validation' y 'warnings' antes de confiar en los misses. "
        "tremor_px solo sirve para comparar entre cuartos o partidas."
    ),
)
_client: OsuClient | None = None


def client() -> OsuClient:
    global _client
    if _client is None:
        _client = OsuClient()
    return _client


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


def _beatmap_for(replay_path: Path) -> Path:
    """Busca el .osu que corresponde al replay: por nombre de archivo o por hash."""
    rep = Replay.from_path(str(replay_path))
    c = client()
    m = re.search(r"osu_(\d+)_\d+", replay_path.name)
    if m:
        p = c.download_osu(int(m.group(1)))
        if md5_file(p) == rep.beatmap_hash:
            return p
    info = c.lookup_checksum(rep.beatmap_hash)
    p = c.download_osu(int(info["id"]))
    if md5_file(p) != rep.beatmap_hash:
        raise OsuError("El mapa del replay cambió desde que se jugó (hash distinto). Pasa el .osu a mano.")
    return p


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
    """Baja el .osu de una dificultad por id o por md5. Devuelve la ruta local."""
    try:
        c = client()
        if beatmap_id is None:
            if not checksum:
                return _err(OsuError("Pasa beatmap_id o checksum."))
            beatmap_id = int(c.lookup_checksum(checksum)["id"])
        return {"path": str(c.download_osu(beatmap_id))}
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_analyze_replay(replay_path: str, beatmap_path: str | None = None) -> dict:
    """Analiza un replay local con las reglas de lazer o Classic según sus mods: UR, timing, streams
    (intervalo de tap vs requerido, aguante), cursor, temblor y misses. Si no pasas beatmap_path, baja el mapa solo."""
    try:
        rp = Path(replay_path).expanduser()
        bp = Path(beatmap_path).expanduser() if beatmap_path else _beatmap_for(rp)
        return analyze(rp, bp)
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_analyze_score(score_id: int) -> dict:
    """Baja el replay de un score, baja su mapa y lo analiza. Requiere login."""
    try:
        rp = client().download_replay(score_id)
        return analyze(rp, _beatmap_for(rp))
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_replay_info(replay_path: str) -> dict:
    """Datos básicos de un .osr sin analizarlo: jugador, mods, conteos, hash del mapa."""
    try:
        r = Replay.from_path(str(Path(replay_path).expanduser()))
    except Exception as e:  # noqa: BLE001
        return _err(e)
    _, lz = read_lazer_info(Path(replay_path).expanduser())
    out = dict(player=r.username, mods=mods_str(int(r.mods)), n300=r.count_300, n100=r.count_100,
               n50=r.count_50, misses=r.count_miss, max_combo=r.max_combo,
               beatmap_md5=r.beatmap_hash, played_at=str(r.timestamp), client="osu!stable")
    if lz:
        out.update(client=lz.get("client_version"), mods=lz.get("mods"), statistics=lz.get("statistics"),
                   pauses=lz.get("pauses"))
    return out


def run() -> None:
    mcp.run()
