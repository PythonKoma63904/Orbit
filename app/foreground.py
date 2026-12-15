"""Put one of orbit's windows in front of everything.

Windows refuses `SetForegroundWindow` to a process that has not had input
lately (the foreground lock): orbit, sitting in the tray while a game ran,
would only flash its taskbar button. The documented way past it is a no-op Alt
press first — already used for the hotkey popups, now in one place.

Built UNARMED by `create_app` (it decides nothing and raises nothing, it just
does nothing) and armed by `__main__`, like `launcher_close`: no test or
screenshot server can raise a real window. `tests/conftest.py` also makes the
real call raise, so a test that arms one fails instead of stealing the user's screen.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

VK_MENU = 0x12              # Alt
KEYEVENTF_KEYUP = 0x2


def _force_real(hwnd: int) -> None:
    import ctypes
    user32 = ctypes.windll.user32
    user32.keybd_event(VK_MENU, 0, 0, 0)                # Alt down
    user32.SetForegroundWindow(int(hwnd))
    user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)  # Alt up


class Foreground:
    def __init__(self):
        self._armed = False

    def arm(self) -> None:
        self._armed = True

    @property
    def armed(self) -> bool:
        return self._armed

    def bring(self, hwnd) -> bool:
        """Bring the window with this handle to the front. False when unarmed,
        when there is no handle, or when Windows' call failed (logged)."""
        if not self._armed or not hwnd:
            return False
        try:
            _force_real(int(hwnd))
            return True
        # not a bare Exception: conftest's refusal (an AssertionError) must
        # reach the test that armed this
        except (OSError, ValueError, TypeError, AttributeError):
            logger.debug("bringing the window forward failed", exc_info=True)
            return False
