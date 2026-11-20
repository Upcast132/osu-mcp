import httpx
import pytest

from osu_mcp import api
from osu_mcp.api import OsuClient, OsuError


@pytest.fixture(autouse=True)
def creds(monkeypatch, tmp_path):
    monkeypatch.setenv("OSU_CLIENT_ID", "1")
    monkeypatch.setenv("OSU_CLIENT_SECRET", "s")
    monkeypatch.setattr(api, "TOKENS", tmp_path / "tokens.json")


def make(responses):
    def handler(req):
        if req.url.path == "/oauth/token":
            return httpx.Response(200, json={"access_token": "t", "expires_in": 3600})
        return responses.pop(0)
    slept = []
    return OsuClient(http=httpx.Client(transport=httpx.MockTransport(handler)), sleep=slept.append), slept


def test_retries_after_429():
    c, slept = make([httpx.Response(429, headers={"Retry-After": "2"}), httpx.Response(429),
                     httpx.Response(200, json={"id": 1})])
    assert c.get("/users/1").json() == {"id": 1}
    assert slept == [2.0, 10]


def test_gives_up_after_about_a_minute():
    c, slept = make([httpx.Response(429) for _ in range(10)])
    with pytest.raises(OsuError, match="429"):
        c.get("/users/1")
    assert sum(slept) <= 60
