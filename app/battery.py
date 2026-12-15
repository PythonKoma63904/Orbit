"""The PC's own battery, for couch mode's clock.

Why a server call and not the web Battery API: WebView2 answers a desktop with
"100 %, charging", so the page cannot tell a PC on mains from a PC with no
battery at all. Windows can: `GetSystemPowerStatus` says "no system battery"
(BatteryFlag 128) or "unknown" (255), and either is shown as no battery —
never a guessed number. Read-only; nothing here changes the PC.

`read(status)` takes the raw status (a dict of the struct's fields) so the
tests describe a handheld, a desktop and an unknown battery without one.
"""
from __future__ import annotations

import ctypes
import logging

logger = logging.getLogger(__name__)

NO_BATTERY = 128        # BatteryFlag: "No system battery"
UNKNOWN = 255           # BatteryFlag / BatteryLifePercent: "unable to read"
CHARGING = 8            # BatteryFlag bit
AC_ONLINE = 1           # ACLineStatus


class _SystemPowerStatus(ctypes.Structure):
    _fields_ = [("ACLineStatus", ctypes.c_ubyte),
                ("BatteryFlag", ctypes.c_ubyte),
                ("BatteryLifePercent", ctypes.c_ubyte),
                ("SystemStatusFlag", ctypes.c_ubyte),
                ("BatteryLifeTime", ctypes.c_ulong),
                ("BatteryFullLifeTime", ctypes.c_ulong)]


def status_real() -> dict:
    """This PC's power status, as Windows reports it. Raises off Windows or
    when the call fails."""
    st = _SystemPowerStatus()
    if not ctypes.windll.kernel32.GetSystemPowerStatus(ctypes.byref(st)):
        raise OSError("GetSystemPowerStatus failed")
    return {name: getattr(st, name) for name, _ in st._fields_}


def read(status=status_real) -> dict:
    """{present, percent, charging}. `present` is False on a PC with no system
    battery, when Windows can't tell, and when the call fails — the clock then
    simply shows no battery. `charging` means on mains (charging, or full and
    plugged in)."""
    try:
        st = status()
        flag = int(st["BatteryFlag"])
        percent = int(st["BatteryLifePercent"])
    except Exception:
        logger.debug("couldn't read the battery", exc_info=True)
        return {"present": False, "percent": None, "charging": False}
    if flag in (NO_BATTERY, UNKNOWN) or not 0 <= percent <= 100:
        return {"present": False, "percent": None, "charging": False}
    return {"present": True, "percent": percent,
            "charging": bool(flag & CHARGING)
            or int(st.get("ACLineStatus", 0)) == AC_ONLINE}
