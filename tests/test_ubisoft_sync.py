"""Ubisoft Connect account-sync connector (the club GraphQL flow Lutris uses).

All HTTP is injected so the localStorage→credentials parse and the owned-games
GraphQL parse are exercised with fixtures, no network. The connector is the
fragile reverse-engineered kind (like Epic), so these also pin its fail-soft
behaviour: a bad/HTML response becomes a clear ConnectorError, never a crash.
"""
import json

import pytest

from app.sync import connections_repo
from app.sync.base import ConnectorError
from app.sync.ubisoft_sync import UbisoftSyncConnector


class FakeResp:
    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def _post_returning(*responses):
    """A fake `post` that yields the queued responses in order and records the
    headers it was called with (so tests can assert the auth scheme)."""
    calls = []
    queue = list(responses)

    def post(url, headers=None, json=None, data=None, **kw):
        calls.append({"url": url, "headers": headers or {}, "json": json,
                      "data": data})
        return queue.pop(0)

    post.calls = calls
    return post


# A localStorage blob shaped like what the login window lifts off connect.ubisoft.com:
# Ubisoft spreads the session across several stored JSON objects.
LOGIN_BLOB = json.dumps([
    {"ticket": "TICKET1", "sessionId": "SESS1", "userId": "U-123",
     "nameOnPlatform": "player1", "expiration": "2030-01-01"},
    {"rememberMeTicket": "REMEMBER1"},
    {"unrelated": "ignored"},
])

OWNED_PAYLOAD = {"data": {"viewer": {"id": "U-123", "ownedGames": {
    "totalCount": 3, "nodes": [
        {"id": "g1", "spaceId": "space-ac", "name": "Assassin's Creed Valhalla",
         "coverUrl": "https://img/ac.jpg",
         "viewer": {"meta": {"ownedPlatformGroups": [{"type": "PC"}]}}},
        {"id": "g2", "spaceId": "space-fc", "name": "Far Cry 6", "coverUrl": None,
         "viewer": {"meta": {"ownedPlatformGroups": [{"type": "PC"},
                                                     {"type": "PS5"}]}}},
        {"id": "g3", "spaceId": "space-console", "name": "Console Only Game",
         "viewer": {"meta": {"ownedPlatformGroups": [{"type": "PS5"}]}}},
    ]}}}}


def _connect(tmp_path):
    connections_repo.save(tmp_path, "ubisoft", {
        "ticket": "TICKET1", "session_id": "SESS1",
        "remember_me": "REMEMBER1", "user_id": "U-123"})


# --- login / credential parse -------------------------------------------------

def test_complete_login_extracts_credentials_from_localstorage(tmp_path):
    c = UbisoftSyncConnector(tmp_path)
    c.complete_login(LOGIN_BLOB)
    data = connections_repo.get(tmp_path, "ubisoft")
    assert data["ticket"] == "TICKET1"
    assert data["session_id"] == "SESS1"
    assert data["remember_me"] == "REMEMBER1"
    assert data["user_id"] == "U-123"
    assert c.status() == "connected"


def test_complete_login_accepts_already_parsed_list(tmp_path):
    c = UbisoftSyncConnector(tmp_path)
    c.complete_login(json.loads(LOGIN_BLOB))  # pywebview may hand back a list
    assert connections_repo.get(tmp_path, "ubisoft")["ticket"] == "TICKET1"


def test_complete_login_without_ticket_raises(tmp_path):
    c = UbisoftSyncConnector(tmp_path)
    with pytest.raises(ConnectorError):
        c.complete_login(json.dumps([{"rememberMeTicket": "x"}]))


def test_complete_login_on_garbage_raises(tmp_path):
    c = UbisoftSyncConnector(tmp_path)
    with pytest.raises(ConnectorError):
        c.complete_login("not json at all {")


def test_status_disconnected_when_empty(tmp_path):
    assert UbisoftSyncConnector(tmp_path).status() == "disconnected"


def test_login_url_targets_connect_ubisoft(tmp_path):
    url = UbisoftSyncConnector(tmp_path).login_url()
    assert url.startswith("https://connect.ubisoft.com/login")
    assert "appId=82b650c0-6cb3-40c0-9f41-25a53b62b206" in url
    assert "nextUrl=" in url


# --- owned games --------------------------------------------------------------

def test_fetch_owned_parses_pc_games_and_filters_console(tmp_path):
    _connect(tmp_path)
    post = _post_returning(FakeResp(OWNED_PAYLOAD))
    c = UbisoftSyncConnector(tmp_path, post=post)
    owned = c.fetch_owned()
    titles = {g.title for g in owned}
    assert titles == {"Assassin's Creed Valhalla", "Far Cry 6"}  # console-only dropped
    ac = next(g for g in owned if g.title.startswith("Assassin"))
    assert ac.provider_game_id == "space-ac"
    assert ac.icon_url == "https://img/ac.jpg"
    # auth scheme sent as Ubisoft expects
    h = post.calls[0]["headers"]
    assert h["Authorization"] == "Ubi_v1 t=TICKET1"
    assert h["Ubi-AppId"] == "82b650c0-6cb3-40c0-9f41-25a53b62b206"
    assert h["Ubi-SessionId"] == "SESS1"


def test_fetch_owned_keeps_games_with_no_platform_info(tmp_path):
    _connect(tmp_path)
    payload = {"data": {"viewer": {"ownedGames": {"nodes": [
        {"spaceId": "s1", "name": "No Platform Field"}]}}}}
    c = UbisoftSyncConnector(tmp_path, post=_post_returning(FakeResp(payload)))
    assert [g.title for g in c.fetch_owned()] == ["No Platform Field"]


def test_fetch_owned_not_connected_raises(tmp_path):
    with pytest.raises(ConnectorError):
        UbisoftSyncConnector(tmp_path).fetch_owned()


def test_fetch_owned_refreshes_on_401_then_retries(tmp_path):
    _connect(tmp_path)
    # first graphql 401 -> refresh (rm_v1) returns a fresh ticket -> retry 200
    post = _post_returning(
        FakeResp({}, status=401),                                   # graphql 401
        FakeResp({"ticket": "TICKET2", "sessionId": "SESS2"}),      # refresh
        FakeResp(OWNED_PAYLOAD),                                    # graphql retry
    )
    c = UbisoftSyncConnector(tmp_path, post=post)
    owned = c.fetch_owned()
    assert len(owned) == 2
    assert connections_repo.get(tmp_path, "ubisoft")["ticket"] == "TICKET2"
    # the refresh call used the remember-me scheme
    assert post.calls[1]["headers"]["Authorization"] == "rm_v1 t=REMEMBER1"
    # the retry used the refreshed ticket
    assert post.calls[2]["headers"]["Authorization"] == "Ubi_v1 t=TICKET2"


def test_fetch_owned_refreshes_on_invalid_ticket_body(tmp_path):
    # Observed live 2026-07-02: a stale ticket no longer 401s — Ubisoft's
    # GraphQL answers HTTP 200 with an INVALID_TICKET error body. The connector
    # must treat that like the 401 (refresh from remember-me, then retry).
    _connect(tmp_path)
    invalid_ticket = {"errors": [{
        "message": "Did not manage to retrieve key group. Please provide a "
                   "valid ticket.",
        "locations": [{"line": 1, "column": 18}], "path": ["viewer"],
        "extensions": {"code": "INVALID_TICKET"}}], "data": None}
    post = _post_returning(
        FakeResp(invalid_ticket, status=200),                       # graphql
        FakeResp({"ticket": "TICKET2", "sessionId": "SESS2"}),      # refresh
        FakeResp(OWNED_PAYLOAD),                                    # retry
    )
    c = UbisoftSyncConnector(tmp_path, post=post)
    owned = c.fetch_owned()
    assert len(owned) == 2
    assert connections_repo.get(tmp_path, "ubisoft")["ticket"] == "TICKET2"
    assert post.calls[1]["headers"]["Authorization"] == "rm_v1 t=REMEMBER1"
    assert post.calls[2]["headers"]["Authorization"] == "Ubi_v1 t=TICKET2"


def test_fetch_owned_html_response_is_clear_error_not_crash(tmp_path):
    _connect(tmp_path)
    resp = FakeResp(ValueError("no json"), status=200)  # HTML login page
    c = UbisoftSyncConnector(tmp_path, post=_post_returning(resp))
    with pytest.raises(ConnectorError):
        c.fetch_owned()


def test_refresh_without_remember_me_raises(tmp_path):
    connections_repo.save(tmp_path, "ubisoft", {"ticket": "T"})  # no remember_me
    with pytest.raises(ConnectorError):
        UbisoftSyncConnector(tmp_path).refresh()
