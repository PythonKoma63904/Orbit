"""Global hotkeys (wave 6, additions round 2): the journal quick-note and
"summon orbit" popups — combos must be unique and clash
with nothing (defaults Ctrl+Alt+J / Ctrl+Alt+O; not Shift+Tab-like).

Pure parts (combo parsing, message dispatch) are unit-tested; the Win32
glue (RegisterHotKey + a GetMessage loop on a daemon thread, stdlib ctypes —
no new dependency) is thin and verified by hand in the live app, like the tray.
"""
from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

# Win32 modifier flags + message id
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN = 0x1, 0x2, 0x4, 0x8
WM_HOTKEY = 0x0312
_MODS = {"alt": MOD_ALT, "ctrl": MOD_CONTROL, "control": MOD_CONTROL,
         "shift": MOD_SHIFT, "win": MOD_WIN}
# Keys a combo may end in besides a letter or a digit: F1–F24 (VK_F1 = 0x70)
# and Space. `ctrl+alt+f5` and `ctrl+alt+space` were written into Settings,
# shown "Saved ✓", and silently skipped by the listener (settings audit S5).
_NAMED_KEYS = {"space": 0x20, **{f"f{n}": 0x6F + n for n in range(1, 25)}}
# Keys no ordinary keyboard has (r35). A handheld's back button reaches Windows
# only as the key its maker's app maps it to — MSI Center M, Armoury Crate SE,
# Legion Space — and some of those send ONE key, not a combo. A bare F13-F24
# takes nothing from a game or a text box, so it may stand alone; F1-F12 may not.
_LONE_KEYS = {f"f{n}" for n in range(13, 25)}


def _parts(spec) -> list[str]:
    return [p.strip().lower() for p in str(spec or "").split("+") if p.strip()]


def parse_hotkey(spec: str):
    """'ctrl+alt+j' -> (mod_flags, virtual_key) or None for junk. The last
    token is the key (a letter, a digit, F1–F24 or Space); everything before it
    is modifiers, and there must be at least one — a bare key would be taken
    from every game and every text box on the PC. The one exception is a key
    no keyboard has (F13-F24), which is what a handheld's back button sends."""
    parts = _parts(spec)
    if len(parts) == 1 and parts[0] in _LONE_KEYS:
        return 0, _NAMED_KEYS[parts[0]]
    if len(parts) < 2:
        return None
    *mods, key = parts
    flags = 0
    for m in mods:
        if m not in _MODS:
            return None
        flags |= _MODS[m]
    if key in _NAMED_KEYS:
        return flags, _NAMED_KEYS[key]
    # isascii: "é".isalnum() is True, and ord("É") is no key Windows has
    if len(key) != 1 or not key.isascii() or not key.isalnum():
        return None
    return flags, ord(key.upper())


def hotkey_problem(spec: str) -> str | None:
    """Why `spec` can't be a global shortcut, in plain words — None if it can.
    Worded from the same rules as parse_hotkey, which decides; Settings shows
    this under the field instead of saving a combo that would never fire."""
    if parse_hotkey(spec) is not None:
        return None
    parts = _parts(spec)
    if not parts:
        return "it's empty — type a shortcut like ctrl+alt+j"
    *mods, key = parts
    unknown = [m for m in mods if m not in _MODS]
    if unknown:
        return (f"“{unknown[0]}” isn't a key orbit knows — start with Ctrl, "
                "Alt, Shift or Win")
    if not mods:
        return (f"“{key}” on its own would be taken from every game — add "
                "Ctrl, Alt, Shift or Win (like ctrl+alt+j), or use F13–F24, "
                "which no keyboard has")
    return (f"“{key}” can't end a shortcut — use a letter, a number, F1–F24 "
            "or Space")


class HotkeyListener:
    """Registers {id: (spec, callback)} and dispatches WM_HOTKEY messages.
    `register(id, mods, vk) -> bool` and `next_message() -> (msg, hotkey_id)
    | None(quit)` are injectable for tests; defaults use ctypes/user32."""

    def __init__(self, bindings: dict, register=None, next_message=None):
        self._bindings = {}
        self._register = register or self._win_register
        self._next = next_message or self._win_next_message
        self._thread = None
        i = 1
        for name, (spec, cb) in bindings.items():
            parsed = parse_hotkey(spec)
            if parsed:
                self._bindings[i] = (name, parsed, cb)
                i += 1
            else:
                logger.warning("hotkey %r for %s is invalid — skipped", spec, name)

    def run_once_setup(self) -> list:
        """Register everything; returns the names that actually registered
        (a combo already taken by another app fails soft)."""
        ok = []
        for hid, (name, (mods, vk), _cb) in self._bindings.items():
            if self._register(hid, mods, vk):
                ok.append(name)
            else:
                logger.warning("hotkey %s could not be registered (in use?)", name)
        return ok

    def dispatch(self, hotkey_id: int) -> bool:
        entry = self._bindings.get(hotkey_id)
        if not entry:
            return False
        try:
            entry[2]()
        except Exception:
            logger.exception("hotkey %s callback failed", entry[0])
        return True

    def _loop(self):
        self.run_once_setup()
        while True:
            msg = self._next()
            if msg is None:
                return
            kind, hid = msg
            if kind == WM_HOTKEY:
                self.dispatch(hid)

    def start(self):
        if self._thread:
            return
        self._thread = threading.Thread(target=self._loop, daemon=True,
                                        name="hotkeys")
        self._thread.start()
        # ponytail: no stop() — daemon thread dies with the app; hotkeys are
        # process-lifetime by design.

    # ---- Win32 glue (not unit-tested; verified live by hand) -------------

    @staticmethod
    def _win_register(hid, mods, vk) -> bool:
        import ctypes
        return bool(ctypes.windll.user32.RegisterHotKey(None, hid, mods, vk))

    @staticmethod
    def _win_next_message():
        import ctypes
        import ctypes.wintypes as wt

        msg = wt.MSG()
        got = ctypes.windll.user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
        if got <= 0:
            return None
        return msg.message, msg.wParam
