"""Índice de solo lectura del almacén de archivos de osu!lazer.

Lazer guarda cada archivo en files/<h0>/<h0h1>/<sha256 del contenido> y sus metadatos en
client.realm. Aquí no se abre el realm: los archivos se clasifican por su cabecera y lo necesario
para encontrar mapas por md5 y listar replays se guarda en SQLite. Como el nombre de cada archivo es
el hash de su contenido, un archivo indexado nunca cambia: cada actualización solo procesa lo nuevo.
"""
from __future__ import annotations

import hashlib
import os
import re
import sys
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .analysis import mods_str
from .api import DATA_DIR, OsuError
from .osr import ReplayError, lazer_accuracy, mods_label, read_replay

MAX_SIZE = 20 * 1024 * 1024
_HEX32 = re.compile(rb"[0-9a-f]{32}")
SCHEMA = """
CREATE TABLE IF NOT EXISTS files(sha TEXT PRIMARY KEY, size INTEGER, kind TEXT);
CREATE TABLE IF NOT EXISTS maps(md5 TEXT PRIMARY KEY, sha TEXT, artist TEXT, title TEXT, version TEXT,
                                creator TEXT, beatmap_id INTEGER);
CREATE TABLE IF NOT EXISTS replays(sha TEXT PRIMARY KEY, player TEXT, beatmap_md5 TEXT, played_at TEXT,
                                   mode INTEGER, mods INTEGER, n300 INTEGER, n100 INTEGER, n50 INTEGER,
                                   nmiss INTEGER, max_combo INTEGER, client TEXT);
CREATE INDEX IF NOT EXISTS replays_played ON replays(played_at);
"""


class LazerError(OsuError):
    pass


def lazer_dir() -> Path:
    """Carpeta de datos de lazer en cada sistema; OSU_LAZER_DIR la reemplaza."""
    if env := os.environ.get("OSU_LAZER_DIR"):
        return Path(env).expanduser()
    home = Path.home()
    if sys.platform == "win32":
        return Path(os.environ.get("APPDATA", home / "AppData" / "Roaming")) / "osu"
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "osu"
    return Path(os.environ.get("XDG_DATA_HOME", home / ".local" / "share")) / "osu"


def _iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def parse_since(s: str | None) -> str | None:
    """'24h', '7d' o fecha ISO (sin zona = hora local) → ISO UTC comparable con played_at."""
    if not s:
        return None
    m = re.fullmatch(r"(\d+)\s*([hd])", s.strip().lower())
    if m:
        n = int(m.group(1))
        delta = timedelta(hours=n) if m.group(2) == "h" else timedelta(days=n)
        return _iso(datetime.now(timezone.utc) - delta)
    try:
        dt = datetime.fromisoformat(s.strip())
    except ValueError as e:
        raise LazerError(f"No entiendo since={s!r}. Usa '24h', '7d' o una fecha como 2026-11-20.") from e
    return _iso(dt if dt.tzinfo else dt.astimezone())


def classify(head: bytes) -> str:
    h = head[3:] if head.startswith(b"\xef\xbb\xbf") else head
    if h.startswith(b"osu file format"):
        return "osu"
    if (len(head) >= 39 and head[0] <= 3 and head[5] == 0x0B and head[6] == 32
            and _HEX32.fullmatch(head[7:39])
            and 20_000_000 <= int.from_bytes(head[1:5], "little", signed=True) <= 40_000_000):
        return "osr"
    return "other"


def _osu_meta(data: bytes) -> dict:
    meta, sec = {}, None
    for raw in data.decode("utf-8", "replace").splitlines():
        line = raw.strip()
        if line.startswith("[") and line.endswith("]"):
            sec = line
            if sec in ("[TimingPoints]", "[HitObjects]"):
                break
            continue
        if sec == "[Metadata]" and ":" in line:
            k, v = line.split(":", 1)
            meta[k.strip()] = v.strip()
    bid = meta.get("BeatmapID", "")
    return dict(artist=meta.get("Artist", ""), title=meta.get("Title", ""), version=meta.get("Version", ""),
                creator=meta.get("Creator", ""), beatmap_id=int(bid) if bid.lstrip("-").isdigit() else None)


class LazerIndex:
    def __init__(self, root: Path | None = None, db: Path | None = None):
        self.root = Path(root) if root else lazer_dir()
        self.db = Path(db) if db else DATA_DIR / "lazer.sqlite"
        self._con: sqlite3.Connection | None = None

    @property
    def store(self) -> Path:
        return self.root / "files"

    def exists(self) -> bool:
        return self.db.exists()

    def ensure(self) -> None:
        if not self.exists():
            raise LazerError("No hay índice de lazer. Corre `osu-mcp index` en una terminal "
                             "(la primera vez tarda unos minutos).")

    def con(self) -> sqlite3.Connection:
        if self._con is None:
            self.db.parent.mkdir(parents=True, exist_ok=True)
            self._con = sqlite3.connect(self.db, timeout=30)
            self._con.executescript(SCHEMA)
        return self._con

    def path_of(self, sha: str) -> Path:
        return self.store / sha[0] / sha[:2] / sha

    def _scan(self) -> set[str]:
        if not self.store.is_dir():
            raise LazerError(f"No encontré el almacén de lazer en {self.store}. "
                             "Define OSU_LAZER_DIR con la carpeta de datos de lazer.")
        found = set()
        for a in os.scandir(self.store):
            if not a.is_dir():
                continue
            for b in os.scandir(a.path):
                if not b.is_dir():
                    continue
                found.update(f.name for f in os.scandir(b.path) if f.is_file(follow_symlinks=False))
        return found

    def update(self, progress=None, max_new: int | None = None) -> dict:
        """Indexa lo nuevo y olvida lo borrado. Con max_new, si hay más archivos nuevos que eso no toca
        nada y lanza LazerError (para no bloquear una tool mientras falta la indexación inicial)."""
        present = self._scan()
        con = self.con()
        known = {r[0] for r in con.execute("SELECT sha FROM files")}
        gone, new = known - present, sorted(present - known)
        if max_new is not None and len(new) > max_new:
            raise LazerError(f"Hay {len(new)} archivos de lazer sin indexar. Corre `osu-mcp index` en una "
                             "terminal (o espera a que termine si ya está corriendo).")
        for sha in gone:
            for table in ("files", "maps", "replays"):
                con.execute(f"DELETE FROM {table} WHERE sha=?", (sha,))
        counts = dict(new=len(new), removed=len(gone), osu=0, osr=0)
        for i, sha in enumerate(new, 1):
            kind = self._add(con, sha)
            if kind in counts:
                counts[kind] += 1
            if i % 500 == 0:
                con.commit()
                if progress:
                    progress(i, len(new))
        con.commit()
        if progress and new:
            progress(len(new), len(new))
        return counts

    def _add(self, con: sqlite3.Connection, sha: str) -> str:
        p, size, kind = self.path_of(sha), 0, "other"
        try:
            size = p.stat().st_size
            if size <= MAX_SIZE:
                with open(p, "rb") as fh:
                    kind = classify(fh.read(64))
            if kind == "osu":
                data = p.read_bytes()
                m = _osu_meta(data)
                con.execute("INSERT OR REPLACE INTO maps VALUES (?,?,?,?,?,?,?)",
                            (hashlib.md5(data).hexdigest(), sha, m["artist"], m["title"], m["version"],
                             m["creator"], m["beatmap_id"]))
            elif kind == "osr":
                r = read_replay(p, frames=False)
                con.execute("INSERT OR REPLACE INTO replays VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                            (sha, r.player, r.beatmap_md5, _iso(r.timestamp), r.mode, r.mods, r.n300, r.n100,
                             r.n50, r.nmiss, r.max_combo, (r.lazer or {}).get("client_version", "osu!stable")))
        except (OSError, ReplayError, ValueError):
            kind = "other"
        con.execute("INSERT OR REPLACE INTO files VALUES (?,?,?)", (sha, size, kind))
        return kind

    def map_path(self, md5: str) -> Path | None:
        row = self.con().execute("SELECT sha FROM maps WHERE md5=?", (md5,)).fetchone()
        if row and self.path_of(row[0]).exists():
            return self.path_of(row[0])
        return None

    def replay_path(self, rid: str) -> Path:
        pre = rid.strip().lower().removeprefix("lazer:")
        if len(pre) < 12 or not re.fullmatch(r"[0-9a-f]+", pre):
            raise LazerError("Id local inválido: usa 'lazer:' y al menos 12 caracteres del hash "
                             "(salen en osu_local_replays).")
        rows = self.con().execute("SELECT sha FROM files WHERE kind='osr' AND sha LIKE ?", (pre + "%",)).fetchall()
        if not rows:
            raise LazerError(f"No encontré el replay {rid} en el índice de lazer.")
        if len(rows) > 1:
            raise LazerError(f"El id {rid} es ambiguo; usa más caracteres del hash.")
        return self.path_of(rows[0][0])

    def replays(self, since: str | None = None, beatmap: str | None = None, player: str | None = None,
                limit: int = 20, md5s: list[str] | None = None) -> list[dict]:
        q = ("SELECT r.sha, r.played_at, r.player, r.beatmap_md5, r.mods, r.n300, r.n100, r.n50, r.nmiss, "
             "r.max_combo, r.client, m.artist, m.title, m.version, m.beatmap_id "
             "FROM replays r LEFT JOIN maps m ON m.md5 = r.beatmap_md5 WHERE r.mode = 0")
        args: list = []
        if since:
            q += " AND r.played_at >= ?"
            args.append(since)
        if player:
            q += " AND lower(r.player) = lower(?)"
            args.append(player)
        if beatmap:
            q += (" AND lower(coalesce(m.artist,'') || ' ' || coalesce(m.title,'') || ' ' || "
                  "coalesce(m.version,'')) LIKE ?")
            args.append(f"%{beatmap.lower()}%")
        if md5s is not None:
            if not md5s:
                return []
            q += f" AND r.beatmap_md5 IN ({','.join('?' * len(md5s))})"
            args.extend(md5s)
        q += " ORDER BY r.played_at DESC LIMIT ?"
        args.append(int(limit))
        out = []
        for (sha, at, pl, md5, mods, a, b, c, miss, combo, client, artist, title, version, bid) in \
                self.con().execute(q, args):
            total = a + b + c + miss
            acc = 100 * (300 * a + 100 * b + 50 * c) / (300 * total) if total else None
            rank, lz_mods, online_id = None, None, None
            try:  # datos de lazer: precisión como la del juego, rank (F = fail) y mods con ajustes
                lz = read_replay(self.path_of(sha), frames=False).lazer or {}
                acc = lazer_accuracy(lz) or acc
                rank = lz.get("rank")
                lz_mods = mods_label(lz.get("mods")) or None
                online_id = lz.get("online_id")
            except (OSError, ReplayError):
                pass
            out.append(dict(
                id=f"lazer:{sha[:12]}", played_at=at, player=pl,
                map=f"{artist} - {title} [{version}]" if title else None, beatmap_id=bid, beatmap_md5=md5,
                mods=lz_mods or mods_str(mods), rank=rank, n300=a, n100=b, n50=c, misses=miss,
                accuracy=round(acc, 2) if acc is not None else None, max_combo=combo, client=client,
                online_id=online_id))
        return out

    def find_maps(self, text: str | None = None, beatmap_id: int | None = None, md5: str | None = None,
                  limit: int = 20) -> list[dict]:
        q, args = "SELECT md5, artist, title, version, creator, beatmap_id FROM maps WHERE 1=1", []
        if md5:
            q += " AND md5 = ?"
            args.append(md5)
        if beatmap_id is not None:
            q += " AND beatmap_id = ?"
            args.append(int(beatmap_id))
        if text:
            q += " AND lower(artist || ' ' || title || ' ' || version) LIKE ?"
            args.append(f"%{text.lower()}%")
        q += " LIMIT ?"
        args.append(int(limit))
        return [dict(md5=a, artist=b, title=c, version=d, creator=e, beatmap_id=f)
                for a, b, c, d, e, f in self.con().execute(q, args)]
