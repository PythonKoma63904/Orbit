import pytest

from app.sync import connections_repo as cr
from app.sync.base import ConnectorError
from app.sync.xbox_sync import XboxSyncConnector


class FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


TOKEN = {"access_token": "MS", "refresh_token": "RT", "expires_in": 3600}
XBL = {"Token": "XBLTOKEN", "DisplayClaims": {"xui": [{"uhs": "UHS"}]}}
XSTS = {"Token": "XSTSTOKEN",
        "DisplayClaims": {"xui": [{"uhs": "UHS", "xid": "2533274"}]}}
TITLES = {"titles": [
    {"titleId": "123", "name": "Halo Infinite", "type": "Game",
     "titleHistory": {"lastTimePlayed": "2025-01-01T00:00:00Z"},
     "detail": {"productId": "9PP5G1F0C2B6"}},
    {"titleId": "999", "name": "Groove Music", "type": "App"}]}


def make_post():
    def _post(url, data=None, json=None, **kw):
        if "oauth20_token" in url:
            return FakeResp(TOKEN)
        if "user.auth.xboxlive.com" in url:
            return FakeResp(XBL)
        if "xsts.auth.xboxlive.com" in url:
            return FakeResp(XSTS)
        raise AssertionError(f"unexpected post {url}")
    return _post


def make_get():
    def _get(url, headers=None, **kw):
        assert "titlehub" in url and "xuid(2533274)" in url
        assert headers["Authorization"] == "XBL3.0 x=UHS;XSTSTOKEN"
        return FakeResp(TITLES)
    return _get


def test_login_url_targets_live(tmp_path):
    url = XboxSyncConnector(tmp_path).login_url()
    assert url.startswith("https://login.live.com/oauth20_authorize.srf?")
    assert "client_id=0000000048093EE3" in url


def test_complete_login_stores_token(tmp_path):
    c = XboxSyncConnector(tmp_path, post=make_post(), now=lambda: 100)
    c.complete_login("https://login.live.com/oauth20_desktop.srf?code=XYZ")
    assert cr.get(tmp_path, "xbox")["refresh_token"] == "RT"
    assert c.status() == "connected"


def test_complete_login_without_code_raises(tmp_path):
    with pytest.raises(ConnectorError):
        XboxSyncConnector(tmp_path).complete_login("https://x/desktop.srf")


def test_fetch_owned_runs_chain_and_filters_apps(tmp_path):
    cr.save(tmp_path, "xbox", {"refresh_token": "RT", "access_token": "MS",
                               "expires_at": 9999})
    c = XboxSyncConnector(tmp_path, get=make_get(), post=make_post(),
                          now=lambda: 100)
    owned = c.fetch_owned()
    assert [g.provider_game_id for g in owned] == ["123"]  # App filtered out
    g = owned[0]
    assert g.title == "Halo Infinite"
    assert g.last_played_at == "2025-01-01T00:00:00Z"
    assert g.store_url == "ms-windows-store://pdp/?productid=9PP5G1F0C2B6"


def test_fetch_owned_disconnected_raises(tmp_path):
    with pytest.raises(ConnectorError):
        XboxSyncConnector(tmp_path).fetch_owned()
