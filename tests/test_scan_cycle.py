"""The scan cycle: one at a time, never fatal, never half a result.

Audit findings PS-08, PS-12 and PS-19 (repros `l_scheduler_thread_dies` and
`m_overlapping_scans`):

* A tray "Scan", the schedule, a click on Scan and a click on Sync all could run
  at once — two refreshes of one single-use refresh token (the loser flagged
  `needs_reconnect` on a login that was fine) and two inserts of one new game.
* One failed settings read, or an interval typed as words, ended the scheduler
  thread for the rest of the session — with nothing in the log but the traceback.
* A launcher whose reader raised anything but `ProviderError` aborted the scan of
  every launcher after it.
"""
import logging
import threading

from app import db, scan_service
from app.db import games_repo
from app.providers.base import DetectedGame, ProviderError
from app.scheduler import ScanScheduler


def make_db(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    conn.close()
    return tmp_path / "t.db"


class Provider:
    display_name = "Fake"

    def __init__(self, pid, games=(), error=None, on_detect=None):
        self.id = pid
        self._games = list(games)
        self._error = error
        self._on_detect = on_detect

    def detect_installed(self):
        if self._on_detect:
            self._on_detect()
        if self._error:
            raise self._error
        return self._games


class Worker:
    def enqueue(self, ids, forced_igdb_id=None):
        pass

    def enqueue_unmatched(self, respect_strikes=False):
        pass

    def enqueue_coop_missing(self):
        return 0


def scheduler(tmp_path, providers, loader=None, **kw):
    return ScanScheduler(
        make_db(tmp_path), tmp_path, providers, [], Worker(), lambda: False,
        settings_loader=loader or (lambda: {"auto_scan": {}, "scan_roots": []}), **kw)


# --- PS-19: one launcher failing is that launcher's problem ---------------------------

def test_a_launcher_that_raises_anything_does_not_stop_the_rest(tmp_path, caplog):
    conn = db.connect(make_db(tmp_path))
    with caplog.at_level(logging.ERROR):
        res = scan_service.scan_installed(conn, [
            Provider("gog", error=PermissionError(5, "Access is denied")),
            Provider("steam", [DetectedGame("1", "Portal", "C:\\P")])])
    assert "error" in res["gog"]
    assert res["steam"]["added"] == 1
    assert any("gog" in r.getMessage() for r in caplog.records)   # and it was logged


def test_a_provider_error_still_reports_its_own_message(tmp_path):
    conn = db.connect(make_db(tmp_path))
    res = scan_service.scan_installed(conn, [Provider("epic", error=ProviderError("boom"))])
    assert res["epic"] == {"error": "boom"}


def test_an_unexpected_failure_does_not_blame_the_user_or_give_advice(tmp_path):
    """A catch-all that cannot tell causes apart may not name one."""
    conn = db.connect(make_db(tmp_path))
    res = scan_service.scan_installed(conn, [Provider("gog", error=OSError("x"))])
    text = res["gog"]["error"].lower()
    assert "reconnect" not in text and "try" not in text


# --- PS-08: one cycle at a time ---------------------------------------------------------

def test_a_second_cycle_while_one_runs_is_folded_into_it(tmp_path):
    entered, release = threading.Event(), threading.Event()
    calls = []

    def hold():
        calls.append(1)
        entered.set()
        release.wait(10)

    sched = scheduler(tmp_path, [Provider("steam", on_detect=hold)])
    first = {}
    t = threading.Thread(target=lambda: first.update(sched.run_once()))
    t.start()
    assert entered.wait(5)

    second = sched.run_once()                       # the tray click, mid-cycle

    assert second == {"skipped": "a scan is already running"}
    release.set()
    t.join(10)
    assert "scan" in first and len(calls) == 1      # the second never detected


def test_the_next_cycle_runs_once_the_first_is_done(tmp_path):
    sched = scheduler(tmp_path, [Provider("steam", [DetectedGame("1", "Portal", "C:\\P")])])
    assert "scan" in sched.run_once()
    assert "scan" in sched.run_once()


def test_a_cycle_that_raises_still_lets_the_next_one_run(tmp_path):
    state = {"boom": True}

    def loader():
        if state["boom"]:
            raise PermissionError(13, "settings.json briefly locked")
        return {"auto_scan": {}, "scan_roots": []}

    sched = scheduler(tmp_path, [Provider("steam")], loader=loader)
    try:
        sched.run_once()
    except PermissionError:
        pass
    state["boom"] = False
    assert "scan" in sched.run_once()               # the lock was let go


def test_scans_of_launchers_never_overlap(tmp_path):
    """The schedule and a click on Scan: both detect, one after the other."""
    inside, worst, gate = [0], [0], threading.Lock()

    def detect():
        with gate:
            inside[0] += 1
            worst[0] = max(worst[0], inside[0])
        threading.Event().wait(0.05)
        with gate:
            inside[0] -= 1

    path = make_db(tmp_path)
    results = []

    def one():
        conn = db.connect(path)
        results.append(scan_service.scan_installed(
            conn, [Provider("steam", [DetectedGame("1", "Portal", "C:\\P")],
                            on_detect=detect)]))
        conn.close()

    ts = [threading.Thread(target=one) for _ in range(3)]
    for t in ts:
        t.start()
    for t in ts:
        t.join(20)
    assert worst[0] == 1
    assert sorted(r["steam"]["added"] for r in results) == [0, 0, 1]
    assert games_repo.list_games(db.connect(path))[0]["title"] == "Portal"


# --- PS-12: the loop outlives its own hiccups ---------------------------------------------

class FakeStop:
    """An Event whose waits return at once: `stops_after` waits, then 'stopped'."""

    def __init__(self, stops_after, during_first_wait=lambda: None):
        self.waits, self._after, self._during = [], stops_after, during_first_wait

    def wait(self, timeout=None):
        self.waits.append(timeout)
        if len(self.waits) == 1:
            self._during()
        return len(self.waits) >= self._after

    def is_set(self):
        return len(self.waits) >= self._after

    def set(self):
        self._after = 0

    def clear(self):
        pass


def test_one_failed_settings_read_does_not_end_auto_scan(tmp_path):
    reads = {"n": 0}

    def loader():
        reads["n"] += 1
        if reads["n"] == 2:
            raise PermissionError(13, "settings.json briefly locked")
        return {"auto_scan": {"on_start": False, "interval_hours": 1}, "scan_roots": []}

    sched = scheduler(tmp_path, [Provider("steam")], loader=loader)
    sched._stop = FakeStop(stops_after=3)
    sched._run()                                    # must return, not raise
    assert len(sched._stop.waits) == 3              # it kept looping past the failure


def test_an_interval_typed_as_words_means_off_not_a_dead_thread(tmp_path):
    sched = scheduler(tmp_path, [Provider("steam")],
                      loader=lambda: {"auto_scan": {"interval_hours": "twice a day"}})
    sched._stop = FakeStop(stops_after=2)
    sched._run()
    assert sched._stop.waits == [60, 60]            # idle re-check, no scan
    assert sched._interval_hours() == 0


def test_an_interval_that_is_a_number_in_a_string_still_counts(tmp_path):
    sched = scheduler(tmp_path, [], loader=lambda: {"auto_scan": {"interval_hours": "6"}})
    assert sched._interval_hours() == 6


def test_a_malformed_auto_scan_block_is_treated_as_empty(tmp_path):
    sched = scheduler(tmp_path, [], loader=lambda: {"auto_scan": ["on_start"]})
    assert sched._interval_hours() == 0


def test_switching_the_interval_off_during_a_long_wait_stops_the_next_scan(tmp_path):
    settings = {"interval_hours": 6}
    sched = scheduler(tmp_path, [Provider("steam")],
                      loader=lambda: {"auto_scan": dict(settings)})
    ran = []
    sched.run_once = lambda: ran.append(1) or {}
    # the user turns it off while the scheduler sleeps its six hours
    sched._stop = FakeStop(stops_after=2,
                           during_first_wait=lambda: settings.update(interval_hours=0))
    sched._run()
    assert sched._stop.waits[0] == 6 * 3600
    assert ran == []                                # the stale 6 was not trusted


def test_the_interval_still_runs_a_cycle_when_it_is_on(tmp_path):
    sched = scheduler(tmp_path, [Provider("steam")],
                      loader=lambda: {"auto_scan": {"interval_hours": 1}})
    ran = []
    sched.run_once = lambda **kw: ran.append(1) or {}
    sched._stop = FakeStop(stops_after=2)
    sched._run()
    assert ran == [1]


def test_on_start_failing_does_not_stop_the_interval_loop(tmp_path):
    state = {"n": 0}

    def loader():
        state["n"] += 1
        if state["n"] == 1:
            raise OSError("first read fails")
        return {"auto_scan": {"interval_hours": 0}}

    sched = scheduler(tmp_path, [Provider("steam")], loader=loader)
    sched._stop = FakeStop(stops_after=2)
    sched._run()
    assert len(sched._stop.waits) == 2


def test_an_absurd_interval_is_capped_to_what_a_wait_can_hold(tmp_path):
    """`Event.wait` refuses a timeout beyond threading.TIMEOUT_MAX; the
    OverflowError used to be retried every minute for the whole session."""
    from app import scheduler
    for typed, want in ((100000, scheduler.MAX_INTERVAL_HOURS),
                        ("inf", scheduler.MAX_INTERVAL_HOURS),
                        ("nan", 0), (-5, 0), (0.5, 0.5)):
        sched = scheduler_with(tmp_path, typed)
        assert sched._interval_hours() == want, typed
    assert scheduler.MAX_INTERVAL_HOURS * 3600 <= threading.TIMEOUT_MAX


def scheduler_with(tmp_path, interval):
    return scheduler(tmp_path, [], loader=lambda: {"auto_scan": {"interval_hours": interval}})
