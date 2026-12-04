"""Politely end a running game (wave 7's "End session" — never a kill).

pids_under() finds the game's processes via psutil (the watcher's approach);
close_windows_of() posts WM_CLOSE to their top-level windows via ctypes —
the same as clicking the window's ✕, so the game can save/prompt. If a game
ignores it, nothing is forced. Fail-soft everywhere.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

WM_CLOSE = 0x0010


def pids_under(install_dir: str, *, process_iter=None) -> list[int]:
    """PIDs whose exe lives inside install_dir (case-insensitive)."""
    if not install_dir:
        return []
    want = install_dir.lower().rstrip("\\") + "\\"
    if process_iter is None:
        import psutil
        process_iter = lambda: psutil.process_iter(["pid", "exe"])  # noqa: E731
    out = []
    try:
        for proc in process_iter():
            exe = (proc.info.get("exe") or "").lower()
            if exe.startswith(want):
                out.append(proc.info["pid"])
    except Exception:
        logger.exception("pid scan failed")
    return out


def close_windows_of(pids, *, post_close=None) -> int:
    """WM_CLOSE to every visible top-level window owned by the pids.
    Returns how many windows were asked to close."""
    if not pids:
        return 0
    if post_close is not None:
        # test path: the caller fakes the enumeration+post in one
        return post_close(list(pids))
    import ctypes
    import ctypes.wintypes as wt

    user32 = ctypes.windll.user32
    asked = 0
    pidset = set(pids)

    @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
    def enum_cb(hwnd, _lp):
        nonlocal asked
        if user32.IsWindowVisible(hwnd):
            pid = wt.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            if pid.value in pidset:
                user32.PostMessageW(hwnd, WM_CLOSE, 0, 0)
                asked += 1
        return True

    user32.EnumWindows(enum_cb, 0)
    return asked
