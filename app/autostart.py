"""Start-with-Windows (wave 7): a per-user Run entry, no admin. The value
builder is pure/tested; winreg glue is thin. Off by default.

"Is it on?" is a question about WINDOWS, not about whether a value with our
name exists: the entry must point at THIS orbit, and Task Manager > Startup must
not have switched it off (that leaves the Run value alone and writes a flag
under StartupApproved)."""
from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
# Task Manager > Startup keeps its on/off switch HERE, beside the Run key: a
# binary value per entry whose first byte is even when enabled (2, 6) and odd
# when the person switched it off (3, 7).
STARTUP_APPROVED_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Explorer"
                        r"\StartupApproved\Run")
VALUE_NAME = "orbit"


def run_command() -> str:
    """What Windows runs at login: the frozen exe when packaged, else this
    checkout's python; --minimized keeps it in the tray. (Login runs from
    C:\\Windows\\system32, so a bare `-m app` would never find the package —
    the toggle reported success and nothing ever started.)"""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --minimized'
    from app.shortcuts import _dev_python_command
    return f"{_dev_python_command()} --minimized"


def set_autostart(enabled: bool, command: str | None = None, *,
                  registry=None) -> bool:
    """Write/remove the Run value. Fail-soft False on error.

    Turning it ON also clears Task Manager's "disabled" flag for the entry —
    otherwise the toggle flips on, reads back as off (Windows still says
    disabled) and the person is stuck. `registry` is the winreg module, injected
    by tests so nothing here ever touches the real registry."""
    try:
        winreg = registry
        if winreg is None:
            import winreg
        key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY)
        if enabled:
            winreg.SetValueEx(key, VALUE_NAME, 0, winreg.REG_SZ,
                              command or run_command())
            try:
                approved = winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                                          STARTUP_APPROVED_KEY)
                winreg.DeleteValue(approved, VALUE_NAME)
            except OSError:
                pass      # no key / no value: nothing had switched it off
        else:
            try:
                winreg.DeleteValue(key, VALUE_NAME)
            except FileNotFoundError:
                pass
        return True
    except Exception:
        logger.exception("autostart write failed")
        return False


def _read_run_value() -> str | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            return winreg.QueryValueEx(key, VALUE_NAME)[0]
    except OSError:
        return None


def _read_startup_approved() -> bytes | None:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, STARTUP_APPROVED_KEY) as key:
            return winreg.QueryValueEx(key, VALUE_NAME)[0]
    except OSError:
        return None


def _same(a: str, b: str) -> bool:
    return os.path.normcase(a.strip()) == os.path.normcase(b.strip())


def is_autostart_enabled(*, read_run=_read_run_value,
                         read_approved=_read_startup_approved,
                         command: str | None = None) -> bool:
    """Would Windows start THIS orbit at login?

    No for: no entry; an entry that is not the command this orbit would write
    (the folder moved, orbit was reinstalled elsewhere, or it is another
    copy's); an entry switched off in Task Manager > Startup. The readers are
    injected so tests never read the real registry."""
    stored = read_run()
    if not stored:
        return False
    if not _same(str(stored), command if command is not None else run_command()):
        return False
    approved = read_approved()
    if isinstance(approved, (bytes, bytearray)) and approved and approved[0] & 1:
        return False
    return True
