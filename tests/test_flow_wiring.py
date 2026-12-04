"""Guards on the WIRING, not on the parsers (round 12).

Every connector, fetcher and poller in this app was already proven against an
injected fake. What nothing proved was that anything ever *calls* them: delete
a connector from `create_app`, or the `.start()` calls from `main()`, and the
whole suite stayed green. These tests fail when the wires are cut.

They also pin the four failure shapes round 12 measured on a real machine:
an outage is not an expired login, an empty library is not a successful sync,
one bad `status()` must not kill the cycle, and a connector that cannot refresh
must not claim it just did.
"""
import json
import socket

import pytest
import requests

from app import db, scan_service
from app.db import games_repo
from app.sync import connections_repo
from app.sync.base import ConnectorError, OwnedGame

ALL_CONNECTORS = {"steam", "gog", "xbox", "epic", "battlenet", "ubisoft"}


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


class Conn:
    """A connector that behaves however the test needs it to."""

    display_name = "Test Platform"
    syncs_live = True

    def __init__(self, cid, owned=(), error=None, status="connected",
                 status_error=None, syncs_live=True):
        self.id = cid
        self.display_name = cid.title()
        self._owned = list(owned)
        self._error = error
        self._status = status
        self._status_error = status_error
        self.syncs_live = syncs_live

    def status(self):
        if self._status_error:
            raise self._status_error
        return self._status

    def fetch_owned(self):
        if self._error:
            raise self._error
        return self._owned


# --- 1. an outage is not an expired login ------------------------------------

def test_an_outage_does_not_tell_the_user_to_reconnect(tmp_path):
    """Measured on a real machine: with the network severed, four connectors were
    flagged `needs_reconnect` and told the user to Disconnect and reconnect four
    perfectly valid logins. A dropped router is not an auth failure."""
    conn = make_conn(tmp_path)
    connections_repo.save(tmp_path, "steam", {"connected": True,
                                              "last_synced": "2026-01-01T00:00:00+00:00"})
    res, _ = scan_service.sync_owned(
        conn, [Conn("steam", error=requests.exceptions.ConnectionError("no route"))],
        tmp_path)

    stored = connections_repo.get(tmp_path, "steam")
    assert stored.get("needs_reconnect") is not True, \
        "an outage must not flag the login as broken"
    assert "reconnect" not in res["steam"]["error"].lower(), \
        f"the message still blames the login: {res['steam']['error']}"
    assert stored["last_synced"] == "2026-01-01T00:00:00+00:00"


def test_a_timeout_is_treated_the_same_as_an_outage(tmp_path):
    conn = make_conn(tmp_path)
    connections_repo.save(tmp_path, "gog", {"refresh_token": "t"})
    scan_service.sync_owned(
        conn, [Conn("gog", error=requests.exceptions.Timeout("slow"))], tmp_path)
    assert connections_repo.get(tmp_path, "gog").get("needs_reconnect") is not True


def test_an_expired_login_still_flags_needs_reconnect(tmp_path):
    """The other half: a real auth failure must still be reported as one."""
    conn = make_conn(tmp_path)
    res, _ = scan_service.sync_owned(
        conn, [Conn("steam", error=ConnectorError("session expired"))], tmp_path)
    assert "expired" in res["steam"]["error"]
    assert connections_repo.get(tmp_path, "steam")["needs_reconnect"] is True


# --- 2. an empty library is not a successful sync ----------------------------

def test_an_empty_library_from_a_stocked_provider_is_not_a_success(tmp_path):
    """No connector calls raise_for_status(); every one reads its list with
    .get(), so a revoked session that answers with a JSON error body yields []
    — and that used to stamp last_synced, clear needs_reconnect and look
    perfectly healthy while the library quietly stopped growing."""
    conn = make_conn(tmp_path)
    games_repo.upsert_owned(conn, "gog", [OwnedGame("1", "Hades")])
    connections_repo.save(tmp_path, "gog", {"refresh_token": "t",
                                            "last_synced": "2026-01-01T00:00:00+00:00"})

    res, _ = scan_service.sync_owned(conn, [Conn("gog", owned=[])], tmp_path)

    assert "error" in res["gog"], "an empty answer was reported as a good sync"
    stored = connections_repo.get(tmp_path, "gog")
    assert stored["needs_reconnect"] is True
    assert stored["last_synced"] == "2026-01-01T00:00:00+00:00", \
        "last_synced was bumped for a sync that imported nothing"
    assert games_repo.list_games(conn)[0]["owned"] == 1, "nothing may be un-owned"


def test_an_empty_library_from_an_empty_provider_is_fine(tmp_path):
    """A platform the user genuinely owns nothing on must not nag forever."""
    conn = make_conn(tmp_path)
    res, _ = scan_service.sync_owned(conn, [Conn("xbox", owned=[])], tmp_path)
    assert res["xbox"] == {"owned": 0, "added": 0}
    assert connections_repo.get(tmp_path, "xbox").get("needs_reconnect") is False


# --- 3. one bad status() must not kill the cycle -----------------------------

def test_a_throwing_status_does_not_stop_the_other_connectors(tmp_path):
    """status() reads and json.loads connections.json. It used to sit OUTSIDE
    the try, so one unreadable file skipped the folder refresh, the wishlist
    prices, the notices check and the storage measurement too."""
    conn = make_conn(tmp_path)
    res, _ = scan_service.sync_owned(conn, [
        Conn("gog", status_error=ValueError("connections.json is not JSON")),
        Conn("steam", owned=[OwnedGame("1", "Portal")])], tmp_path)
    assert "error" in res["gog"]
    assert res["steam"]["added"] == 1, "a later connector was skipped"


# --- 4. a connector that cannot refresh must not claim it just did -----------

def test_a_capture_only_connector_does_not_bump_last_synced(tmp_path):
    """Battle.net's fetch_owned makes zero network calls — it re-parses the
    blob the login window captured. Proven: with every socket severed it still
    reported {"owned": 7} and advanced last_synced. "Last synced 2 minutes ago"
    was a lie about data that could be months old."""
    conn = make_conn(tmp_path)
    connections_repo.save(tmp_path, "battlenet",
                          {"data": {"x": 1}, "last_synced": "2026-01-01T00:00:00+00:00"})
    res, _ = scan_service.sync_owned(
        conn, [Conn("battlenet", owned=[OwnedGame("wow", "World of Warcraft")],
                    syncs_live=False)], tmp_path)
    assert res["battlenet"]["added"] == 1, "it must still import the games"
    assert connections_repo.get(tmp_path, "battlenet")["last_synced"] == \
        "2026-01-01T00:00:00+00:00"


def test_the_real_battlenet_connector_declares_itself_capture_only():
    from app.sync.battlenet_sync import BattleNetSyncConnector
    from app.sync.steam_sync import SteamSyncConnector
    assert BattleNetSyncConnector.syncs_live is False
    assert SteamSyncConnector.syncs_live is True


# --- 5. create_app really wires the real things ------------------------------

def _app(tmp_path):
    from app.server import create_app
    return create_app(tmp_path)


def test_create_app_wires_all_six_connectors_into_the_scheduler(tmp_path):
    app = _app(tmp_path)
    assert {c.id for c in app.config["CONNECTORS"]} == ALL_CONNECTORS
    assert {p.id for p in app.config["PROVIDERS"]} == ALL_CONNECTORS
    sched = app.config["SCAN_SCHEDULER"]
    assert sched._connectors is app.config["CONNECTORS"]
    assert sched._providers is app.config["PROVIDERS"]
    assert sched._worker is app.config["METADATA_WORKER"]


def test_create_app_wires_the_poller_to_the_watcher_and_steam_disk(tmp_path,
                                                                   monkeypatch):
    """The whole credential path — the watcher's active set, the steam
    creds out of connections.json, steam_id3(), and Steam's own cache — none of
    which any test executed before. Swap active_ids for `lambda: []` in
    server.py and this goes red."""
    from app import steam_local_stats
    from app.providers import steam as steam_provider

    connections_repo.save(tmp_path, "steam", {
        "connected": True, "api_key": "k", "steam_id": "76561197960278073"})
    app = _app(tmp_path)                      # owns tmp_path/library.db
    conn = db.connect(tmp_path / "library.db")
    games_repo.upsert_owned(conn, "steam", [OwnedGame("620", "Portal 2")])
    gid = games_repo.list_games(conn)[0]["id"]
    conn.close()
    seen = {}

    def fake_read_unlocks(root, appid, id3=None):
        seen["appid"], seen["id3"] = str(appid), id3
        return {"ACH_ONE": 1700000000, "ACH_TWO": 1700000001}

    monkeypatch.setattr(steam_local_stats, "read_unlocks", fake_read_unlocks)
    monkeypatch.setattr(steam_provider, "read_steam_root_from_registry",
                        lambda: "c:\\steam")

    class Watcher:
        def active_game_ids(self):
            return [gid]

    app.config["WATCHER"] = Watcher()
    app.config["ACHIEVEMENT_POLLER"].poll_once()

    assert seen.get("appid") == "620", "the poller never reached Steam's cache"
    assert str(seen.get("id3")) == "12345", \
        "the 17-digit steam_id was not turned into the id3 the file name uses"
    conn = db.connect(tmp_path / "library.db")
    rows = conn.execute("SELECT api_name FROM achievement_unlocks"
                        " WHERE game_id = ?", (gid,)).fetchall()
    assert sorted(r["api_name"] for r in rows) == ["ACH_ONE", "ACH_TWO"]


# --- 6. main() really starts the threads -------------------------------------

def test_main_starts_every_background_thread(tmp_path, monkeypatch):
    """`app/__main__.py:main()` was executed by no test at all. Remove any of
    the four .start() calls and nothing failed."""
    import app.__main__ as main_mod
    from app import config

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
    monkeypatch.setenv("UNILIB_DATA_DIR", str(tmp_path))
    config.ensure_data_layout(tmp_path)
    settings = config.load_settings(tmp_path)
    settings["port"] = free_port
    config.save_settings(tmp_path, settings)

    started, stopped = [], []

    class Stub:
        def __init__(self, name):
            self.name = name

        def start(self):
            started.append(self.name)

        def stop(self):
            stopped.append(self.name)

        def flush_all(self):
            pass

        def active_game_ids(self):
            return []

        def session_started_at(self, gid):
            return None

    real_create_app = main_mod.create_app

    def create_app_with_stubs(base):
        app = real_create_app(base)
        for key in ("WATCHER", "METADATA_WORKER", "SCAN_SCHEDULER",
                    "ACHIEVEMENT_POLLER"):
            app.config[key] = Stub(key)
        return app

    from tests.test_boot import FakeServer
    monkeypatch.setattr(main_mod, "create_app", create_app_with_stubs)
    monkeypatch.setattr(main_mod.waitress, "create_server", FakeServer)
    monkeypatch.setattr(main_mod.webbrowser, "open", lambda *a, **kw: None)
    monkeypatch.setattr("sys.argv", ["orbit", "--browser"])

    main_mod.main()

    assert sorted(started) == ["ACHIEVEMENT_POLLER", "METADATA_WORKER",
                               "SCAN_SCHEDULER", "WATCHER"]
    assert sorted(stopped) == ["ACHIEVEMENT_POLLER", "METADATA_WORKER",
                               "SCAN_SCHEDULER", "WATCHER"]


# --- 7. the back catalogue Steam already wrote to disk -----------------------

def test_the_poller_sweeps_the_whole_steam_back_catalogue_silently(tmp_path):
    """Measured on a real machine: hundreds of unlocks across dozens of games
    sat in Steam's own cache and orbit had read a few dozen of them, for 2
    games — because the local reader was only ever asked about a game that was
    RUNNING."""
    from app import notices
    from app.achievement_poll import AchievementPoller

    conn = make_conn(tmp_path)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("620", "Portal 2"),
                                            OwnedGame("9100044", "Pocket Comet")])
    games_repo.upsert_owned(conn, "gog", [OwnedGame("99", "Hades")])
    ids = {g["title"]: g["id"] for g in games_repo.list_games(conn)}
    conn.commit()

    disk = {"620": {"ACH_A": 1700000000, "ACH_B": 1700000001},
            "9100044": {"ACH_C": 1600000000}}
    poller = AchievementPoller(
        conn_factory=lambda: db.connect(tmp_path / "t.db"),
        active_ids=lambda: [],                       # nothing is running
        fetcher=lambda *a, **kw: {},
        creds=lambda: {},
        local_reader=lambda appid: disk.get(str(appid), {}))

    assert poller.sweep_local() == 3

    conn = db.connect(tmp_path / "t.db")
    rows = conn.execute("SELECT game_id, api_name, source, unlocked_at"
                        " FROM achievement_unlocks").fetchall()
    assert len(rows) == 3
    assert {r["source"] for r in rows} == {"steam_local"}
    assert all(r["game_id"] != ids["Hades"] for r in rows), \
        "a GOG row must never be asked about Steam progress"
    when = {r["api_name"]: r["unlocked_at"] for r in rows}
    assert when["ACH_C"].startswith("2020-09-13"), \
        "the real unlock time from the file was thrown away and stamped 'now'"
    assert notices.unseen(conn) == [], "a back catalogue is not hundreds of toasts"

    # idempotent: a second boot learns nothing and says nothing
    assert poller.sweep_local() == 0


def test_a_swept_game_still_announces_a_genuinely_new_unlock(tmp_path):
    """The sweep must not silence the toast the user actually wants."""
    from app import notices
    from app.achievement_poll import AchievementPoller

    conn = make_conn(tmp_path)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("620", "Portal 2")])
    gid = games_repo.list_games(conn)[0]["id"]
    conn.commit()

    disk = {"620": {"ACH_A": 1700000000}}
    poller = AchievementPoller(
        conn_factory=lambda: db.connect(tmp_path / "t.db"),
        active_ids=lambda: [gid],
        fetcher=lambda *a, **kw: {},
        creds=lambda: {},
        local_reader=lambda appid: disk.get(str(appid), {}),
        # News is judged by the unlock's own time against this session's
        # start (audit A-3), so the clock lives in the same era as the data.
        clock=lambda: 1700000500)
    poller.sweep_local()

    disk["620"]["ACH_NEW"] = 1700000900        # the user just unlocked one
    fired = poller.poll_once()
    assert fired == {gid: ["ACH_NEW"]}
    conn = db.connect(tmp_path / "t.db")
    assert [n["ref"] for n in notices.unseen(conn)] == [f"{gid}:ACH_NEW"]


def test_create_app_sweeps_on_the_poller_thread(tmp_path):
    """The sweep is worthless if nothing calls it."""
    import inspect
    from app.achievement_poll import AchievementPoller
    assert "sweep_local" in inspect.getsource(AchievementPoller._run), \
        "_run must sweep Steam's cache once before it starts polling"
