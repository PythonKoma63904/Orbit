"""The API key assistant, driven in a real page (plan 2026-12-08-api-key-assistant).

Headless Edge over CDP on a throwaway data dir. Every outside door is faked:
`webbrowser.open` and the URI opener only record (nothing opens a browser
tab), the server's clipboard is a FAKE the test "copies" into between polls
(`app.config["CLIPBOARD"]`), and the page's `navigator.clipboard.writeText` is
replaced before the page boots so nothing here ever touches a real clipboard.

What is pinned: the IGDB button copies https://localhost BEFORE it opens
Twitch, then listens; a copied Client ID and then Secret land in their own
boxes and Settings saves each at once; while IGDB listens, a lookalike of
another key (a commit id, an MD5) changes nothing; a new secret for an app
already set up is ASKED about, never guessed; pasting a key into the wrong box routes it — and
a key with no box on this screen pastes as normal; the wizard fills and its
Save & continue saves; a typed key still waits for Save; the clipboard
refusing puts the link in an orbit box; and leaving the page stops the asking.
"""
import json
import threading
import time
import urllib.request

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the API key assistant net DID NOT RUN. Check by "
    "hand: Settings → General, press 'Open Twitch — copies the redirect link' "
    "(the Twitch page opens, Ctrl+V pastes https://localhost), copy the Client "
    "ID there and watch it appear in orbit; while Twitch listens, copy a git "
    "commit id and see that the IsThereAnyDeal box does not change; leave "
    "Settings and the listening stops."))

BROWSED, OPENED = [], []
# made up, in the real shapes (api-keys-derive.js)
TWITCH_ID = "a1b2c3d4e5f6g7h8i9j0k1l2m3n4o5"
TWITCH_SECRET = "z9y8x7w6v5u4t3s2r1q0p9o8n7m6l5"
SGDB = "0123456789abcdef0123456789abcdef"
SGDB2 = "fedcba9876543210fedcba9876543210"
ITAD = "0123456789abcdef0123456789abcdef01234567"
TWITCH_PAGE = "https://dev.twitch.tv/console/apps/create"
SGDB_PAGE = "https://www.steamgriddb.com/profile/preferences/api"
KEYS = ("igdb_client_id", "igdb_client_secret", "sgdb_api_key", "itad_api_key")


class FakeClipboard:
    """What app/clipboard.py answers, minus Windows: a counter and a text."""

    def __init__(self):
        self.seq, self.text = 1, ""

    def sequence(self):
        return self.seq

    def read_text(self):
        return self.text

    def copy(self, text):
        self.text = text
        self.seq += 1


FAKE = FakeClipboard()

# Before the page boots: a recording clipboard (and a switch to make it
# refuse), a log of the copy and the open in the order they happened, and a
# count of the clipboard polls.
STUB = """
window.__log = []; window.__polls = 0; window.__clipFails = false;
Clipboard.prototype.writeText = function (t) {
  if (window.__clipFails) return Promise.reject(new DOMException('refused', 'NotAllowedError'));
  window.__log.push('copy:' + t); return Promise.resolve();
};
const __fetch = window.fetch;
window.fetch = function (url, opts) {
  const u = String(url);
  if (u.includes('/api/open-url')) window.__log.push('open:' + JSON.parse(opts.body).url);
  if (u.includes('/api/clipboard/key')) window.__polls++;
  return __fetch.apply(this, arguments);
};
"""


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.api import routes
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("keys")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["STORE_EXTRAS_FETCHER"] = lambda *a, **k: {}
    app.config["DLC_RESOLVER"] = lambda *a, **k: []
    app.config["URI_OPENER"] = OPENED.append
    app.config["CLIPBOARD"] = FAKE
    real_open = routes.webbrowser.open
    routes.webbrowser.open = BROWSED.append
    db.connect(data_dir / "library.db").close()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()
    routes.webbrowser.open = real_open


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1440, 900)
    b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": STUB})
    yield b
    b.close()


def _wait(browser, cond, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({cond})"):
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


def _goto(browser, url, ready):
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    return _wait(browser, ready, 25.0)


def _settings(app_url):
    with urllib.request.urlopen(f"{app_url}/api/settings", timeout=10) as r:
        return json.load(r)


def _put(app_url, values):
    """Saved keys, as orbit's own Python callers send them (no Origin — the
    guard lets it through, as it does single_instance.py)."""
    req = urllib.request.Request(
        f"{app_url}/api/settings", method="PUT", data=json.dumps(values).encode(),
        headers={"Content-Type": "application/json"})
    urllib.request.urlopen(req, timeout=10).close()


def _reset(app_url):
    """Every key empty again."""
    _put(app_url, {k: "" for k in KEYS})


def _heard(browser):
    """Let the watch answer two more polls, so whatever was just copied has
    certainly been heard (or ignored) before the test looks."""
    n = browser.eval("window.__polls")
    assert _wait(browser, f"window.__polls >= {n + 2}")


def _dialog(browser):
    """The OPEN orbit dialog, by computed display (a node can merely exist)."""
    return browser.eval("""(() => { const d = document.getElementById('app-dialog');
      if (!d || getComputedStyle(d).display === 'none') return null;
      return {title: d.querySelector('h2')?.textContent || '',
              buttons: [...d.querySelectorAll('.dlg-row button')].map(b => b.textContent.trim())}; })()""")


def _until_saved(app_url, key, value, timeout=8.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if _settings(app_url).get(key) == value:
            return True
        time.sleep(0.15)
    return False


def _card(browser, service):
    return browser.eval(f"""(() => {{
      const c = document.querySelector('.ka-card[data-service="{service}"]');
      if (!c) return null;
      const st = c.querySelector('.ka-status');
      return {{ armed: c.classList.contains('armed'),
               pill: c.querySelector('.ds').textContent.trim(),
               button: c.querySelector('.ka-go').textContent.trim(),
               status: getComputedStyle(st).display === 'none' ? '' : st.textContent.trim(),
               boxes: Object.fromEntries([...c.querySelectorAll('[data-key]')]
                 .map((i) => [i.dataset.key, i.value])) }}; }})()""")


def _press(browser, service):
    browser.eval(f"document.querySelector('.ka-card[data-service=\"{service}\"] .ka-go').click()")


def _arm(browser, app_url, service, route="#/settings/general"):
    """Open the page fresh, press the card's button, and wait until the watch
    has its baseline (the SECOND poll is only sent once the first answered —
    a copy before that would BE the baseline and never be heard)."""
    assert _goto(browser, f"{app_url}/{route}",
                 f"document.querySelector('.ka-card[data-service=\"{service}\"] .ka-go')")
    BROWSED.clear()
    _press(browser, service)
    assert _wait(browser, f"document.querySelector('.ka-card[data-service=\"{service}\"]')"
                          ".classList.contains('armed')"), f"{service} never started listening"
    assert _wait(browser, "window.__polls >= 2"), "the watch never took its baseline"


def _paste(browser, sel, text):
    return browser.eval(f"""(() => {{ const dt = new DataTransfer(); dt.setData('text/plain', {text!r});
      const ev = new ClipboardEvent('paste', {{clipboardData: dt, bubbles: true, cancelable: true}});
      document.querySelector({sel!r}).dispatchEvent(ev); return ev.defaultPrevented; }})()""")


def test_the_igdb_button_copies_the_link_then_opens_twitch_and_listens(browser, app_url):
    _reset(app_url)
    _arm(browser, app_url, "igdb")
    assert browser.eval("window.__log") == ["copy:https://localhost", f"open:{TWITCH_PAGE}"], (
        "the redirect link must be on the clipboard BEFORE the browser opens "
        "(writeText needs orbit's window focused)")
    assert BROWSED == [TWITCH_PAGE]
    card = _card(browser, "igdb")
    assert card["button"] == "Stop listening", card
    assert "OAuth Redirect URLs" in card["status"] and "Client ID" in card["status"], card
    assert card["pill"] == "not set up", card
    # the other cards are not listening and say nothing
    assert _card(browser, "sgdb")["status"] == "" and not _card(browser, "sgdb")["armed"]


def test_the_client_id_then_the_secret_land_in_their_boxes_and_are_saved(browser, app_url):
    _reset(app_url)
    _arm(browser, app_url, "igdb")
    FAKE.copy(TWITCH_ID)
    assert _wait(browser, f"document.querySelector('#igdb-id').value === {TWITCH_ID!r}"), \
        _card(browser, "igdb")
    assert _until_saved(app_url, "igdb_client_id", TWITCH_ID), "a recognised key is saved at once"
    assert _wait(browser, "document.querySelector('.ka-card[data-service=igdb] .ka-status')"
                          ".textContent.startsWith('Client ID saved')"), _card(browser, "igdb")
    card = _card(browser, "igdb")
    assert card["status"] == "Client ID saved — now press New Secret and copy it.", card
    assert card["boxes"]["igdb_client_secret"] == "" and card["armed"], card

    FAKE.copy(TWITCH_SECRET)
    assert _wait(browser, f"document.querySelector('#igdb-secret').value === {TWITCH_SECRET!r}")
    assert _until_saved(app_url, "igdb_client_secret", TWITCH_SECRET)
    assert _wait(browser, "document.querySelector('.ka-card[data-service=igdb] .ka-status')"
                          ".textContent === 'Client Secret saved — IGDB is ready.'"), \
        _card(browser, "igdb")
    card = _card(browser, "igdb")
    assert card["boxes"]["igdb_client_id"] == TWITCH_ID, "the secret must not move the ID"
    assert not card["armed"] and card["pill"] == "connected", card
    # every box of the armed service is filled: the watch is over, nothing is asked
    n = browser.eval("window.__polls")
    time.sleep(2.5)
    assert browser.eval("window.__polls") == n, "the watch kept asking after the last box"


def test_while_igdb_listens_a_lookalike_of_another_key_changes_nothing(browser, app_url):
    """The user is a developer: a git commit id is 40 hex — an IsThereAnyDeal key's
    exact shape — and an MD5 is SteamGridDB's. Copied while Twitch listens,
    they used to overwrite AND save over the user's working keys (review, 2026-12-08).
    The listening now takes only the keys of the card the user pressed."""
    _reset(app_url)
    _put(app_url, {"sgdb_api_key": SGDB, "itad_api_key": ITAD})
    _arm(browser, app_url, "igdb")
    for lookalike in ("9f8e7d6c5b4a39281706f5e4d3c2b1a098765432",   # a commit id
                      "d41d8cd98f00b204e9800998ecf8427e"):          # an MD5
        FAKE.copy(lookalike)
        _heard(browser)
    assert browser.eval("document.querySelector('#itad-key').value") == ITAD
    assert browser.eval("document.querySelector('#sgdb-key').value") == SGDB
    s = _settings(app_url)
    assert (s["itad_api_key"], s["sgdb_api_key"]) == (ITAD, SGDB), s
    assert _card(browser, "itad")["status"] == "" and _card(browser, "sgdb")["status"] == ""
    igdb = _card(browser, "igdb")
    assert igdb["armed"] and igdb["boxes"] == {"igdb_client_id": "", "igdb_client_secret": ""}, igdb
    # Stop listening ends it, and the line goes quiet
    _press(browser, "igdb")
    assert _wait(browser, "!document.querySelector('.ka-card[data-service=igdb]')"
                          ".classList.contains('armed')")
    igdb = _card(browser, "igdb")
    assert igdb["status"] == "" and igdb["button"].startswith("Open Twitch"), igdb


def test_a_new_secret_for_an_app_already_set_up_is_asked_about_not_guessed(browser, app_url):
    """IGDB set up, the user presses New Secret and copies ONLY the secret — the
    natural way to replace a revoked one. orbit used to guess 'a new app's ID'
    and SAVE the user's secret as the user's Client ID. Now it asks, in an orbit dialog."""
    _reset(app_url)
    _put(app_url, {"igdb_client_id": TWITCH_ID, "igdb_client_secret": TWITCH_SECRET})
    new_secret = "n3wn3wn3wn3wn3wn3wn3wn3wn3wn3w"
    _arm(browser, app_url, "igdb")
    FAKE.copy(new_secret)
    assert _wait(browser, "document.getElementById('app-dialog')"
                          " && getComputedStyle(document.getElementById('app-dialog')).display !== 'none'"),         _card(browser, "igdb")
    d = _dialog(browser)
    assert d["title"] == "Client ID or Client Secret?", d
    assert d["buttons"] == ["Client ID", "Client Secret", "Neither"], d
    time.sleep(0.4)
    s = _settings(app_url)
    assert (s["igdb_client_id"], s["igdb_client_secret"]) == (TWITCH_ID, TWITCH_SECRET),         "nothing is filled or saved before the user answers"
    browser.eval("document.querySelector('#app-dialog [data-v=\"igdb_client_secret\"]').click()")
    assert _until_saved(app_url, "igdb_client_secret", new_secret)
    assert _settings(app_url)["igdb_client_id"] == TWITCH_ID, "the ID is untouched"
    assert _wait(browser, "document.querySelector('.ka-card[data-service=igdb] .ka-status')"
                          ".textContent === 'Client Secret saved — IGDB is ready.'"),         _card(browser, "igdb")
    card = _card(browser, "igdb")
    assert card["boxes"] == {"igdb_client_id": TWITCH_ID, "igdb_client_secret": new_secret}, card
    assert not card["armed"], "IGDB is ready, so the listening is over"


def test_a_key_pasted_into_the_wrong_box_goes_to_its_own(browser, app_url):
    _reset(app_url)
    assert _goto(browser, f"{app_url}/#/settings/general", "document.querySelector('#igdb-id')")
    assert _paste(browser, "#igdb-id", SGDB2) is True
    assert _wait(browser, f"document.querySelector('#sgdb-key').value === {SGDB2!r}")
    assert browser.eval("document.querySelector('#igdb-id').value") == ""
    assert _until_saved(app_url, "sgdb_api_key", SGDB2), "a recognised paste is saved too"
    # inside its own service, the box the user pasted into wins
    assert _paste(browser, "#igdb-secret", TWITCH_SECRET) is True
    assert _wait(browser, f"document.querySelector('#igdb-secret').value === {TWITCH_SECRET!r}")
    assert browser.eval("document.querySelector('#igdb-id').value") == ""
    # anything that is not a key pastes as normal
    assert _paste(browser, "#igdb-id", "hello there") is False


def test_a_typed_key_still_waits_for_save(browser, app_url):
    _reset(app_url)
    assert _goto(browser, f"{app_url}/#/settings/general", "document.querySelector('#itad-key')")
    browser.eval(f"""(() => {{ const i = document.querySelector('#itad-key');
      i.value = {ITAD!r}; i.dispatchEvent(new Event('input', {{bubbles: true}})); }})()""")
    assert _wait(browser, "document.querySelector('.ka-card[data-service=itad] .ds')"
                          ".textContent === 'connected'"), _card(browser, "itad")
    time.sleep(0.6)
    assert _settings(app_url)["itad_api_key"] == "", "typing must not save by itself"
    browser.eval("document.querySelector('#save').click()")
    assert _until_saved(app_url, "itad_api_key", ITAD)


def test_the_wizard_fills_the_key_and_save_and_continue_saves_it(browser, app_url):
    _reset(app_url)
    assert _goto(browser, f"{app_url}/#/welcome", "document.querySelector('#ob-start')")
    browser.eval("document.querySelector('#ob-start').click()")
    assert _wait(browser, "document.querySelector('#ob-keys .ka-card')")
    services = browser.eval("[...document.querySelectorAll('.ka-card')].map((c) => c.dataset.service)")
    assert services == ["igdb", "sgdb"], "ITAD stays out of first-run"
    # an IsThereAnyDeal key has no box here, so it pastes as normal — never swallowed
    assert _paste(browser, "#ob-sgdb", ITAD) is False
    browser.eval("window.__log = []")
    BROWSED.clear()
    _press(browser, "sgdb")
    assert _wait(browser, "document.querySelector('.ka-card[data-service=sgdb]').classList.contains('armed')")
    before = browser.eval("window.__polls")
    assert _wait(browser, f"window.__polls >= {before + 2}")
    assert browser.eval("window.__log") == [f"open:{SGDB_PAGE}"], "SteamGridDB copies nothing"
    assert BROWSED == [SGDB_PAGE]
    FAKE.copy(SGDB)
    assert _wait(browser, f"document.querySelector('#ob-sgdb').value === {SGDB!r}")
    assert _wait(browser, "document.querySelector('.ka-card[data-service=sgdb] .ka-status')"
                          ".textContent === 'API key filled in — SteamGridDB is ready.'"), \
        _card(browser, "sgdb")
    time.sleep(0.4)
    assert _settings(app_url)["sgdb_api_key"] == "", "the wizard saves on Save & continue"
    browser.eval("document.querySelector('#ob-keys-next').click()")
    assert _wait(browser, "document.querySelector('#ob-scan')")
    s = _settings(app_url)
    assert s["sgdb_api_key"] == SGDB, s
    assert s["igdb_client_id"] == "" and s["igdb_client_secret"] == ""


@pytest.mark.parametrize("size", [(1024, 720), (1440, 800), (1920, 1080)])
def test_the_wizard_keys_step_is_whole_in_a_short_window(browser, app_url, size):
    """The keys step got taller with its cards, and `.welcome` (a flex item of
    the 100vh `#view`) shrank to the window while centring it — so the card
    overflowed UPWARD, its top edge and heading off the top where no scroll
    reaches (1024x720: top at -11px). Height sweep, the usual way."""
    _reset(app_url)
    browser.resize(*size)
    try:
        assert _goto(browser, f"{app_url}/#/welcome", "document.querySelector('#ob-start')")
        browser.eval("document.querySelector('#ob-start').click()")
        assert _wait(browser, "document.querySelector('#ob-keys .ka-card')")
        _press(browser, "igdb")              # listening: its step line makes it tallest
        assert _wait(browser, "document.querySelector('.ka-card.armed')")
        got = browser.eval("""(() => { const v = document.getElementById('view');
          v.scrollTop = 0;
          const top = document.querySelector('.welcome-card').getBoundingClientRect().top;
          v.scrollTop = v.scrollHeight;
          const row = document.querySelector('#ob-keys-next').getBoundingClientRect();
          const out = { top, rowBottom: row.bottom, h: innerHeight };
          v.scrollTop = 0; return out; })()""")
        assert got["top"] >= 0, f"{size}: the card starts {got['top']}px above the window"
        assert got["rowBottom"] <= got["h"], f"{size}: Save & continue can't be scrolled to: {got}"
        _press(browser, "igdb")              # Stop listening
    finally:
        browser.resize(1440, 900)


def test_when_the_clipboard_refuses_the_link_waits_in_an_orbit_box(browser, app_url):
    _reset(app_url)
    assert _goto(browser, f"{app_url}/#/settings/general",
                 "document.querySelector('.ka-card[data-service=igdb] .ka-go')")
    browser.eval("window.__clipFails = true")
    BROWSED.clear()
    try:
        _press(browser, "igdb")
        assert _wait(browser, "document.querySelector('#app-dialog .dlg-input')")
        got = browser.eval("""(() => { const d = document.getElementById('app-dialog');
          return { display: getComputedStyle(d).display,
                   value: d.querySelector('.dlg-input').value,
                   title: d.querySelector('h2').textContent }; })()""")
        assert got["display"] != "none" and got["value"] == "https://localhost", got
        time.sleep(0.3)
        assert BROWSED == [], "Twitch must wait until the user has the link"
        browser.eval("document.querySelector('#app-dialog [data-v=\"__ok\"]').click()")
        deadline = time.time() + 5
        while not BROWSED and time.time() < deadline:
            time.sleep(0.1)
        assert BROWSED == [TWITCH_PAGE]
        assert _wait(browser, "document.querySelector('.ka-card[data-service=igdb]')"
                              ".classList.contains('armed')")
        _press(browser, "igdb")                              # Stop listening
    finally:
        browser.eval("window.__clipFails = false")


def test_leaving_the_page_stops_the_listening(browser, app_url):
    _reset(app_url)
    _arm(browser, app_url, "sgdb")
    assert _wait(browser, "window.__polls >= 4"), "it is not polling about once a second"
    browser.eval("location.hash = '#/library'")
    assert _wait(browser, "!document.querySelector('.ka-card')")
    time.sleep(1.6)                 # a tick already scheduled sees its page gone
    n = browser.eval("window.__polls")
    browser.eval("window.dispatchEvent(new Event('focus'))")   # the module-level ear
    time.sleep(2.5)
    assert browser.eval("window.__polls") == n, (
        f"{browser.eval('window.__polls') - n} clipboard polls after the page left")
    # and what the user copies now goes nowhere
    FAKE.copy(SGDB2)
    time.sleep(0.5)
    assert _settings(app_url)["sgdb_api_key"] == ""
