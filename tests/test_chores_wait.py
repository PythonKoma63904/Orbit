"""orbit's own chores wait while the user plays.

Every few hours orbit scans by itself: it walks the launchers' folders, syncs
the accounts, checks prices, queues art and measures install sizes (a large one
can be 155 GB). None of it asked whether a game was running. Now the
automatic cycle waits while a game is REALLY played — seen for
HANDOFF_MAX_SECS, the hand-off rule, so a launcher stub holds nothing — and
catches up QUIET_AFTER_SECS after the game was last seen. Playtime itself
never waits, and a Scan the user presses runs at once.
"""
import threading

from app import db, storage
from app.playtime.watcher import (HANDOFF_MAX_SECS, POLL_INTERVAL_SECS,
                                  QUIET_AFTER_SECS)
from app.scheduler import ScanScheduler
from tests.test_watcher import FakeClock, make_watcher, run

GAME_DIR = "C:\\Games\\Foo"
GAME_EXE = "C:\\Games\\Foo\\foo.exe"


# --- the watcher's answer: may chores run? ----------------------------------

def test_chores_may_run_before_anything_was_played():
    watcher = make_watcher([], FakeClock(), [])
    assert watcher.secs_since_play() is None
    assert watcher.chores_may_run()


def test_a_game_really_played_holds_chores_until_a_minute_after_it_was_last_seen():
    clock, ended, procs = FakeClock(), [], []
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME_DIR)
    procs.append(GAME_EXE)
    watcher.tick()
    # young: it may still be a launcher stub, so nothing is held for it yet
    assert watcher.chores_may_run()
    run(watcher, clock, HANDOFF_MAX_SECS)
    assert watcher.secs_since_play() == 0
    assert not watcher.chores_may_run()
    run(watcher, clock, 3600)                          # an hour of play
    assert not watcher.chores_may_run()

    procs.clear()                                      # the user quits
    run(watcher, clock, QUIET_AFTER_SECS - POLL_INTERVAL_SECS)
    assert ended, "the session is filed long before chores resume"
    assert not watcher.chores_may_run(), "chores resumed the moment the user quit"
    run(watcher, clock, 2 * POLL_INTERVAL_SECS)
    assert watcher.chores_may_run(), "chores never caught up after the game"


def test_a_launcher_stub_never_holds_chores():
    """Riot/Ubisoft/EA: the exe hands over to its store client and exits in
    seconds. That is not play, so nothing waits for it."""
    clock, ended, procs = FakeClock(), [], []
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME_DIR)
    procs.append(GAME_EXE)
    run(watcher, clock, 10)
    procs.clear()
    for _ in range(40):
        clock.advance(POLL_INTERVAL_SECS)
        watcher.tick()
        assert watcher.chores_may_run()


# --- the scan cycle ------------------------------------------------------------

def _db(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    conn.close()
    return tmp_path / "t.db"


class _Provider:
    id, display_name = "fake", "Fake"

    def __init__(self, log):
        self._log = log

    def detect_installed(self):
        self._log.append("scan")
        return []


class _Worker:
    def __init__(self, log):
        self._log = log

    def enqueue(self, ids, forced_igdb_id=None):
        pass

    def enqueue_unmatched(self, respect_strikes=False):
        self._log.append("art")

    def enqueue_coop_missing(self):
        return 0


def _scheduler(tmp_path, log, quiet):
    return ScanScheduler(
        _db(tmp_path), tmp_path, [_Provider(log)], [], _Worker(log),
        has_keys=lambda: True,
        settings_loader=lambda: {"auto_scan": {}, "scan_roots": []},
        quiet=quiet, hold_poll=0)


def _answers(log, *values):
    """A `quiet` that answers `values` in turn (then True), logging each."""
    it = iter(values)

    def quiet():
        v = next(it, True)
        log.append("quiet" if v else "playing")
        return v
    return quiet


def test_the_automatic_cycle_waits_until_the_game_is_over(tmp_path, monkeypatch):
    log = []
    monkeypatch.setattr(storage, "measure_missing",
                        lambda conn, **kw: log.append("sizes") or 0)
    sched = _scheduler(tmp_path, log, _answers(log, False, False, False))
    sched.run_once(wait_for_play=True)
    assert log[:4] == ["playing", "playing", "playing", "quiet"]
    for chore in ("scan", "sizes", "art"):
        assert chore in log and log.index(chore) > 3, chore


def test_a_game_started_mid_cycle_holds_what_is_left(tmp_path, monkeypatch):
    log = []
    monkeypatch.setattr(storage, "measure_missing",
                        lambda conn, **kw: log.append("sizes") or 0)
    # quiet when the cycle starts and the scan runs; then the user launches a game
    sched = _scheduler(tmp_path, log, _answers(log, True, True, *[False] * 6))
    sched.run_once(wait_for_play=True)
    assert log.index("scan") < log.index("playing")
    last_playing = len(log) - 1 - log[::-1].index("playing")
    assert log.index("sizes") > last_playing
    assert log.index("art") > last_playing


def test_copying_the_launchers_art_waits_out_a_game_started_after_the_scan(
        tmp_path, monkeypatch):
    """The day-one art copy is the cycle's biggest disk job (~83 MB on the first
    run). It sat between the scan / account sync and the next `hold()`, so a game
    the user launched while the sync talked to the network got the copy under it."""
    from app import local_art
    log = []
    monkeypatch.setattr(storage, "measure_missing",
                        lambda conn, **kw: log.append("sizes") or 0)
    monkeypatch.setattr(local_art, "fill_from_providers",
                        lambda conn, base, providers: log.append("local_art") or 0)
    # quiet when the cycle starts; the user launches a game right after the scan
    sched = _scheduler(tmp_path, log, _answers(log, True, *[False] * 4))
    sched.run_once(wait_for_play=True)
    last_playing = len(log) - 1 - log[::-1].index("playing")
    assert log.index("scan") < log.index("playing")
    assert log.index("local_art") > last_playing, log


def test_quitting_during_the_early_access_check_is_not_logged_as_a_failure(
        tmp_path, caplog):
    """Its own `hold()` raises `_Stopped` when orbit quits mid-wait; a plain
    `except Exception` around the step logged that as "Early Access check
    failed" with a traceback, and the cycle only stopped at the NEXT hold."""
    from app import scheduler as sched_mod
    log = []

    def check(conn, hold):
        log.append("early_access")
        raise sched_mod._Stopped()

    sched = ScanScheduler(
        _db(tmp_path), tmp_path, [_Provider(log)], [], _Worker(log),
        has_keys=lambda: True,
        settings_loader=lambda: {"auto_scan": {}, "scan_roots": []},
        quiet=lambda: True, hold_poll=0, early_access_check=check)
    with caplog.at_level("INFO", logger=sched_mod.logger.name):
        out = sched.run_once(wait_for_play=True)
    assert "early_access" in log
    assert out == {"stopped": True}
    assert "Early Access check failed" not in caplog.text
    assert "sizes" not in log and "art" not in log, "the cycle ran on after quitting"


def test_the_size_walk_waits_between_games(tmp_path):
    """A 155 GB folder walk must not START while the user plays: the walk asks
    before every game, not once for the whole list."""
    conn = db.connect(_db(tmp_path))
    for i, folder in enumerate(("C:\\G\\one", "C:\\G\\two"), start=1):
        conn.execute("INSERT INTO games (id, provider, provider_game_id, title,"
                     " sort_title, added_at, updated_at, installed, install_dir)"
                     " VALUES (?, 'steam', ?, ?, ?, '2026-01-01', '2026-01-01',"
                     " 1, ?)", (i, str(i), f"Game {i}", f"game {i}", folder))
    conn.commit()
    log = []
    storage.measure_missing(conn, sizer=lambda d: log.append(d) or 1,
                            hold=lambda: log.append("hold"))
    assert log == ["hold", "C:\\G\\one", "hold", "C:\\G\\two"]


def test_a_scan_the_user_presses_never_waits(tmp_path, monkeypatch):
    log = []
    monkeypatch.setattr(storage, "measure_missing",
                        lambda conn, **kw: log.append("sizes") or 0)
    sched = _scheduler(tmp_path, log, _answers(log, *[False] * 50))
    sched.run_once()                                  # the tray's Scan
    assert "playing" not in log and "scan" in log and "sizes" in log


def test_quitting_orbit_while_a_cycle_waits_ends_it_without_running_it(tmp_path):
    log = []
    sched = _scheduler(tmp_path, log, lambda: False)   # a game that never ends
    sched._hold_poll = 0.01
    out = {}
    t = threading.Thread(target=lambda: out.update(sched.run_once(
        wait_for_play=True)))
    t.start()
    sched.stop()
    t.join(5)
    assert not t.is_alive(), "a held cycle kept orbit from quitting"
    assert "scan" not in log
    assert out.get("stopped")


def test_the_scheduler_loop_is_the_one_that_waits(tmp_path):
    """The schedule's own runs pass wait_for_play — not just a method nobody
    calls with it."""
    calls = []
    sched = _scheduler(tmp_path, [], lambda: True)
    sched.run_once = lambda **kw: calls.append(kw) or {}
    sched._safe_run()
    assert calls == [{"wait_for_play": True}]


def test_the_app_wires_the_watcher_into_the_scheduler(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path)
    sched, watcher = app.config["SCAN_SCHEDULER"], app.config["WATCHER"]
    assert sched._quiet == watcher.chores_may_run
