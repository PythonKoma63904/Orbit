"""Two honest sentences where the sync told white lies.

PS-15 (repro `j_transient_text_at_connect`): a store that hiccups WHILE the user
is connecting got the sync-time apology — "orbit will try again. Your sign-in
is fine and still saved" — when nothing was saved and nothing would retry.

PS-16 (repro `k_steam_private_profile`): a Steam profile whose Game details are
private answers `{"response": {}}`. That synced as "healthy, 0 games" and, once
games existed in the library, flipped to "returned an empty library - sign in
again" — advice a key connector (an API key, no login) cannot follow.
"""
import pytest

from app import db, scan_service
from app.db import games_repo
from app.server import create_app
from app.sync import connections_repo as cr
from app.sync.base import (ConnectorError, OwnedGame, TransientError,
                           connect_unavailable, empty_library, hidden_library,
                           unavailable)
from app.sync.gog_sync import GOGSyncConnector
from app.sync.steam_sync import SteamSyncConnector


class Reply:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


# --- PS-15 -----------------------------------------------------------------------------

def test_the_connect_wording_names_the_store_and_says_nothing_was_saved():
    said = connect_unavailable("GOG")
    assert "GOG" in said and "nothing was saved" in said
    assert "reconnect" not in said.lower()
    assert "still saved" not in said and "will try again" not in said


def test_the_sync_wording_is_unchanged_because_there_it_is_true():
    assert "still saved" in unavailable("GOG")


@pytest.fixture
def gog_app(tmp_path):
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [
        GOGSyncConnector(tmp_path, post=lambda *a, **k: Reply(ValueError("<html>"), 502))]
    app.config["LOGIN_WINDOW_OPENER"] = (
        lambda url, capture: "https://embed.gog.com/on_login_success?code=abc")
    return app


@pytest.mark.parametrize("route,body", [
    ("login-window", None),
    ("login-complete", {"redirect_url": "https://embed.gog.com/on_login_success?code=abc"}),
])
def test_a_store_hiccup_while_connecting_gets_the_connect_wording(gog_app, tmp_path,
                                                                 route, body):
    res = gog_app.test_client().post(f"/api/connections/gog/{route}", json=body)

    error = res.get_json()["error"]
    assert res.status_code == 503
    assert "nothing was saved" in error
    assert "still saved" not in error and "reconnect" not in error.lower()
    assert cr.get(tmp_path, "gog") == {}              # and it really wasn't saved


def test_a_key_connector_that_cannot_reach_the_store_at_connect_says_so(tmp_path):
    def down(*a, **k):
        import requests
        raise requests.exceptions.ConnectionError("no route to host")
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [SteamSyncConnector(tmp_path, get=down)]
    res = app.test_client().post("/api/connections/steam/connect",
                                 json={"api_key": "KEY", "profile": "gabe"})
    assert res.status_code == 503
    assert "nothing was saved" in res.get_json()["error"]
    assert cr.get(tmp_path, "steam") == {}


def test_a_real_rejection_while_connecting_still_says_what_it_said(tmp_path):
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [GOGSyncConnector(
        tmp_path, post=lambda *a, **k: Reply({"error": "invalid_grant"}, 400))]
    res = app.test_client().post(
        "/api/connections/gog/login-complete",
        json={"redirect_url": "https://embed.gog.com/on_login_success?code=abc"})
    assert res.status_code == 400
    assert "sign in again" in res.get_json()["error"].lower()


# --- PS-16 -----------------------------------------------------------------------------

def steam(tmp_path, answer):
    cr.save(tmp_path, "steam", {"connected": True, "api_key": "KEY",
                                "steam_id": "76561198000000000"})
    return SteamSyncConnector(tmp_path, get=lambda *a, **k: Reply(answer))


def test_a_profile_that_shows_no_games_is_its_own_state(tmp_path):
    with pytest.raises(TransientError) as caught:
        steam(tmp_path, {"response": {}}).fetch_owned()
    said = str(caught.value)
    assert "Game details" in said and "Steam" in said
    assert "reconnect" not in said.lower() and "sign in" not in said.lower()


def test_a_public_library_of_nothing_is_still_just_empty(tmp_path):
    assert steam(tmp_path, {"response": {"game_count": 0}}).fetch_owned() == []


def test_a_normal_library_still_reads(tmp_path):
    owned = steam(tmp_path, {"response": {"game_count": 1, "games": [
        {"appid": 620, "name": "Portal 2", "playtime_forever": 60}]}}).fetch_owned()
    assert [(g.provider_game_id, g.playtime_secs) for g in owned] == [("620", 3600)]


def test_a_private_profile_is_never_stamped_healthy_nor_flagged(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    connector = steam(tmp_path, {"response": {}})

    first, _ = scan_service.sync_owned(conn, [connector], tmp_path)
    saved = cr.get(tmp_path, "steam")
    assert "Game details" in first["steam"]["error"]
    assert not saved.get("last_synced")               # not "synced just now"
    assert not saved.get("needs_reconnect")

    # ...and it stays that way after games exist in the library (the old flip)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("620", "Portal 2")])
    later, _ = scan_service.sync_owned(conn, [connector], tmp_path)
    assert "Game details" in later["steam"]["error"]
    assert not cr.get(tmp_path, "steam").get("needs_reconnect")
    assert games_repo.list_games(conn)[0]["owned"] == 1


def test_the_manual_sync_route_says_it_too(tmp_path):
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [steam(tmp_path, {"response": {}})]
    res = app.test_client().post("/api/connections/steam/sync")
    assert res.status_code == 409
    assert "Game details" in res.get_json()["error"]
    assert not cr.get(tmp_path, "steam").get("needs_reconnect")


def test_an_empty_library_from_a_key_connector_gives_no_signin_advice():
    for kind, wants_signin in (("key", False), ("oauth", True)):
        said = empty_library("Steam", kind).lower()
        assert ("sign in" in said) is wants_signin
    assert "api key" in empty_library("Steam", "key").lower()
    assert "reconnect" not in hidden_library("Steam").lower()


def test_an_empty_library_from_a_key_connector_is_flagged_without_signin_words(tmp_path):
    class KeyConn:
        id, display_name, auth_kind = "steam", "Steam", "key"

        def status(self):
            return "connected"

        def fetch_owned(self):
            return []
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("620", "Portal 2")])
    cr.save(tmp_path, "steam", {"connected": True})
    res, _ = scan_service.sync_owned(conn, [KeyConn()], tmp_path)
    assert "sign in" not in res["steam"]["error"].lower()
    assert cr.get(tmp_path, "steam")["needs_reconnect"] is True


def test_a_rejected_key_is_still_an_auth_failure(tmp_path):
    """The other half: a real 401/403 keeps its existing wording (and the net
    in test_sync_transient_failures pins "sign in again" for every connector)."""
    c = SteamSyncConnector(tmp_path, get=lambda *a, **k: Reply({}, 403))
    cr.save(tmp_path, "steam", {"connected": True, "api_key": "K", "steam_id": "7"})
    with pytest.raises(ConnectorError) as caught:
        c.fetch_owned()
    assert not isinstance(caught.value, TransientError)
