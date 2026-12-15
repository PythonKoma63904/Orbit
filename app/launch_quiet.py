"""Start a store launcher's game without the launcher's window coming forward.

Steam only: a `steam://rungameid/<id>` link with Steam NOT running makes Steam
show its main window. So orbit starts `steam.exe -silent` (tray only) first and
then sends the same link. With Steam running, nothing changes. Epic already
carries `silent=true` in its link (app/providers/epic.py).

Fail-soft in one direction only: any failure here leaves the link to go out
exactly as it does today. The real process start and the real running-check
are module functions looked up at call time, so tests/conftest.py can make
the real start raise (a test must never start Steam).
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)

STEAM_LINK_PREFIX = "steam://rungameid/"


def is_steam_link(link) -> bool:
    return isinstance(link, str) and link.lower().startswith(STEAM_LINK_PREFIX)


def _steam_exe_real() -> Path | None:
    from app.providers.steam import read_steam_root_from_registry
    root = read_steam_root_from_registry()
    if root is None:
        return None
    exe = Path(root) / "steam.exe"
    return exe if exe.exists() else None


def _steam_running_real() -> bool:
    try:
        import psutil
        for proc in psutil.process_iter(["name"]):
            if (proc.info.get("name") or "").lower() == "steam.exe":
                return True
    except Exception:
        # the check failed: say "not running" and let the link go out as today
        logger.exception("steam running-check failed")
    return False


def _spawn_real(argv: list[str], cwd: str) -> None:
    subprocess.Popen(argv, cwd=cwd)


class QuietLaunch:
    """`before(link)` runs once per launch, before the link is sent."""

    def __init__(self, *, enabled, find_steam=None, is_running=None, spawn=None):
        self._enabled = enabled                       # () -> the launch_quietly tick
        self._find_steam = find_steam or (lambda: _steam_exe_real())
        self._is_running = is_running or (lambda: _steam_running_real())
        self._spawn = spawn or (lambda argv, cwd: _spawn_real(argv, cwd))

    def before(self, link) -> None:
        if not is_steam_link(link) or not self._enabled():
            return
        try:
            if self._is_running():
                return
            exe = self._find_steam()
            if exe is None:
                logger.info("steam.exe not found: the game's link is sent as before")
                return
            self._spawn([str(exe), "-silent"], str(Path(exe).parent))
        except OSError:
            # could not start Steam quietly: the link still goes out, as before
            logger.warning("starting Steam quietly failed; sending the link as before",
                           exc_info=True)
