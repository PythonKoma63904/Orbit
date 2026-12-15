"""What became of a Play press — the launch-outcome detector.

After Play it answers exactly ONE of:

  started      a process from the game's folder has lived HANDOFF_MAX_SECS
               (the watcher's hand-off rule — a launcher stub never does), or
               was already running when the user pressed Play
  busy         Steam's own content log says it is updating the game
               (app/providers/steam_updates.py — the one reader of that log)
  no_launcher  the store launcher its link needs is not running at all
  signin       Steam is running and nobody is signed in (Steam's own
               ActiveProcess\\ActiveUser is 0)
  crashed      a process from the game's folder appeared, closed with a
               non-zero exit code inside the hand-off window, and nothing
               followed it
  nothing      none of the above by WINDOW_SECS: "didn't start, and orbit
               couldn't tell why" — never a made-up reason

Every answer is a fact orbit saw, in the launcher's own words where it has
some; there is no "probably". The words the user reads (and what to do next) are
derived ONCE, in `explain()`: couch shows them after it comes back to the
front, and the desktop's "Couldn't start <game>" dialog (`repair.js
launchFailed`) shows the same dict.

Nothing here acts on the PC: it lists processes, holds a query-only handle on
the game's own processes so it can read an exit code, and reads two Steam
facts. Tests inject all of it; the real loop runs only once __main__ starts it.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import namedtuple
from dataclasses import dataclass, field

from app.playtime.watcher import ABSENCE_TIMEOUT_SECS, HANDOFF_MAX_SECS, _norm

logger = logging.getLogger(__name__)

WINDOW_SECS = 120           # nothing by then -> an answer, never a blind wait
SUCCESSOR_SECS = ABSENCE_TIMEOUT_SECS   # a stub's game may follow it this long
BUSY_SECS = 15              # an update must be Steam's latest word this long
TICK_SECS = 1.0             # a crash on start often lives under a second or two
SLACK_SECS = 2.0            # process start times vs. our own clock
STILL_ACTIVE = 259

FAILED = ("busy", "no_launcher", "signin", "crashed", "nothing")

Proc = namedtuple("Proc", "pid exe name created")

LAUNCHER_NAMES = {"steam": "Steam", "epic": "the Epic Games Launcher",
                  "ubisoft": "Ubisoft Connect", "battlenet": "Battle.net"}


# ---- the real PC (read-only) ------------------------------------------------

def list_processes_real() -> list[Proc]:
    import psutil
    out = []
    for p in psutil.process_iter(["pid", "exe", "name", "create_time"]):
        i = p.info
        out.append(Proc(i.get("pid"), i.get("exe") or "",
                        (i.get("name") or "").lower(),
                        i.get("create_time") or 0.0))
    return out


def _kernel32():
    import ctypes
    from ctypes import wintypes
    k = ctypes.WinDLL("kernel32", use_last_error=True)   # its own prototypes
    k.OpenProcess.restype = wintypes.HANDLE
    k.OpenProcess.argtypes = (wintypes.DWORD, wintypes.BOOL, wintypes.DWORD)
    k.GetExitCodeProcess.argtypes = (wintypes.HANDLE,
                                     ctypes.POINTER(wintypes.DWORD))
    k.CloseHandle.argtypes = (wintypes.HANDLE,)
    return k


def open_process_real(pid):
    """A query-only handle that keeps the process's exit code readable after
    it is gone, or None."""
    return _kernel32().OpenProcess(0x1000 | 0x00100000, False, int(pid)) or None


def exit_code_real(handle):
    """The exit code, or None while it still runs / when unreadable."""
    import ctypes
    from ctypes import wintypes
    code = wintypes.DWORD()
    if not _kernel32().GetExitCodeProcess(handle, ctypes.byref(code)):
        return None
    return None if code.value == STILL_ACTIVE else code.value


def close_real(handle) -> None:
    _kernel32().CloseHandle(handle)


def steam_signed_in_real():
    """True/False from Steam's own ActiveUser (0 = nobody signed in), None
    when it can't be read. conftest answers None for every test."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Valve\Steam\ActiveProcess") as key:
            return bool(winreg.QueryValueEx(key, "ActiveUser")[0])
    except OSError:
        return None


# ---- the words: ONE derivation for couch and the desktop --------------------

def _code(code) -> str:
    return f"0x{code:08X}" if code >= 0x80000000 else str(code)


def explain(state: str, title: str, *, launcher: str | None = None,
            exit_code=None, secs=None, seen: bool = False,
            repairable: bool = False) -> dict:
    """{state, failed, message, next, repair, exit_code} — plain words, and
    what to do next. Every sentence states what orbit saw."""
    title = title or "The game"
    who = LAUNCHER_NAMES.get(launcher or "", "its launcher")
    msg, nxt, repair = "", "", False
    if state == "started":
        msg = f"{title} is running."
    elif state == "busy":
        msg = f"Steam is updating {title} before it can start."
        nxt = ("When the update is done, press Play again — Steam's "
               "Downloads page shows how long it takes.")
    elif state == "no_launcher":
        msg = f"{title} didn't start: {who} isn't running."
        nxt = f"Open {who}, then press Play again."
    elif state == "signin":
        msg = f"{title} didn't start: Steam is open, but nobody is signed in."
        nxt = "Sign in to Steam, then press Play again."
    elif state == "crashed":
        after = (f" {int(secs)} seconds after it started" if secs is not None
                 else "")
        msg = (f"{title} closed by itself{after} "
               f"(error code {_code(exit_code)}).")
        nxt = "Press Play to try again."
        repair = repairable
    else:
        msg = (f"{title} opened and closed again by itself, and orbit couldn't "
               "tell why." if seen else
               f"{title} didn't start, and orbit couldn't tell why.")
        nxt = (f"Press Play to try again, or start it from {who} to see its "
               "own message." if launcher else "Press Play to try again.")
    return {"state": state, "failed": state in FAILED, "message": msg,
            "next": nxt, "repair": repair,
            "exit_code": exit_code if state == "crashed" else None}


def _steam_busy(st, since=None) -> bool:
    """Steam's latest state line for the app says it is updating it (and not
    running it). With `since`, only a line written after that moment counts,
    and "queued behind another download" counts too."""
    if not st:
        return False
    flags = st.get("flags") or frozenset()
    if "App Running" in flags:
        return False
    if since is not None and st.get("at", 0) < since:
        return False
    if "Update Running" in flags:
        return True
    return since is not None and {"Update Required", "Update Queued"} <= flags


# ---- the detector -----------------------------------------------------------

@dataclass
class _Launch:
    game_id: int
    title: str
    folder: str                     # normalised install dir
    launcher: object | None         # launcher_close.Launcher, or None
    appid: str | None               # a Steam game's appid
    via: str | None
    repairable: bool
    t0: float                       # wall clock at Play
    m0: float                       # monotonic at Play
    handles: dict = field(default_factory=dict)   # pid -> handle | None
    first: dict = field(default_factory=dict)     # pid -> mono first seen
    codes: list = field(default_factory=list)     # exit codes, in order gone
    run_start: float | None = None
    run_secs: float | None = None
    gone_at: float | None = None
    seen: bool = False
    busy_since: float | None = None


class LaunchOutcomes:
    def __init__(self, *, processes=list_processes_real,
                 open_process=open_process_real, exit_code=exit_code_real,
                 close=close_real, steam_state=None,
                 steam_signed_in=lambda: steam_signed_in_real(),
                 on_outcome=None, mono=time.monotonic, wall=time.time,
                 tick_secs=TICK_SECS):
        self._processes = processes
        self._open = open_process
        self._exit_code = exit_code
        self._close = close
        self._steam_state = steam_state      # appid -> {"flags", "at"} | None
        self._signed_in = steam_signed_in
        self._on_outcome = on_outcome        # (game_id, outcome) -> None
        self._mono, self._wall = mono, wall
        self._tick_secs = tick_secs
        self._lock = threading.Lock()
        self._live: dict[int, _Launch] = {}
        self._results: dict[int, dict] = {}
        self._unread: dict | None = None
        self._wake = threading.Event()
        self._stop = threading.Event()
        self._thread = None

    # ---- what the routes ask ----

    def begin(self, game: dict, *, link=None, via=None,
              repairable=False) -> None:
        """Start watching what this Play press does. A game with no folder
        can't be watched, so it gets no answer at all (never a guess)."""
        from app.launcher_close import launcher_for
        gid = game["id"]
        launch = None
        if game.get("install_dir"):
            appid = (str(game.get("provider_game_id") or "")
                     if game.get("provider") == "steam" else "") or None
            launch = _Launch(
                gid, game.get("title") or "", _norm(game["install_dir"]),
                launcher_for(link), appid, via, repairable,
                self._wall(), self._mono())
        with self._lock:
            old = self._live.pop(gid, None)
            self._results.pop(gid, None)
            if launch is not None:
                self._live[gid] = launch
        if old is not None:
            self._drop_handles(old)
        if launch is not None:
            self._wake.set()

    def get(self, game_id: int) -> dict:
        with self._lock:
            if game_id in self._live:
                return {"game_id": game_id, "state": "watching",
                        "failed": False}
            return dict(self._results.get(game_id) or {"game_id": game_id,
                                                       "state": "none",
                                                       "failed": False})

    def take(self) -> dict:
        """The newest failed answer of a couch launch, handed over once."""
        with self._lock:
            out, self._unread = self._unread, None
            return out or {}

    # ---- the work ----

    def tick(self) -> None:
        with self._lock:
            live = list(self._live.values())
        if not live:
            return
        procs = self._processes()
        names = {p.name for p in procs}
        m = self._mono()
        done = []
        for launch in live:
            outcome = self._step(launch, procs, names, m)
            if outcome is not None:
                done.append((launch, outcome))
        for launch, outcome in done:
            with self._lock:
                if self._live.get(launch.game_id) is not launch:
                    continue                  # Play was pressed again meanwhile
                del self._live[launch.game_id]
                self._results[launch.game_id] = outcome
                if outcome["failed"] and launch.via == "couch":
                    self._unread = outcome
            self._drop_handles(launch)
            logger.info("launch of game %s: %s", launch.game_id,
                        outcome["state"])
            if self._on_outcome is not None:
                try:
                    self._on_outcome(launch.game_id, outcome)
                except Exception:
                    logger.exception("acting on a launch outcome failed")

    def _answer(self, launch: _Launch, state: str, **kw) -> dict:
        out = explain(state, launch.title,
                      launcher=launch.launcher.key if launch.launcher else None,
                      seen=launch.seen, repairable=launch.repairable, **kw)
        out.update(game_id=launch.game_id, title=launch.title)
        return out

    def _step(self, launch: _Launch, procs, names, m):
        mine = [p for p in procs if p.exe and
                p.exe.lower().startswith(launch.folder)]
        if any(p.created and p.created < launch.t0 - SLACK_SECS for p in mine):
            return self._answer(launch, "started")   # Play only focused it
        alive = {p.pid for p in mine}
        for p in mine:
            if p.pid not in launch.handles:
                launch.handles[p.pid] = self._safe(self._open, p.pid)
                launch.first[p.pid] = m
        for pid in [pid for pid in launch.handles if pid not in alive]:
            handle = launch.handles.pop(pid)
            launch.first.pop(pid, None)
            if handle is not None:
                launch.codes.append(self._safe(self._exit_code, handle))
                self._safe(self._close, handle)
        if mine:
            launch.seen = True
            launch.gone_at = None
            if launch.run_start is None:
                launch.run_start = m
            if m - launch.run_start >= HANDOFF_MAX_SECS:
                return self._answer(launch, "started")
        elif launch.run_start is not None:
            launch.run_secs = m - launch.run_start
            launch.run_start, launch.gone_at = None, m
        bad = [c for c in launch.codes if c not in (None, 0)]
        if (not mine and bad and launch.gone_at is not None
                and m - launch.gone_at >= SUCCESSOR_SECS):
            return self._answer(launch, "crashed", exit_code=bad[-1],
                                secs=launch.run_secs)
        st = (self._safe(self._steam_state, launch.appid)
              if launch.appid and self._steam_state else None)
        if not mine and _steam_busy(st, since=launch.t0 - SLACK_SECS):
            launch.busy_since = launch.busy_since or m
            if m - launch.busy_since >= BUSY_SECS:
                return self._answer(launch, "busy")
        else:
            launch.busy_since = None
        if m - launch.m0 < WINDOW_SECS or mine:
            return None
        # the window is over and nothing is running: the answer, in order of
        # what orbit can SEE
        if _steam_busy(st):
            return self._answer(launch, "busy")
        lc = launch.launcher
        if lc is not None and not (names & lc.roots):
            return self._answer(launch, "no_launcher")
        if lc is not None and lc.key == "steam" and \
                self._safe(self._signed_in) is False:
            return self._answer(launch, "signin")
        if bad:
            return self._answer(launch, "crashed", exit_code=bad[-1],
                                secs=launch.run_secs)
        return self._answer(launch, "nothing")

    @staticmethod
    def _safe(fn, *args):
        try:
            return fn(*args)
        except Exception:
            logger.debug("a launch-outcome read failed", exc_info=True)
            return None

    def _drop_handles(self, launch: _Launch) -> None:
        for handle in launch.handles.values():
            if handle is not None:
                self._safe(self._close, handle)
        launch.handles.clear()

    # ---- the loop: asleep (no process list at all) while nothing is pending

    def start(self) -> None:
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, daemon=True,
                                            name="launch-outcome")
            self._thread.start()

    def _run(self) -> None:
        while not self._stop.is_set():
            with self._lock:
                pending = bool(self._live)
            if not pending:
                self._wake.wait()
                self._wake.clear()
                continue
            try:
                self.tick()
            except Exception:
                logger.exception("the launch-outcome check failed")
            self._stop.wait(self._tick_secs)

    def stop(self) -> None:
        self._stop.set()
        self._wake.set()
