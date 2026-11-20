"""CLI: osu-mcp [serve|setup|login|analyze REPLAY [MAPA]]"""
import getpass
import json
import sys

from .api import CONFIG, OsuClient, OsuError, REDIRECT, _save_private


def main() -> None:
    cmd = sys.argv[1] if len(sys.argv) > 1 else "serve"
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
        elif cmd == "analyze" and len(sys.argv) >= 3:
            from pathlib import Path
            from .analysis import analyze
            from .server import _beatmap_for
            rp = Path(sys.argv[2]).expanduser()
            bp = Path(sys.argv[3]).expanduser() if len(sys.argv) > 3 else _beatmap_for(rp)
            print(json.dumps(analyze(rp, bp), indent=2, ensure_ascii=False))
        else:
            print(__doc__)
            sys.exit(1)
    except OsuError as e:
        print("Error:", e, file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
