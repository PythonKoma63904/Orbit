"""The metadata worker's thread: one at a time, and a stop that means stopped.

A restore parks the worker (`stop()`), swaps the library, and starts it again.
`stop()` gave up after a 5-second join and FORGOT the thread; `start()` then
made a second one — and cleared the one stop flag both threads read, so the old
one never left. Two workers drained the queue side by side: twice the request
rate against IGDB/Steam, and a job holding the OLD library's game id able to
write into the library that had just been restored (audit RT-11,
worker_restart.py). These drive the real thread with a deliberately slow job.
"""
import threading
import time

import pytest

from app import db
from app.db import games_repo
from app.metadata.queue import MetadataWorker
from app.providers.base import DetectedGame


def _wait(predicate, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)
    return False


def _steam_games(tmp_path, n):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame(str(100 + i), f"G{i}", f"C:\\G{i}") for i in range(n)])
    ids = [g["id"] for g in games_repo.list_games(conn)]
    conn.close()
    return ids


def _slow_worker(tmp_path, job_secs, ran):
    """Every job (a controller-only fetch: no keys, no media) takes `job_secs`
    and records the thread it ran on."""
    def slow_fetch(appid):
        ran.append(threading.current_thread())
        time.sleep(job_secs)
        return None

    def media(*a, **k):
        return {}

    return MetadataWorker(tmp_path / "t.db", tmp_path, igdb_factory=lambda: None,
                          sgdb_factory=lambda: None, media=media,
                          min_interval=0, controller_fetch=slow_fetch)


_BEFORE: set = set()


def _workers_alive():
    """Worker threads THIS test started (another suite may have leaked one)."""
    return [t for t in threading.enumerate()
            if t.name == "metadata-worker" and t.is_alive()
            and t.ident not in _BEFORE]


@pytest.fixture(autouse=True)
def _note_threads_already_running():
    _BEFORE.clear()
    _BEFORE.update(t.ident for t in threading.enumerate())
    yield


def test_a_restart_during_a_slow_job_never_makes_a_second_worker(tmp_path):
    ids = _steam_games(tmp_path, 6)
    ran = []
    worker = _slow_worker(tmp_path, 0.6, ran)
    worker.enqueue(ids[:1], mode="controller")
    worker.start()
    try:
        assert _wait(lambda: ran), "the first job never started"
        assert worker.stop(timeout=0.1) is False, (
            "stop() must say so when the job in flight outlives the wait")
        worker.start()                           # what the restore's finally does
        worker.enqueue(ids[1:], mode="controller")
        assert _wait(lambda: len(ran) == 6, 10), f"{len(ran)} of 6 jobs ran"
        assert len(set(ran)) == 1, "jobs ran on more than one worker thread"
        assert len(_workers_alive()) <= 1
    finally:
        worker.stop(timeout=5)
    assert _wait(lambda: not _workers_alive(), 5)


def test_stop_waits_for_the_job_in_flight(tmp_path):
    """True from stop() is the promise the restore relies on: no job is
    running and none will start before start() — so nothing can write an old
    game id into the library it is about to swap in."""
    ids = _steam_games(tmp_path, 1)
    ran = []
    worker = _slow_worker(tmp_path, 0.4, ran)
    worker.enqueue(ids, mode="controller")
    worker.start()
    assert _wait(lambda: ran)
    assert worker.stop(timeout=5) is True
    assert worker.queue_state()["history"], "stop() returned before the job ended"
    assert not _workers_alive()


def test_a_stop_then_start_with_nothing_in_flight_still_works(tmp_path):
    """The ordinary restore: idle worker, stop, start, and the next job runs."""
    ids = _steam_games(tmp_path, 2)
    ran = []
    worker = _slow_worker(tmp_path, 0, ran)
    worker.start()
    assert worker.stop(timeout=5) is True
    worker.start()
    try:
        worker.enqueue(ids, mode="controller")
        assert _wait(lambda: len(ran) == 2), "the restarted worker ran nothing"
        assert len(_workers_alive()) == 1
    finally:
        worker.stop(timeout=5)


class _BusyWorker:
    """A worker whose job in flight outlives any wait — stop() answers False."""

    def __init__(self):
        self.calls = []

    def stop(self, timeout=5.0):
        self.calls.append(("stop", timeout))
        return False

    def start(self):
        self.calls.append(("start",))

    def discard_queued(self):
        self.calls.append(("discard",))
        return 0


def test_a_restore_never_swaps_under_a_job_still_writing(tmp_path):
    """The other half of RT-11: the restore stopped the worker, did not care
    whether it HAD stopped, and swapped the library under a job that went on
    to write its old game id into the restored one. If the job outlives the
    wait, nothing is changed and the user is told to try again; the worker carries
    on as before."""
    from app import backup
    from app.server import create_app
    from tests.test_backup import _seed, _titles

    base = tmp_path / "data"
    _seed(base)
    zip_path = backup.export_backup(base, tmp_path / "out")
    conn = db.connect(base / "library.db")
    conn.execute("UPDATE games SET title = 'Changed Since'")
    conn.commit()
    conn.close()
    app = create_app(base)
    busy = app.config["METADATA_WORKER"] = _BusyWorker()

    r = app.test_client().post("/api/backup/import", json={"path": str(zip_path)})
    assert r.status_code == 409, r.get_json()
    assert "Nothing was changed" in r.get_json()["error"]
    assert _titles(base) == ["Changed Since"], "the library was swapped anyway"
    assert ("discard",) not in busy.calls, "the queue was thrown away for nothing"
    assert busy.calls[-1] == ("start",), "the worker was left parked"


def test_start_twice_is_one_worker(tmp_path):
    ids = _steam_games(tmp_path, 1)
    ran = []
    worker = _slow_worker(tmp_path, 0, ran)
    worker.start()
    worker.start()
    try:
        worker.enqueue(ids, mode="controller")
        assert _wait(lambda: ran)
        assert len(_workers_alive()) == 1
    finally:
        worker.stop(timeout=5)
