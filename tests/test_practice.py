import pytest
from factories import make_osu

from osu_mcp.practice import PracticeCache, find_practice, measure, suggest_rate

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
    assert first["share_pct"] > 80 and first["longest_group"] == 12 and first["url"].endswith("/b/" + str(first["beatmap_id"]))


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
    assert suggest_rate(150, 181) == 0.8  # 0,85 daría 154 BPM, más que los 150 cómodos


def test_longest_group_is_the_whole_quarter_sequence(tmp_path):
    p = tmp_path / "m.osu"
    p.write_bytes(make_osu([(100, 100, 0), (160, 100, 125, "s"), (220, 100, 250, "s"), (280, 100, 375, "s"),
                            (340, 100, 500, "s"), (400, 100, 625, "s"), (100, 300, 4000)]))
    m = measure(p)
    assert m["counts"]["slider_chain"] == 5 and m["longest"]["slider_chain"] == 6  # grupo de 6 notas a 1/4


def test_time_budget_returns_partial_results_and_resumes(tmp_path):
    c = FakeClient(tmp_path)
    cache = PracticeCache(tmp_path / "p.sqlite")

    def fresh_clock():
        t = iter(range(0, 10_000, 100))
        return lambda: next(t)
    pending = []
    for _ in range(4):
        out = find_practice(c, "stream", (4.0, 5.5), (None, None), None, 5, set(), set(), cache,
                            sleep=lambda s: None, clock=fresh_clock(), time_budget_s=150)
        pending.append(out["pending"])
        if not out["pending"]:
            break
    assert pending[0] == 2 and pending[-1] == 0 and "vuelve a llamar" in find_practice(
        FakeClient(tmp_path), "stream", (4.0, 5.5), (None, None), None, 5, set(), set(),
        PracticeCache(tmp_path / "q.sqlite"), sleep=lambda s: None, clock=fresh_clock(), time_budget_s=150)["note"]
    assert [r["beatmap_id"] for r in out["results"]] == [1, 3] and sorted(set(c.downloads)) == [1, 2, 3]


def test_longest_for_jumps_counts_consecutive_labels(tmp_path):
    p = tmp_path / "m.osu"
    p.write_bytes(make_osu([(50, 50, 0), (300, 50, 500), (50, 300, 1000), (300, 300, 1500), (150, 150, 3500)]))
    m = measure(p)
    assert m["counts"]["jump"] == 3 and m["longest"]["jump"] == 3
