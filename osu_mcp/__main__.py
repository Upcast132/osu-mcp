"""CLI: osu-mcp [serve|setup|login|index|skin [NOMBRE|RUTA]|analyze REPLAY|lazer:ID [MAPA] [--full]]"""
import getpass
import json
import sys
from pathlib import Path

from .api import CONFIG, OsuClient, OsuError, REDIRECT, _save_private


def main() -> None:
    for s in (sys.stdout, sys.stderr):  # consolas de Windows (cp1252) no imprimen todo Unicode
        if hasattr(s, "reconfigure"):
            s.reconfigure(errors="replace")
    cmd =sys.argv[1] if len(sys.argv) > 1 else "serve"
    try:
        if cmd == "serve":
            from .server import run
            run()
        elif cmd == "setup":
            print(f"Crea un cliente OAuth en https://osu.ppy.sh/home/account/edit#oauth\n"
                  f"Callback URL: {REDIRECT}\n")
            cid = input("Client ID: ").strip()
            sec = getpass.getpass("Client Secret: ").strip()
            _save_private(CONFIG, {"client_id": cid, "client_secret": sec})
            print(f"Guardado en {CONFIG}. Ahora corre: osu-mcp login")
        elif cmd == "login":
            print("Sesión iniciada como", OsuClient().login())
        elif cmd == "index":
            from .lazer import LazerIndex
            idx = LazerIndex()
            print(f"Indexando {idx.store} (solo se leen los archivos nuevos)…")
            res = idx.update(progress=lambda i, n: print(f"\r  {i}/{n} archivos nuevos", end="", flush=True))
            print(f"\nListo: {res['new']} nuevos ({res['osu']} mapas, {res['osr']} replays), "
                  f"{res['removed']} eliminados. Índice: {idx.db}")
        elif cmd == "skin":
            from .skin import default_skin_spec, load_skin, save_default_skin
            if len(sys.argv) < 3:
                spec = default_skin_spec()
                print("No hay skin por defecto. Elige una: osu-mcp skin <nombre o ruta de .osk/carpeta>"
                      if not spec else f"Skin por defecto: {spec} → {load_skin(spec).name}")
            else:
                sk = load_skin(sys.argv[2])  # valida antes de guardar
                save_default_skin(sys.argv[2])
                print(f"Skin por defecto: {sk.name}")
        elif cmd == "analyze" and len(sys.argv) >= 3:
            from .analysis import analyze
            from .server import _map_for, _replay_path
            args = [a for a in sys.argv[2:] if a != "--full"]
            rp = _replay_path(args[0])
            bp = Path(args[1]).expanduser() if len(args) > 1 else _map_for(rp)
            detail = "full" if "--full" in sys.argv else "summary"
            print(json.dumps(analyze(rp, bp, detail=detail), indent=2, ensure_ascii=False))
        elif cmd in ("-h", "--help", "help"):
            print(__doc__)
        else:
            print(__doc__)
            sys.exit(1)
    except (OsuError, ValueError) as e:
        print("Error:", e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
