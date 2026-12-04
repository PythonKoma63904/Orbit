"""OS-level controller watcher for desktop couch re-entry.

The browser Gamepad API only delivers input to a *focused* document. After you
exit couch mode the OS-fullscreen toggle drops input focus from the embedded
WebView, so `navigator.getGamepads()` returns a frozen snapshot and the in-page
poll never sees a press — the pad goes "dead" on the desktop (the recurring
R5/Verify-3 report; see docs/web-ui.md, "Couch mode").

This watcher reads the controller directly via **XInput**, independently of
WebView focus, so any button/trigger/stick press on the desktop can wake the
window and re-offer couch mode. It is intentionally scoped by the caller's
`is_enabled` predicate (only act when orbit is the foreground app and not
already in couch) so it never steals focus from a game or another app.

Windows-only: `read_xinput` returns None where XInput is unavailable, so the
watcher simply never fires off-Windows. The polling/edge logic is pure and
dependency-injected (`read_state`, `on_input`, `is_enabled`, `now`) so it is
unit-testable without a physical pad.
"""
from __future__ import annotations

import ctypes
import logging
import threading
from ctypes import wintypes

logger = logging.getLogger(__name__)

POLL_INTERVAL_SECS = 0.08      # ~12 Hz — responsive without being busy
IDLE_POLL_SECS = 1.0           # no pad seen: one look a second is plenty
# How many consecutive "no pad at all" reads before backing off. A connected
# but idle pad reports 0, not None, so this only trips with nothing plugged in.
IDLE_AFTER_EMPTY_TICKS = 25
LOG_THROTTLE_SECS = 2.0        # don't spam app.log when buttons are mashed

# XInput button bits we care to surface to the frontend (it maps A/B for the
# offer's confirm/dismiss). Full set lives in the XInput headers.
PAD_A = 0x1000
PAD_B = 0x2000
# Synthetic bits OR'd into the mask so triggers/sticks count as "any input"
# (so ANY controller input wakes the window) without colliding with buttons.
TRIGGER_BIT = 1 << 16
STICK_BIT = 1 << 17
# A DirectInput/winmm joystick (e.g. a PlayStation DualSense/DualShock, which
# XInput cannot see) showed activity. Distinct bit so it never reads as A/B.
JOY_BIT = 1 << 18

_TRIGGER_THRESHOLD = 30
_STICK_DEADZONE = 12000


class _XINPUT_GAMEPAD(ctypes.Structure):
    _fields_ = [
        ("wButtons", wintypes.WORD),
        ("bLeftTrigger", ctypes.c_ubyte),
        ("bRightTrigger", ctypes.c_ubyte),
        ("sThumbLX", ctypes.c_short),
        ("sThumbLY", ctypes.c_short),
        ("sThumbRX", ctypes.c_short),
        ("sThumbRY", ctypes.c_short),
    ]


class _XINPUT_STATE(ctypes.Structure):
    _fields_ = [("dwPacketNumber", wintypes.DWORD), ("Gamepad", _XINPUT_GAMEPAD)]


def _load_xinput():
    """The XInput DLL name varies by Windows version; try newest first."""
    for name in ("xinput1_4", "xinput1_3", "xinput9_1_0"):
        try:
            return getattr(ctypes.windll, name)
        except Exception:
            continue
    return None


_xinput = _load_xinput()


def parse_battery(raw):
    """(battery_type, battery_level) from XInputGetBatteryInformation →
    {"wired": bool, "level": 0..3} or None. Types: 0/1 = disconnected/
    unknown-ish, 2 = wired, 3 = alkaline, 4 = NiMH."""
    if not raw:
        return None
    btype, level = raw
    if btype in (0, 1):
        return None
    return {"wired": btype == 2, "level": int(level)}


class _XINPUT_BATTERY_INFORMATION(ctypes.Structure):
    _fields_ = [("BatteryType", ctypes.c_ubyte),
                ("BatteryLevel", ctypes.c_ubyte)]


def read_battery():
    """First connected pad's battery (wave 8's couch pill) —
    {"wired", "level" 0..3} or None. Fail-soft everywhere; the function
    only exists on xinput1_4/1_3."""
    if _xinput is None or not hasattr(_xinput, "XInputGetBatteryInformation"):
        return None
    for index in range(4):
        info = _XINPUT_BATTERY_INFORMATION()
        try:
            # BATTERY_DEVTYPE_GAMEPAD = 0
            if _xinput.XInputGetBatteryInformation(
                    index, 0, ctypes.byref(info)) != 0:
                continue
        except Exception:
            continue
        parsed = parse_battery((info.BatteryType, info.BatteryLevel))
        if parsed:
            return parsed
    return None


def read_xinput() -> int | None:
    """Current activity bitmask across all four XInput slots, or None if no
    controller is connected / XInput is unavailable.

    Low 16 bits = XInput `wButtons`; `TRIGGER_BIT` set if either trigger is
    pressed; `STICK_BIT` set if a stick is past its deadzone. None (no pad) is
    deliberately distinct from 0 (pad present, nothing pressed)."""
    if _xinput is None:
        return None
    combined: int | None = None
    for index in range(4):
        state = _XINPUT_STATE()
        try:
            if _xinput.XInputGetState(index, ctypes.byref(state)) != 0:
                continue                       # slot empty / device not connected
        except Exception:
            continue
        gp = state.Gamepad
        mask = int(gp.wButtons)
        if gp.bLeftTrigger > _TRIGGER_THRESHOLD or gp.bRightTrigger > _TRIGGER_THRESHOLD:
            mask |= TRIGGER_BIT
        if (abs(gp.sThumbLX) > _STICK_DEADZONE or abs(gp.sThumbLY) > _STICK_DEADZONE
                or abs(gp.sThumbRX) > _STICK_DEADZONE or abs(gp.sThumbRY) > _STICK_DEADZONE):
            mask |= STICK_BIT
        combined = (combined or 0) | mask
    return combined


# ── DirectInput / winmm joystick reader (sees PlayStation pads) ──────────────
# XInput only enumerates XInput devices (Xbox & compatible); a DualSense/DualShock
# presents as a DirectInput/HID joystick, so XInput can't wake the window for it.
# The legacy winmm joystick API (joyGetPosEx) reads ANY joystick at the OS level,
# focus-independently — so it covers PlayStation (and other generic) pads.

JOY_RETURNALL = 0x000000FF        # JOYINFOEX.dwFlags: fill buttons + all axes + POV
JOYERR_NOERROR = 0
_JOY_POV_CENTERED = (0xFFFF, 0xFFFFFFFF, -1)   # dwPOV when the hat is not pressed
_JOY_AXIS_CENTER = 32767                        # winmm axes are 0..65535
_JOY_AXIS_DEADZONE = 20000                      # generous: only a firm push counts


class _JOYINFOEX(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("dwFlags", wintypes.DWORD),
        ("dwXpos", wintypes.DWORD), ("dwYpos", wintypes.DWORD), ("dwZpos", wintypes.DWORD),
        ("dwRpos", wintypes.DWORD), ("dwUpos", wintypes.DWORD), ("dwVpos", wintypes.DWORD),
        ("dwButtons", wintypes.DWORD), ("dwButtonNumber", wintypes.DWORD),
        ("dwPOV", wintypes.DWORD), ("dwReserved1", wintypes.DWORD),
        ("dwReserved2", wintypes.DWORD),
    ]


def _joy_active(buttons: int, pov: int, axes) -> bool:
    """Pure: True if a winmm joystick shows REAL input. Uses buttons + POV
    (unambiguous) and the main X/Y sticks past a generous deadzone; deliberately
    ignores Z/R/U/V, which on some DirectInput pads rest at an extreme (a resting
    trigger/throttle axis would otherwise read as a false wake)."""
    if buttons:
        return True
    if pov not in _JOY_POV_CENTERED:
        return True
    return any(abs(int(ax) - _JOY_AXIS_CENTER) > _JOY_AXIS_DEADZONE for ax in axes)


def _load_winmm():
    try:
        return ctypes.windll.winmm
    except Exception:
        return None


_winmm = _load_winmm()


def _monotonic() -> float:
    import time
    return time.monotonic()


# How often every winmm slot is looked at again, so a pad plugged in later is
# found; in between only the slots that answered last time are read.
JOY_RESCAN_SECS = 5.0


class JoystickReader:
    """winmm joystick reads that remember which slots hold a device.

    winmm offers sixteen slots and a pad sits in one: reading all sixteen on
    every 80 ms tick, fifteen of them empty, was most of the watcher's ~6.5 ms
    per read (audit RT-14). Calling an instance answers like the old function:
    `JOY_BIT` if any joystick (DirectInput — PlayStation pads included) shows
    input, 0 if one is present but idle, None if winmm or a pad is missing
    (read_xinput's None-vs-0 distinction, which the back-off relies on)."""

    def __init__(self, winmm, *, now=None, rescan_secs: float = JOY_RESCAN_SECS):
        self._winmm = winmm
        self._now = now or _monotonic
        self._rescan_secs = rescan_secs
        self._slots: list[int] = []
        self._next_scan = float("-inf")

    def __call__(self) -> int | None:
        if self._winmm is None:
            return None
        now = self._now()
        if now >= self._next_scan:
            try:
                slots = range(int(self._winmm.joyGetNumDevs()))
            except Exception:
                return None
            self._next_scan = now + self._rescan_secs
        else:
            slots = self._slots
        present: list[int] = []
        active = False
        for index in slots:
            info = _JOYINFOEX()
            info.dwSize = ctypes.sizeof(_JOYINFOEX)
            info.dwFlags = JOY_RETURNALL
            try:
                if self._winmm.joyGetPosEx(index, ctypes.byref(info)) != JOYERR_NOERROR:
                    continue                   # slot empty / device not connected
            except Exception:
                continue
            present.append(index)
            active = active or _joy_active(int(info.dwButtons), int(info.dwPOV),
                                           (int(info.dwXpos), int(info.dwYpos)))
        self._slots = present
        if active:
            return JOY_BIT
        return 0 if present else None


read_joystick = JoystickReader(_winmm)


def read_controllers() -> int | None:
    """Combined desktop-wake activity across BOTH input stacks: XInput (Xbox) OR
    winmm/DirectInput (PlayStation & other generic pads). Returns None only when
    NEITHER source sees any device, so the watcher stays a true no-op with no pad.
    The XInput A/B button bits survive for the frontend's focus-independent
    confirm; a PlayStation press contributes only JOY_BIT, after which the window
    is shown and the (now-focused) Web Gamepad poll handles ✕/○ confirm."""
    xi = read_xinput()
    jo = read_joystick()
    if xi is None and jo is None:
        return None
    return (xi or 0) | (jo or 0)


class ControllerWatcher:
    """Edge-detects desktop controller input and calls `on_input(mask)`.

    on_input(mask) fires once per fresh press (a rising bit in the activity
    mask), only while `is_enabled()` is true. Nothing is READ while it is
    false (a game is in front, or couch has the pad): the first read after
    re-arming only records where the pad is, so a button still held from
    couch-exit or from the game doesn't fire the instant detection re-arms —
    only a press *after release* counts.
    """

    def __init__(self, read_state=read_xinput, on_input=lambda mask: None,
                 is_enabled=lambda: True, now=_monotonic):
        self._read_state = read_state
        self._on_input = on_input
        self._is_enabled = is_enabled
        self._now = now
        self._prev = 0
        self._armed = False      # False = the next read only records the pad
        self._last_log = 0.0
        # Polling XInput's four slots plus winmm at 12.5 Hz, forever, was the
        # app's idle CPU floor — ~1.1 M ticks a day on a machine with no
        # controller attached, each taking the GIL away from the server
        # threads. Back off to 1 Hz until a pad actually answers; the couch
        # wake path tolerates that latency easily.
        self._interval = POLL_INTERVAL_SECS
        self._empty_ticks = 0
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None

    def tick(self) -> None:
        """One polling pass. Public so tests can drive it without threads."""
        if not self._is_enabled():
            # Asked FIRST: the read was ~6.5 ms (four XInput slots + sixteen
            # winmm ones) at 12.5 Hz, ~7.5% of a core spent while a game had
            # the foreground and nothing here could act on a press (RT-14).
            self._armed = False
            return
        raw = self._read_state()
        # `None` means NO PAD; `0` means a pad is there with nothing pressed.
        # read_controllers() documents that distinction and it is the whole
        # basis of this back-off — keying on falsiness instead would slow the
        # poll down while a controller sat connected and idle, which is exactly
        # when the next button press needs to be caught quickly.
        if raw is None:
            if self._empty_ticks < IDLE_AFTER_EMPTY_TICKS:
                self._empty_ticks += 1
                if self._empty_ticks >= IDLE_AFTER_EMPTY_TICKS:
                    self._interval = IDLE_POLL_SECS
        else:
            self._empty_ticks = 0
            self._interval = POLL_INTERVAL_SECS
        state = raw or 0
        newly = state & ~self._prev
        self._prev = state
        if not self._armed:
            self._armed = True          # where the pad IS now, not a press
            return
        if not newly:
            return
        now = self._now()
        if now - self._last_log >= LOG_THROTTLE_SECS:
            self._last_log = now
            logger.info("desktop controller input detected (mask=0x%X) — "
                        "waking window for couch re-entry", state)
        self._on_input(state)

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop_event.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="controller-watch")
        self._thread.start()

    def _run(self) -> None:
        while not self._stop_event.wait(self._interval):
            try:
                self.tick()
            except Exception:
                logger.exception("controller watch tick failed")

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
