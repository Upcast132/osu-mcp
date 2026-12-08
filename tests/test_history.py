import hashlib

from factories import OSU, build_osr, put

from osu_mcp.history import map_history
from osu_mcp.lazer import LazerIndex


class Resp:
    def __init__(self, data):
        self.data = data

    def json(self):
        return self.data


class FakeClient:
    def __init__(self, md5):
        self.md5 = md5

    def user(self, name):
        return {"id": 7, "username": "Tester"}

    def lookup_checksum(self, md5):
        return {"id": 123}

    def get(self, path, **kw):
        if path == "/beatmaps/123":
            return Resp({"checksum": self.md5, "version": "Hard", "beatmapset": {"artist": "Art", "title": "Song"}})
        if path == "/beatmaps/123/scores/users/7/all":
            return Resp({"scores": [
                dict(id=555, ended_at="2026-11-19T10:00:00Z", mods=[{"acronym": "HD"}], accuracy=0.95, rank="A",
                     pp=100.0, statistics={"miss": 2}, has_replay=True),
                dict(id=556, ended_at="2026-11-18T10:00:00Z", mods=[{"acronym": "DT", "settings": {"speed_change": 1.2}}],
                     accuracy=0.9, rank="B", pp=80.0, statistics={"miss": 5}, has_replay=False)]})
        raise AssertionError(path)


def make_index(tmp_path):
    root, md5 = tmp_path / "osu", hashlib.md5(OSU).hexdigest()
    put(root, OSU)
    put(root, build_osr([(0, 1, 1, 0)], md5=md5, player="Tester",
                        lazer={"online_id": 555, "rank": "A", "mods": [{"acronym": "HD"}]}))
    put(root, build_osr([(0, 1, 1, 0)], md5=md5, player="Tester",
                        lazer={"online_id": -1, "rank": "F", "mods": [
                            {"acronym": "DC", "settings": {"speed_change": 0.85}}, {"acronym": "HD"}]}))
    idx = LazerIndex(root, tmp_path / "i.sqlite")
    idx.update()
    return idx, md5


def test_history_merges_api_and_local(tmp_path):
    idx, md5 = make_index(tmp_path)
    out = map_history("123", FakeClient(md5), idx, player="Tester")
    assert out["map"] == "Art - Song [Hard]" and out["beatmap_id"] == 123
    assert sorted((r["source"], r["mods"]) for r in out["plays"]) == [
        ("api", "DT(1.2)"), ("api+lazer", "HD"), ("lazer", "DC(0.85)HD")]
    merged = next(r for r in out["plays"] if r["source"] == "api+lazer")
    assert merged["refs"][0] == "score:555" and merged["refs"][1].startswith("lazer:")


def test_history_by_text_and_md5_without_api(tmp_path):
    idx, md5 = make_index(tmp_path)
    assert map_history("song", None, idx)["total"] == 2
    assert map_history(md5, None, idx)["total"] == 2
