"""Launching games the correct way per provider.

Launcher-backed games (Steam, ...) go through their protocol URI so DRM
and the launcher's own bookkeeping work. Standalone games run directly.
Per-game `launch_args` are appended to a direct-exe launch, and named
`play_actions` (config tools, mod launchers) can be launched explicitly.
`sidekicks` are companion apps (Discord, mod managers, and the like) that
are started WITH the launch and, when asked, closed
again when the session ends.

Whatever goes wrong while starting something is a `GameLaunchError` with words
the user can read, never an `OSError` escaping as an HTTP 500.
"""
import json
import logging
import subprocess
import threading
import time
from pathlib import Path

from app import riot
from app.os_open import open_external

logger = logging.getLogger(__name__)

# game_id -> [Popen] of sidekicks orbit itself started (only these are ever
# closed; a Discord the user had open stayed untouched)
_SIDEKICKS: dict[int, list] = {}

# how long, in total, session end waits for the sidekicks it just terminated
SIDEKICK_EXIT_WAIT_SECS = 2.0


class GameLaunchError(Exception):
    pass


# ---- saying why a launch failed ---------------------------------------------------

_LAUNCHERS = (
    ("steam://", "Steam"),
    ("battlenet://", "Battle.net"),
    ("uplay://", "Ubisoft Connect"),
    ("com.epicgames.launcher://", "the Epic Games Launcher"),
    ("goggalaxy://", "GOG Galaxy"),
    ("shell:appsfolder", "the Xbox app"),
    ("ms-windows-store://", "the Microsoft Store"),
)

ERROR_ACCESS_DENIED = 5
ERROR_BAD_EXE_FORMAT = 193
ERROR_ELEVATION_REQUIRED = 740
ERROR_NO_ASSOCIATION = 1155
ERROR_CANCELLED = 1223


def _os_code(exc: OSError):
    return getattr(exc, "winerror", None) or exc.errno


def _launcher_name(uri: str) -> str | None:
    low = uri.lower()
    return next((name for prefix, name in _LAUNCHERS if low.startswith(prefix)), None)


def explain_os_error(exc: OSError, target: str, *, uri: bool = False) -> str:
    """What to tell the user when Windows refused to start `target`.

    A specific cause gets a specific sentence (and, where the cause is certain,
    what to do). Anything else says what Windows said — no guessed diagnosis."""
    code = _os_code(exc)
    shown = Path(target).name or target
    if uri:
        launcher = _launcher_name(target)
        if code == ERROR_NO_ASSOCIATION:
            who = launcher or "the launcher this game belongs to"
            return (f"Windows has nothing set up to open this game's link, so "
                    f"orbit can't start it through {who}. Install or repair "
                    f"{who}, then try again.")
        what = launcher or "the launcher"
        reason = exc.strerror or str(exc)
        return f"Windows couldn't open {what} to start this game: {reason}"
    if code == ERROR_CANCELLED:
        return f"The administrator prompt was cancelled, so {shown} wasn't started."
    if code == ERROR_ELEVATION_REQUIRED:
        return (f"{shown} needs administrator rights, and Windows wouldn't "
                "start it without them.")
    if isinstance(exc, PermissionError) or code == ERROR_ACCESS_DENIED:
        return f"Windows wouldn't let orbit start {shown} (access was denied)."
    if isinstance(exc, FileNotFoundError) or code in (2, 3):
        return f"Not found: {target} — re-link the game to its new location"
    if code == ERROR_BAD_EXE_FORMAT:
        return f"{shown} isn't a program Windows can run."
    return f"Windows couldn't start {shown}: {exc.strerror or exc}"


# ---- the double click --------------------------------------------------------------

class LaunchGuard:
    """A second Play for the same thing within a moment is the first one again.

    Two quick clicks on a direct-exe game started two processes. Launcher links
    don't need this (the launcher coalesces them); a spawn does."""

    def __init__(self, window: float = 3.0, clock=time.monotonic):
        self._window = window
        self._clock = clock
        self._last: dict = {}
        self._lock = threading.Lock()

    def allow(self, key) -> bool:
        now = self._clock()
        with self._lock:
            last = self._last.get(key)
            if last is not None and now - last < self._window:
                return False
            self._last[key] = now
            return True

    def forget(self, key) -> None:
        """The launch failed, so it did not start: a retry is not a double click."""
        with self._lock:
            self._last.pop(key, None)


# ---- sidekicks ----------------------------------------------------------------------

def _exe_running(target: Path, *, process_iter=None) -> bool:
    if process_iter is None:
        import psutil
        process_iter = lambda: psutil.process_iter(["exe"])  # noqa: E731
    want = str(target).lower()
    try:
        for proc in process_iter():
            if (proc.info.get("exe") or "").lower() == want:
                return True
    except Exception:
        logger.exception("sidekick running-check failed")
    return False


def start_sidekicks(game: dict, *, process_spawner=None,
                    process_iter=None) -> int:
    """Start the game's companion apps (skipping ones already running).
    Remembers what orbit spawned so close_sidekicks can end ONLY those."""
    process_spawner = process_spawner or subprocess.Popen
    try:
        kicks = json.loads(game.get("sidekicks") or "[]")
    except Exception:
        kicks = []
    started = 0
    for k in kicks:
        # test the TEXT: Path("") is `.`, a directory that exists, so an empty
        # target used to pass `exists()` and start Popen(["."]) on every launch
        raw = (k.get("target") or "").strip()
        if not raw:
            continue
        target = Path(raw)
        if not target.exists():
            continue
        if _exe_running(target, process_iter=process_iter):
            continue
        try:
            proc = process_spawner([str(target)], cwd=str(target.parent))
        except Exception:
            logger.exception("sidekick %s failed to start", target)
            continue
        if k.get("close_on_exit"):
            _SIDEKICKS.setdefault(game["id"], []).append(proc)
        started += 1
    return started


def close_sidekicks(game_id: int, *, wait: float | None = None) -> int:
    """Politely end the sidekicks orbit started for this game (session end).
    terminate() them all, then wait a short, bounded while for them to be gone
    (SIDEKICK_EXIT_WAIT_SECS in total, not each); never touches anything orbit
    didn't start."""
    procs = _SIDEKICKS.pop(game_id, [])
    closed = 0
    for proc in procs:
        try:
            proc.terminate()
            closed += 1
        except Exception:
            logger.debug("sidekick terminate failed", exc_info=True)
    deadline = time.monotonic() + (SIDEKICK_EXIT_WAIT_SECS if wait is None else wait)
    for proc in procs:
        try:
            proc.wait(timeout=max(0.0, deadline - time.monotonic()))
        except Exception:     # still running, or nothing to wait on — move on
            logger.debug("sidekick did not exit in time", exc_info=True)
    return closed


# ---- arguments --------------------------------------------------------------------

def _split_args(value) -> list[str]:
    """Split a launch-options string the way Windows does (CommandLineToArgvW).

    `shlex` in POSIX mode — what this used to be — treats a backslash as an
    escape, so `-savedir D:\\Saves\\one` reached the game as `D:Savesone`.
    On Windows a backslash is a path separator unless it sits in front of a
    double quote: 2n backslashes + quote = n backslashes and the quote toggles
    quoting; 2n+1 = n backslashes and a literal quote; inside quotes `""` is a
    literal quote. An unclosed quote takes the rest of the line."""
    text = str(value or "")
    args: list[str] = []
    cur: list[str] = []
    started = in_quotes = False          # started: an empty "" is still an argument
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            j = i
            while j < n and text[j] == "\\":
                j += 1
            run = j - i
            if j < n and text[j] == '"':
                cur.append("\\" * (run // 2))
                if run % 2:
                    cur.append('"')
                    j += 1
            else:
                cur.append("\\" * run)
            started, i = True, j
        elif c == '"':
            if in_quotes and i + 1 < n and text[i + 1] == '"':
                cur.append('"')
                i += 2
            else:
                in_quotes = not in_quotes
                i += 1
            started = True
        elif c in " \t" and not in_quotes:
            if started:
                args.append("".join(cur))
                cur, started = [], False
            i += 1
        else:
            cur.append(c)
            started = True
            i += 1
    if started:
        args.append("".join(cur))
    return args


# ---- launching ---------------------------------------------------------------------

def _open(uri_opener, target: str) -> None:
    try:
        uri_opener(target)
    except OSError as exc:
        raise GameLaunchError(explain_os_error(exc, target, uri=True)) from exc


def _spawn(process_spawner, uri_opener, argv: list[str], cwd: str) -> None:
    """Start a program. A refusal becomes a GameLaunchError — except WinError
    740 ("needs elevation"): CreateProcess cannot show the UAC prompt and
    ShellExecute can, so that one goes round again through the shell."""
    try:
        process_spawner(argv, cwd=cwd)
        return
    except OSError as exc:
        failure = exc
    if _os_code(failure) == ERROR_ELEVATION_REQUIRED:
        try:
            uri_opener(argv[0], arguments=subprocess.list2cmdline(argv[1:]), cwd=cwd)
            return
        except OSError as exc:
            failure = exc
    raise GameLaunchError(explain_os_error(failure, argv[0])) from failure


def launch_game(game: dict, *, action=None, uri_opener=None,
                process_spawner=None, guard: LaunchGuard | None = None,
                quiet=None) -> bool:
    """Start the game (or one of its play actions). Returns True when it started
    and False when `guard` recognised the click as a double click of one that
    just did; raises GameLaunchError, in plain words, when it could not."""
    uri_opener = uri_opener or open_external
    process_spawner = process_spawner or subprocess.Popen
    gid = game.get("id")

    def spawn(key, argv, cwd):
        """One spawn, behind the double-click guard when there is one."""
        guarded = guard is not None and gid is not None
        if guarded and not guard.allow((gid, key)):
            return False
        try:
            _spawn(process_spawner, uri_opener, argv, cwd)
        except Exception:        # whatever went wrong, it did not start
            if guarded:
                guard.forget((gid, key))
            raise
        return True

    # An explicit alternate play action (config tool, mod launcher, …).
    if action is not None:
        target = (action.get("target") or "").strip()
        if not target:
            raise GameLaunchError("This play action has no target.")
        if action.get("is_uri"):
            _open(uri_opener, target)
            return True
        target_path = Path(target)
        if not target_path.exists():
            raise GameLaunchError(
                f"Not found: {target} — re-link the game to its new location")
        return spawn(("action", target),
                     [str(target_path), *_split_args(action.get("args"))],
                     str(target_path.parent))

    # Default launch: provider URI if present, else the exe (+ launch_args).
    if game.get("launch_uri"):
        # Steam, when it is not running, is started -silent first
        # (app/launch_quiet.py); that never blocks the link below
        if quiet is not None:
            quiet.before(game["launch_uri"])
        _open(uri_opener, game["launch_uri"])
        return True

    exe = game.get("exe_path")
    if not exe:
        raise GameLaunchError("Game has neither a launch URI nor an exe path")
    exe_path = Path(exe)
    if not exe_path.exists():
        raise GameLaunchError(
            f"Executable not found: {exe} — re-link the game to its new location")

    # League of Legends / VALORANT error if you run their game exe directly —
    # they must be bootstrapped by the Riot Client. Route them through it.
    try:
        riot_cmd = riot.riot_launch_command(str(exe_path))
    except FileNotFoundError:
        raise GameLaunchError(
            "This game must be started through the Riot Client, which wasn't "
            "found near the game files. Open Riot Client once, then try again.")
    if riot_cmd:
        argv, cwd = riot_cmd
        return spawn("exe", argv, cwd)

    return spawn("exe", [str(exe_path), *_split_args(game.get("launch_args"))],
                 str(exe_path.parent))
