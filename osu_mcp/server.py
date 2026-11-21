"""Server MCP de osu!: perfil, scores, replays (API y lazer local) y análisis."""
from __future__ import annotations

from pathlib import Path

from .analysis import analyze, judge, mods_str
from .api import OsuClient, OsuError
from .compare import compare_plays
from .history import map_history
from .lazer import LazerError, parse_since
from .lazer import LazerIndex as LazerIndexCls
from .maps import find_beatmap
from .osr import ReplayFile, read_replay
from .patterns import load_map, pattern_report

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

LazerIndex = LazerIndexCls  # punto de inyección para tests
MAX_NEW_IN_TOOL = 3000  # más archivos nuevos que esto: la tool no indexa, pide `osu-mcp index`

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
        "tremor_px solo sirve para comparar entre cuartos o partidas. "
        "Para saber qué tipo de patrón le cuesta al jugador usa osu_map_patterns(replay=...); para ver progreso en "
        "un mapa usa osu_map_history y luego osu_compare_plays con sus refs ('lazer:<id>' o 'score:<id>')."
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
    if not idx.exists():
        return None
    try:
        idx.update(max_new=MAX_NEW_IN_TOOL)
    except LazerError:
        pass
    return idx


def _replay_path(s: str) -> Path:
    if s.strip().lower().startswith("score:"):
        return client().download_replay(int(s.split(":", 1)[1]))
    if s.strip().lower().startswith("lazer:"):
        idx = LazerIndex()
        idx.ensure()
        try:
            return idx.replay_path(s)
        except LazerError:
            idx.update(max_new=MAX_NEW_IN_TOOL)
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
def osu_local_replays(since: str | None = "24h", beatmap: str | None = None, player: str | None = None,
                      limit: int = 20) -> dict:
    """Replays guardados en tu osu!lazer, incluidos los de mapas graveyard/loved que no se suben al servidor
    y los de versiones viejas de un mapa. since: '24h', '7d', fecha ISO o null (todo); beatmap: texto del
    título; player: por defecto tu usuario. Analiza uno con osu_analyze_replay(replay='lazer:<id>').
    Devuelve {'replays': [...]} y, si el índice está incompleto, una 'note'."""
    try:
        idx = LazerIndex()
        idx.ensure()
        note = None
        try:
            idx.update(max_new=MAX_NEW_IN_TOOL)
        except LazerError as e:
            note = f"{e} Muestro solo lo que ya está indexado."
        out = {"replays": idx.replays(parse_since(since), beatmap, player or _my_name(), max(1, min(limit, 200)))}
        if note:
            out["note"] = note
        return out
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


@mcp.tool()
def osu_map_patterns(beatmap: str | None = None, replay: str | None = None, detail: str = "summary") -> dict:
    """Patrones del mapa (streams, entradas salto→stream, zigzag, saltos, pilas, cadenas de sliders) por tramos
    de 15 s. beatmap: id o md5. Con replay (ruta, 'lazer:<id>' o 'score:<id>') agrega misses y 100s por tipo
    de patrón, para saber qué patrón le cuesta al jugador. detail='full' lista cada miss con su patrón."""
    try:
        if detail not in ("summary", "full"):
            raise ValueError("detail debe ser 'summary' o 'full'")
        if replay:
            rp = _replay_path(replay)
            j = judge(rp, _map_for(rp))
            out = dict(beatmap=f"{j.bm.title} [{j.bm.version}]", player=j.replay.player, mods=j.rules["mods"])
            out.update(pattern_report(j.bm, j.hit, detail))
            return out
        if not beatmap:
            raise ValueError("Pasa beatmap (id o md5) o replay.")
        b = beatmap.strip()
        path = client().download_osu(int(b)) if b.isdigit() else find_beatmap(b.lower(), "", client(), _index_if_any())
        bm = load_map(path)
        return dict(beatmap=f"{bm.title} [{bm.version}]", **pattern_report(bm, None, detail))
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_compare_plays(replays: list[str]) -> dict:
    """Compara 2 o más plays del mismo mapa (rutas, 'lazer:<id>' o 'score:<id>'): velocidad, precisión, misses,
    UR del mapa y real, streams, error medio y cuartos, más las notas que se fallan en la mayoría de los plays."""
    try:
        items = []
        for ref in replays:
            rp = _replay_path(ref)
            items.append((ref, rp, _map_for(rp)))
        return compare_plays(items)
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_map_history(beatmap: str, limit: int = 30) -> dict:
    """Todos tus plays en un mapa (beatmap id, md5 o texto del título): scores de la API y replays locales de
    lazer (fails, graveyard, velocidades distintas), de más nuevo a más viejo, con refs para analizar o comparar."""
    try:
        return map_history(beatmap, client(), _index_if_any(), max(1, min(limit, 200)), player=_my_name())
    except Exception as e:  # noqa: BLE001
        return _err(e)


def run() -> None:
    mcp.run()
