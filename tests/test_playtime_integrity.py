"""Playtime is the user's most valuable data — these tests drive the REAL
wiring (server.py's session hook and heartbeat, __main__.main()'s boot and
shutdown, the game-detail route) rather than the watcher alone, which
tests/test_watcher.py covers with a fake clock."""
import json
import socket

from app import config, db
from app.db import games_repo
from app.playtime.watcher import PlaytimeWatcher
from app.providers.base import DetectedGame
from app.server import create_app
from tests.test_watcher import FakeClock, run

S, L = "2026-06-12T12:00:00+00:00", "2026-06-12T12:25:00+00:00"


def _app_with_a_game(tmp_path):
    app = create_app(tmp_path)
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", str(tmp_path / "P2"))])
    conn.close()
    return app


def _sessions(db_path):
    conn = db.connect(db_path)
    try:
        return [tuple(r) for r in conn.execute(
            "SELECT game_id, started_at, ended_at, duration_secs"
            " FROM play_sessions ORDER BY id")]
    finally:
        conn.close()


def _open_rows(db_path):
    conn = db.connect(db_path)
    try:
        return [tuple(r) for r in conn.execute(
            "SELECT game_id, started_at, last_seen, duration_secs"
            " FROM open_sessions")]
    finally:
        conn.close()


# --- RT-07: the hook commits, then something after the commit raises ---------

def test_a_broken_save_backup_setting_cannot_multiply_a_session(tmp_path):
    """The audit's case: `record_session` committed, then the save-backup step
    raised on a malformed setting; the watcher retried the raising hook and
    the SAME session was recorded again every 5 seconds — a one-hour session
    filed as six. Driven through the real hook and the real watcher."""
    app = _app_with_a_game(tmp_path)
    config.settings_path(tmp_path).write_text(
        json.dumps({"save_backup": {"keep": 5, "dest": 12}}), encoding="utf-8")
    clock, procs = FakeClock(), [str(tmp_path / "P2" / "portal2.exe")]
    watcher = PlaytimeWatcher(
        on_session_end=app.config["WATCHER"]._on_session_end,
        process_paths=lambda: list(procs), now=clock.now, mono=clock.mono)
    watcher.track(1, str(tmp_path / "P2"))
    watcher.tick()
    run(watcher, clock, 3600)
    procs.clear()
    run(watcher, clock, 15 * 60)
    rows = _sessions(app.config["DB_PATH"])
    assert [r[3] for r in rows] == [3600], rows
    conn = db.connect(app.config["DB_PATH"])
    assert games_repo.get_game(conn, 1)["total_playtime_secs"] == 3600
    conn.close()


def test_the_session_hook_cannot_raise_once_the_session_is_saved(tmp_path):
    """The other half of the same fix: the watcher retries a hook that raises,
    so once record_session has committed nothing after it may raise — the
    save backup is a courtesy, the session is the data."""
    app = _app_with_a_game(tmp_path)
    config.settings_path(tmp_path).write_text(
        json.dumps({"save_backup": {"keep": 5, "dest": 12}}), encoding="utf-8")
    app.config["WATCHER"]._on_session_end(1, S, L, 1500)     # must not raise
    assert _sessions(app.config["DB_PATH"]) == [(1, S, L, 1500)]


# --- RT-03: the heartbeat the server wires, and what main() does with it ------

def test_the_server_writes_the_watchers_heartbeat_to_disk(tmp_path):
    app = _app_with_a_game(tmp_path)
    app.config["WATCHER"]._on_heartbeat([(1, S, L, 1500)])
    assert _open_rows(app.config["DB_PATH"]) == [(1, S, L, 1500)]


def _run_main(tmp_path, monkeypatch, events, *, busy_port=False):
    """Run __main__.main() in --browser mode with its workers stubbed — the
    same harness as test_flow_wiring's — recording the shutdown order."""
    import app.__main__ as main_mod
    import app.discord_presence as presence_mod

    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        free_port = s.getsockname()[1]
    monkeypatch.setenv("UNILIB_DATA_DIR", str(tmp_path))
    config.ensure_data_layout(tmp_path)
    settings = config.load_settings(tmp_path)
    settings["port"] = free_port
    config.save_settings(tmp_path, settings)

    class Stub:
        def __init__(self, name):
            self.name = name

        def start(self):
            pass

        def stop(self):
            events.append(f"{self.name}.stop")

        def flush_all(self):
            events.append("WATCHER.flush_all")

        def active_game_ids(self):
            return []

        def session_started_at(self, gid):
            return None

    class Presence:
        def __init__(self, **kw):
            pass

        def start(self):
            pass

        def stop(self):
            events.append("presence.stop")

    real_create_app = main_mod.create_app

    def create_app_with_stubs(base):
        app = real_create_app(base)
        for key in ("WATCHER", "METADATA_WORKER", "SCAN_SCHEDULER",
                    "ACHIEVEMENT_POLLER"):
            app.config[key] = Stub(key)
        return app

    from tests.test_boot import FakeServer, other_orbit_holds
    monkeypatch.setattr(main_mod, "create_app", create_app_with_stubs)
    monkeypatch.setattr(presence_mod, "PresenceUpdater", Presence)
    monkeypatch.setattr(main_mod.waitress, "create_server", FakeServer)
    monkeypatch.setattr(main_mod.webbrowser, "open", lambda *a, **kw: None)
    monkeypatch.setattr("sys.argv", ["orbit", "--browser"])
    if not busy_port:
        main_mod.main()
        return
    # A live orbit holds this library (its mutex) and takes the hand-over.
    from app import single_instance
    monkeypatch.setattr(single_instance, "hand_over", lambda port, uri=None: True)
    with other_orbit_holds(tmp_path):
        main_mod.main()


def _seed_open_session(tmp_path):
    config.ensure_data_layout(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\P2")])
    games_repo.save_open_sessions(conn, [(1, S, L, 1500)])
    conn.close()


def test_main_saves_the_running_session_before_stopping_anything(tmp_path,
                                                                   monkeypatch):
    """flush_all ran after the presence updater and pad watcher had been
    stopped and joined — on a Windows logoff the process can be gone before
    that, with the evening still in memory. It is the first thing now."""
    events = []
    _run_main(tmp_path, monkeypatch, events)
    assert events and events[0] == "WATCHER.flush_all", events


def test_main_files_the_session_a_killed_orbit_left_open(tmp_path, monkeypatch):
    _seed_open_session(tmp_path)
    _run_main(tmp_path, monkeypatch, [])
    assert _sessions(tmp_path / "library.db") == [(1, S, L, 1500)]
    assert _open_rows(tmp_path / "library.db") == []


def test_a_second_orbit_leaves_the_running_ones_session_alone(tmp_path,
                                                               monkeypatch):
    """A desktop-icon double-click while orbit already runs in the tray boots a
    second copy far enough to find the first and hand over. Had it closed the
    open sessions on the way, it would have filed the RUNNING copy's evening
    at the minute of the double-click — and the real end, arriving later with
    the same start, would have been a duplicate."""
    _seed_open_session(tmp_path)
    _run_main(tmp_path, monkeypatch, [], busy_port=True)
    assert _sessions(tmp_path / "library.db") == []
    assert _open_rows(tmp_path / "library.db") == [(1, S, L, 1500)]


# --- PERS-18 + the activity feed --------------------------------------------

def test_the_game_page_counts_every_session_and_feeds_only_real_play(tmp_path):
    """The rail's "N sessions" was `sessions.length` of a LIMIT-50 list, and the
    activity feed printed a 0-second launcher hand-off as "Played for …"
    (a 0-second launch is not a day). The count is every launch —
    the same question as the Stats deck's "sessions logged" — the feed is
    sittings, through `games_repo.is_play`."""
    app = _app_with_a_game(tmp_path)
    conn = db.connect(app.config["DB_PATH"])
    for day in range(1, 31):
        for hour in (10, 20):
            games_repo.record_session(
                conn, 1, f"2026-06-{day:02d}T{hour}:00:00+00:00",
                f"2026-06-{day:02d}T{hour}:30:00+00:00", 1800)
    handoff = "2026-07-01T10:00:00+00:00"
    games_repo.record_session(conn, 1, handoff, handoff, 0)
    conn.close()

    body = app.test_client().get("/api/games/1").get_json()
    assert body["session_count"] == 61
    assert body["longest_session_secs"] == 1800
    assert all(s["duration_secs"] > 0 for s in body["sessions"]), \
        "a launcher hand-off is not a sitting"
    assert len(body["sessions"]) == 49
