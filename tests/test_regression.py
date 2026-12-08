"""Regresión con replays reales de su autor. No van al repo: define OSU_MCP_REGRESSION=1 para correrlos
en tu propia máquina (los que falten en tu almacén de lazer se saltan)."""
import os
from pathlib import Path

import pytest

from osu_mcp.analysis import analyze

pytestmark = pytest.mark.skipif(not os.environ.get("OSU_MCP_REGRESSION"),
                                reason="regresión opt-in: define OSU_MCP_REGRESSION=1")

H = Path.home()
FOOL_REPLAY = H / ".local/share/osu-mcp/replays/7918862613.osr"
FOOL_MAP = H / ".local/share/osu-mcp/maps/3010441.osu"
STORE = H / ".local/share/osu/files"
OLD_MAP = STORE / "0/08/0811ce933fbdcba63334e81be34569058d7e560b66b1e64750ef3ee3f84b9cc6"
NEW_MAP = STORE / "f/f5/f5a5ab4573c42cf08c5057618ae24c052ef6311c44a364274b5665aa799fdbe6"
STORE_REPLAY = STORE / "f/f9/f90a1994e769edf46ba9ec1cf14352ac547215aa2517b7084f2eedcdcd778755"
EXPORTS = H / ".local/share/osu/exports"


def need(*paths):
    for p in paths:
        if not p.exists():
            pytest.skip(f"falta archivo local: {p}")


def check(r, counts, ur):
    real = r["validation"]["real"]
    assert (real["great"], real["ok"], real["meh"], real["miss"]) == counts
    assert r["validation"]["simulated"] == real
    assert r["ur"] == ur


def test_fool_moon_api_replay():
    need(FOOL_REPLAY, FOOL_MAP)
    check(analyze(FOOL_REPLAY, FOOL_MAP), (848, 95, 8, 10), 214.3)


@pytest.mark.parametrize("stamp,counts,ur", [
    ("2026-11-10_18-05", (790, 138, 10, 53), 195.3),
    ("2026-11-20_15-02", (787, 144, 11, 49), 196.5),
])
def test_angels_crying_exports(stamp, counts, ur):
    files = sorted(EXPORTS.glob(f"*Angels Crying*({stamp}).osr"))
    if not files:
        pytest.skip("falta el export")
    need(OLD_MAP)
    check(analyze(files[0], OLD_MAP), counts, ur)


def test_angels_crying_store_replay():
    need(STORE_REPLAY, NEW_MAP)
    check(analyze(STORE_REPLAY, NEW_MAP), (800, 120, 17, 54), 197.0)


def test_summary_is_default_only_when_asked():
    need(FOOL_REPLAY, FOOL_MAP)
    s = analyze(FOOL_REPLAY, FOOL_MAP, detail="summary")
    assert "streams_summary" in s and "streams" not in s and s["ur"] == 214.3


FAILS = [
    ("1/1b/1bcd1d0a6b533473230ebf6a088f13799652f5cd3405d41583f5c8c06e8f69fb", "12ea43d65787c2949bd2e3bcb5351db6",
     (189, 36, 1, 24)),  # Crystalia, fail a los 44 s
    ("0/02/023ae18ea865", "cc69c4423aa7ab0f0cc5c1cc8b5c99f7", (665, 48, 3, 72)),  # Rubik's Cube, fail a los 207 s
]


@pytest.mark.parametrize("replay,map_md5,counts", FAILS)
def test_failed_play_only_judges_until_the_fail(replay, map_md5, counts):
    folder, prefix = (STORE / replay).parent, (STORE / replay).name
    found = sorted(folder.glob(prefix + "*")) if folder.exists() else []
    mp = H / f".local/share/osu-mcp/maps/{map_md5}.osu"
    if not found:
        pytest.skip("falta el replay local")
    need(mp)
    r = analyze(found[0], mp)
    real = r["validation"]["real"]
    assert (real["great"], real["ok"], real["meh"], real["miss"]) == counts
    assert r["validation"]["simulated"] == real
    assert any("termina" in w for w in r["warnings"])
