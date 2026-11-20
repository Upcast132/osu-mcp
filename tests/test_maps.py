import hashlib

import pytest
from factories import OSU, put

from osu_mcp import maps
from osu_mcp.api import OsuError
from osu_mcp.lazer import LazerIndex


class FakeClient:
    def __init__(self, files, lookup=None):
        self.files, self.lookup, self.calls = files, lookup, []

    def download_osu(self, bid, force=False):
        self.calls.append((bid, force))
        return self.files[(bid, force)]

    def lookup_checksum(self, md5):
        if self.lookup is None:
            raise OsuError("API /beatmaps/lookup: 404")
        return {"id": self.lookup}


@pytest.fixture(autouse=True)
def data_dir(monkeypatch, tmp_path):
    monkeypatch.setattr(maps, "DATA_DIR", tmp_path / "data")


def test_lazer_then_cache(tmp_path):
    md5 = hashlib.md5(OSU).hexdigest()
    root = tmp_path / "osu"
    put(root, OSU)
    idx = LazerIndex(root, tmp_path / "i.sqlite")
    idx.update()
    p = maps.find_beatmap(md5, index=idx)
    assert p == maps.cache_path(md5) and p.read_bytes() == OSU
    assert maps.find_beatmap(md5) == p  # segunda vez sale de la caché, sin índice ni API


def test_api_with_stale_cached_id_forces_download(tmp_path):
    md5 = hashlib.md5(OSU).hexdigest()
    stale, fresh = tmp_path / "stale.osu", tmp_path / "fresh.osu"
    stale.write_bytes(b"osu file format v14\nviejo")
    fresh.write_bytes(OSU)
    c = FakeClient({(7, False): stale, (7, True): fresh}, lookup=7)
    assert maps.find_beatmap(md5, client=c).read_bytes() == OSU
    assert c.calls == [(7, False), (7, True)]


def test_not_found_mentions_md5(tmp_path):
    with pytest.raises(OsuError, match="f" * 32):
        maps.find_beatmap("f" * 32, client=FakeClient({}))
