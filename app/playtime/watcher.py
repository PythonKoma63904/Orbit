"""Playtime tracking.

After a game is launched we watch the process list for any process whose
exe path lives inside the game's install directory. This also catches
games started indirectly (Steam spawns the game process, not us).

Two clocks: ``time.monotonic`` MEASURES a session, the wall clock only LABELS
it (started_at / ended_at). The wall clock can be set back mid-session, which
used to write a negative session that was then subtracted from the game's
total. A session's length only ever comes from real sightings of the game's
process — never from a timer, a grace window or a sleeping PC.
"""
from __future__ import annotations

import logging
import sqlite3
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone

import psutil

POLL_INTERVAL_SECS = 5
# How long after Play the game's own process may take to appear: a Steam
# patch, a store client's login, League's lobby before its first match. Two
# minutes abandoned all of those without a word.
FIRST_SIGHT_TIMEOUT_SECS = 30 * 60
ABSENCE_TIMEOUT_SECS = 20       # a session ends after this long without the process
# A sighting shorter than this that vanishes may be a launcher stub handing
# the launch to its store client (Riot, Ubisoft, EA): it is held, not filed,
# while the real game is awaited — and the session starts when the GAME does.
HANDOFF_MAX_SECS = 60
# How long a game stays watched after a stub vanished or a session ended, so
# the real exe, a self-restart or League's next match is still recorded.
GRACE_SECS = 10 * 60
# Ticks are POLL_INTERVAL_SECS apart. A longer gap between two of them means
# the PC slept (or the process was frozen): nothing was seen in it, so none of
# it is play — the session ends at its last sighting and a new one starts.
SLEEP_GAP_SECS = 3 * POLL_INTERVAL_SECS
HEARTBEAT_SECS = 60             # open sessions are written to disk this often
# orbit's own chores (the scan cycle, install-size walks, closing a launcher it
# started) stay out of a game's way: they wait while one is REALLY played — seen
# for HANDOFF_MAX_SECS, which a launcher stub never is — and for this long after
# it was last seen, so they catch up about a minute after the user quits.
QUIET_AFTER_SECS = 60
MAX_SAVE_ATTEMPTS = 8           # a failing save is retried with back-off, then dropped
RETRY_MAX_SECS = 10 * 60

logger = logging.getLogger(__name__)


def default_process_paths() -> list[str]:
    paths = []
    for proc in psutil.process_iter(["exe"]):
        exe = proc.info.get("exe")
        if exe:
            paths.append(exe)
    return paths


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _iso(moment: datetime) -> str:
    return moment.isoformat(timespec="seconds")


def _norm(path: str) -> str:
    # trailing separator so /games/foo never swallows /games/foobar; use the
    # path's own separator style (a POSIX dir must not get a backslash, or
    # Linux playtime never matches a single process)
    sep = "/" if "/" in path and "\\" not in path else "\\"
    return path.lower().rstrip("\\/") + sep


def _suffix(kind: str) -> tuple:
    """A client session carries its kind as a fifth field; a game session is
    the four fields it always was."""
    return () if kind == "game" else (kind,)


@dataclass
class _Tracking:
    game_id: int
    install_dir: str            # normalized: lowercase, single trailing separator
    watch_until: float          # monotonic: stop watching after this if nothing is open
    started_at: datetime | None = None   # the open session's first sighting (label)
    start_mono: float = 0.0
    seen_at: datetime | None = None      # its latest sighting (label)
    seen_mono: float = 0.0
    held: bool = False          # a stub that vanished: awaiting the real game
    kind: str = "game"          # "game", or "client": the game OPEN at all

    def duration(self) -> int:
        return max(0, round(self.seen_mono - self.start_mono))


@dataclass
class _Closed:
    """A session that has ended and is on its way to disk."""
    game_id: int
    started_at: str
    ended_at: str
    duration: int
    kind: str = "game"
    attempts: int = 0
    next_try: float = 0.0

    def args(self) -> tuple:
        return (self.game_id, self.started_at, self.ended_at, self.duration,
                *_suffix(self.kind))


class PlaytimeWatcher:
    """Turns process sightings into play sessions.

    on_session_end(game_id, started_at_iso, ended_at_iso, duration_secs)
    is called from the watcher thread whenever a session closes.
    on_heartbeat([(game_id, started_at_iso, last_seen_iso, duration_secs)])
    is called once a minute with every open session, so a session survives
    orbit being killed (server.py writes them to `open_sessions`).

    A game tracked with a `client_dir` (League of Legends: its lobby lives one
    folder above the match) is watched twice: its own sessions as above, and
    "client" sessions — any process under client_dir, the match included —
    which reach both hooks with a fifth field, "client". The client stream
    never makes the game "active" (a lobby is not playing), but while it is
    open the game's own stream stays watched, so the next match is recorded
    however long the queue took.
    """

    def __init__(self, on_session_end, process_paths=default_process_paths,
                 now=_utc_now, mono=time.monotonic, on_heartbeat=None):
        self._on_session_end = on_session_end
        self._on_heartbeat = on_heartbeat
        self._process_paths = process_paths
        self._now = now
        self._mono = mono
        self._tracked: dict[tuple[int, str], _Tracking] = {}
        self._unsaved: list[_Closed] = []
        self._last_tick: tuple[datetime, float] | None = None
        self._last_beat: float | None = None
        self._last_play: float | None = None   # mono: a game last seen REALLY played
        self._lock = threading.Lock()
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def track(self, game_id: int, install_dir: str,
              client_dir: str | None = None) -> None:
        until = self._mono() + FIRST_SIGHT_TIMEOUT_SECS
        dirs = [("game", install_dir)] + ([("client", client_dir)] if client_dir else [])
        with self._lock:
            for kind, folder in dirs:
                normalized = _norm(folder)
                live = self._tracked.get((game_id, kind))
                if live is not None and live.started_at is not None:
                    # Already playing (or a stub is awaiting its game):
                    # pressing Play again (or a play-action / mod launcher)
                    # just focuses the running game, so keep the session —
                    # replacing it used to file a four-hour evening as twenty
                    # minutes.
                    live.install_dir = normalized
                    live.watch_until = max(live.watch_until, until)
                    continue
                self._tracked[(game_id, kind)] = _Tracking(
                    game_id=game_id, install_dir=normalized, watch_until=until,
                    kind=kind)

    def active_game_ids(self) -> list[int]:
        with self._lock:
            return [t.game_id for t in self._tracked.values()
                    if t.kind == "game" and t.started_at is not None
                    and not t.held]

    def open_game_ids(self) -> list[int]:
        """Every game with a session open right now, of ANY kind — a launcher
        stub still awaiting its game and a client lobby included.
        `active_game_ids` answers "what is being played"; this answers "would
        ending Windows now cut a session short?", which the couch power menu
        asks before it sleeps, restarts or shuts the PC down."""
        with self._lock:
            return list(dict.fromkeys(t.game_id for t in self._tracked.values()
                                      if t.started_at is not None))

    def session_started_at(self, game_id: int):
        """When the running session began (UTC), or None. Read by the tray's
        "● Playing: X — 2 h 14 min" line."""
        with self._lock:
            live = self._tracked.get((game_id, "game"))
            return live.started_at if live and not live.held else None

    def session_secs(self, game_id: int) -> int | None:
        """How long the running session has been SEEN (first to latest
        sighting), or None when there is none — the same measure the hand-off
        rule uses. A session that has lived HANDOFF_MAX_SECS can no longer be
        held as a launcher stub, so it is a game really being played: the
        wallpaper follower waits for that instead of flashing a stub's art."""
        with self._lock:
            live = self._tracked.get((game_id, "game"))
            if live is None or live.started_at is None or live.held:
                return None
            return live.duration()

    def secs_since_play(self) -> float | None:
        """0 while a game is REALLY being played (a session seen for at least
        HANDOFF_MAX_SECS — the hand-off rule), else the seconds since one was
        last seen, or None when none has been this run."""
        with self._lock:
            if any(self._really_played(t) for t in self._tracked.values()):
                return 0.0
            if self._last_play is None:
                return None
            return max(0.0, self._mono() - self._last_play)

    def chores_may_run(self) -> bool:
        """May orbit's own background chores run now? Not while a game is
        really played, nor for QUIET_AFTER_SECS after it was last seen.
        Playtime itself never asks this: it is never held."""
        since = self.secs_since_play()
        return since is None or since >= QUIET_AFTER_SECS

    @staticmethod
    def _really_played(t: "_Tracking") -> bool:
        return (t.kind == "game" and t.started_at is not None and not t.held
                and t.duration() >= HANDOFF_MAX_SECS)

    def tick(self) -> None:
        """One polling pass. Public so tests can drive it without threads."""
        now, m = self._now(), self._mono()
        try:
            self._retry_unsaved(m)
            # Nothing is being watched, so there is nothing a process list
            # could tell us. Without this the loop ran psutil.process_iter
            # every 5 s forever — ~17,000 full enumerations a day, each opening
            # a handle per process, answering a question nobody asked.
            with self._lock:
                watching = bool(self._tracked)
            if watching:
                self._poll(now, m)
        finally:
            # Stamped AFTER the work: a slow session-end hook (it copies a save
            # backup on this thread) is the app working, not the PC sleeping.
            self._last_tick = (self._now(), self._mono())

    def _slept(self, now: datetime, m: float) -> bool:
        if self._last_tick is None:
            return False
        wall, mono = self._last_tick
        # Both clocks: whether QueryPerformanceCounter counts a suspend is not
        # something to depend on, and a clock set BACK gives a negative gap.
        return (m - mono > SLEEP_GAP_SECS
                or (now - wall).total_seconds() > SLEEP_GAP_SECS)

    def _poll(self, now: datetime, m: float) -> None:
        slept = self._slept(now, m)
        paths = [p.lower() for p in self._process_paths()]
        closed: list[_Closed] = []
        with self._lock:
            running_now = {key: any(p.startswith(t.install_dir) for p in paths)
                           for key, t in self._tracked.items()}
            for (gid, kind), up in running_now.items():
                game = self._tracked.get((gid, "game"))
                if kind == "client" and up and game is not None:
                    # the client is open: the next match may be a long queue away
                    game.watch_until = max(game.watch_until, m + GRACE_SECS)
            for key, t in list(self._tracked.items()):
                running = running_now[key]
                if t.started_at is not None and slept:
                    closed.append(self._close(t, m))
                if running:
                    if t.started_at is None or t.held:
                        # The first sighting — or the game itself arriving
                        # after its launcher stub: the session starts HERE, so
                        # the store client's login/patch time is never play.
                        t.started_at, t.start_mono, t.held = now, m, False
                    t.seen_at, t.seen_mono = now, m
                    if self._really_played(t):
                        self._last_play = m
                elif t.started_at is None:
                    if m > t.watch_until:
                        del self._tracked[key]            # nothing came (back)
                elif t.held:
                    if m > max(t.watch_until, t.seen_mono + GRACE_SECS):
                        # The game never arrived: file the hand-off as what it
                        # was — a launch, at the stub's own sighting.
                        closed.append(self._close(t, m))
                        del self._tracked[key]
                elif m - t.seen_mono > ABSENCE_TIMEOUT_SECS:
                    if t.seen_mono - t.start_mono < HANDOFF_MAX_SECS:
                        t.held = True
                    else:
                        closed.append(self._close(t, m))
            beat = self._due_heartbeat(m)
        for c in closed:
            self._save(c, m)
        if beat:
            try:
                self._on_heartbeat(beat)
            except Exception as exc:
                logger.warning("writing the playtime heartbeat failed: %s", exc)

    def _close(self, t: _Tracking, m: float) -> _Closed:
        """End t's open session at its last sighting; t stays watched for
        GRACE_SECS in case the game comes back. Call with the lock held."""
        c = _Closed(t.game_id, _iso(t.started_at), _iso(t.seen_at), t.duration(),
                    kind=t.kind)
        t.started_at = t.seen_at = None
        t.held = False
        t.watch_until = m + GRACE_SECS
        return c

    def _due_heartbeat(self, m: float) -> list[tuple] | None:
        """Every open session, once a minute (call with the lock held)."""
        if self._on_heartbeat is None or (
                self._last_beat is not None
                and m - self._last_beat < HEARTBEAT_SECS):
            return None
        rows = [(t.game_id, _iso(t.started_at), _iso(t.seen_at), t.duration(),
                 *_suffix(t.kind))
                for t in self._tracked.values() if t.started_at is not None]
        if rows:
            self._last_beat = m
        return rows or None

    def _save(self, c: _Closed, m: float, retry: bool = True) -> None:
        """Persist one closed session. A failing write is retried with
        back-off — not every tick forever (716 attempts and 716 tracebacks an
        hour when the game's row had been deleted)."""
        try:
            self._on_session_end(*c.args())
            return
        except sqlite3.IntegrityError as exc:
            # Permanent: the game's row is gone (deleted mid-session).
            logger.warning("dropped the %ss session for game %s — it can't be "
                           "saved: %s", c.duration, c.game_id, exc)
            return
        except Exception as exc:
            c.attempts += 1
            if not retry:
                logger.exception("saving the session for game %s failed",
                                 c.game_id)
                return
            if c.attempts >= MAX_SAVE_ATTEMPTS:
                logger.error("gave up saving the %ss session for game %s after "
                             "%d attempts: %s", c.duration, c.game_id,
                             c.attempts, exc)
                return
            if c.attempts == 1:
                logger.exception("saving the session for game %s failed — "
                                 "retrying", c.game_id)
            else:
                logger.warning("saving the session for game %s failed again "
                               "(attempt %d): %s", c.game_id, c.attempts, exc)
        c.next_try = m + min(POLL_INTERVAL_SECS * 2 ** c.attempts, RETRY_MAX_SECS)
        with self._lock:
            self._unsaved.append(c)

    def _retry_unsaved(self, m: float) -> None:
        with self._lock:
            due = [c for c in self._unsaved if c.next_try <= m]
            self._unsaved = [c for c in self._unsaved if c.next_try > m]
        for c in due:
            self._save(c, m)

    def flush_all(self) -> None:
        """Close every open session at its LAST SIGHTING (app shutdown) — not
        at the moment the app went away, which invented the minutes between."""
        m = self._mono()
        with self._lock:
            closing = [self._close(t, m) for t in self._tracked.values()
                       if t.started_at is not None]
            self._tracked.clear()
            closing += self._unsaved
            self._unsaved = []
        for c in closing:
            # no retry here: the app is going away (the heartbeat row is still
            # on disk for the next start). One bad write must still not swallow
            # the other games' minutes or escape into main()'s finally.
            self._save(c, m, retry=False)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="playtime-watcher")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop_event.wait(POLL_INTERVAL_SECS):
            try:
                self.tick()
            except Exception:
                logger.exception("playtime tick failed")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None
