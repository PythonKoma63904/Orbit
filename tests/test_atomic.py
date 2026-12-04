"""`app.atomic` — the all-or-nothing write every small state file goes through.

settings.json, connections.json, the achievement cache and every downloaded
artwork file are written through here, from several waitress threads at once.
Two things have to hold or the user sees it on screen:

  * a write is ALL-OR-NOTHING — a failure half way leaves the previous file
    exactly as it was, and no `.tmp` litter in the data folder;
  * reads and writes of ONE file are serialized by ONE lock, and two different
    files never wait for each other (a per-path lock, not a global one — a
    global one would put every artwork download in a single queue).

The bug that created this module: a fixed temp name (`settings.json.tmp`)
shared by every thread, so the colour picker's rapid PUT /api/settings while
dragging made two writes clobber each other and surfaced as an error toast.
"""
import json
import os
import sys
import threading
import time
from pathlib import Path

import pytest

from app import atomic


# --- reading -----------------------------------------------------------------

def test_a_missing_file_returns_the_default_not_an_error(tmp_path):
    """Every caller reads before the file exists (first run). `None` by
    default, or whatever the caller wants to see instead."""
    missing = tmp_path / "settings.json"
    assert atomic.read_text(missing) is None
    assert atomic.read_text(missing, default="{}") == "{}"


def test_a_default_never_shadows_a_real_file(tmp_path):
    p = tmp_path / "settings.json"
    atomic.write_text(p, '{"port": 8756}')
    assert atomic.read_text(p, default="{}") == '{"port": 8756}'


def test_text_round_trips_as_utf8(tmp_path):
    """Game titles carry accents and CJK; a mismatched codec here would come
    back as mojibake in the library, or raise on the way out."""
    p = tmp_path / "connections.json"
    payload = json.dumps({"name": "Ōkami — Café 東方", "sign": "★"})
    atomic.write_text(p, payload)
    assert json.loads(atomic.read_text(p))["name"] == "Ōkami — Café 東方"
    assert p.read_text(encoding="utf-8") == payload


def test_write_bytes_writes_exactly_those_bytes(tmp_path):
    """Artwork goes through write_bytes — no newline translation, no encoding."""
    p = tmp_path / "cover.jpg"
    blob = bytes(range(256)) * 4
    atomic.write_bytes(p, blob)
    assert p.read_bytes() == blob


# --- all-or-nothing ----------------------------------------------------------

def test_a_failed_write_leaves_the_old_file_untouched(tmp_path, monkeypatch):
    """This is the whole point of the module. If the final os.replace fails
    (disk full, antivirus, a vanished folder) the user must still have the
    previous settings.json — not a truncated one, and not a data folder
    slowly filling with `settings.json.abc123.tmp` leftovers."""
    p = tmp_path / "settings.json"
    atomic.write_text(p, '{"port": 8756}')

    def boom(src, dst):
        raise OSError("no space left on device")

    monkeypatch.setattr(os, "replace", boom)
    with pytest.raises(OSError):
        atomic.write_text(p, '{"port": 9999}')
    monkeypatch.undo()

    assert p.read_text(encoding="utf-8") == '{"port": 8756}'
    assert [f.name for f in tmp_path.iterdir()] == ["settings.json"], \
        "a failed write left a temp file behind in the data folder"


def test_the_reader_never_sees_a_half_written_file(tmp_path):
    """Eight threads writing the same file while reading it back — the whole
    reason `os.replace` is used instead of opening the destination and
    writing into it. Every read must parse as one complete document, never a
    long payload with a short one's tail."""
    p = tmp_path / "settings.json"
    payloads = [json.dumps({"who": i, "pad": "x" * (i * 700)}) for i in range(8)]
    atomic.write_text(p, payloads[0])
    errors: list[Exception] = []

    def hammer(i):
        try:
            for _ in range(40):
                atomic.write_text(p, payloads[i])
                got = atomic.read_text(p)
                json.loads(got)             # torn file -> ValueError
                assert got in payloads, "read a mix of two writes"
        except Exception as exc:            # noqa: BLE001 - record, don't raise
            errors.append(exc)

    threads = [threading.Thread(target=hammer, args=(i,)) for i in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not errors, f"concurrent access corrupted the file: {errors[0]!r}"
    assert json.loads(p.read_text(encoding="utf-8"))["who"] in range(8)


# --- the lock is per path ----------------------------------------------------

def test_the_lock_is_per_path_and_it_really_locks(tmp_path):
    """Both halves of the contract, because each half alone is meaningless.

    A second write of the SAME file must wait (otherwise there is no
    serialization at all and the Windows os.replace race is back). A write of
    a DIFFERENT file must not wait — a single global lock would queue every
    artwork download behind whatever settings.json is doing.
    """
    a, b = tmp_path / "a.json", tmp_path / "b.json"
    atomic.write_text(a, "old")
    wrote_a, wrote_b = threading.Event(), threading.Event()

    with atomic._lock_for(a):
        threading.Thread(daemon=True, target=lambda: (
            atomic.write_text(b, "B"), wrote_b.set())).start()
        threading.Thread(daemon=True, target=lambda: (
            atomic.write_text(a, "A"), wrote_a.set())).start()

        assert wrote_b.wait(5), \
            "b.json waited for a.json's lock — that is one global lock"
        assert not wrote_a.wait(0.3), \
            "a second write of a.json did not wait for the lock at all"
        assert a.read_text(encoding="utf-8") == "old"

    assert wrote_a.wait(5)
    assert a.read_text(encoding="utf-8") == "A"


def test_two_spellings_of_one_path_share_one_lock(tmp_path, monkeypatch):
    """The lock is keyed by the normalised absolute path. Callers pass what
    they happen to hold — `settings_path(base)` here, a relative path there —
    and on Windows `D:\\x` and `d:\\X` are the same file. Two keys for one
    file means two locks, which means no lock."""
    monkeypatch.chdir(tmp_path)
    p = tmp_path / "settings.json"
    same = atomic._lock_for(p)
    assert atomic._lock_for(Path("settings.json")) is same
    assert atomic._lock_for(Path("./settings.json")) is same
    if sys.platform == "win32":
        assert atomic._lock_for(Path(str(p).upper())) is same
    assert atomic._lock_for(tmp_path / "other.json") is not same


# --- the Windows "someone else has it open" retry ----------------------------

def test_a_briefly_locked_destination_is_retried_not_raised(tmp_path,
                                                            monkeypatch):
    """WinError 32: os.replace fails while ANOTHER process holds the
    destination open — in practice that was the WebView2 renderer painting
    the very hero image being refreshed. It clears on its own, so a couple of
    short retries turn a traceback into a hiccup."""
    p = tmp_path / "hero.jpg"
    p.write_bytes(b"old")
    monkeypatch.setattr(atomic, "_RETRY_DELAYS", (0.0, 0.0, 0.0, 0.0))
    real_replace, attempts = os.replace, []

    def flaky(src, dst):
        attempts.append(1)
        if len(attempts) < 3:
            raise PermissionError(32, "used by another process")
        real_replace(src, dst)

    monkeypatch.setattr(os, "replace", flaky)
    atomic.write_bytes(p, b"new")
    monkeypatch.undo()

    assert len(attempts) == 3, "the replace was not retried"
    assert p.read_bytes() == b"new"


def test_a_permanently_locked_destination_still_raises(tmp_path, monkeypatch):
    """Retrying forever would hang a request thread. After the last delay the
    real error must surface — and the temp file must still be cleaned up."""
    p = tmp_path / "hero.jpg"
    p.write_bytes(b"old")
    monkeypatch.setattr(atomic, "_RETRY_DELAYS", (0.0, 0.0))

    def always_locked(src, dst):
        raise PermissionError(32, "used by another process")

    monkeypatch.setattr(os, "replace", always_locked)
    with pytest.raises(PermissionError):
        atomic.write_bytes(p, b"new")
    monkeypatch.undo()

    assert p.read_bytes() == b"old"
    assert [f.name for f in tmp_path.iterdir()] == ["hero.jpg"]


def test_the_retry_gives_up_in_a_bounded_time(tmp_path, monkeypatch):
    """The delays are a fixed short ladder, not an unbounded loop: a request
    thread parked on a locked file is a frozen UI."""
    assert sum(atomic._RETRY_DELAYS) < 2.0
    p = tmp_path / "hero.jpg"
    p.write_bytes(b"old")

    def always_locked(src, dst):
        raise PermissionError(32, "used by another process")

    monkeypatch.setattr(os, "replace", always_locked)
    started = time.monotonic()
    with pytest.raises(PermissionError):
        atomic.write_bytes(p, b"new")
    elapsed = time.monotonic() - started
    monkeypatch.undo()
    assert elapsed < 5.0, f"a locked file blocked the caller for {elapsed:.1f}s"
