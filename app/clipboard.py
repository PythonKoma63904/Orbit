"""Read the Windows clipboard, for the API key assistant.

Read here and not in the page: pywebview handles no WebView2
PermissionRequested, so navigator.clipboard.readText() would raise WebView2's
native permission prompt — and it only works while orbit's window has focus,
which is exactly when the user is NOT copying (they are in their browser).
POST /api/clipboard/key is the only caller, and it lets one key-shaped word
out. Stdlib ctypes; inert (0 / None) off Windows.
"""
import ctypes
import sys

CF_UNICODETEXT = 13
# A key is at most 128 characters (256 bytes of UTF-16). Anything bigger than
# this is never pulled into orbit; generous because GlobalSize may round up.
MAX_BYTES = 1024


class ClipboardBusy(Exception):
    """Another program has the clipboard open. Busy is not "empty"."""


if sys.platform == "win32":
    from ctypes import wintypes as _w

    # private DLL objects: argtypes set here can't change anyone else's
    # ctypes.windll.user32 (64-bit handles need them declared)
    _user32 = ctypes.WinDLL("user32", use_last_error=True)
    _kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    for _fn, _args, _res in (
            (_user32.GetClipboardSequenceNumber, [], _w.DWORD),
            (_user32.OpenClipboard, [_w.HWND], _w.BOOL),
            (_user32.CloseClipboard, [], _w.BOOL),
            (_user32.IsClipboardFormatAvailable, [_w.UINT], _w.BOOL),
            (_user32.GetClipboardData, [_w.UINT], _w.HANDLE),
            (_user32.RegisterClipboardFormatW, [_w.LPCWSTR], _w.UINT),
            (_kernel32.GlobalLock, [_w.HGLOBAL], _w.LPVOID),
            (_kernel32.GlobalUnlock, [_w.HGLOBAL], _w.BOOL),
            (_kernel32.GlobalSize, [_w.HGLOBAL], ctypes.c_size_t)):
        _fn.argtypes, _fn.restype = _args, _res
    # A password manager marks what it copies with this format, asking clipboard
    # monitors to look away. While the assistant listens, orbit is one.
    _EXCLUDED = _user32.RegisterClipboardFormatW(
        "ExcludeClipboardContentFromMonitorProcessing")
else:
    _user32 = None


def sequence() -> int:
    """Windows' clipboard change counter; 0 when there is nothing to ask."""
    return _user32.GetClipboardSequenceNumber() if _user32 else 0


def read_text() -> str | None:
    """The clipboard's text, or None when it holds no text or a password
    manager asked monitors to look away. Raises ClipboardBusy when another
    program holds it open."""
    if _user32 is None:
        return None
    if not _user32.OpenClipboard(None):
        raise ClipboardBusy
    try:
        if (_user32.IsClipboardFormatAvailable(_EXCLUDED)
                or not _user32.IsClipboardFormatAvailable(CF_UNICODETEXT)):
            return None
        handle = _user32.GetClipboardData(CF_UNICODETEXT)
        size = _kernel32.GlobalSize(handle) if handle else 0
        if size > MAX_BYTES:   # too big to be a key: not locked, not read
            return None
        ptr = _kernel32.GlobalLock(handle) if size else None
        if not ptr:
            return None
        try:   # bounded by the block's size: never read past it for a NUL
            text = ctypes.wstring_at(ptr, size // 2)
        finally:
            _kernel32.GlobalUnlock(handle)
        return text.split("\0", 1)[0]
    finally:
        _user32.CloseClipboard()
