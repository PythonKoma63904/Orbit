import pytest
import requests

from app import config
from app.providers.base import DetectedGame, Provider, ProviderError
from app.server import create_app


class FakeProvider(Provider):
    id = "steam"
    display_name = "Steam"

    def __init__(self, games=(), error=None):
        self._games = list(games)
        self._error = error

    def detect_installed(self):
        if self._error:
            raise self._error
        return self._games


PORTAL2 = DetectedGame("620", "Portal 2", "C:\\X\\Portal 2",
                       launch_uri="steam://rungameid/620")


from app.sync.base import (ConnectorError, OwnedGame, SyncConnector,
                           TransientError)


class FakeConnector(SyncConnector):
    id = "steam"
    display_name = "Steam"
    auth_kind = "key"

    def __init__(self, owned=(), error=None, connected=True):
        self._owned = list(owned)
        self._error = error
        self._connected = connected

    def status(self):
        return "connected" if self._connected else "disconnected"

    def connect(self, creds):
        self._connected = True

    def fetch_owned(self):
        if self._error:
            raise self._error
        return self._owned


class FakeOAuthConnector(SyncConnector):
    id = "gog"
    display_name = "GOG"
    auth_kind = "oauth"

    def __init__(self, connected=False, owned=()):
        self._connected = connected
        self._owned = list(owned)
        self.completed_with = None

    def status(self):
        return "connected" if self._connected else "disconnected"

    def login_url(self):
        return "https://auth.gog.com/auth?client_id=x"

    def complete_login(self, redirect_url):
        if "code=" not in redirect_url:
            raise ConnectorError("No login code found in that URL")
        self.completed_with = redirect_url
        self._connected = True

    def fetch_owned(self):
        return self._owned


def _client_with_connector(tmp_path, connector):
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [connector]
    return app.test_client()


def test_login_returns_url_for_oauth(tmp_path):
    client = _client_with_connector(tmp_path, FakeOAuthConnector())
    body = client.post("/api/connections/gog/login").get_json()
    assert body["login_url"].startswith("https://auth.gog.com/auth")


def test_login_rejects_key_connector(tmp_path):
    client = _client_with_connector(tmp_path, FakeConnector())  # steam, key
    assert client.post("/api/connections/steam/login").status_code == 400


def test_login_complete_finishes_oauth(tmp_path):
    connector = FakeOAuthConnector()
    client = _client_with_connector(tmp_path, connector)
    res = client.post("/api/connections/gog/login-complete",
                      json={"redirect_url": "https://x?code=ABC"})
    assert res.status_code == 200
    assert res.get_json()["status"] == "connected"
    assert connector.completed_with == "https://x?code=ABC"


def test_login_complete_bad_url_400(tmp_path):
    client = _client_with_connector(tmp_path, FakeOAuthConnector())
    res = client.post("/api/connections/gog/login-complete",
                      json={"redirect_url": "https://x"})
    assert res.status_code == 400


def test_login_reports_can_window(tmp_path):
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [FakeOAuthConnector()]
    body = app.test_client().post("/api/connections/gog/login").get_json()
    assert body["can_window"] is False          # no opener configured
    app.config["LOGIN_WINDOW_OPENER"] = lambda url, capture: None
    body = app.test_client().post("/api/connections/gog/login").get_json()
    assert body["can_window"] is True


def test_login_window_connects_via_opener(tmp_path):
    connector = FakeOAuthConnector()
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [connector]
    # opener simulates the captured redirect URL carrying the code
    app.config["LOGIN_WINDOW_OPENER"] = lambda url, capture: "https://x?code=ABC"
    res = app.test_client().post("/api/connections/gog/login-window")
    assert res.status_code == 200
    assert res.get_json()["status"] == "connected"
    assert connector.completed_with == "https://x?code=ABC"


def test_login_window_cancelled_returns_409(tmp_path):
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [FakeOAuthConnector()]
    app.config["LOGIN_WINDOW_OPENER"] = lambda url, capture: None  # closed early
    assert app.test_client().post(
        "/api/connections/gog/login-window").status_code == 409


def test_login_window_without_opener_409(tmp_path):
    client = _client_with_connector(tmp_path, FakeOAuthConnector())
    assert client.post("/api/connections/gog/login-window").status_code == 409


def test_list_connections_reports_status(tmp_path):
    client = _client_with_connector(tmp_path, FakeConnector(connected=False))
    body = client.get("/api/connections").get_json()
    assert body[0]["id"] == "steam"
    assert body[0]["status"] == "disconnected"
    assert body[0]["auth_kind"] == "key"


def test_sync_imports_owned_games(tmp_path):
    connector = FakeConnector(owned=[
        OwnedGame("620", "Portal 2", playtime_secs=7200,
                  store_url="steam://install/620")])
    client = _client_with_connector(tmp_path, connector)
    res = client.post("/api/connections/steam/sync")
    assert res.status_code == 200
    assert res.get_json()["added"] == 1
    games = client.get("/api/games").get_json()
    assert games[0]["title"] == "Portal 2"
    assert games[0]["owned"] == 1
    assert games[0]["installed"] == 0
    assert games[0]["account_playtime_secs"] == 7200


def test_connect_autosyncs_owned_games(tmp_path):
    """Connecting a key account immediately imports its library (no manual
    'Sync now') — automatic sync on account connect is a requirement."""
    connector = FakeConnector(owned=[OwnedGame("620", "Portal 2")],
                              connected=False)
    client = _client_with_connector(tmp_path, connector)
    res = client.post("/api/connections/steam/connect", json={"api_key": "k"})
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "connected"
    assert body["synced"]["added"] == 1
    assert client.get("/api/games").get_json()[0]["title"] == "Portal 2"


def test_connect_ok_but_first_sync_fails_reports_real_error(tmp_path):
    """A connect that succeeds but whose first sync errors stays connected and
    surfaces the HONEST error (no raw 500, no silent swallow)."""
    connector = FakeConnector(error=ConnectorError("library is private"),
                              connected=False)
    client = _client_with_connector(tmp_path, connector)
    res = client.post("/api/connections/steam/connect", json={"api_key": "k"})
    assert res.status_code == 200
    body = res.get_json()
    assert body["status"] == "connected"
    assert body["sync_error"] == "library is private"
    assert "synced" not in body


def test_login_window_autosyncs(tmp_path):
    connector = FakeOAuthConnector(owned=[OwnedGame("7", "The Witcher 3")])
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [connector]
    app.config["LOGIN_WINDOW_OPENER"] = lambda url, capture: "https://x?code=ABC"
    res = app.test_client().post("/api/connections/gog/login-window")
    assert res.status_code == 200
    assert res.get_json()["synced"]["added"] == 1


def test_login_complete_autosyncs(tmp_path):
    connector = FakeOAuthConnector(owned=[OwnedGame("7", "The Witcher 3")])
    client = _client_with_connector(tmp_path, connector)
    res = client.post("/api/connections/gog/login-complete",
                      json={"redirect_url": "https://x?code=ABC"})
    assert res.status_code == 200
    assert res.get_json()["synced"]["added"] == 1


def test_sync_reports_connector_error_as_409(tmp_path):
    client = _client_with_connector(
        tmp_path, FakeConnector(error=ConnectorError("token expired")))
    res = client.post("/api/connections/steam/sync")
    assert res.status_code == 409
    assert "token expired" in res.get_json()["error"]


def test_sync_unknown_connector_404(tmp_path):
    client = _client_with_connector(tmp_path, FakeConnector())
    assert client.post("/api/connections/nope/sync").status_code == 404


def test_sync_unexpected_error_is_409_not_500(tmp_path):
    # regression: a non-ConnectorError (e.g. JSONDecodeError when a platform
    # returns HTML) used to escape the route as a 500 Internal Server Error.
    client = _client_with_connector(
        tmp_path, FakeConnector(error=ValueError("not json")))
    res = client.post("/api/connections/steam/sync")
    assert res.status_code == 409
    # …and an error nobody foresaw no longer flags the login as dead (it used
    # to say "needs reconnect"; a junk reply is judged in sync/base.read_json,
    # and what is left over says nothing about the sign-in — 2026-12-02)
    body = client.get("/api/connections").get_json()
    assert body[0]["status"] == "connected"


def test_sync_all_survives_unexpected_error(tmp_path):
    # one connector blowing up unexpectedly must not abort the whole batch.
    boom = FakeConnector(error=ValueError("boom"), connected=True)  # steam
    other = FakeOAuthConnector(connected=True)  # gog
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [boom, other]
    res = app.test_client().post("/api/connections/sync-all")
    assert res.status_code == 200
    body = res.get_json()
    assert "error" in body["steam"]   # the bad one is reported, not crashed
    assert "gog" in body              # the loop reached the next connector


def test_sync_all_syncs_connected_only(tmp_path):
    connected = FakeConnector(owned=[OwnedGame("620", "Portal 2")], connected=True)
    disconnected = FakeOAuthConnector()  # id "gog", disconnected
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [connected, disconnected]
    body = app.test_client().post("/api/connections/sync-all").get_json()
    assert body["steam"]["added"] == 1
    assert "gog" not in body  # disconnected accounts are skipped


def test_failed_sync_marks_needs_reconnect(tmp_path):
    client = _client_with_connector(
        tmp_path, FakeConnector(error=ConnectorError("expired")))
    assert client.post("/api/connections/steam/sync").status_code == 409
    body = client.get("/api/connections").get_json()
    assert body[0]["status"] == "needs_reconnect"


@pytest.mark.parametrize("boom", [
    TransientError("Steam isn't answering properly right now."),
    requests.exceptions.Timeout("timed out"),
    requests.exceptions.ConnectionError("no route to host"),
])
def test_sync_when_the_store_is_down_keeps_you_connected(tmp_path, boom):
    """Pressing Sync now while the store is struggling reports the outage and
    leaves the card Connected — it must not send the user to re-authenticate."""
    client = _client_with_connector(tmp_path, FakeConnector(error=boom))
    res = client.post("/api/connections/steam/sync")
    assert res.status_code == 409
    assert "reconnect" not in res.get_json()["error"].lower()
    body = client.get("/api/connections").get_json()
    assert body[0]["status"] == "connected"


def test_first_sync_failing_on_a_store_outage_keeps_you_connected(tmp_path):
    """Same rule on the auto-sync that runs straight after a fresh connect."""
    client = _client_with_connector(tmp_path, FakeConnector(
        connected=False, error=TransientError("Steam isn't answering.")))
    r = client.post("/api/connections/steam/connect",
                    json={"api_key": "k", "profile": "1"}).get_json()
    assert "reconnect" not in r["sync_error"].lower()
    body = client.get("/api/connections").get_json()
    assert body[0]["status"] == "connected"


def test_connect_then_disconnect(tmp_path):
    client = _client_with_connector(tmp_path, FakeConnector(connected=False))
    assert client.post("/api/connections/steam/connect",
                       json={"api_key": "k", "profile": "1"}).status_code == 200
    assert client.delete("/api/connections/steam").status_code == 200


def test_install_fires_store_uri(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("app.api.routes.open_external",
                        lambda uri: opened.append(uri))
    connector = FakeConnector(owned=[
        OwnedGame("620", "Portal 2", store_url="steam://install/620")])
    client = _client_with_connector(tmp_path, connector)
    client.post("/api/connections/steam/sync")
    res = client.post("/api/games/1/install")
    assert res.status_code == 200
    assert opened == ["steam://install/620"]


def test_install_without_store_url_409(tmp_path):
    client = _client_with_connector(tmp_path, FakeConnector())
    from app import db
    conn = db.connect(client.application.config["DB_PATH"])
    conn.execute("""INSERT INTO games (title, sort_title, provider, installed,
                    owned, added_at, updated_at) VALUES
                    ('X','x','steam',0,1,'t','t')""")
    conn.commit()
    assert client.post("/api/games/1/install").status_code == 409


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = [FakeProvider([PORTAL2])]
    return app.test_client()


def test_games_empty_initially(client):
    res = client.get("/api/games")
    assert res.status_code == 200
    assert res.get_json() == []


def test_scan_then_list(client):
    res = client.post("/api/providers/scan")
    assert res.status_code == 200
    assert res.get_json()["steam"] == {"added": 1, "updated": 0, "missing": 0}
    games = client.get("/api/games").get_json()
    assert len(games) == 1
    assert games[0]["title"] == "Portal 2"
    assert games[0]["provider"] == "steam"


def test_scan_single_provider_only(tmp_path):
    steam = FakeProvider([PORTAL2]); steam.id = "steam"
    epic = FakeProvider([DetectedGame("pc", "Pocket Comet", "C:\\F")]); epic.id = "epic"
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = [steam, epic]
    client = app.test_client()
    res = client.post("/api/providers/scan?provider=steam").get_json()
    assert "steam" in res and "epic" not in res  # only the requested launcher
    providers = {g["provider"] for g in client.get("/api/games").get_json()}
    assert providers == {"steam"}


def test_scan_reports_provider_error_without_failing(tmp_path):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = [FakeProvider(error=ProviderError("boom"))]
    res = app.test_client().post("/api/providers/scan")
    assert res.status_code == 200
    assert "boom" in res.get_json()["steam"]["error"]


def test_launch_unknown_game_404(client):
    assert client.post("/api/games/999/launch").status_code == 404


def test_launch_opens_uri_and_tracks(client, monkeypatch):
    opened = []
    monkeypatch.setattr("app.launcher.open_external",
                        lambda uri: opened.append(uri))
    client.post("/api/providers/scan")
    res = client.post("/api/games/1/launch")
    assert res.status_code == 200
    assert opened == ["steam://rungameid/620"]


def test_launch_failure_returns_409(client):
    client.post("/api/providers/scan")
    # break the game: no URI, dead exe path
    from app import db
    conn = db.connect(client.application.config["DB_PATH"])
    conn.execute("UPDATE games SET launch_uri = NULL,"
                 " exe_path = 'C:\\gone\\nope.exe' WHERE id = 1")
    conn.commit()
    conn.close()
    res = client.post("/api/games/1/launch")
    assert res.status_code == 409
    assert "re-link" in res.get_json()["error"]


def test_active_playtime_endpoint(client):
    res = client.get("/api/playtime/active")
    assert res.status_code == 200
    assert res.get_json() == {"active_game_ids": []}


def test_index_serves_html(client):
    res = client.get("/")
    assert res.status_code == 200
    assert b"<!DOCTYPE html>" in res.data


def test_settings_roundtrip_via_api(client):
    res = client.get("/api/settings")
    assert res.status_code == 200
    assert res.get_json()["igdb_client_id"] == ""
    res = client.put("/api/settings", json={"igdb_client_id": "abc",
                                            "igdb_client_secret": "s3",
                                            "sgdb_api_key": "k9"})
    assert res.status_code == 200
    assert client.get("/api/settings").get_json()["sgdb_api_key"] == "k9"


def test_settings_rejects_unknown_keys(client):
    res = client.put("/api/settings", json={"hacker": 1})
    assert res.status_code == 400


def test_media_route_serves_files(client):
    base = client.application.config["DATA_DIR"]
    (base / "media" / "covers").mkdir(parents=True, exist_ok=True)
    (base / "media" / "covers" / "1.jpg").write_bytes(b"JPEG")
    res = client.get("/media/covers/1.jpg")
    assert res.status_code == 200
    assert res.data == b"JPEG"


def test_game_detail_includes_sessions(client):
    client.post("/api/providers/scan")
    from app import db
    from app.db import games_repo
    conn = db.connect(client.application.config["DB_PATH"])
    games_repo.record_session(conn, 1, "2026-06-10T10:00:00+00:00",
                              "2026-06-10T11:00:00+00:00", 3600)
    conn.close()
    res = client.get("/api/games/1")
    body = res.get_json()
    assert body["title"] == "Portal 2"
    assert len(body["sessions"]) == 1
    assert body["screenshots"] == []


def test_game_detail_404(client):
    assert client.get("/api/games/99").status_code == 404


def test_patch_multiplayer(client):
    client.post("/api/providers/scan")
    res = client.patch("/api/games/1", json={"multiplayer": "lan"})
    assert res.status_code == 200
    assert client.get("/api/games/1").get_json()["multiplayer"] == "lan"
    assert client.patch("/api/games/1", json={"multiplayer": "nope"}).status_code == 400


def test_patch_controller_support(client):
    client.post("/api/providers/scan")
    res = client.patch("/api/games/1", json={"controller_support": "none"})
    assert res.status_code == 200
    assert client.get("/api/games/1").get_json()["controller_support"] == "none"
    assert client.patch(
        "/api/games/1", json={"controller_support": "lots"}).status_code == 400


def test_controller_refresh_endpoint(client):
    client.post("/api/providers/scan")   # seeds a Steam game (controller_support NULL)
    r = client.post("/api/metadata/controller-refresh")
    assert r.status_code == 200
    assert r.get_json()["queued"] >= 1


def test_metadata_status_endpoint(client):
    res = client.get("/api/metadata/status")
    assert res.status_code == 200
    body = res.get_json()
    assert "pending" in body
    assert body["keys_configured"] is False


def test_metadata_refresh_without_keys_409(client):
    res = client.post("/api/metadata/refresh", json={})
    assert res.status_code == 409


def test_metadata_refresh_routes_modes(tmp_path):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = []
    calls = []

    class FakeWorker:
        def enqueue(self, ids, forced_igdb_id=None):
            calls.append(("enqueue", list(ids)))
        def enqueue_all(self):
            calls.append(("all", None)); return 42
        def enqueue_missing(self):
            calls.append(("missing", None)); return 7
        def enqueue_unmatched(self):
            calls.append(("unmatched", None)); return 3

    app.config["METADATA_WORKER"] = FakeWorker()
    app.config["HAS_KEYS"] = lambda: True
    c = app.test_client()
    assert c.post("/api/metadata/refresh", json={"missing": True}).get_json()["queued"] == 7
    assert c.post("/api/metadata/refresh", json={"all": True}).get_json()["queued"] == 42
    assert c.post("/api/metadata/refresh", json={}).get_json()["queued"] == 3
    assert [k for k, _ in calls] == ["missing", "all", "unmatched"]


def _seed_benched(app):
    """A benched (>= STRIKE_LIMIT, still unmatched) game + a healthy one."""
    from app import db
    from app.db import games_repo
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Hopeless Title", "C:\\A"),
        DetectedGame("2", "Fine Title", "C:\\B")])
    for _ in range(games_repo.STRIKE_LIMIT):
        games_repo.add_match_strike(conn, 1)
    conn.close()


def test_metadata_benched_lists_and_retries_all(tmp_path):
    from app.db import games_repo
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = []
    _seed_benched(app)
    queued = []

    class FakeWorker:
        def enqueue(self, ids, forced_igdb_id=None):
            queued.extend(ids)

    app.config["METADATA_WORKER"] = FakeWorker()
    app.config["HAS_KEYS"] = lambda: True
    c = app.test_client()

    body = c.get("/api/metadata/benched").get_json()
    assert body["limit"] == games_repo.STRIKE_LIMIT
    assert [b["title"] for b in body["benched"]] == ["Hopeless Title"]

    r = c.post("/api/metadata/benched/retry", json={}).get_json()
    assert r["queued"] == 1 and queued == [1]
    # strikes cleared → no longer benched
    assert c.get("/api/metadata/benched").get_json()["benched"] == []


def test_metadata_benched_retry_single_game(tmp_path):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = []
    _seed_benched(app)
    queued = []

    class FakeWorker:
        def enqueue(self, ids, forced_igdb_id=None):
            queued.extend(ids)

    app.config["METADATA_WORKER"] = FakeWorker()
    app.config["HAS_KEYS"] = lambda: True
    c = app.test_client()
    r = c.post("/api/metadata/benched/retry", json={"game_id": 1}).get_json()
    assert r["queued"] == 1 and queued == [1]


def test_metadata_benched_retry_without_keys_409(tmp_path):
    app = create_app(tmp_path)
    app.config["HAS_KEYS"] = lambda: False
    assert app.test_client().post(
        "/api/metadata/benched/retry", json={}).status_code == 409


def test_match_endpoint_requires_keys(client):
    client.post("/api/providers/scan")
    res = client.post("/api/games/1/match", json={"igdb_id": 72})
    assert res.status_code == 409


def test_patch_user_rating_validates(client):
    client.post("/api/providers/scan")
    assert client.patch("/api/games/1",
                        json={"user_rating": 4}).get_json()["user_rating"] == 4
    assert client.patch("/api/games/1",
                        json={"user_rating": None}).get_json()["user_rating"] is None
    for bad in (0, 6, "great"):
        assert client.patch("/api/games/1",
                            json={"user_rating": bad}).status_code == 400


def test_patch_hidden_and_hidden_listing(client):
    client.post("/api/providers/scan")
    res = client.patch("/api/games/1", json={"hidden": True})
    assert res.get_json()["hidden"] == 1
    assert client.get("/api/games").get_json() == []
    hidden = client.get("/api/games?hidden=1").get_json()
    assert [g["id"] for g in hidden] == [1]
    client.patch("/api/games/1", json={"hidden": False})
    assert len(client.get("/api/games").get_json()) == 1


def test_unlaunchable_review_list_and_keep(client, tmp_path):
    """Round 6: launchers report things that aren't games (the
    Battle.net client, a GOG mod tool). They land as installed rows with no way
    to start them — this is the review list, and Keep must stop the asking."""
    from app import db
    conn = db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " installed, added_at, updated_at) VALUES ('Battle.net', 'battlenet',"
        " 'battlenet', 'bn', 1, '2026-01-01', '2026-01-01')")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " installed, exe_path, added_at, updated_at) VALUES ('Real Game',"
        " 'real game', 'steam', '1', 1, 'C:\\\\g.exe', '2026-01-01', '2026-01-01')")
    conn.commit()
    conn.close()

    listed = client.get("/api/games/unlaunchable").get_json()["games"]
    assert [g["title"] for g in listed] == ["Battle.net"]

    gid = listed[0]["id"]
    assert client.post(f"/api/games/{gid}/keep").status_code == 200
    assert client.get("/api/games/unlaunchable").get_json()["games"] == []
    assert client.post("/api/games/999/keep").status_code == 404


def test_display_settings_roundtrip(client):
    """A fresh install serves the declared defaults, and a PUT round-trips.

    This used to restate the whole `display` dict as a literal, which made it a
    second copy of the schema rather than a test of it: every change to
    DEFAULT_SETTINGS broke it for no behavioural reason, and it happily asserted
    `cover_achievements: False` for rounds after the feature was deleted — its
    own comment said "nothing reads it any more". Whether a key SHOULD exist is
    now `tests/test_settings_schema.py`'s job (both directions). This one checks
    what the endpoint does.
    """
    s = client.get("/api/settings").get_json()
    assert s["display"] == config.DEFAULT_SETTINGS["display"]

    # a PUT of `display` MERGES into it (config.apply_patch), so the UI sends
    # only what changed; tests/test_settings_writes.py covers the races
    res = client.put("/api/settings",
                     json={"display": {"poster_size": "l",
                                       "library_view": "list"}})
    assert res.status_code == 200
    after = client.get("/api/settings").get_json()["display"]
    assert after["poster_size"] == "l"
    assert after["library_view"] == "list"
    # the sibling keys survived the write
    assert after["theme"] == "midnight"
    assert after["nav"]["favorites"] is True

    # a key the schema does not declare is rejected at the top level only
    assert client.put("/api/settings", json={"nonsense": 1}).status_code == 400


def test_add_manual_game_and_launch(client, tmp_path, monkeypatch):
    exe = tmp_path / "indie.exe"
    exe.write_bytes(b"MZ")
    res = client.post("/api/games/manual",
                      json={"title": "My Indie", "exe_path": str(exe)})
    assert res.status_code == 201
    game = res.get_json()
    assert game["provider"] == "manual"
    assert game["install_dir"] == str(tmp_path)
    spawned = []
    monkeypatch.setattr("app.launcher.subprocess.Popen",
                        lambda cmd, cwd: spawned.append(cmd))
    assert client.post(f"/api/games/{game['id']}/launch").status_code == 200
    assert spawned == [[str(exe)]]


def test_add_manual_game_validation(client, tmp_path):
    exe = tmp_path / "x.exe"
    exe.write_bytes(b"MZ")
    assert client.post("/api/games/manual",
                       json={"title": " ", "exe_path": str(exe)}).status_code == 400
    assert client.post("/api/games/manual",
                       json={"title": "X", "exe_path": str(tmp_path / "nope.exe")
                             }).status_code == 400


def test_delete_only_manual_games(client, tmp_path):
    exe = tmp_path / "y.exe"
    exe.write_bytes(b"MZ")
    gid = client.post("/api/games/manual",
                      json={"title": "Bye", "exe_path": str(exe)}).get_json()["id"]
    assert client.delete(f"/api/games/{gid}").status_code == 200
    assert client.delete(f"/api/games/{gid}").status_code == 404
    client.post("/api/providers/scan")
    steam_id = client.get("/api/games").get_json()[0]["id"]
    assert client.delete(f"/api/games/{steam_id}").status_code == 409


def test_open_url_validates_scheme(client, monkeypatch):
    opened = []
    monkeypatch.setattr("app.api.routes.webbrowser.open",
                        lambda url: opened.append(url))
    assert client.post("/api/open-url",
                       json={"url": "https://store.steampowered.com/app/620"}
                       ).status_code == 200
    assert opened == ["https://store.steampowered.com/app/620"]
    for bad in ("javascript:alert(1)", "file:///C:/x", ""):
        assert client.post("/api/open-url", json={"url": bad}).status_code == 400


def test_pick_file_without_native_window(client):
    res = client.post("/api/dialog/pick-file")
    assert res.status_code == 409


def test_patch_user_fields_and_validation(client):
    client.post("/api/providers/scan")
    res = client.patch("/api/games/1", json={
        "title": "Renamed", "release_date": "2011-04-19",
        "developer": "Valve", "publisher": "Valve",
        "summary": "my words", "genres": ["Puzzle"]})
    assert res.status_code == 200
    g = res.get_json()
    assert g["title"] == "Renamed"
    assert g["summary"] == "my words"
    assert client.patch("/api/games/1", json={"title": "  "}).status_code == 400
    assert client.patch("/api/games/1",
                        json={"genres": "Puzzle"}).status_code == 400


class FakeSGDBArt:
    def search(self, term):
        return [(33, term)]

    def grids(self, gid, limit=12):
        return [{"url": "https://x/g1.png", "thumb": "https://x/t1.png"}]

    def heroes(self, gid, limit=12):
        return [{"url": "https://x/h1.jpg", "thumb": "https://x/ht1.jpg"}]


def test_art_options_and_apply(client, monkeypatch):
    client.post("/api/providers/scan")
    client.application.config["SGDB_FACTORY"] = lambda: FakeSGDBArt()
    res = client.get("/api/games/1/art-options?kind=cover")
    assert res.status_code == 200
    assert res.get_json() == [{"url": "https://x/g1.png",
                               "thumb": "https://x/t1.png"}]
    assert client.get("/api/games/1/art-options?kind=background"
                      ).get_json()[0]["url"] == "https://x/h1.jpg"
    assert client.get("/api/games/1/art-options?kind=nope").status_code == 400

    monkeypatch.setattr("app.api.routes.media_cache.download_single",
                        lambda data_dir, rel, url: rel)
    res = client.post("/api/games/1/art",
                      json={"kind": "cover", "url": "https://x/g1.png"})
    assert res.status_code == 200
    game = res.get_json()
    assert game["cover_path"] == "covers/1-custom.png"
    from app import db
    conn = db.connect(client.application.config["DB_PATH"])
    from app.db import games_repo
    assert "cover_path" in games_repo.locked_set(conn, 1)
    conn.close()


def test_art_options_without_keys_409(client):
    client.post("/api/providers/scan")
    assert client.get("/api/games/1/art-options?kind=cover").status_code == 409


def test_artsearch_by_free_text(client):
    """Round 4: the editors' art search fetches SGDB by whatever the
    user types (a game name), not by the folder/collection name."""
    client.application.config["SGDB_FACTORY"] = lambda: FakeSGDBArt()
    res = client.get("/api/artsearch?q=Helldivers%202&kind=hero")
    assert res.status_code == 200
    assert res.get_json()[0]["url"] == "https://x/h1.jpg"
    assert client.get("/api/artsearch?q=Doom&kind=cover"
                      ).get_json()[0]["url"] == "https://x/g1.png"
    # guards: blank query, bad kind, keyless
    assert client.get("/api/artsearch?q=&kind=hero").status_code == 400
    assert client.get("/api/artsearch?q=Doom&kind=nope").status_code == 400
    client.application.config["SGDB_FACTORY"] = lambda: None
    assert client.get("/api/artsearch?q=Doom&kind=hero").status_code == 409


def test_reset_info_unlocks(client, tmp_path):
    client.post("/api/providers/scan")
    client.patch("/api/games/1", json={"title": "Renamed"})
    res = client.post("/api/games/1/reset-info")
    assert res.status_code == 200
    from app import db
    from app.db import games_repo
    conn = db.connect(client.application.config["DB_PATH"])
    assert games_repo.locked_set(conn, 1) == set()
    conn.close()


def _scan_with_franchise(client):
    """Two Pocket Comet games sharing a franchise, set directly in the db."""
    import json
    from app import db
    from app.db import games_repo
    from app.providers.base import DetectedGame
    conn = db.connect(client.application.config["DB_PATH"])
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Pocket Comet Racers", "C:\\A"),
        DetectedGame("2", "Pocket Comet City", "C:\\B")])
    franchise_json = json.dumps([{"id": 1, "name": "Pocket Comet", "kind": "franchise"}])
    conn.execute("UPDATE games SET franchises = ?, igdb_id = id", (franchise_json,))
    conn.commit()
    conn.close()


def test_collections_list(client):
    _scan_with_franchise(client)
    cols = client.get("/api/collections").get_json()
    assert cols == [{"keys": [{"kind": "franchise", "id": 1}],
                     "kind": "franchise", "id": 1, "name": "Pocket Comet", "count": 2}]


class FakeIGDBMembers:
    def games_in_franchise(self, fid, name=""):
        return [{"igdb_id": 1, "name": "Pocket Comet Racers", "year": 2005,
                 "cover_url": "https://x/a.jpg", "rating_count": 50,
                 "steam_appid": "11", "store_url": "https://store/11"},
                {"igdb_id": 99, "name": "Pocket Comet Heroes", "year": 2008,
                 "cover_url": "https://x/b.jpg", "rating_count": 40,
                 "steam_appid": "99", "store_url": "https://store/99"},
                {"igdb_id": 7, "name": "Pocket Comet Tiny Mobile", "year": 2009,
                 "cover_url": None, "rating_count": 1,            # below floor -> dropped
                 "steam_appid": None, "store_url": None}]
    def games_in_collection(self, cid, name=""):
        return []


def test_collection_detail_is_fast_owned_only(client):
    _scan_with_franchise(client)
    client.application.config["IGDB_FACTORY"] = lambda: FakeIGDBMembers()
    data = client.get("/api/collections/franchise:1").get_json()
    assert data["name"] == "Pocket Comet"
    assert sorted(g["title"] for g in data["owned"]) == ["Pocket Comet City", "Pocket Comet Racers"]
    assert "more" not in data  # detail is local/fast; "more" is loaded lazily


def test_collection_detail_composite_key_unions(client):
    """A merged collection (two keys) returns the union + the combined name."""
    import json
    from app import db
    from app.db import games_repo
    from app.providers.base import DetectedGame
    conn = db.connect(client.application.config["DB_PATH"])
    games_repo.upsert_detected(conn, "epic", [
        DetectedGame("1", "Starfall Legion: VANGUARD", "C:\\A"),
        DetectedGame("2", "Starfall Legion: VANGUARD III", "C:\\B")])
    conn.execute("UPDATE games SET franchises = ?", (json.dumps(
        [{"id": 10, "name": "Starfall Legion", "kind": "franchise"},
         {"id": 20, "name": "Vanguard", "kind": "franchise"}]),))
    conn.commit()
    conn.close()
    data = client.get("/api/collections/franchise:10~franchise:20").get_json()
    assert data["name"] == "Starfall Legion · Vanguard"
    assert sorted(g["title"] for g in data["owned"]) == \
        ["Starfall Legion: VANGUARD", "Starfall Legion: VANGUARD III"]


def test_collection_bad_keyspec_404(client):
    assert client.get("/api/collections/notakind:1").status_code == 404


class FakeIGDBGame:
    def game_by_id(self, igdb_id):
        return {"id": igdb_id, "name": "Hades II", "summary": "a roguelike",
                "genres": [{"name": "Indie"}], "cover": {"image_id": "cv"},
                "screenshots": [{"image_id": "s1"}]}
    def search(self, name, limit=10):
        return [{"id": 99, "name": name, "summary": "by search"}]


def test_wishlist_game_returns_igdb_metadata(client):
    from app import db
    from app.db import wishlist_repo
    conn = db.connect(client.application.config["DB_PATH"])
    item = wishlist_repo.add_item(conn, "Hades II", "https://store/x", 1145350)
    conn.close()
    client.application.config["IGDB_FACTORY"] = lambda: FakeIGDBGame()
    data = client.get(f"/api/wishlist/{item['id']}/game").get_json()
    assert data["title"] == "Hades II"
    assert data["summary"] == "a roguelike"
    assert data["genres"] == ["Indie"]
    assert data["cover_url"]


def test_wishlist_game_falls_back_to_title_search(client):
    from app import db
    from app.db import wishlist_repo
    conn = db.connect(client.application.config["DB_PATH"])
    item = wishlist_repo.add_item(conn, "Some Game", "https://store/x")  # no igdb_id
    conn.close()
    client.application.config["IGDB_FACTORY"] = lambda: FakeIGDBGame()
    data = client.get(f"/api/wishlist/{item['id']}/game").get_json()
    assert data["summary"] == "by search"


def test_collection_more_is_full_curated_list(client):
    _scan_with_franchise(client)
    client.application.config["IGDB_FACTORY"] = lambda: FakeIGDBMembers()
    more = client.get("/api/collections/franchise:1/more").get_json()["more"]
    # owned id 1 excluded; low-rated id 7 dropped by the floor; id 99 kept w/ store_url;
    # release-sorted; NOT capped/buyability-gated
    assert [m["igdb_id"] for m in more] == [99]
    assert more[0]["store_url"] == "https://store/99"


class FakeIGDBReboot:
    """IGDB's answer for a series whose reboot shares the original's name,
    plus a duplicate entry of the reboot (same name, same year, another id)."""
    def games_in_franchise(self, fid, name=""):
        row = {"cover_url": None, "rating_count": 50, "steam_appid": None,
               "store_url": None}
        return [{**row, "igdb_id": 1, "name": "Tomb Raider", "year": 1996},
                {**row, "igdb_id": 50, "name": "Tomb Raider", "year": 2013},
                {**row, "igdb_id": 51, "name": "Tomb Raider", "year": 2013},
                {**row, "igdb_id": 9, "name": "Tomb Raider: Legend", "year": 2006}]

    def games_in_collection(self, cid, name=""):
        return []


def test_an_owned_reboot_does_not_hide_the_original_it_is_named_after(client):
    """Owning Tomb Raider (2013) hid Tomb Raider (1996) from the series wall:
    the title match meant for IGDB's duplicate entries of ONE game also
    matched a different game with the same name. A duplicate shares the
    release year; a reboot does not."""
    import json
    from app import db
    from app.db import games_repo
    from app.providers.base import DetectedGame
    conn = db.connect(client.application.config["DB_PATH"])
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("203160", "Tomb Raider", "C:\\A"),
        DetectedGame("391220", "Rise of the Tomb Raider", "C:\\B")])
    conn.execute("UPDATE games SET franchises = ?", (json.dumps(
        [{"id": 3, "name": "Tomb Raider", "kind": "franchise"}]),))
    conn.execute("UPDATE games SET igdb_id = 50, release_date = '2013-03-05'"
                 " WHERE title = 'Tomb Raider'")
    conn.commit()
    conn.close()
    client.application.config["IGDB_FACTORY"] = lambda: FakeIGDBReboot()
    more = client.get("/api/collections/franchise:3/more").get_json()["more"]
    # the 1996 original stays; the owned reboot (id) and its duplicate (title
    # AND year) go
    assert [(m["name"], m["year"]) for m in more] == [
        ("Tomb Raider", 1996), ("Tomb Raider: Legend", 2006)]


def test_collection_more_without_keys(client):
    _scan_with_franchise(client)
    assert client.get("/api/collections/franchise:1/more").get_json()["more"] == []


def test_manual_add_with_igdb_id_force_matches(tmp_path):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = []
    calls = []

    class FakeWorker:
        def enqueue(self, ids, forced_igdb_id=None):
            calls.append((list(ids), forced_igdb_id))

        def enqueue_unmatched(self):
            pass

    app.config["METADATA_WORKER"] = FakeWorker()
    app.config["HAS_KEYS"] = lambda: True
    exe = tmp_path / "g.exe"; exe.write_text("x")
    res = app.test_client().post("/api/games/manual", json={
        "title": "Hades", "exe_path": str(exe), "igdb_id": 72})
    assert res.status_code == 201
    assert calls == [([1], 72)]  # the picked match is force-matched


def test_auto_scan_settings_roundtrip(client):
    s = client.get("/api/settings").get_json()
    assert s["auto_scan"]["interval_hours"] == 6 and s["auto_scan"]["on_start"]
    res = client.put("/api/settings", json={"auto_scan": {
        "on_start": False, "interval_hours": 12, "include_account_sync": False}})
    assert res.status_code == 200
    saved = client.get("/api/settings").get_json()["auto_scan"]
    assert saved["interval_hours"] == 12 and saved["on_start"] is False


def test_stats_endpoint(client):
    client.post("/api/providers/scan")
    s = client.get("/api/stats").get_json()
    assert s["totals"]["games"] == 1
    assert "daily" in s and "top_games" in s and "by_provider" in s


# --- Wave 1 / 1a: tags ---

from app import db as _db
from app.db import games_repo as _gr


def _seed_game(tmp_path, title="Alpha"):
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_detected_games(
        conn, "steam",
        [DetectedGame(title, title, "C:\\X", exe_path="C:\\X\\g.exe")])
    gid = [g for g in _gr.list_games(conn) if g["title"] == title][0]["id"]
    conn.close()
    return gid


def test_tag_crud_routes(tmp_path):
    client = create_app(tmp_path).test_client()
    created = client.post("/api/tags", json={"name": "RPG", "color": "#8b5cf6"})
    assert created.status_code == 201
    tag = created.get_json()
    assert client.get("/api/tags").get_json()[0]["name"] == "RPG"
    # duplicate name -> 409, bad colour / empty name -> 400
    assert client.post("/api/tags", json={"name": "RPG", "color": "#111111"}).status_code == 409
    assert client.post("/api/tags", json={"name": "X", "color": "purple"}).status_code == 400
    assert client.post("/api/tags", json={"name": " ", "color": "#111111"}).status_code == 400
    assert client.patch(f"/api/tags/{tag['id']}", json={"name": "Role"}).get_json()["name"] == "Role"
    assert client.patch("/api/tags/999", json={"name": "Z"}).status_code == 404
    assert client.delete(f"/api/tags/{tag['id']}").status_code == 200
    assert client.delete(f"/api/tags/{tag['id']}").status_code == 404


def test_game_tags_routes(tmp_path):
    app = create_app(tmp_path)
    gid = _seed_game(tmp_path)
    client = app.test_client()
    tag = client.post("/api/tags", json={"name": "RPG", "color": "#8b5cf6"}).get_json()
    put = client.put(f"/api/games/{gid}/tags", json={"tag_ids": [tag["id"]]})
    assert put.status_code == 200 and put.get_json()[0]["name"] == "RPG"
    assert client.get(f"/api/games/{gid}/tags").get_json()[0]["name"] == "RPG"
    assert client.get(f"/api/games/{gid}").get_json()["tags"][0]["name"] == "RPG"
    assert client.put(f"/api/games/{gid}/tags", json={"tag_ids": "nope"}).status_code == 400
    assert client.put("/api/games/999/tags", json={"tag_ids": []}).status_code == 404
    assert client.post(f"/api/tags/{tag['id']}/assign",
                       json={"game_ids": [gid], "remove": True}).status_code == 200
    assert client.get(f"/api/games/{gid}/tags").get_json() == []


def test_completion_status_patch(tmp_path):
    app = create_app(tmp_path)
    gid = _seed_game(tmp_path)
    client = app.test_client()
    res = client.patch(f"/api/games/{gid}", json={"completion_status": "beaten"})
    assert res.status_code == 200 and res.get_json()["completion_status"] == "beaten"
    assert client.patch(f"/api/games/{gid}",
                        json={"completion_status": "nope"}).status_code == 400


def test_user_collections_routes(tmp_path):
    app = create_app(tmp_path)
    gid = _seed_game(tmp_path)
    client = app.test_client()
    col = client.post("/api/user-collections", json={"name": "Co-op night"})
    assert col.status_code == 201
    cid = col.get_json()["id"]
    assert client.post("/api/user-collections", json={"name": "Co-op night"}).status_code == 409
    assert client.post("/api/user-collections", json={"name": " "}).status_code == 400
    assert client.post(f"/api/user-collections/{cid}/games", json={"game_ids": [gid]}).status_code == 200
    detail = client.get(f"/api/user-collections/{cid}").get_json()
    assert detail["name"] == "Co-op night" and detail["owned"][0]["id"] == gid
    assert client.get(f"/api/games/{gid}").get_json()["user_collections"][0]["name"] == "Co-op night"
    assert client.patch(f"/api/user-collections/{cid}", json={"name": "Party"}).get_json()["name"] == "Party"
    assert client.post(f"/api/user-collections/{cid}/games",
                       json={"game_ids": [gid], "op": "remove"}).status_code == 200
    assert client.get(f"/api/user-collections/{cid}").get_json()["owned"] == []
    assert client.delete(f"/api/user-collections/{cid}").status_code == 200
    assert client.get(f"/api/user-collections/{cid}").status_code == 404


def test_notes_and_sort_as_patch(tmp_path):
    app = create_app(tmp_path)
    gid = _seed_game(tmp_path)
    client = app.test_client()
    assert client.patch(f"/api/games/{gid}", json={"notes": "hi"}).get_json()["notes"] == "hi"
    assert client.patch(f"/api/games/{gid}", json={"notes": "x" * 5000}).status_code == 400
    assert client.patch(f"/api/games/{gid}", json={"sort_as": "Zed"}).get_json()["sort_as"] == "Zed"
    assert client.patch(f"/api/games/{gid}", json={"sort_as": ""}).get_json()["sort_as"] is None


def test_window_fullscreen_toggle(tmp_path):
    app = create_app(tmp_path)
    app.config["WEBVIEW_WINDOW"] = object()      # pretend we're in window mode
    calls = []
    app.config["WINDOW_FULLSCREEN"] = lambda: calls.append(1)
    client = app.test_client()
    client.post("/api/window/fullscreen", json={"on": True})
    client.post("/api/window/fullscreen", json={"on": True})    # already on → no re-toggle
    client.post("/api/window/fullscreen", json={"on": False})
    assert len(calls) == 2                                        # entered + exited
    # browser mode (no window) is a safe no-op
    assert create_app(tmp_path).test_client().post(
        "/api/window/fullscreen", json={"on": True}).get_json()["ok"] is False


def test_window_fullscreen_reactivates_on_exit(tmp_path):
    """Exiting couch (fullscreen OFF) must re-activate the window so the embedded
    WebView regains input focus. The Gamepad API only delivers input to a focused
    document; after the OS-fullscreen toggle the WebView loses focus and the pad
    goes 'dead' on the desktop, so 'press any button to re-enter couch' detection
    stops working until you click (the recurring R5/Verify-3 bug). JS window.focus()
    can't restore native focus — the route must re-activate the window itself."""
    app = create_app(tmp_path)
    events = []

    class FakeWindow:
        width, height, x, y = 1280, 800, 100, 60

        def show(self):
            events.append("show")

        def resize(self, w, h):
            events.append("resize")

        def move(self, x, y):
            events.append("move")

    app.config["WEBVIEW_WINDOW"] = FakeWindow()
    app.config["WINDOW_FULLSCREEN"] = lambda: events.append("toggle")
    client = app.test_client()

    client.post("/api/window/fullscreen", json={"on": True})
    assert "show" not in events                  # entering couch must NOT re-activate
    client.post("/api/window/fullscreen", json={"on": False})
    assert events.count("show") == 1             # exiting re-activates exactly once
    # idempotent: a second 'off' is already-exited → no extra re-activate
    client.post("/api/window/fullscreen", json={"on": False})
    assert events.count("show") == 1


def test_gamepass_catalog_route(tmp_path):
    app = create_app(tmp_path)
    app.config["CATALOG_FETCHER"] = lambda: [
        {"title": "Forza", "cover": None, "store_url": "https://x"}]
    client = app.test_client()
    assert client.get("/api/catalog/gamepass").get_json()["games"][0]["title"] == "Forza"


def test_achievements_route(tmp_path):
    """REPLACED in round 10, not weakened — the contract changed on purpose.

    Before: the route passed the fetcher's dict straight through, so `total`
    was whatever Steam said even with no items, and a non-Steam game got a bare
    `{}`. Now the route owns the merge: it lays the stored manual/orbit unlocks
    over the Steam snapshot and RECOUNTS from `items`, and every empty answer
    carries a `reason`, because "no achievements", "no Steam key" and "we can't
    tell which Steam game this is" needed to stop looking identical.
    """
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda appid, key, sid: {
        "total": 3, "unlocked": 1, "items": [
            {"api_name": "A", "name": "A", "desc": "", "icon": "",
             "unlocked": True, "unlocked_at": 1},
            {"api_name": "B", "name": "B", "desc": "", "icon": "",
             "unlocked": False, "unlocked_at": None},
            {"api_name": "C", "name": "C", "desc": "", "icon": "",
             "unlocked": False, "unlocked_at": None}]}
    app.config["IGDB_FACTORY"] = lambda: None
    conn = _db.connect(tmp_path / "library.db")
    _gr.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    sid = _gr.list_games(conn)[0]["id"]
    _gr.add_manual_game(conn, "Manual", "C:\\m.exe")
    mid = [g for g in _gr.list_games(conn) if g["title"] == "Manual"][0]["id"]
    conn.close()
    client = app.test_client()
    body = client.get(f"/api/games/{sid}/achievements").get_json()
    assert body["total"] == 3 and body["unlocked"] == 1
    assert [i["source"] for i in body["items"]] == ["steam", None, None]
    # a game with no Steam counterpart: still 200, but it says why
    manual = client.get(f"/api/games/{mid}/achievements").get_json()
    assert manual["items"] == [] and manual["reason"]


def test_hltb_route_row_cache_then_igdb_only(tmp_path):
    # The HowLongToBeat scraper is retired (dead upstream; decided
    # 2026-07-03): time-to-beat = the row cache, else IGDB time_to_beat,
    # else an honest {} — no title-based web fallback exists any more.
    app = create_app(tmp_path)
    calls = []

    class FakeIGDB:
        def time_to_beat(self, igdb_id):
            calls.append(igdb_id)
            return {"main": 36000, "extra": None, "full": None}

    app.config["IGDB_FACTORY"] = lambda: FakeIGDB()
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_manual_game(conn, "Hades", "C:\\G\\g.exe")
    gid = _gr.list_games(conn)[0]["id"]
    conn.execute("UPDATE games SET igdb_id = 1115 WHERE id = ?", (gid,))
    conn.commit()
    _gr.add_manual_game(conn, "Unmatched", "C:\\G\\u.exe")
    uid = [g for g in _gr.list_games(conn) if g["title"] == "Unmatched"][0]["id"]
    conn.close()
    client = app.test_client()
    assert client.get(f"/api/games/{gid}/hltb").get_json()["main_secs"] == 36000
    client.get(f"/api/games/{gid}/hltb")          # row-cached now
    assert calls == [1115]                        # IGDB hit exactly once
    assert client.get(f"/api/games/{uid}/hltb").get_json() == {}  # no fallback
    assert client.get("/api/games/999/hltb").status_code == 404
    assert "HLTB_FETCHER" not in app.config       # wiring fully removed


def test_launch_options_patch(tmp_path):
    import json as J
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_manual_game(conn, "Game", "C:\\G\\g.exe")
    gid = _gr.list_games(conn)[0]["id"]
    conn.close()
    client = app.test_client()
    assert client.patch(f"/api/games/{gid}", json={"launch_args": "-dx11"}
                        ).get_json()["launch_args"] == "-dx11"
    r = client.patch(f"/api/games/{gid}",
                     json={"play_actions": [{"name": "Config", "target": "C:\\G\\c.exe"}]})
    assert J.loads(r.get_json()["play_actions"])[0]["name"] == "Config"
    # invalid action (no target) -> 400
    assert client.patch(f"/api/games/{gid}",
                        json={"play_actions": [{"name": "x"}]}).status_code == 400
    # launching a bad action index -> 400 (no spawn)
    assert client.post(f"/api/games/{gid}/launch", json={"action": 9}).status_code == 400


def test_onboarded_setting(tmp_path):
    client = create_app(tmp_path).test_client()
    assert client.get("/api/settings").get_json()["onboarded"] is False
    client.put("/api/settings", json={"onboarded": True})
    assert client.get("/api/settings").get_json()["onboarded"] is True


def test_save_backup_routes(tmp_path):
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_manual_game(conn, "Game", "C:\\G\\g.exe")
    gid = _gr.list_games(conn)[0]["id"]
    conn.close()
    client = app.test_client()
    save = tmp_path / "saves"
    save.mkdir()
    (save / "s.sav").write_bytes(b"D")
    assert client.put(f"/api/games/{gid}/save-backup",
                      json={"save_path": str(save)}).get_json()["save_path"] == str(save)
    assert client.put(f"/api/games/{gid}/save-backup",
                      json={"save_path": "C:\\nope"}).status_code == 400
    snap = client.post(f"/api/games/{gid}/save-backup/run").get_json()["snapshot"]
    assert client.get(f"/api/games/{gid}/save-backup").get_json()["snapshots"] == [snap]
    assert client.post(f"/api/games/{gid}/save-backup/restore",
                       json={"snapshot": snap}).status_code == 200
    assert client.delete(f"/api/games/{gid}/save-backup").status_code == 200


def test_restoring_a_save_snapshot_keeps_as_many_as_the_user_asked_for(tmp_path):
    """The run route pruned to the user's `save_backup.keep`, but the restore
    route's safety snapshot pruned to the module default of 5 — so with
    keep = 10, one restore silently deleted the five oldest snapshots."""
    import zipfile
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_manual_game(conn, "Game", "C:\\G\\g.exe")
    gid = _gr.list_games(conn)[0]["id"]
    conn.close()
    client = app.test_client()
    client.put("/api/settings", json={"save_backup": {"keep": 10, "dest": ""}})
    save = tmp_path / "saves"
    save.mkdir()
    (save / "s.sav").write_bytes(b"NOW")
    client.put(f"/api/games/{gid}/save-backup", json={"save_path": str(save)})
    d = tmp_path / "save-backups" / str(gid)
    d.mkdir(parents=True, exist_ok=True)
    for i in range(1, 9):                        # eight, inside a keep of ten
        with zipfile.ZipFile(d / f"2026-01-0{i}-000000.zip", "w") as z:
            z.writestr("s.sav", f"STATE{i}")
    assert client.post(f"/api/games/{gid}/save-backup/restore",
                       json={"snapshot": "2026-01-01-000000.zip"}).status_code == 200
    kept = client.get(f"/api/games/{gid}/save-backup").get_json()["snapshots"]
    assert len(kept) == 9, f"a restore deleted snapshots the user asked to keep: {kept}"


def test_a_save_restore_answers_a_sentence_for_every_failure(tmp_path, monkeypatch):
    """A running game holds its saves and writes them again as it quits, so
    the restore is refused while it runs; and a restore that fails for any
    reason is a sentence, never a bare 500 after the damage (audit PERS-02 —
    the route only caught FileNotFoundError)."""
    import zipfile
    from app import save_backup
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    gid = _gr.add_manual_game(conn, "Game", "C:\\G\\g.exe")["id"]
    conn.close()
    client = app.test_client()
    save = tmp_path / "saves"
    save.mkdir()
    (save / "s.sav").write_bytes(b"NOW")
    client.put(f"/api/games/{gid}/save-backup", json={"save_path": str(save)})
    d = tmp_path / "save-backups" / str(gid)
    d.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(d / "2026-01-01-000000.zip", "w") as z:
        z.writestr("s.sav", "OLD")
    url = f"/api/games/{gid}/save-backup/restore"
    body = {"snapshot": "2026-01-01-000000.zip"}

    class Running:
        def active_game_ids(self):
            return [gid]
    real = app.config["WATCHER"]
    app.config["WATCHER"] = Running()
    r = client.post(url, json=body)
    app.config["WATCHER"] = real
    assert r.status_code == 409 and "Close the game" in r.get_json()["error"]
    assert (save / "s.sav").read_bytes() == b"NOW"
    assert client.get(f"/api/games/{gid}/save-backup").get_json()[
        "snapshots"] == ["2026-01-01-000000.zip"]

    def locked(*a, **kw):
        raise PermissionError("the game holds s.sav")
    monkeypatch.setattr(save_backup, "_take_snapshot", locked)
    r = client.post(url, json=body)
    assert r.status_code == 409 and "Nothing was changed" in r.get_json()["error"]
    assert (save / "s.sav").read_bytes() == b"NOW"

    def boom(*a, **kw):
        raise RuntimeError("something nobody foresaw")
    monkeypatch.setattr(save_backup, "restore", boom)
    r = client.post(url, json=body)
    assert r.status_code == 500 and r.get_json()["error"].endswith(".")


def test_relink_game(tmp_path):
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_manual_game(conn, "Game", "C:\\Old\\g.exe")
    gid = _gr.list_games(conn)[0]["id"]
    conn.close()
    client = app.test_client()
    newexe = tmp_path / "New" / "g.exe"
    newexe.parent.mkdir(parents=True)
    newexe.write_bytes(b"x")
    r = client.post(f"/api/games/{gid}/relink", json={"exe_path": str(newexe)})
    assert r.status_code == 200 and r.get_json()["exe_path"] == str(newexe)
    assert r.get_json()["installed"] == 1
    assert client.post(f"/api/games/{gid}/relink",
                       json={"exe_path": "C:\\nope.exe"}).status_code == 400
    assert client.post("/api/games/999/relink",
                       json={"exe_path": str(newexe)}).status_code == 404


def test_open_folder(tmp_path):
    app = create_app(tmp_path)
    opened = []
    app.config["FOLDER_OPENER"] = lambda p: opened.append(p)
    gdir = tmp_path / "GameDir"
    gdir.mkdir()
    exe = gdir / "g.exe"
    exe.write_bytes(b"x")
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_manual_game(conn, "Game", str(exe))   # install_dir = exe parent = gdir
    gid = _gr.list_games(conn)[0]["id"]
    conn.close()
    client = app.test_client()
    assert client.post(f"/api/games/{gid}/open-folder").status_code == 200
    assert opened == [str(gdir)]
    assert client.post("/api/games/999/open-folder").status_code == 404


def test_open_folder_default_opener_is_open_external(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    app.config.pop("FOLDER_OPENER", None)
    gdir = tmp_path / "GameDir"
    gdir.mkdir()
    exe = gdir / "g.exe"
    exe.write_bytes(b"x")
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_manual_game(conn, "Game", str(exe))   # install_dir = exe parent = gdir
    gid = _gr.list_games(conn)[0]["id"]
    conn.close()
    seen = []
    monkeypatch.setattr("app.api.routes.open_external", lambda t: seen.append(t))
    client = app.test_client()
    assert client.post(f"/api/games/{gid}/open-folder").status_code == 200
    assert seen == [str(gdir)]


def test_bulk_games(tmp_path):
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    _gr.add_detected_games(conn, "steam", [
        DetectedGame("a", "Alpha", "C:\\A", exe_path="C:\\A\\a.exe"),
        DetectedGame("b", "Beta", "C:\\B", exe_path="C:\\B\\b.exe")])
    _gr.add_manual_game(conn, "Manual", "C:\\M\\m.exe")
    ids = [g["id"] for g in _gr.list_games(conn)]
    conn.close()
    client = app.test_client()
    assert client.post("/api/games/bulk", json={"game_ids": ids, "op": "favorite"}).status_code == 200
    assert all(g["favorite"] for g in client.get("/api/games").get_json())
    assert client.post("/api/games/bulk",
                       json={"game_ids": ids, "op": "completion", "value": "beaten"}).status_code == 200
    assert client.post("/api/games/bulk",
                       json={"game_ids": ids, "op": "completion", "value": "bad"}).status_code == 400
    # delete only affects the manual game; the two detected ones are skipped
    r = client.post("/api/games/bulk", json={"game_ids": ids, "op": "delete"})
    assert r.status_code == 200 and r.get_json()["skipped"] == 2
    titles = {g["title"] for g in client.get("/api/games").get_json()}
    assert "Manual" not in titles and "Alpha" in titles
    assert client.post("/api/games/bulk", json={"game_ids": ids, "op": "zzz"}).status_code == 400
    assert client.post("/api/games/bulk", json={"game_ids": "no", "op": "hide"}).status_code == 400


def test_favorite_patch(tmp_path):
    app = create_app(tmp_path)
    gid = _seed_game(tmp_path)
    client = app.test_client()
    assert client.patch(f"/api/games/{gid}", json={"favorite": True}).get_json()["favorite"] == 1
    assert client.patch(f"/api/games/{gid}", json={"favorite": False}).get_json()["favorite"] == 0


def test_saved_views_routes(tmp_path):
    import json as _json
    client = create_app(tmp_path).test_client()
    created = client.post("/api/views", json={
        "name": "LAN + installed",
        "filter": {"v": 1, "filter": {"providers": ["steam"]}},
        "sort": {"by": "playtime", "dir": -1}})
    assert created.status_code == 201
    view = created.get_json()
    assert view["name"] == "LAN + installed"
    listed = client.get("/api/views").get_json()
    assert listed[0]["name"] == "LAN + installed"
    assert _json.loads(listed[0]["filter_json"])["filter"]["providers"] == ["steam"]
    assert _json.loads(listed[0]["sort_json"])["dir"] == -1
    # dup name -> 409, empty -> 400
    assert client.post("/api/views", json={"name": "LAN + installed"}).status_code == 409
    assert client.post("/api/views", json={"name": " "}).status_code == 400
    # rename + delete
    assert client.patch(f"/api/views/{view['id']}", json={"name": "Party"}).get_json()["name"] == "Party"
    assert client.patch("/api/views/999", json={"name": "x"}).status_code == 404
    assert client.delete(f"/api/views/{view['id']}").status_code == 200
    assert client.delete(f"/api/views/{view['id']}").status_code == 404


def test_malformed_numeric_bodies_are_400_not_500(client):
    """Garbage where a number belongs must be a client error, not a crash."""
    app = client.application
    app.config["HAS_KEYS"] = lambda: True
    app.config["IGDB_FACTORY"] = lambda: object()   # matching asks for IGDB
    client.post("/api/providers/scan")   # game id 1 exists
    assert client.post("/api/games/1/match",
                       json={"igdb_id": "abc"}).status_code == 400
    assert client.post("/api/metadata/benched/retry",
                       json={"game_id": "abc"}).status_code == 400
    assert client.post("/api/metadata/refresh",
                       json={"game_id": "abc"}).status_code == 400


def test_game_screenshots_are_numerically_ordered(client, tmp_path):
    """1.jpg, 2.jpg, 10.jpg — not the lexicographic 1, 10, 2."""
    client.post("/api/providers/scan")   # game id 1 exists
    shots = client.application.config["DATA_DIR"] / "media" / "screenshots" / "1"
    shots.mkdir(parents=True, exist_ok=True)
    for name in ("1.jpg", "2.jpg", "10.jpg"):
        (shots / name).write_bytes(b"x")
    body = client.get("/api/games/1").get_json()
    assert body["screenshots"] == [
        "screenshots/1/1.jpg", "screenshots/1/2.jpg", "screenshots/1/10.jpg"]
