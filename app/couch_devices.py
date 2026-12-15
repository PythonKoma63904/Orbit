"""Couch mode picks its screen and its sound.

Opening couch mode should not mean dragging the window to the right screen and
switching the sound by hand in Windows. orbit does both the moment couch mode
opens, and puts them back when it closes.

Settings → Automation → Couch mode writes `couch_devices`: `screen` (a monitor
device path, the id `wallpaper.WindowsDesktop.screens()` already uses),
`sound` (an audio endpoint id), their names for when the device is unplugged,
and `put_back`. Both ids are THIS PC's (`backup.THIS_PC_KEYS`).

**When.** Only on the two edges of couch mode — `POST /api/window/fullscreen`
on (`arrive`) and off (`leave`) — plus orbit quitting while couch is open
(`__main__`) and a restart/shut down from the couch power menu (`sound_back`).
Nothing runs in between: no thread, no poll. A device that is gone is skipped
QUIETLY (one info line in the log), never an error box: a TV that isn't
plugged in tonight is not a fault, and couch opens where orbit already is.

Three parts, each replaceable on its own — tests and screenshot servers inject
fakes for the last two and never touch the PC they run on (`tests/conftest.py`
makes the real setters raise):

* `CouchDevices` — what to change, and what to put back. Pure over its parts.
* `WindowsAudio` — the default sound output, through Core Audio over plain
  ctypes COM (the `IDesktopWallpaper` pattern in `wallpaper.py`):
  `IMMDeviceEnumerator` lists the active render endpoints and their friendly
  names, and the undocumented-but-universal `IPolicyConfig` sets the default
  — the same interface Windows' own Sound panel, EarTrumpet and SoundSwitch
  use. All three roles are switched (console, multimedia, communications),
  which is what the Windows 11 output picker does, and each role's previous
  device is remembered on its own and put back on its own.
* `WindowsPlacer` — orbit's window onto a screen BEFORE it goes fullscreen
  (pywebview fullscreens on whichever screen the window is on). Done in real
  pixels on a per-monitor-DPI-aware thread, because two screens can run at
  150% and 100% and pywebview's own `move()` scales by the DPI of the screen
  the window is LEAVING. The window's placement is saved with
  `GetWindowPlacement` and given back with `SetWindowPlacement` — a round trip
  of Windows' own record, maximised state included, nothing converted.

COM layouts (IUnknown's three first; checked against mmdeviceapi.h /
propsys.h and the PolicyConfig.h that Sunshine and others ship):
  CLSID MMDeviceEnumerator  {BCDE0395-E52F-467C-8E3D-C4579291692E}
  IID IMMDeviceEnumerator   {A95664D2-9614-4F35-A746-DE8DB63617E6}
      3 EnumAudioEndpoints(EDataFlow, DWORD stateMask, IMMDeviceCollection**)
      4 GetDefaultAudioEndpoint(EDataFlow, ERole, IMMDevice**)
  IMMDeviceCollection  3 GetCount(UINT*)  4 Item(UINT, IMMDevice**)
  IMMDevice            4 OpenPropertyStore(DWORD, IPropertyStore**)  5 GetId(LPWSTR*)
  IPropertyStore       5 GetValue(REFPROPERTYKEY, PROPVARIANT*)
  PKEY_Device_FriendlyName {A45C254E-DF1C-4EFD-8020-67D146A850E0}, 14
  CLSID CPolicyConfigClient {870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}
  IID IPolicyConfig (Win 7+) {F8679F50-850A-41CF-9C72-430F290290C8}
      13 SetDefaultEndpoint(LPCWSTR deviceId, ERole)
"""
from __future__ import annotations

import logging
import threading

from app.wallpaper import _guid, _PerMonitorDpi

logger = logging.getLogger(__name__)

ROLES = (0, 1, 2)          # eConsole, eMultimedia, eCommunications


class CouchDevices:
    def __init__(self, *, settings, screens, audio, placer):
        self._settings = settings   # () -> the `couch_devices` group
        self._screens = screens     # () -> [{id, name, x, y, w, h, ...}]
        self._audio = audio         # () -> WindowsAudio or a fake
        self._placer = placer       # () -> WindowsPlacer or a fake
        self._lock = threading.Lock()
        self._before: dict | None = None   # what to put back; None = not in couch

    def available(self) -> dict:
        """What Settings lists: this PC's screens and sound outputs right now."""
        try:
            screens = [{"id": s["id"], "name": s["name"],
                        "primary": bool(s.get("primary"))}
                       for s in self._screens()]
        except Exception:
            logger.exception("listing the screens failed")
            screens = []
        try:
            audio = self._audio()
            current = audio.defaults().get(0)
            sounds = [{"id": d["id"], "name": d["name"],
                       "default": d["id"] == current} for d in audio.outputs()]
        except Exception:
            logger.exception("listing the sound outputs failed")
            sounds = []
        return {"screens": screens, "sounds": sounds}

    def arrive(self, hwnd) -> None:
        """Couch mode is opening: the window onto the chosen screen, the sound onto
        the chosen output — each only if it is plugged in and not there already."""
        with self._lock:
            if self._before is not None:
                return                   # already arrived: nothing twice
            want = self._settings() or {}
            before: dict = {}
            if want.get("screen") and hwnd:
                try:
                    screen = next((s for s in self._screens()
                                   if s["id"] == want["screen"]), None)
                    if screen is None:
                        logger.info("couch screen %r isn't plugged in — "
                                    "staying put", want.get("screen_name"))
                    elif not self._placer().on_screen(hwnd, screen):
                        before["place"] = self._placer().place(hwnd, screen)
                except Exception:
                    logger.exception("moving to the couch screen failed")
            if want.get("sound"):
                try:
                    audio = self._audio()
                    if want["sound"] not in {d["id"] for d in audio.outputs()}:
                        logger.info("couch sound %r isn't connected — "
                                    "leaving the sound alone",
                                    want.get("sound_name"))
                    else:
                        now = audio.defaults()
                        if any(now.get(r) != want["sound"] for r in ROLES):
                            before["sound"] = now
                            for r in ROLES:
                                audio.set_default(want["sound"], r)
                except Exception:
                    logger.exception("switching to the couch sound failed")
            self._before = before

    def sound_back(self) -> None:
        """The sound only, now — the couch power menu is about to restart or
        shut down, and tomorrow's desk should not wake up on the TV."""
        with self._lock:
            if self._before and (self._settings() or {}).get("put_back", True):
                self._sound_back(self._before.pop("sound", None))

    def leave(self, hwnd) -> bool:
        """Couch mode closed. With `put_back`, the window goes where it was and
        each sound role to the device it had. Returns True when this module
        MOVED the window — its place is then this module's business, and the
        route must not replay its own pre-couch snapshot on top."""
        with self._lock:
            before, self._before = self._before, None
            if not before:
                return False
            moved = "place" in before
            if not (self._settings() or {}).get("put_back", True):
                return moved             # stay on the couch screen, as asked
            if moved and hwnd:
                try:
                    self._placer().restore(hwnd, before["place"])
                except Exception:
                    logger.exception("putting the window back failed")
            self._sound_back(before.get("sound"))
            return moved

    def _sound_back(self, was: dict | None) -> None:
        if not was:
            return
        try:
            audio = self._audio()
            here = {d["id"] for d in audio.outputs()}
            for role, dev in was.items():
                if dev and dev in here:
                    audio.set_default(dev, role)
                elif dev:
                    logger.info("the sound output couch mode replaced is gone "
                                "— leaving role %s where it is", role)
        except Exception:
            logger.exception("putting the sound back failed")


# --------------------------------------------------------------- audio -----

class WindowsAudio:
    """The real default sound output. Every call is short-lived: COM is
    initialised on the calling thread, used and released, because the server
    answers each request on whichever waitress thread is free."""

    def outputs(self) -> list[dict]:
        """Every ACTIVE render endpoint: [{id, name}] — "Speakers (Studio H1)",
        "ACME 24G (NVIDIA High Definition Audio)"."""
        with _Apartment():
            en = _create(_ENUM_CLSID, _ENUM_IID)
            try:
                coll = _out_ptr(en, 3, _c().c_int, _c().c_uint)(0, 1)  # eRender, ACTIVE
                try:
                    n = _c().c_uint()
                    _vfn(coll, 3, _c().HRESULT, _c().POINTER(_c().c_uint))(
                        _c().byref(n))
                    out = []
                    for i in range(n.value):
                        dev = _out_ptr(coll, 4, _c().c_uint)(i)
                        try:
                            out.append({"id": _device_id(dev),
                                        "name": _friendly_name(dev)})
                        finally:
                            _release(dev)
                    return out
                finally:
                    _release(coll)
            finally:
                _release(en)

    def defaults(self) -> dict:
        """{role: endpoint id or None} for the three roles."""
        with _Apartment():
            en = _create(_ENUM_CLSID, _ENUM_IID)
            try:
                out = {}
                for role in ROLES:
                    try:
                        dev = _out_ptr(en, 4, _c().c_int, _c().c_int)(0, role)
                    except OSError:              # E_NOTFOUND: no output at all
                        out[role] = None
                        continue
                    try:
                        out[role] = _device_id(dev)
                    finally:
                        _release(dev)
                return out
            finally:
                _release(en)

    def set_default(self, device_id: str, role: int) -> None:
        with _Apartment():
            pc = _create(_POLICY_CLSID, _POLICY_IID)
            try:
                _vfn(pc, 13, _c().HRESULT, _c().c_wchar_p, _c().c_int)(
                    device_id, role)
            finally:
                _release(pc)


_ENUM_CLSID = "{BCDE0395-E52F-467C-8E3D-C4579291692E}"
_ENUM_IID = "{A95664D2-9614-4F35-A746-DE8DB63617E6}"
_POLICY_CLSID = "{870AF99C-171D-4F9E-AF0D-E63DF40C2BC9}"
_POLICY_IID = "{F8679F50-850A-41CF-9C72-430F290290C8}"
_FRIENDLY_NAME = ("{A45C254E-DF1C-4EFD-8020-67D146A850E0}", 14)


def _c():
    import ctypes
    return ctypes


class _Apartment:
    def __enter__(self):
        hr = _c().windll.ole32.CoInitializeEx(None, 2)   # apartment-threaded
        self._uninit = hr in (0, 1)       # S_OK / S_FALSE; else another mode
        return self

    def __exit__(self, *exc):
        if self._uninit:
            _c().windll.ole32.CoUninitialize()


def _create(clsid: str, iid: str):
    ct = _c()
    p = ct.c_void_p()
    ct.OleDLL("ole32").CoCreateInstance(
        ct.byref(_guid(clsid)), None, 0x17,             # CLSCTX_ALL
        ct.byref(_guid(iid)), ct.byref(p))
    return p


def _vfn(p, index, restype, *argtypes):
    ct = _c()
    vtbl = ct.cast(p, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
    f = ct.WINFUNCTYPE(restype, ct.c_void_p, *argtypes)(vtbl[index])
    return lambda *a: f(p, *a)


def _out_ptr(p, index, *argtypes):
    """A method whose last argument is an interface pointer it hands back."""
    ct = _c()

    def call(*a):
        out = ct.c_void_p()
        _vfn(p, index, ct.HRESULT, *argtypes, ct.POINTER(ct.c_void_p))(
            *a, ct.byref(out))
        return out
    return call


def _release(p) -> None:
    if p:
        _vfn(p, 2, _c().c_ulong)()


def _device_id(dev) -> str:
    ct = _c()
    s = ct.c_wchar_p()
    _vfn(dev, 5, ct.HRESULT, ct.POINTER(ct.c_wchar_p))(ct.byref(s))
    try:
        return s.value or ""
    finally:
        ct.windll.ole32.CoTaskMemFree(s)


def _friendly_name(dev) -> str:
    ct = _c()

    class PROPERTYKEY(ct.Structure):
        _fields_ = [("fmtid", ct.c_ubyte * 16), ("pid", ct.c_ulong)]

    class PROPVARIANT(ct.Structure):     # 24 bytes on x64, 16 on x86
        _fields_ = [("vt", ct.c_ushort), ("r1", ct.c_ushort),
                    ("r2", ct.c_ushort), ("r3", ct.c_ushort),
                    ("val", ct.c_void_p), ("pad", ct.c_void_p)]
    store = _out_ptr(dev, 4, ct.c_ulong)(0)              # STGM_READ
    try:
        key = PROPERTYKEY((ct.c_ubyte * 16).from_buffer_copy(
            bytes(_guid(_FRIENDLY_NAME[0]))), _FRIENDLY_NAME[1])
        pv = PROPVARIANT()
        _vfn(store, 5, ct.HRESULT, ct.POINTER(PROPERTYKEY),
             ct.POINTER(PROPVARIANT))(ct.byref(key), ct.byref(pv))
        try:
            VT_LPWSTR = 31
            return ct.wstring_at(pv.val) if pv.vt == VT_LPWSTR and pv.val else ""
        finally:
            ct.windll.ole32.PropVariantClear(ct.byref(pv))
    finally:
        _release(store)


# -------------------------------------------------------------- window -----

class WindowsPlacer:
    """orbit's window onto a screen, and back. Coordinates are real pixels:
    every call runs with this thread made per-monitor DPI aware (v2)."""

    def on_screen(self, hwnd, screen) -> bool:
        with _PerMonitorDpi():
            r = _window_rect(hwnd)
        cx, cy = (r[0] + r[2]) // 2, (r[1] + r[3]) // 2
        return (screen["x"] <= cx < screen["x"] + screen["w"]
                and screen["y"] <= cy < screen["y"] + screen["h"])

    def place(self, hwnd, screen) -> bytes:
        """Centre the window on `screen` (no bigger than 90% of it) and return
        Windows' own record of where it was, for `restore`."""
        u = _user32()
        with _PerMonitorDpi():
            wp = _placement_type()()
            wp.length = _c().sizeof(wp)
            if not u.GetWindowPlacement(hwnd, _c().byref(wp)):
                raise OSError("GetWindowPlacement failed")
            saved = bytes(wp)
            if u.IsZoomed(hwnd) or u.IsIconic(hwnd):
                u.ShowWindow(hwnd, 9)                    # SW_RESTORE
            left, top, right, bottom = _window_rect(hwnd)
            w = min(right - left, int(screen["w"] * 0.9))
            h = min(bottom - top, int(screen["h"] * 0.9))
            x = screen["x"] + (screen["w"] - w) // 2
            y = screen["y"] + (screen["h"] - h) // 2
            SWP_NOZORDER, SWP_NOACTIVATE = 0x4, 0x10
            if not u.SetWindowPos(hwnd, None, x, y, w, h,
                                  SWP_NOZORDER | SWP_NOACTIVATE):
                raise OSError("SetWindowPos failed")
            return saved

    def restore(self, hwnd, saved: bytes) -> None:
        u = _user32()
        with _PerMonitorDpi():
            wp = _placement_type().from_buffer_copy(saved)
            if not u.IsWindowVisible(hwnd):
                wp.showCmd = 0                           # SW_HIDE: never show it
            elif wp.showCmd == 2:                        # SW_SHOWMINIMIZED
                wp.showCmd = 1                           # → SW_SHOWNORMAL
            if not u.SetWindowPlacement(hwnd, _c().byref(wp)):
                raise OSError("SetWindowPlacement failed")


def _user32():
    ct = _c()
    from ctypes import wintypes
    u = ct.WinDLL("user32", use_last_error=True)
    for name in ("GetWindowPlacement", "SetWindowPlacement", "GetWindowRect"):
        getattr(u, name).argtypes = [wintypes.HWND, ct.c_void_p]
    for name in ("IsZoomed", "IsIconic", "IsWindowVisible"):
        getattr(u, name).argtypes = [wintypes.HWND]
    u.ShowWindow.argtypes = [wintypes.HWND, ct.c_int]
    u.SetWindowPos.argtypes = [wintypes.HWND, wintypes.HWND, ct.c_int, ct.c_int,
                               ct.c_int, ct.c_int, ct.c_uint]
    return u


def _window_rect(hwnd) -> tuple[int, int, int, int]:
    from ctypes import wintypes
    r = wintypes.RECT()
    if not _user32().GetWindowRect(hwnd, _c().byref(r)):
        raise OSError("GetWindowRect failed")
    return (r.left, r.top, r.right, r.bottom)


def _placement_type():
    ct = _c()
    from ctypes import wintypes

    class WINDOWPLACEMENT(ct.Structure):
        _fields_ = [("length", ct.c_uint), ("flags", ct.c_uint),
                    ("showCmd", ct.c_uint), ("ptMin", wintypes.POINT),
                    ("ptMax", wintypes.POINT), ("rcNormal", wintypes.RECT)]
    return WINDOWPLACEMENT
