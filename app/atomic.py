"""Concurrency-safe reads and writes for the app's small JSON state files.

A fixed temp name (e.g. settings.json.tmp) is NOT safe when two threads write
at once: they share the one temp file, so one thread's os.replace can hit a
temp another already moved (FileNotFoundError) or is still writing
(PermissionError on Windows). And on Windows os.replace briefly takes exclusive
access of the destination, so a *reader* opening the same file at that instant
gets PermissionError too. waitress serves the API on several threads, and the
Settings colour picker fires a rapid PUT /api/settings for each step as you
drag — which is exactly how those races surfaced on screen as an error.

The fix: route reads and writes for a given file through one per-path lock, so
access to a single file is serialized (different files never contend), and give
each write its own uniquely-named temp + atomic os.replace.
"""
from __future__ import annotations

import os
import tempfile
import threading
from pathlib import Path

_locks: dict[str, threading.Lock] = {}
_locks_guard = threading.Lock()


def _lock_for(path: Path) -> threading.Lock:
    key = os.path.normcase(os.path.abspath(str(path)))
    with _locks_guard:
        lock = _locks.get(key)
        if lock is None:
            lock = _locks[key] = threading.Lock()
        return lock


def read_text(path: Path, *, default: str | None = None,
              encoding: str = "utf-8") -> str | None:
    path = Path(path)
    with _lock_for(path):
        if not path.exists():
            return default
        return path.read_text(encoding=encoding)


def read_bytes(path: Path) -> bytes | None:
    """The file's bytes, or None when it isn't there — for a reader that has to
    decide the encoding itself (settings.json, which a person may have saved
    from PowerShell with a byte-order mark or as UTF-16)."""
    path = Path(path)
    with _lock_for(path):
        if not path.exists():
            return None
        return path.read_bytes()


def write_text(path: Path, text: str, encoding: str = "utf-8") -> None:
    write_bytes(path, text.encode(encoding))


def write_bytes(path: Path, data: bytes) -> None:
    path = Path(path)
    with _lock_for(path):
        fd, tmp = tempfile.mkstemp(dir=str(path.parent),
                                   prefix=path.name + ".", suffix=".tmp")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            _replace_with_retry(tmp, path)
        except BaseException:
            try:
                os.unlink(tmp)
            except OSError:
                pass
            raise


# Windows only: os.replace fails with WinError 32 while ANOTHER process holds
# the destination open, and the lock above cannot help — the other process is
# the WebView2 renderer with the picture on screen. It was hit on a hero
# just set as custom artwork, i.e. the file most likely to be visible
# at the moment it is refreshed. It is transient (the renderer closes the
# handle), so a few short retries turn a traceback into a hiccup.
_RETRY_DELAYS = (0.05, 0.15, 0.4, 1.0)


def _replace_with_retry(tmp: str, path: Path) -> None:
    import time
    for delay in _RETRY_DELAYS:
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(delay)
    os.replace(tmp, path)          # last go: let a real failure raise
