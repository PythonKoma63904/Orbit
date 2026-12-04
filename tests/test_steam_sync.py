import pytest

from app.sync.base import OwnedGame, SyncConnector, ConnectorError


def test_owned_game_defaults():
    g = OwnedGame("620", "Portal 2")
    assert g.provider_game_id == "620"
    assert g.title == "Portal 2"
    assert g.playtime_secs is None
    assert g.last_played_at is None
    assert g.store_url is None


def test_base_connector_not_implemented():
    with pytest.raises(NotImplementedError):
        SyncConnector().fetch_owned()
    assert issubclass(ConnectorError, Exception)


from app.sync import connections_repo as cr
from app.sync.steam_sync import SteamSyncConnector


class FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


def make_get(routes):
    """routes: dict mapping a substring of the URL -> payload."""
    def _get(url, params=None, **kw):
        for needle, payload in routes.items():
            if needle in url:
                _get.calls.append((url, params))
                return FakeResp(payload)
        raise AssertionError(f"unexpected URL {url}")
    _get.calls = []
    return _get


OWNED_PAYLOAD = {"response": {"game_count": 2, "games": [
    {"appid": 620, "name": "Portal 2", "playtime_forever": 120,
     "rtime_last_played": 1700000000},
    {"appid": 400, "name": "Portal", "playtime_forever": 0,
     "rtime_last_played": 0}]}}


def test_connect_with_raw_steamid_stores_credentials(tmp_path):
    c = SteamSyncConnector(tmp_path, get=make_get({}))
    c.connect({"api_key": "KEY", "profile": "76561190000000000"})
    assert c.status() == "connected"
    saved = cr.get(tmp_path, "steam")
    assert saved["api_key"] == "KEY"
    assert saved["steam_id"] == "76561190000000000"


def test_connect_resolves_vanity_name(tmp_path):
    get = make_get({"ResolveVanityURL":
                    {"response": {"success": 1, "steamid": "76561190000000001"}}})
    c = SteamSyncConnector(tmp_path, get=get)
    c.connect({"api_key": "KEY", "profile": "gabe"})
    assert cr.get(tmp_path, "steam")["steam_id"] == "76561190000000001"


def test_connect_unknown_vanity_raises(tmp_path):
    get = make_get({"ResolveVanityURL": {"response": {"success": 42}}})
    c = SteamSyncConnector(tmp_path, get=get)
    with pytest.raises(ConnectorError):
        c.connect({"api_key": "KEY", "profile": "nope"})


def test_connect_requires_key_and_profile(tmp_path):
    c = SteamSyncConnector(tmp_path, get=make_get({}))
    with pytest.raises(ConnectorError):
        c.connect({"api_key": "", "profile": "x"})


def test_fetch_owned_maps_fields(tmp_path):
    cr.save(tmp_path, "steam",
            {"connected": True, "api_key": "KEY", "steam_id": "76561190000000000"})
    c = SteamSyncConnector(tmp_path, get=make_get({"GetOwnedGames": OWNED_PAYLOAD}))
    owned = c.fetch_owned()
    assert [g.provider_game_id for g in owned] == ["620", "400"]
    portal2 = owned[0]
    assert portal2.title == "Portal 2"
    assert portal2.playtime_secs == 7200            # 120 min -> secs
    assert portal2.last_played_at.startswith("2023-11-14")
    assert portal2.store_url == "steam://install/620"
    assert owned[1].last_played_at is None           # rtime 0 -> None


def test_fetch_owned_when_disconnected_raises(tmp_path):
    c = SteamSyncConnector(tmp_path, get=make_get({}))
    with pytest.raises(ConnectorError):
        c.fetch_owned()
