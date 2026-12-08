"""Arranca el server como lo hace cualquier cliente MCP (proceso hijo por stdio) y pide la lista de tools."""
import json
import os
import subprocess
import sys
import threading

EXPECTED = {
    "osu_get_user", "osu_get_scores", "osu_download_replay", "osu_get_beatmap_file", "osu_analyze_replay",
    "osu_analyze_score", "osu_local_replays", "osu_replay_info", "osu_map_patterns", "osu_compare_plays",
    "osu_map_history", "osu_render_map", "osu_session_report", "osu_find_practice",
}


def test_serve_por_stdio_lista_las_tools(tmp_path):
    env = {**os.environ, "OSU_MCP_CONFIG": str(tmp_path / "c"), "OSU_MCP_DATA": str(tmp_path / "d")}
    p = subprocess.Popen([sys.executable, "-m", "osu_mcp", "serve"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                         stderr=subprocess.DEVNULL, text=True, encoding="utf-8", env=env)
    watchdog = threading.Timer(60, p.kill)
    watchdog.start()
    try:
        for m in (
            {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {
                "protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "test", "version": "0"}}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        ):
            p.stdin.write(json.dumps(m) + "\n")
            p.stdin.flush()  # sin cerrar stdin: mcp 1.x termina al ver EOF antes de responder
        names = set()
        for line in p.stdout:
            msg = json.loads(line)  # cualquier cosa que no sea JSON-RPC en stdout rompería a los clientes
            if msg.get("id") == 2:
                names = {t["name"] for t in msg["result"]["tools"]}
                break
        assert names == EXPECTED
    finally:
        watchdog.cancel()
        p.kill()
        p.wait()
