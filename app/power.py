"""Sleep, Restart and Shut down from couch mode's ☰ menu.

The controller is the only thing in reach on the sofa. Three lines at the bottom of couch mode's Quick menu, each confirmed
by HOLDING A for a second while a ring fills; if a game is still running the
menu says which one and does nothing. Couch mode only — on the desktop the
Windows Start menu is right there.

The route (`/api/power`) decides whether it may; this module only knows how.
The real calls are reached through `app.config["POWER"]` (this module's `act`),
and `tests/conftest.py` makes `_sleep_real` and `_shutdown_real` raise, so no
test and no screenshot server can ever put the PC it runs on to sleep.

**Sleep is `SetSuspendState(FALSE, FALSE, FALSE)`, called directly.** The
famous shortcut `rundll32.exe powrprof.dll,SetSuspendState 0,1,0` is a trap:
rundll32 calls its entry point as `(HWND, HINSTANCE, LPSTR, int)`, so the
function never sees "0,1,0" — its first BOOLEAN, bHibernate, receives rundll32's
own window handle, which is not zero, and a PC with hibernation enabled (on
this kind of PC `powercfg /a` lists S3 and Hibernate) HIBERNATES instead of sleeping.
`test_power.py` keeps rundll32 out of this file. The docs also require the
SE_SHUTDOWN_NAME privilege to be ENABLED in the token (it is present but off
for a normal user), so it is switched on first. On a Modern Standby PC (S0 low
power idle, no S3) the call fails with ERROR_NOT_SUPPORTED; that is said in
words rather than guessed around.

**Restart and Shut down are `shutdown.exe /r|/s /t 0`** from System32 by full
path. It enables its own privilege, and `/t 0` does NOT imply `/f`: an app with
unsaved work still gets Windows' "close apps" screen instead of being killed.
Before either, the route files every session the watcher still holds and puts
the sound back (`couch_devices`), because orbit is about to be closed by Windows.
"""
from __future__ import annotations

import logging
import os
import subprocess
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

ACTIONS = ("sleep", "restart", "shutdown")
# How long the route waits for a call to fail before it answers "on its way".
# shutdown.exe returns within a moment either way; SetSuspendState fails at
# once when it can't sleep, and when it CAN it only returns after the PC wakes.
WAIT_SECS = 2.0
ERROR_NOT_SUPPORTED = 50


class PowerError(Exception):
    """Something the user can be told as-is. The message is a plain sentence."""


def act(action: str) -> None:
    """The real thing — `app.config["POWER"]`."""
    if action == "sleep":
        _sleep_real()
    elif action == "restart":
        _shutdown_real("/r")
    elif action == "shutdown":
        _shutdown_real("/s")
    else:
        raise ValueError(action)


def start(action: str, call, wait: float = WAIT_SECS) -> None:
    """Run `call(action)` on its own thread and raise a PowerError it hits in
    its first `wait` seconds. A request thread must not be the one that sleeps
    the PC: SetSuspendState returns only after the machine wakes up."""
    box: dict = {}

    def go():
        try:
            call(action)
        except Exception as exc:          # handed back, never lost
            box["error"] = exc

    t = threading.Thread(target=go, daemon=True, name=f"power-{action}")
    t.start()
    t.join(wait)
    err = box.get("error")
    if err is None:
        return
    if isinstance(err, PowerError):
        raise err
    logger.exception("the %s call failed", action, exc_info=err)
    raise PowerError(_FAILED[action]) from err


_FAILED = {"sleep": "Windows didn't go to sleep.",
           "restart": "Windows didn't start the restart.",
           "shutdown": "Windows didn't start shutting down."}


# ------------------------------------------------------------- Windows -----

def _sleep_real() -> None:
    _enable_shutdown_privilege()
    import ctypes
    _suspend(ctypes.WinDLL("powrprof", use_last_error=True))


def _suspend(powrprof) -> None:
    """`SetSuspendState(bHibernate=FALSE, bForce=FALSE, bWakeupEventsDisabled=
    FALSE)` — three real BOOLEANs (a byte each), wake timers left as they are."""
    import ctypes
    fn = powrprof.SetSuspendState
    fn.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte]
    fn.restype = ctypes.c_ubyte
    if fn(0, 0, 0):
        return
    err = ctypes.get_last_error()
    if err == ERROR_NOT_SUPPORTED:
        raise PowerError("This PC can't be put to sleep by a program — its "
                         "standby only starts from the power button or the "
                         "Start menu.")
    raise PowerError(f"Windows didn't go to sleep (error {err}).")


def _enable_shutdown_privilege() -> None:
    """Switch SE_SHUTDOWN_NAME on in orbit's own token. Fail-soft: without it
    SetSuspendState says so itself, and that answer reaches the screen."""
    import ctypes
    from ctypes import wintypes

    class LUID(ctypes.Structure):
        _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.LONG)]

    class PRIVS(ctypes.Structure):       # TOKEN_PRIVILEGES with one entry
        _fields_ = [("count", wintypes.DWORD), ("luid", LUID),
                    ("attrs", wintypes.DWORD)]
    try:
        adv = ctypes.WinDLL("advapi32", use_last_error=True)
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.GetCurrentProcess.restype = wintypes.HANDLE
        adv.OpenProcessToken.argtypes = [wintypes.HANDLE, wintypes.DWORD,
                                         ctypes.POINTER(wintypes.HANDLE)]
        adv.LookupPrivilegeValueW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR,
                                              ctypes.POINTER(LUID)]
        adv.AdjustTokenPrivileges.argtypes = [
            wintypes.HANDLE, wintypes.BOOL, ctypes.c_void_p, wintypes.DWORD,
            ctypes.c_void_p, ctypes.c_void_p]
        token = wintypes.HANDLE()
        TOKEN_ADJUST_PRIVILEGES, TOKEN_QUERY, SE_PRIVILEGE_ENABLED = 0x20, 0x8, 0x2
        if not adv.OpenProcessToken(k32.GetCurrentProcess(),
                                    TOKEN_ADJUST_PRIVILEGES | TOKEN_QUERY,
                                    ctypes.byref(token)):
            return
        try:
            p = PRIVS(count=1, attrs=SE_PRIVILEGE_ENABLED)
            if adv.LookupPrivilegeValueW(None, "SeShutdownPrivilege",
                                         ctypes.byref(p.luid)):
                adv.AdjustTokenPrivileges(token, False, ctypes.byref(p), 0,
                                          None, None)
        finally:
            k32.CloseHandle(token)
    except (OSError, AttributeError):
        logger.debug("enabling the shutdown privilege failed", exc_info=True)


def _shutdown_real(flag: str) -> None:
    exe = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "shutdown.exe"
    try:
        done = subprocess.run([str(exe), flag, "/t", "0"], capture_output=True,
                              text=True, timeout=15,
                              creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except (OSError, subprocess.SubprocessError) as exc:
        raise PowerError(_FAILED["restart" if flag == "/r" else "shutdown"]) from exc
    if done.returncode != 0:
        said = (done.stderr or done.stdout or "").strip().splitlines()
        logger.warning("shutdown.exe %s answered %s: %s", flag, done.returncode,
                       said[-1] if said else "")
        raise PowerError(_FAILED["restart" if flag == "/r" else "shutdown"]
                         + (f" Windows said: {said[-1]}" if said else ""))
