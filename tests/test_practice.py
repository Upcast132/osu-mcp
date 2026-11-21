import pytest
from factories import make_osu

from osu_mcp.practice import PracticeCache, find_practice, suggest_rate

STREAM = [(100 + 10 * i, 100, 125 * i) for i in range(12)]              # 12 notas a 1/4 (120 BPM)
SLOW = [(100 + 40 * i, 100 + 30 * i, 1000 * i) for i in range(12)]       # sin patrón


class FakeClient:
    def __init__(self, tmp_path):
        self.tmp, self.downloads, self.searches = tmp_path, [], []
        self.maps = {1: make_osu(STREAM), 2: make_osu(SLOW), 3: make_osu(STREAM)}

    def get(self, path, **params):
        self.searches.append(params.get("q"))

        class R:
            def json(_):
                bm = lambda i, stars, bpm, mode="osu", ck=None: dict(  # noqa: E731
                    id=i, mode=mode, difficulty_rating=stars, bpm=bpm, version=f"D{i}", checksum=ck or f"ck{i}",
                    total_length=60, playcount=100 - i)
                return {"beatmapsets": [dict(artist="A", title=f"T{i}", beatmaps=[bm(i, 4.5, 120)]) for i in (1, 2, 3)]
                        + [dict(artist="A", title="Mania", beatmaps=[bm(4, 4.5, 120, mode="mania")]),
                           dict(artist="A", title="Duro", beatmaps=[bm(5, 7.0, 120)])], "cursor_string": None}
        return R()

    def download_osu(self, bid, force=False):
        self.downloads.append(bid)
        p = self.tmp / f"{bid}.osu"
        p.write_bytes(self.maps[bid])
        return p


def run(client, tmp_path, **kw):
    cache = PracticeCache(tmp_path / "p.sqlite")
    args = dict(pattern="stream", stars=(4.0, 5.5), bpm=(None, None), comfort_bpm=None, limit=5,
                exclude_checksums=set(), exclude_ids=set(), cache=cache, sleep=lambda s: None)
    args.update(kw)
    return find_practice(client, **args)


def test_ranks_by_share_and_filters(tmp_path):
    c = FakeClient(tmp_path)
    out = run(c, tmp_path)
    ids = [r["beatmap_id"] for r in out["results"]]
    assert ids == [1, 3]  # empate de porcentaje: por id; el mapa 2 no tiene el patrón, mania y 7.0★ se filtran
    first = out["results"][0]
    assert first["share_pct"] > 80 and first["longest_run"] >= 10 and first["url"].endswith("/b/" + str(first["beatmap_id"]))


def test_cache_avoids_redownloading(tmp_path):
    c = FakeClient(tmp_path)
    run(c, tmp_path)
    n = len(c.downloads)
    run(c, tmp_path)
    assert len(c.downloads) == n


def test_excludes_played(tmp_path):
    c = FakeClient(tmp_path)
    out = run(c, tmp_path, exclude_ids={1}, exclude_checksums={"ck3"})
    assert out["results"] == []  # 1 y 3 excluidos; el 2 no tiene el patrón


def test_unknown_pattern(tmp_path):
    with pytest.raises(ValueError):
        run(FakeClient(tmp_path), tmp_path, pattern="nada")


def test_suggest_rate():
    assert suggest_rate(None, 180) is None and suggest_rate(150, 140) is None
    assert suggest_rate(144, 180) == 0.8 and suggest_rate(100, 200) == 0.5 and suggest_rate(163, 180) == 0.9
