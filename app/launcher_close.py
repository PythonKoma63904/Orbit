"""Close the launcher orbit had to open, a minute after the game.

Starting an Epic, Ubisoft or Battle.net game (optionally Steam) through its
link starts the store's launcher when it isn't running — and then it stays,
in the tray, for the rest of the day. So orbit remembers, at the moment it
opens the link, whether that launcher was ALREADY running; if it was not,
orbit started it, and a minute after the game's session ends orbit closes it.

What may be touched, and only that:
  * a launcher whose main process was created between orbit's launch and the
    end of the game — never one that ran before, never one opened after
    the game, never anything picked by its name alone;
  * the processes of that launcher's own tree that are the launcher's own
    (`own`) — a helper it keeps that is not a game (`leave`, Battle.net's
    Agent, which restarts Battle.net when killed) stays, and anything else in
    the tree means something is still running under it (a game the user started
    from the launcher itself), so nothing is touched at all;
  * not while the window in front belongs to it (the user is using it now), not
    while a game launched through it runs or is starting again, and not if
    the user unticks its box meanwhile.
Epic, Ubisoft and Battle.net have no polite quit: they are ended the way Task
Manager does (TerminateProcess, children first). Steam is asked:
`steam://exit`.

Built UNARMED by create_app — it decides but acts on nothing — and armed by
__main__ (`arm()`), like the workers it starts: no test or screenshot server
can end a process.
"""
from __future__ import annotations

import logging
import threading
import time
from collections import namedtuple
from dataclasses import dataclass, field

import psutil

from app import config

logger = logging.getLogger(__name__)

CLOSE_AFTER_SECS = 60       # "a minute after the game ends"
_SLACK_SECS = 2.0           # process start times vs. our own clock

Proc = namedtuple("Proc", "pid ppid name created")


@dataclass(frozen=True)
class Launcher:
    key: str                    # its tick in settings.close_launchers
    schemes: tuple              # the launch links that start it
    roots: frozenset            # its main program(s)
    own: frozenset              # its own processes: ended with it
    leave: frozenset = frozenset()   # its helpers that are not games: left alone
    polite: str | None = None   # a link that asks it to quit, if it has one


LAUNCHERS = (
    Launcher(
        "epic", ("com.epicgames.launcher://",),
        roots=frozenset({"epicgameslauncher.exe"}),
        own=frozenset({"epicgameslauncher.exe", "epicwebhelper.exe",
                       "crashreportclient.exe", "epicgamesupdater.exe",
                       "unrealcefsubprocess.exe"}),
        leave=frozenset({"epiconlineservicesuserhelper.exe",
                         "epiconlineserviceshost.exe",
                         "eosoverlayrenderer-win64-shipping.exe",
                         "eosoverlayrenderer-win32-shipping.exe"})),
    Launcher(
        "ubisoft", ("uplay://",),
        roots=frozenset({"ubisoftconnect.exe", "upc.exe"}),
        own=frozenset({"ubisoftconnect.exe", "upc.exe", "uplaywebcore.exe",
                       "uplaycrashreporter.exe", "ubisoftgamelauncher.exe",
                       "ubisoftgamelauncher64.exe"})),
    Launcher(
        "battlenet", ("battlenet://",),
        roots=frozenset({"battle.net.exe", "battle.net launcher.exe"}),
        own=frozenset({"battle.net.exe", "battle.net launcher.exe",
                       "blizzarderror.exe", "gamesessionmonitor.exe",
                       "battlenet.overlay.runtime.exe",
                       "blizzardbrowser.exe"}),
        leave=frozenset({"agent.exe"})),
    Launcher(
        "steam", ("steam://",),
        roots=frozenset({"steam.exe"}),
        own=frozenset({"steam.exe", "steamwebhelper.exe", "steamservice.exe",
                       "gameoverlayui.exe", "gameoverlayui64.exe",
                       "steamerrorreporter.exe", "steamerrorreporter64.exe",
                       "fossilize-replay.exe", "fossilize-replay64.exe",
                       "steam_monitor.exe", "streaming_client.exe",
                       "steamsysinfo.exe", "x64launcher.exe", "x86launcher.exe",
                       "gldriverquery.exe", "gldriverquery64.exe",
                       "vulkandriverquery.exe", "vulkandriverquery64.exe"}),
        polite="steam://exit"),
)


def launcher_for(uri) -> Launcher | None:
    """The store launcher a launch link starts, or None."""
    low = (uri or "").strip().lower()
    return next((lc for lc in LAUNCHERS
                 if any(low.startswith(s) for s in lc.schemes)), None)


def _name(p: Proc) -> str:
    return (p.name or "").lower()


# ---- the real PC (only ever called once __main__ armed the closer) ----------

def _list_processes_real() -> list[Proc]:
    out = []
    for p in psutil.process_iter(["pid", "ppid", "name", "create_time"]):
        info = p.info
        out.append(Proc(info.get("pid"), info.get("ppid"),
                        info.get("name") or "", info.get("create_time") or 0.0))
    return out


def _end_process_real(p: Proc) -> bool:
    return _end_if_same(p, psutil.Process)


def _end_if_same(p: Proc, process_factory) -> bool:
    """End ONE process the way Task Manager does — if it is still the process
    that was decided on (Windows reuses a PID once its process is gone)."""
    try:
        proc = process_factory(p.pid)
        if abs(proc.create_time() - p.created) > 0.5:
            return False
        proc.terminate()
        return True
    except psutil.Error:
        return False


def _ask_to_quit_real(link: str) -> None:
    from app.os_open import open_external
    open_external(link)


def _foreground_pid_real() -> int | None:
    try:
        import ctypes
        import ctypes.wintypes as wt
        user32 = ctypes.windll.user32
        user32.GetForegroundWindow.restype = ctypes.c_void_p
        hwnd = user32.GetForegroundWindow()
        if not hwnd:
            return None
        pid = wt.DWORD()
        user32.GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
        return int(pid.value) or None
    except Exception:
        return None


def _schedule_real(secs, fn) -> None:
    timer = threading.Timer(secs, fn)
    timer.daemon = True
    timer.name = "launcher-close"
    timer.start()


# ---- the decisions ---------------------------------------------------------

@dataclass
class _Opened:
    """A launcher orbit's own launch started."""
    launcher: Launcher
    since: float                                   # just before orbit's launch
    games: set = field(default_factory=set)        # launched through it
    pending: set = field(default_factory=set)      # ...whose session hasn't ended
    last_end: float | None = None                  # the latest session end


class LauncherCloser:
    def __init__(self, *, settings, active_game_ids, list_processes=None,
                 now=time.time, foreground_pid=None, schedule=None,
                 end_process=None, ask_to_quit=None):
        self._settings = settings
        self._active = active_game_ids
        self._list = list_processes or _list_processes_real
        self._now = now
        self._fg = foreground_pid or _foreground_pid_real
        self._schedule = schedule or _schedule_real
        self._end = end_process          # None = unarmed
        self._ask = ask_to_quit
        self._opened: dict[str, _Opened] = {}
        self._lock = threading.Lock()

    @property
    def armed(self) -> bool:
        return self._end is not None and self._ask is not None

    def arm(self) -> None:
        """Let it act on this PC (__main__ only)."""
        self._end = self._end or _end_process_real
        self._ask = self._ask or _ask_to_quit_real

    def _ticked(self, lc: Launcher) -> bool:
        try:
            ticks = self._settings().get("close_launchers") or {}
        except Exception:
            return False
        default = config.DEFAULT_SETTINGS["close_launchers"].get(lc.key, False)
        return bool(ticks.get(lc.key, default))

    def before_launch(self, game_id: int, uri) -> None:
        """Called by the launch route right BEFORE it opens `uri`: is the
        launcher it starts already running, or will orbit start it?"""
        if not self.armed:
            return
        lc = launcher_for(uri)
        if lc is None or not self._ticked(lc):
            return
        try:
            procs = self._list()
        except Exception:
            logger.debug("listing processes before a launch failed",
                         exc_info=True)
            return
        with self._lock:
            rec = self._opened.get(lc.key)
            if rec is not None and self._roots(rec, procs, until=None):
                rec.games.add(game_id)          # still the one orbit started
                rec.pending.add(game_id)
                return
            self._opened.pop(lc.key, None)      # that one is gone
            if any(_name(p) in lc.roots for p in procs):
                return                          # already running, not ours
            self._opened[lc.key] = _Opened(
                lc, since=self._now() - _SLACK_SECS, games={game_id},
                pending={game_id})

    def launch_failed(self, game_id: int) -> None:
        """The link never opened: whatever starts next was not orbit's doing."""
        with self._lock:
            for key, rec in list(self._opened.items()):
                rec.pending.discard(game_id)
                if rec.last_end is None and not rec.pending:
                    del self._opened[key]

    def on_session_end(self, game_id: int) -> None:
        """The watcher filed a session (server.end_session): if the game went
        through a launcher orbit started, look again in a minute."""
        if not self.armed:
            return
        hit = False
        with self._lock:
            for rec in self._opened.values():
                if game_id in rec.games:
                    rec.pending.discard(game_id)
                    rec.last_end = self._now()
                    hit = True
        if hit:
            self._schedule(CLOSE_AFTER_SECS, self.close_due)

    def close_due(self) -> None:
        """Close every launcher whose minute is up (the timer's job)."""
        now = self._now()
        try:
            active = set(self._active() or [])
        except Exception:
            return
        due = []
        with self._lock:
            for key, rec in list(self._opened.items()):
                if (rec.pending or rec.last_end is None
                        or now - rec.last_end < CLOSE_AFTER_SECS - 1
                        or active & rec.games):
                    continue        # still in use, or a later end re-armed it
                del self._opened[key]           # one attempt, whatever happens
                due.append(rec)
        for rec in due:
            try:
                self._close(rec)
            except Exception:
                logger.exception("closing %s after the game failed",
                                 rec.launcher.key)

    # ---- one launcher ----

    def _roots(self, rec: _Opened, procs, until) -> list[Proc]:
        """The launcher's main processes orbit's launch created: started after
        orbit's launch and (once the game is over) before its end."""
        return sorted(
            (p for p in procs if _name(p) in rec.launcher.roots
             and p.created >= rec.since
             and (until is None or p.created <= until + _SLACK_SECS)),
            key=lambda p: p.created)

    @staticmethod
    def _tree(roots, procs) -> list[tuple[int, Proc]]:
        """(depth, process) for the roots and everything under them. A
        process is only a child if it is younger than its parent: Windows
        reuses the id of a parent that is gone."""
        by_pid = {p.pid: p for p in procs}
        children: dict[int, list[Proc]] = {}
        for p in procs:
            parent = by_pid.get(p.ppid)
            if parent is not None and p.pid != p.ppid \
                    and p.created >= parent.created:
                children.setdefault(parent.pid, []).append(p)
        tree, seen = [], set()

        def walk(p, depth):
            for c in children.get(p.pid, []):
                if c.pid not in seen:
                    seen.add(c.pid)
                    tree.append((depth, c))
                    walk(c, depth + 1)
        for r in roots:
            if r.pid not in seen:
                seen.add(r.pid)
                tree.append((0, r))
                walk(r, 1)
        return tree

    def _close(self, rec: _Opened) -> None:
        lc = rec.launcher
        if not self._ticked(lc):
            return
        procs = self._list()
        roots = self._roots(rec, procs, until=rec.last_end)
        if not roots:
            return                          # the user closed it already
        tree = self._tree(roots, procs)
        strangers = sorted({_name(p) for _, p in tree} - lc.own - lc.leave)
        if strangers:
            logger.info("leaving %s open: %s still runs under it", lc.key,
                        ", ".join(strangers))
            return
        if self._fg() in {p.pid for _, p in tree}:
            logger.info("leaving %s open: the user is using it", lc.key)
            return
        if lc.polite:
            logger.info("asking %s to quit — orbit opened it for a game",
                        lc.key)
            self._ask(lc.polite)
            return
        ending = [p for _, p in sorted(tree, key=lambda dp: (-dp[0], -dp[1].created))
                  if _name(p) in lc.own]
        ended = sum(1 for p in ending if self._end(p))
        logger.info("closed %s (%d of %d processes) — orbit opened it for a "
                    "game that ended a minute ago", lc.key, ended, len(ending))
