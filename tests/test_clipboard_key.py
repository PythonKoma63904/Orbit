"""The API key assistant's ear: POST /api/clipboard/key.

The user presses "Open Twitch", copies the Client ID in the browser, and orbit fills
it in. The clipboard is read in PYTHON (app/clipboard.py): in the page,
navigator.clipboard.readText() raises WebView2's native permission prompt and
only works while orbit has focus — exactly when the user is copying in a browser.

What these hold: arming takes a baseline without reading; an unchanged
clipboard is not read; only ONE key-shaped word ever leaves the server (never
prose, a link, a path, a password with spaces); a busy clipboard is not an
answer (the counter is not advanced, so the next poll reads); a page orbit
didn't serve is refused; nothing is logged; a text too big to be a key is
never pulled in. No test reads what the clipboard holds: the route gets a fake
(conftest makes the default inert), read_text() runs against a fake ctypes
layer, and the one real call asks Windows only for the change counter.
"""
import ctypes
import logging
import sys

import pytest

from app import clipboard
from app.clipboard import ClipboardBusy
from app.server import create_app

OWN = {"Origin": "http://localhost", "Sec-Fetch-Site": "same-origin"}

# The key shapes (length + class only): Twitch ID/secret, SteamGridDB,
# IsThereAnyDeal. Made-up values.
TWITCH = "k3j9x0q2m5n8b1v4c7z6a0s9d2f5g8"
SGDB = "0123456789abcdef0123456789abcdef"
ITAD = "0123456789abcdef0123456789abcdef01234567"


class FakeClipboard:
    def __init__(self, seq=7, text=None):
        self.seq, self.text, self.reads, self.busy = seq, text, 0, False

    def copy(self, text):
        self.seq += 1
        self.text = text

    def sequence(self):
        return self.seq

    def read_text(self):
        self.reads += 1
        if self.busy:
            raise ClipboardBusy
        return self.text


@pytest.fixture
def board(tmp_path):
    fake = FakeClipboard()
    app = create_app(tmp_path)
    app.config["CLIPBOARD"] = fake
    fake.client = app.test_client()
    return fake


def _ask(board, since):
    r = board.client.post("/api/clipboard/key", json={"since": since}, headers=OWN)
    assert r.status_code == 200, r.status_code
    return r.get_json()


def test_arming_takes_a_baseline_without_reading(board):
    board.text = TWITCH                       # already there before the user armed it
    assert _ask(board, None) == {"seq": 7, "token": None}
    r = board.client.post("/api/clipboard/key", json={}, headers=OWN)
    assert r.get_json() == {"seq": 7, "token": None}
    assert board.reads == 0


def test_an_unchanged_clipboard_is_not_read(board):
    board.text = TWITCH
    assert _ask(board, 7) == {"seq": 7, "token": None}
    assert board.reads == 0


@pytest.mark.parametrize("key", [TWITCH, SGDB, ITAD])
def test_a_copied_key_comes_back(board, key):
    board.copy(f"  {key}\r\n")                # a double-click copy drags whitespace
    assert _ask(board, 7) == {"seq": 8, "token": key}
    assert board.reads == 1


@pytest.mark.parametrize("text", [
    "hey, are we still on for tonight?",
    f"{TWITCH}\n{SGDB}",                      # two words is not one key
    "https://localhost",                      # what orbit itself copies
    "https://dev.twitch.tv/console/apps/create",
    r"C:\Users\someone\Documents\passwords.txt",
    "correct horse battery staple",
    "abc123def456",                           # too short
    "a" * 129,                                # too long
    "",
    None,                                     # no text on the clipboard
])
def test_anything_else_never_leaves_the_server(board, text):
    board.copy(text)
    assert _ask(board, 7) == {"seq": 8, "token": None}


def test_a_busy_clipboard_is_not_an_answer(board):
    board.copy(SGDB)
    board.busy = True
    assert _ask(board, 7) == {"seq": 7, "token": None}   # NOT advanced
    board.busy = False
    assert _ask(board, 7) == {"seq": 8, "token": SGDB}   # the next poll reads
    assert board.reads == 2


@pytest.mark.parametrize("headers", [
    {"Origin": "http://evil.example"},
    {"Origin": "http://evil.example", "Sec-Fetch-Site": "cross-site"},
    {"Host": "evil.example:8756", "Origin": "http://evil.example:8756",
     "Sec-Fetch-Site": "same-origin"},        # a DNS-rebinding page
])
def test_a_page_orbit_did_not_serve_is_refused(board, headers):
    board.copy(TWITCH)
    r = board.client.post("/api/clipboard/key", json={"since": 7}, headers=headers)
    assert r.status_code == 403
    assert TWITCH.encode() not in r.data
    assert board.reads == 0


def test_a_key_is_never_logged(board):
    lines = []

    class Everything(logging.Handler):
        def emit(self, record):
            lines.append(self.format(record))

    catch = Everything(level=logging.DEBUG)
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(catch)
    root.setLevel(logging.DEBUG)
    try:
        board.copy(TWITCH)
        assert _ask(board, 7)["token"] == TWITCH
        board.client.post("/api/clipboard/key", json={"since": 7},
                          headers={"Origin": "http://evil.example"})
    finally:
        root.removeHandler(catch)
        root.setLevel(old_level)
    assert lines, "nothing was logged at all — the probe saw nothing"
    assert not [line for line in lines if TWITCH in line]


def test_no_test_app_reaches_the_real_clipboard(tmp_path):
    """tests/conftest.py gives every app built without a CLIPBOARD an inert
    one. The baseline call reads only the change counter, never the content."""
    from app.api import routes
    assert routes.clipboard is not clipboard
    r = create_app(tmp_path).test_client().post(
        "/api/clipboard/key", json={"since": None}, headers=OWN)
    seq = r.get_json()["seq"]
    assert seq == 0


@pytest.mark.skipif(sys.platform != "win32", reason="the clipboard is Windows' here")
def test_the_real_clipboard_counter_answers():
    """The one real call: Windows' change COUNTER, never what the board holds."""
    assert isinstance(clipboard.sequence(), int)


@pytest.mark.skipif(sys.platform != "win32", reason="the clipboard is Windows' here")
def test_read_text_calls_are_declared_for_64_bit_handles():
    """Left to ctypes' defaults, a HANDLE or pointer comes back as a 32-bit
    int and read_text() locks and reads a wrong address. Checked by
    declaration, so no test has to open the real clipboard to catch it."""
    from ctypes import wintypes as w
    u, k = clipboard._user32, clipboard._kernel32
    for fn, args, res in (
            (u.OpenClipboard, [w.HWND], w.BOOL),
            (u.CloseClipboard, [], w.BOOL),
            (u.IsClipboardFormatAvailable, [w.UINT], w.BOOL),
            (u.GetClipboardData, [w.UINT], w.HANDLE),
            (k.GlobalSize, [w.HGLOBAL], ctypes.c_size_t),
            (k.GlobalLock, [w.HGLOBAL], w.LPVOID),
            (k.GlobalUnlock, [w.HGLOBAL], w.BOOL)):
        assert list(fn.argtypes or []) == args, fn.__name__
        assert fn.restype is res, fn.__name__


class FakeWindows:
    """user32 + kernel32 over a clipboard holding `text` — read_text() runs
    its real code against this, never against the real clipboard."""
    def __init__(self, text):
        self.block = ctypes.create_unicode_buffer(text)   # NUL-terminated
        self.locks = 0

    def OpenClipboard(self, hwnd): return 1
    def CloseClipboard(self): return 1
    def IsClipboardFormatAvailable(self, fmt): return fmt == clipboard.CF_UNICODETEXT
    def GetClipboardData(self, fmt): return 0x1234
    def GlobalSize(self, handle): return 2 * len(self.block)   # UTF-16 bytes
    def GlobalUnlock(self, handle): return 1

    def GlobalLock(self, handle):
        self.locks += 1
        return ctypes.addressof(self.block)


@pytest.mark.parametrize("text, read", [
    (f"  {TWITCH}\r\n", True),
    ("x" * 511, True),                        # 512 chars with the NUL = 1024 bytes
    ("x" * 512, False),                       # 1026 bytes: over the cap
    ("a long letter someone copied. " * 400, False),
])
def test_a_big_text_is_never_pulled_into_orbit(monkeypatch, text, read):
    """A key is at most 128 characters; a bigger block is neither locked nor
    read, so a long text never enters orbit's memory at all."""
    fake = FakeWindows(text)
    monkeypatch.setattr(clipboard, "_user32", fake)
    monkeypatch.setattr(clipboard, "_kernel32", fake, raising=False)
    monkeypatch.setattr(clipboard, "_EXCLUDED", 0xC0DE, raising=False)
    assert clipboard.read_text() == (text if read else None)
    assert fake.locks == int(read)
