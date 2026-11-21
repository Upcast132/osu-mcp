import hashlib

import pytest
from factories import OSU, build_osr, put

from osu_mcp.lazer import LazerIndex
from osu_mcp.session import session_report

TODAY, BEFORE = 638_000_000_000_000_000, 637_990_000_000_000_000  # ticks .NET: 2022-09-28 y 2022-09-17
SINCE = "2022-09-20T00:00:00+00:00"


def _lz(rank="A", mods=None):
    return {"rank": rank, "mods": mods or [{"acronym": "HD"}], "statistics": {"great": 9, "ok": 1},
            "maximum_statistics": {"great": 10}}


@pytest.fixture
def idx(tmp_path):
    root = tmp_path / "osu"
    md5 = hashlib.md5(OSU).hexdigest()
    put(root, OSU)
    other = OSU.replace(b"Title:Song", b"Title:Otro").replace(b"BeatmapID:123", b"BeatmapID:999")
    put(root, other)
    omd5 = hashlib.md5(other).hexdigest()

    def rep(md5_, ticks, misses, rank="A", n=0, mods=None):
        put(root, build_osr([(n, 1, 1, 0)], md5=md5_, player="Upcast", ticks=ticks, counts=(9, 1, 0, 0, 0, misses),
                            lazer=_lz(rank, mods)))
    rep(md5, BEFORE, 20, n=1)             # mejor anterior en el mapa repetido
    rep(md5, BEFORE + 10**9, 0, n=5, mods=[{"acronym": "RX"}, {"acronym": "HD"}])  # Relax: no comparable
    rep(md5, TODAY + 3 * 10**9, 0, n=6, mods=[{"acronym": "AP"}])                  # Autopilot hoy: no comparable
    rep(md5, TODAY, 12, n=2)              # hoy: mejor
    rep(md5, TODAY + 10**9, 30, "F", n=3)  # hoy: fail
    rep(omd5, TODAY + 2 * 10**9, 5, n=4)   # mapa nuevo hoy
    i = LazerIndex(root, tmp_path / "i.sqlite")
    i.update()
    return i


def fake(row):
    return {"ur_real": 150.0 if row["misses"] < 15 else 190.0, "mean_error_ms": 2.0 if row["misses"] < 15 else 6.0,
            "by_pattern": {"jump": {"notes": 100, "misses": row["misses"]}, "stream": {"notes": 10, "misses": 0}}}


def test_report(idx):
    out = session_report(idx, fake, since=SINCE, player="Upcast")
    t = out["totals"]
    assert (t["plays"], t["passes"], t["fails"], t["maps"], t["new_maps"], t["repeated_maps"]) == (3, 2, 1, 2, 1, 1)
    assert t["assisted"] == 1  # el Autopilot de hoy se cuenta aparte
    assert out["analyzed"] == 3 and out["errors"] == [] and out["skipped"] == 0  # hoy x2 + anterior x1 (+ nuevo)


def test_repeated_map_delta(idx):
    out = session_report(idx, fake, since=SINCE, player="Upcast")
    (m,) = out["maps"]
    assert m["map"].startswith("Art - Song") and m["plays_today"] == 2
    assert m["previous_best"]["misses"] == 20 and m["best_today"]["misses"] == 12  # el RX anterior no cuenta
    assert m["delta"]["misses"] == -8 and m["delta"]["ur_real"] == -40.0 and m["verdict"] == "mejor"
    assert out["weak_patterns"][0]["pattern"] == "jump"


def test_max_plays_and_errors(idx):
    def boom(row):
        raise ValueError("sin mapa")
    out = session_report(idx, boom, since=SINCE, player="Upcast", max_plays=1)
    assert out["errors"] and out["skipped"] >= 1 and out["analyzed"] == 0
