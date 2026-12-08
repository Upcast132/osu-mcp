"""Server MCP de osu!: perfil, scores, replays (API y lazer local) y análisis."""
from __future__ import annotations

import hashlib
from pathlib import Path

from .analysis import analyze, analyze_judged, cluster_misses, judge, mods_str
from .api import DATA_DIR, OsuClient, OsuError
from .compare import compare_plays
from .history import map_history
from .lazer import LazerError, parse_since
from .lazer import LazerIndex as LazerIndexCls
from .maps import find_beatmap
from .osr import ReplayFile, read_replay
from .patterns import PATTERNS, by_pattern, classify, load_map, note_features, pattern_report
from .practice import PracticeCache, find_practice
from .render import build_panels, to_png, to_svg
from .session import session_report
from .skin import SkinError, default_skin_spec, load_skin

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

LazerIndex = LazerIndexCls  # punto de inyección para tests
MAX_NEW_IN_TOOL = 3000  # más archivos nuevos que esto: la tool no indexa, pide `osu-mcp index`
RENDER_DIR = DATA_DIR / "renders"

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
        "un mapa usa osu_map_history y luego osu_compare_plays con sus refs ('lazer:<id>' o 'score:<id>'). "
        "osu_session_report resume una sesión, osu_render_map dibuja tramos (SVG/PNG) y osu_find_practice busca "
        "mapas para practicar un patrón."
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


def _beatmap_path(b: str) -> Path:
    b = b.strip()
    return client().download_osu(int(b)) if b.isdigit() else find_beatmap(b.lower(), "", client(), _index_if_any())


def _client_or_none():
    try:
        return client()
    except Exception:  # noqa: BLE001
        return None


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
        bm = load_map(_beatmap_path(beatmap))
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


@mcp.tool()
def osu_render_map(replay: str | None = None, beatmap: str | None = None, at: list[float] | None = None,
                   window_s: float = 1.5, cursor: bool = False, skin: str | None = None, columns: int = 2) -> dict:
    """Dibuja tramos del mapa (SVG, y PNG si Pillow está instalado: pip install 'osu-mcp[render]'). Notas
    numeradas, sliders, misses en rojo y 100/50 en ámbar. Con replay (ruta, 'lazer:<id>' o 'score:<id>') y sin
    'at', dibuja los 6 tramos con más misses; sin replay 'at' (segundos) es obligatorio. cursor=True agrega la
    trayectoria del cursor. skin: ruta de un .osk o carpeta, o parte del nombre de una skin en tu carpeta de exports
    de lazer (por defecto la configurada con `osu-mcp skin`); sin skin se usa un dibujo básico. Cada nota muestra
    su error de timing en ms (+ tarde, - temprano), los misses llevan una X y entre notas va el tiempo en ms.
    En streams densos (más de 8 notas casi apiladas) usa window_s=0.8 para que las notas no se solapen.
    Devuelve las rutas de los archivos y un resumen de cada tramo."""
    try:
        if not replay and not beatmap:
            raise ValueError("Pasa replay o beatmap.")
        if not replay and not at:
            raise ValueError("Pasa 'at' (lista de tiempos en segundos) para dibujar un mapa sin replay.")
        window_s = max(0.3, min(float(window_s), 4.0))
        if replay:
            rp = _replay_path(replay)
            j = judge(rp, _map_for(rp))
            bm, hit, radius, frames = j.bm, j.hit, j.windows["radius"], j.frames
            centers = list(at or [c["start_s"] for c in sorted(
                cluster_misses([h["t"] / 1000 for h in hit if h["res"] == "miss"], top=6), key=lambda c: -c["count"])])
            if not centers:
                raise ValueError("El replay no tiene misses; pasa 'at' con los tiempos que quieres ver.")
            key = f"{replay}"
        else:
            bm, hit, radius, frames = load_map(_beatmap_path(beatmap)), None, None, None
            centers, key = list(at), f"{beatmap}"
        centers = [float(c) for c in centers][:12]
        panels = build_panels(bm, hit, centers, window_s, radius, frames, cursor and frames is not None)
        spec, sk, notes = skin or default_skin_spec(), None, []
        if spec:
            try:
                sk = load_skin(spec)
            except SkinError as e:
                notes.append(f"{e} Usé el dibujo básico.")
        cols = max(1, min(int(columns), 4))
        name = hashlib.md5(f"{key}|{centers}|{window_s}|{cursor}|{sk.name if sk else ''}|{cols}".encode()).hexdigest()[:12]
        svg = RENDER_DIR / f"{name}.svg"
        svg.parent.mkdir(parents=True, exist_ok=True)
        svg.write_text(to_svg(panels, cols, skin=sk), encoding="utf-8")
        png = svg.with_suffix(".png")
        has_png = to_png(panels, png, cols, skin=sk)
        if not has_png:
            notes.append("Sin PNG: instala Pillow con pip install 'osu-mcp[render]'. El SVG se abre en el navegador.")
        out = dict(files=dict(svg=str(svg), png=str(png) if has_png else None), skin=sk.name if sk else None,
                   panels=[p.summary for p in panels])
        if notes:
            out["note"] = " ".join(notes)
        return out
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_session_report(since: str = "24h", max_plays: int = 25) -> dict:
    """Reporte de tu sesión (por defecto las últimas 24 h) con tus replays locales de lazer: plays, pases y
    fails, mapas nuevos y repetidos, cambio de cada mapa repetido contra tu mejor anterior (precisión, misses,
    UR real, error medio), sesgo medio de timing y los patrones donde más fallas. Analiza hasta max_plays."""
    try:
        idx = LazerIndex()
        idx.ensure()
        note = None
        try:
            idx.update(max_new=MAX_NEW_IN_TOOL)
        except LazerError as e:
            note = f"{e} El reporte usa solo lo ya indexado."
        c = _client_or_none()

        def analyze_play(row: dict) -> dict:
            rp = idx.replay_path(row["id"])
            j = judge(rp, find_beatmap(row["beatmap_md5"], "", c, idx))
            s = analyze_judged(j, detail="summary")
            feats = note_features(j.bm)
            bp = by_pattern(feats, classify(feats), j.hit)
            return dict(ur_real=round(s["ur"] / j.rules["rate"], 1) if s["ur"] else None,
                        mean_error_ms=s["mean_error_ms"],
                        by_pattern={k: dict(notes=v["notes"], misses=v["misses"]) for k, v in bp.items()})

        out = session_report(idx, analyze_play, parse_since(since or "24h"), _my_name(), max(1, min(max_plays, 60)))
        if note:
            out["note"] = note
        return out
    except Exception as e:  # noqa: BLE001
        return _err(e)


@mcp.tool()
def osu_find_practice(pattern: str = "stream", stars_min: float = 4.0, stars_max: float = 5.5,
                      bpm_min: float | None = None, bpm_max: float | None = None,
                      comfort_bpm: float | None = None, limit: int = 8) -> dict:
    """Busca mapas rankeados para practicar un patrón (stream, zigzag_stream, jump_to_stream, jump, slider_chain,
    burst, stack), midiendo sus notas reales, y los ordena por qué parte del mapa es ese patrón. Excluye lo que
    ya jugaste. Con comfort_bpm (el BPM de stream que ya dominas) sugiere la velocidad HT/DC para practicarlo.
    La primera búsqueda descarga unos 80 mapas y puede tardar; después usa caché."""
    try:
        if pattern not in PATTERNS:
            raise ValueError(f"Patrón desconocido: {pattern!r}. Opciones: {', '.join(PATTERNS)}")
        c = client()
        ids, checksums = set(), set()
        try:
            uid = c.user(None)["id"]
            ids |= {s["beatmap"]["id"] for s in c.scores(uid, "best", 100, True, "osu")}
            ids |= {s["beatmap"]["id"] for s in c.scores(uid, "recent", 100, True, "osu")}
        except OsuError:
            pass
        idx = _index_if_any()
        if idx is not None:
            for r in idx.replays(limit=5000):
                checksums.add(r["beatmap_md5"])
                if r["beatmap_id"] is not None:
                    ids.add(r["beatmap_id"])
        return find_practice(c, pattern, (stars_min, stars_max), (bpm_min, bpm_max), comfort_bpm,
                             max(1, min(limit, 30)), checksums, ids, PracticeCache())
    except Exception as e:  # noqa: BLE001
        return _err(e)


def run() -> None:
    mcp.run()
