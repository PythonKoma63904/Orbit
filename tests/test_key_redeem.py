""""Paste a key": the key is never stored or logged anywhere.

The key leaves the page once — Steam's and GOG's redeem links carry it — and it
does so as the POST body of /api/open-url, so it never appears in a request
path. These hold that: nothing orbit logs at any level mentions it, nothing in
the data folder gains it, and the two modules that touch it hand it to nothing
but the store link and the clipboard. Made-up keys only; webbrowser.open is
faked, so no test opens a page.
"""
import logging
import re
from pathlib import Path

from app.server import create_app

JS = Path(__file__).resolve().parents[1] / "app" / "web" / "js"
KEY = "7XK2P-AB3CD-9QWER"


class _Everything(logging.Handler):
    def __init__(self):
        super().__init__(level=logging.DEBUG)
        self.lines = []

    def emit(self, record):
        self.lines.append(self.format(record))


def test_redeeming_a_key_logs_and_stores_nothing(tmp_path, monkeypatch):
    opened = []
    monkeypatch.setattr("app.api.routes.webbrowser.open", opened.append)
    app = create_app(tmp_path)
    catch = _Everything()
    root = logging.getLogger()
    old_level = root.level
    root.addHandler(catch)
    root.setLevel(logging.DEBUG)
    try:
        client = app.test_client()
        for url in (f"https://store.steampowered.com/account/registerkey?key={KEY}",
                    f"https://www.gog.com/redeem/{KEY.replace('-', '')}X"):
            r = client.post("/api/open-url", json={"url": url},
                            headers={"Origin": "http://localhost",
                                     "Sec-Fetch-Site": "same-origin"})
            assert r.status_code == 200, r.get_json()
        # a refused write is logged — by path and headers, never by body
        client.post("/api/open-url", json={"url": f"https://x/?key={KEY}"},
                    headers={"Origin": "https://evil.example"})
    finally:
        root.removeHandler(catch)
        root.setLevel(old_level)
    assert opened[0].endswith(KEY)                       # it did reach the store link
    assert catch.lines, "nothing was logged at all — the probe saw nothing"
    assert not [l for l in catch.lines if "7XK2P" in l]
    for f in tmp_path.rglob("*"):
        if f.is_file():
            assert b"7XK2P" not in f.read_bytes(), f


def test_the_key_modules_hand_the_key_to_nothing_else():
    """No storage, no console, no other endpoint: the only exits are the
    store link (openExternal) and the clipboard."""
    for name in ("key-derive.js", "key-redeem.js"):
        src = (JS / name).read_text(encoding="utf-8")
        for banned in ("localStorage", "sessionStorage", "indexedDB", "console.",
                       "fetch(", "document.cookie", "patchSettings", "saveDisplay"):
            assert banned not in src, f"{name} uses {banned}"
    api_calls = set(re.findall(r"import \{([^}]*)\} from \"\./api\.js\"",
                               (JS / "key-redeem.js").read_text(encoding="utf-8")))
    assert {n.strip() for c in api_calls for n in c.split(",")} == {"openExternal"}


def test_the_paste_listener_is_bound_once_and_the_palette_offers_it():
    app_js = (JS / "app.js").read_text(encoding="utf-8")
    assert 'import "./key-redeem.js";' in app_js
    src = (JS / "key-redeem.js").read_text(encoding="utf-8")
    # module level: the line starts at column 0, outside any function
    assert re.search(r'^document\.addEventListener\("paste"', src, re.M)
    palette = (JS / "command-palette.js").read_text(encoding="utf-8")
    assert "Redeem a key" in palette and "askForKey" in palette
