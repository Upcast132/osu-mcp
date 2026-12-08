"""Cliente mínimo de la API v2 de osu! con OAuth.

- Lecturas públicas: client credentials (solo client id y secret).
- Bajar replays y /me: token de usuario (authorization code), con `osu-mcp login`.
"""
from __future__ import annotations

import json
import os
import secrets
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import httpx

BASE = "https://osu.ppy.sh"
API = f"{BASE}/api/v2"
CONFIG_DIR = Path(os.environ.get("OSU_MCP_CONFIG", Path.home() / ".config" / "osu-mcp"))
DATA_DIR = Path(os.environ.get("OSU_MCP_DATA", Path.home() / ".local" / "share" / "osu-mcp"))
TOKENS = CONFIG_DIR / "tokens.json"
CONFIG = CONFIG_DIR / "config.json"
REDIRECT = os.environ.get("OSU_REDIRECT_URI", "http://localhost:7270/callback")
RETRY_SCHEDULE = (5, 10, 20, 25)
MAX_WAIT = 60


class OsuError(RuntimeError):
    pass


def _credentials() -> tuple[str, str]:
    cid, sec = os.environ.get("OSU_CLIENT_ID"), os.environ.get("OSU_CLIENT_SECRET")
    if (not cid or not sec) and CONFIG.exists():
        cfg = json.loads(CONFIG.read_text(encoding="utf-8"))
        cid, sec = cid or str(cfg.get("client_id", "")), sec or cfg.get("client_secret", "")
    if not cid or not sec:
        raise OsuError("Faltan credenciales. Corre `osu-mcp setup` o define OSU_CLIENT_ID y OSU_CLIENT_SECRET.")
    return str(cid), sec


def _save_private(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    path.chmod(0o600)


class OsuClient:
    def __init__(self, http: httpx.Client | None = None, sleep=time.sleep) -> None:
        self.http = http or httpx.Client(timeout=30, headers={"User-Agent": "osu-mcp/0.2"})
        self._sleep = sleep
        self._app_token: tuple[str, float] | None = None

    def _request(self, method: str, url: str, **kw) -> httpx.Response:
        """Hace la petición y reintenta si la API responde 429 (máximo ~60 s de espera)."""
        waited = 0.0
        for delay in RETRY_SCHEDULE + (None,):
            r = self.http.request(method, url, **kw)
            if r.status_code != 429:
                return r
            try:
                wait = float(r.headers["Retry-After"]) if "Retry-After" in r.headers else delay
            except ValueError:
                wait = delay
            if delay is None or wait is None or waited + wait > MAX_WAIT:
                break
            self._sleep(wait)
            waited += wait
        raise OsuError("La API de osu! sigue limitando las peticiones (429). Espera un minuto y vuelve a intentar.")

    # ---------- tokens ----------
    def _app(self) -> str:
        if self._app_token and self._app_token[1] > time.time() + 60:
            return self._app_token[0]
        cid, sec = _credentials()
        r = self._request("POST", f"{BASE}/oauth/token", data=dict(
            client_id=cid, client_secret=sec, grant_type="client_credentials", scope="public"))
        if r.status_code != 200:
            raise OsuError(f"No se pudo obtener token de app: {r.status_code} {r.text[:200]}")
        j = r.json()
        self._app_token = (j["access_token"], time.time() + j["expires_in"])
        return j["access_token"]

    def _user(self) -> str | None:
        if not TOKENS.exists():
            return None
        tok = json.loads(TOKENS.read_text(encoding="utf-8"))
        if tok.get("expires_at", 0) > time.time() + 60:
            return tok["access_token"]
        cid, sec = _credentials()
        r = self._request("POST", f"{BASE}/oauth/token", data=dict(
            client_id=cid, client_secret=sec, grant_type="refresh_token",
            refresh_token=tok["refresh_token"]))
        if r.status_code != 200:
            raise OsuError("La sesión expiró. Corre `osu-mcp login` otra vez.")
        self._store_user(r.json())
        return r.json()["access_token"]

    @staticmethod
    def _store_user(j: dict) -> None:
        _save_private(TOKENS, dict(access_token=j["access_token"], refresh_token=j["refresh_token"],
                                   expires_at=time.time() + j["expires_in"]))

    def get(self, path: str, user: bool = False, **params):
        token = self._user() if user else (self._user() or self._app())
        if user and not token:
            raise OsuError("Esto necesita tu sesión. Corre `osu-mcp login` en una terminal.")
        r = self._request("GET", f"{API}{path}", params={k: v for k, v in params.items() if v is not None},
                          headers={"Authorization": f"Bearer {token}", "x-api-version": "20240529"})
        if r.status_code >= 400:
            raise OsuError(f"API {path}: {r.status_code} {r.text[:200]}")
        return r

    # ---------- login interactivo ----------
    def login(self) -> str:
        cid, sec = _credentials()
        state = secrets.token_urlsafe(16)
        got: dict = {}
        port = urlparse(REDIRECT).port or 80

        class H(BaseHTTPRequestHandler):
            def do_GET(self):  # noqa: N802
                q = parse_qs(urlparse(self.path).query)
                got.update({k: v[0] for k, v in q.items()})
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                self.wfile.write("Listo, ya puedes cerrar esta pestaña.".encode())

            def log_message(self, *a):
                pass

        srv = HTTPServer(("127.0.0.1", port), H)
        th = threading.Thread(target=srv.handle_request, daemon=True)
        th.start()
        url = f"{BASE}/oauth/authorize?" + urlencode(dict(
            client_id=cid, redirect_uri=REDIRECT, response_type="code", scope="public identify", state=state))
        print("Abre esta URL si no se abrió sola:\n" + url)
        webbrowser.open(url)
        th.join(timeout=300)
        srv.server_close()
        if got.get("state") != state or "code" not in got:
            raise OsuError("No llegó el código de autorización (o el state no coincide).")
        r = self._request("POST", f"{BASE}/oauth/token", data=dict(
            client_id=cid, client_secret=sec, code=got["code"],
            grant_type="authorization_code", redirect_uri=REDIRECT))
        if r.status_code != 200:
            raise OsuError(f"Error al canjear el código: {r.status_code} {r.text[:200]}")
        self._store_user(r.json())
        me = self.get("/me", user=True).json()
        return me["username"]

    # ---------- endpoints ----------
    def user(self, username: str | None, mode: str = "osu") -> dict:
        if username is None:
            return self.get(f"/me/{mode}", user=True).json()
        return self.get(f"/users/@{username}/{mode}").json()

    def scores(self, user_id: int, kind: str, limit: int, include_fails: bool, mode: str) -> list:
        return self.get(f"/users/{user_id}/scores/{kind}", limit=limit, mode=mode,
                        include_fails=int(include_fails) if kind == "recent" else None).json()

    def score(self, score_id: int) -> dict:
        return self.get(f"/scores/{score_id}").json()

    def lookup_checksum(self, md5: str) -> dict:
        return self.get("/beatmaps/lookup", checksum=md5).json()

    def download_replay(self, score_id: int) -> Path:
        out = DATA_DIR / "replays" / f"{score_id}.osr"
        if out.exists():
            return out
        r = self.get(f"/scores/{score_id}/download", user=True)
        if not r.content or r.headers.get("content-type", "").startswith("application/json"):
            raise OsuError("El score no tiene replay disponible.")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(r.content)
        return out

    def download_osu(self, beatmap_id: int, force: bool = False) -> Path:
        out = DATA_DIR / "maps" / f"{beatmap_id}.osu"
        if out.exists() and out.stat().st_size > 0 and not force:
            return out
        r = self._request("GET", f"{BASE}/osu/{beatmap_id}")
        if r.status_code != 200 or not r.content:
            raise OsuError(f"No se pudo bajar el mapa {beatmap_id}: {r.status_code}")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(r.content)
        return out
