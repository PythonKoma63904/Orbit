"""One orbit per library.

Autostart in the tray plus a desktop-icon double-click used to give two full
orbits — two playtime watchers, two schedulers refreshing one single-use token,
two trays. The first fix asked whatever listened on the configured port
whether it was orbit; the boot audit (RT-09) found four ways that still made
two, or none:

  * waitress sets SO_REUSEADDR, and on Windows that lets a SECOND server bind
    a port the first already holds, so two launches inside the probe→bind gap
    both found the port free and both became full orbits;
  * a live orbit too busy to answer within one 2-second try was taken for a
    hung one, and a second orbit booted beside it on a free port;
  * an orbit that was QUITTING still answered, so a quick relaunch handed over
    to it — and then it exited, leaving nothing open;
  * the second launch ran every background worker until it reached the probe.

So the decision is made FIRST in main(), before anything opens app.log,
touches the library or starts a thread:

1. A named mutex per data folder (`Local\\orbit-<hash>`): the OS answers "is
   another orbit running on THIS library?" atomically. Per folder, so a
   verification copy (UNILIB_DATA_DIR) or a test runs beside the real one.
2. Another orbit holds it: hand over — ask it, on the port it really serves
   (`orbit.port`, written once it is listening), whether it is a live orbit
   that isn't quitting; then show its window or forward the orbit:// link,
   and exit. Asked again for up to CLAIM_WAIT_SECS while waiting on the mutex:
   a busy orbit gets time to answer, a quitting one is waited out.
3. Only a holder that never answers in all that time is hung: this launch
   boots anyway (logged), as the old free-port fallback did.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import sys
import time
import urllib.request
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)

CLAIM_WAIT_SECS = 20.0     # how long a second launch tries to hand over
POLL_SECS = 0.5            # each try waits this long on the mutex first
PORT_FILE = "orbit.port"   # the port THE orbit serves on (installer reads it)

_WAIT_OBJECT_0, _WAIT_ABANDONED = 0x0, 0x80


def lock_name(base: Path) -> str:
    """The mutex for one library — its data folder, case-blind."""
    key = os.path.normcase(os.path.abspath(str(base)))
    return "Local\\orbit-" + hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]


class InstanceLock:
    """A named Windows mutex, owned by the thread that acquires it (main()'s).

    Abandoned ownership counts as acquired: an orbit that was killed releases
    nothing, and Windows hands the mutex to the next waiter. Off Windows there
    is no mutex and the lock is always free."""

    def __init__(self, name: str):
        self.name = name
        self._handle = None
        self._owned = False

    _k32 = None

    @classmethod
    def _kernel32(cls):
        if cls._k32 is None:
            import ctypes
            from ctypes import wintypes
            k32 = ctypes.WinDLL("kernel32", use_last_error=True)
            k32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL,
                                         wintypes.LPCWSTR]
            k32.CreateMutexW.restype = wintypes.HANDLE
            k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
            k32.WaitForSingleObject.restype = wintypes.DWORD
            k32.ReleaseMutex.argtypes = [wintypes.HANDLE]
            k32.CloseHandle.argtypes = [wintypes.HANDLE]
            cls._k32 = k32
        return cls._k32

    def acquire(self, timeout: float) -> bool:
        if sys.platform != "win32":
            self._owned = True
            return True
        k32 = self._kernel32()
        if self._handle is None:
            self._handle = k32.CreateMutexW(None, False, self.name)
            if not self._handle:
                raise OSError(f"could not create the mutex {self.name}")
        result = k32.WaitForSingleObject(self._handle, max(0, int(timeout * 1000)))
        self._owned = result in (_WAIT_OBJECT_0, _WAIT_ABANDONED)
        return self._owned

    def release(self) -> None:
        if self._handle is not None:
            k32 = self._kernel32()
            if self._owned:
                k32.ReleaseMutex(self._handle)
            k32.CloseHandle(self._handle)
        self._handle = None
        self._owned = False


# ---- the port THE orbit serves on ---------------------------------------------

def read_port(base: Path) -> int | None:
    try:
        port = int((Path(base) / PORT_FILE).read_text(encoding="utf-8").strip())
    except (OSError, ValueError):
        return None
    return port if 0 < port < 65536 else None


def write_port(base: Path, port: int) -> None:
    from app import atomic
    try:
        atomic.write_text(Path(base) / PORT_FILE, str(int(port)))
    except OSError:
        logger.exception("could not record the port orbit serves on")


def clear_port(base: Path, port: int) -> None:
    """Remove the port file at exit — only if it is still this orbit's."""
    if read_port(base) == port:
        try:
            (Path(base) / PORT_FILE).unlink()
        except OSError:
            pass


# ---- talking to the orbit that holds the library ------------------------------

def is_live_orbit(port: int, *, timeout: float = 2.0,
                  opener=urllib.request.urlopen) -> bool:
    """A live orbit answers /api/app as orbit — and not while it is quitting
    (a quitting one would accept the hand-over and then exit)."""
    try:
        with opener(f"http://127.0.0.1:{port}/api/app", timeout=timeout) as r:
            body = json.loads(r.read())
    except Exception:
        return False                    # hung, foreign, or not listening
    return body.get("app") == "orbit" and not body.get("quitting")


def activate_running(port: int, *, timeout: float = 2.0,
                     opener=urllib.request.urlopen) -> bool:
    """True = a live orbit answered on `port` and was told to show itself."""
    if not is_live_orbit(port, timeout=timeout, opener=opener):
        return False
    try:
        req = urllib.request.Request(
            f"http://127.0.0.1:{port}/api/window/show", method="POST")
        opener(req, timeout=timeout)
    except Exception:
        pass        # --browser mode has no window; still one running orbit
    return True


def hand_over(port: int, uri: str | None = None, *,
              opener=urllib.request.urlopen, forward=None) -> bool:
    """Give this launch to the running orbit: an orbit:// link is forwarded to
    it, a plain launch shows its window. True = it took it."""
    if not uri:
        return activate_running(port, opener=opener)
    if not is_live_orbit(port, opener=opener):
        return False
    if forward is None:
        from app.shortcuts import forward_uri_to_running as forward
    return bool(forward(uri, port))


# ---- the decision ------------------------------------------------------------

@dataclass
class Claim:
    """This process is THE orbit for its library (or boots as if it were)."""
    lock: InstanceLock | None
    waited: float = 0.0
    hung_holder: bool = False     # booted beside a holder that never answered

    def release(self) -> None:
        if self.lock is not None:
            self.lock.release()
            self.lock = None


def claim(base: Path, port, *, uri: str | None = None,
          wait: float = CLAIM_WAIT_SECS, lock: InstanceLock | None = None,
          handover=None, clock=time.monotonic) -> Claim | None:
    """Become the orbit for `base`, or hand this launch to the one that is.

    None = the running orbit took it (window shown / link forwarded) and this
    process should exit. `port` is the configured port, or a callable giving
    it — read only when another orbit has to be asked."""
    lock = lock or InstanceLock(lock_name(base))
    handover = handover or hand_over
    started = clock()
    first = True
    while True:
        if lock.acquire(0 if first else POLL_SECS):
            return Claim(lock, waited=clock() - started)
        first = False
        configured = port() if callable(port) else port
        try:
            if handover(read_port(base) or configured, uri):
                lock.release()
                return None
        except Exception:
            logger.debug("handing over to the running orbit failed", exc_info=True)
        if clock() - started >= wait:
            lock.release()
            return Claim(None, waited=clock() - started, hung_holder=True)
