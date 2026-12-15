"""The game page's extras, driven in a real page.

Headless Edge over CDP on a throwaway data dir with a hand-made library:
"Still refundable on Steam" under Play (quiet, then amber near the end, never
for a game the user owned before orbit knew the library), "Repair files…" on the
right-click menu where a launcher can repair (and the Steam confirm reaching
`steam://validate/<appid>`), and Ctrl+V of a CD key opening the redeem dialog
outside a text field only. Every outside door is faked: the URI opener and
`webbrowser.open` only record, so nothing opens Steam or a browser.
"""
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the game-page extras net DID NOT RUN. Check by "
    "hand: a Steam game bought in the last two weeks shows 'Still refundable "
    "on Steam' under Play; right-click an installed Steam game → Repair "
    "files…; press Ctrl+V on Home with a Steam key copied."))

OPENED, BROWSED = [], []
KEY = "7XK2P-AB3CD-9QWER"          # made up


def _iso(delta):
    return (datetime.now(timezone.utc) - delta).isoformat(timespec="seconds")


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.api import routes
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("gpx")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["STORE_EXTRAS_FETCHER"] = lambda *a, **k: {}   # a dict, not a list
    app.config["DLC_RESOLVER"] = lambda *a, **k: []
    app.config["URI_OPENER"] = OPENED.append
    real_open = routes.webbrowser.open
    routes.webbrowser.open = BROWSED.append
    conn = db.connect(data_dir / "library.db")
    rows = [  # id, title, provider, pid, installed, owned, first_seen, played
        (1, "HOOD", "steam", "2000001", 0, 1, _iso(timedelta(days=2, hours=-1)), 3780),
        (2, "Almost Gone", "steam", "2000002", 1, 1, _iso(timedelta(days=2)), 7200 - 600),
        (3, "Old Favourite", "steam", "2000003", 1, 1, None, 600),
        (4, "My Own Exe", "manual", None, 1, 0, None, 0),
    ]
    for gid, title, prov, pid, inst, owned, seen, played in rows:
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " installed, owned, first_seen_at, account_playtime_secs, launch_uri,"
            " exe_path, added_at, updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (gid, title, title.lower(), prov, pid, inst, owned, seen, played,
             f"steam://rungameid/{pid}" if prov == "steam" else None,
             "C:\\Games\\mine.exe" if prov == "manual" else None,
             _iso(timedelta(days=30)), _iso(timedelta(days=1))))
    conn.commit()
    conn.close()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()
    routes.webbrowser.open = real_open


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1440, 900)
    yield b
    b.close()


def _wait(browser, cond, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({cond})"):
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


def _goto(browser, url, ready):
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    return _wait(browser, ready, 25.0)


def _dialog(browser):
    """The OPEN dialog, read by computed display (a node can merely exist)."""
    return browser.eval("""(() => { const d = document.getElementById('app-dialog');
      if (!d || getComputedStyle(d).display === 'none') return null;
      return {title: d.querySelector('h2')?.textContent || '',
              msg: d.querySelector('.dlg-msg')?.textContent || '',
              buttons: [...d.querySelectorAll('.dlg-row button')].map(b => b.textContent.trim())}; })()""")


def _close_dialog(browser):
    browser.eval("document.querySelector('#app-dialog [data-v=\"__cancel\"]')?.click()")
    _wait(browser, "!document.getElementById('app-dialog')", 5)


def test_a_new_steam_game_says_it_is_still_refundable_and_turns_amber_near_the_end(browser, app_url):
    assert _goto(browser, f"{app_url}/#/game/1", "document.querySelector('.game-cta')")
    _wait(browser, "document.querySelector('.refund-line')", 5)
    line = browser.eval("""(() => { const l = document.querySelector('.refund-line');
      return l && {display: getComputedStyle(l).display, amber: l.classList.contains('amber'),
                   text: l.textContent.replace(/\\s+/g, ' ').trim()}; })()""")
    assert line and line["display"] != "none", line
    assert "Still refundable on Steam" in line["text"]
    assert "about 12 days and 57 min of play left" in line["text"]
    assert not line["amber"]

    assert _goto(browser, f"{app_url}/#/game/2", "document.querySelector('.game-cta')")
    _wait(browser, "document.querySelector('.refund-line')", 5)
    amber = browser.eval("""(() => { const l = document.querySelector('.refund-line');
      const warn = getComputedStyle(document.documentElement).getPropertyValue('--warn').trim();
      const probe = document.createElement('span'); probe.style.color = warn; document.body.append(probe);
      const want = getComputedStyle(probe).color; probe.remove();
      return l && {amber: l.classList.contains('amber'), want,
                   got: getComputedStyle(l.querySelector('.refund-text')).color}; })()""")
    assert amber and amber["amber"] and amber["got"] == amber["want"], amber

    assert _goto(browser, f"{app_url}/#/game/3", "document.querySelector('.game-cta')")
    time.sleep(0.5)
    assert browser.eval("document.querySelector('.refund-line')") is None


def test_repair_files_is_offered_where_a_launcher_can_do_it(browser, app_url):
    assert _goto(browser, f"{app_url}/#/game/3", "document.querySelector('.game-cta')")
    items = browser.eval("""(async () => {
      const { showContextMenu } = await import('/js/context-menu.js');
      const games = await (await fetch('/api/games')).json();
      const out = {};
      for (const id of [3, 4]) {
        showContextMenu(200, 200, games.find(g => g.id === id));
        out[id] = [...document.querySelectorAll('.ctx-menu > button')].map(b => b.textContent.trim());
        document.body.click();
      }
      return out; })()""", await_promise=True)
    assert "Repair files…" in items["3"], items
    assert "Repair files…" not in items["4"], items      # a manual game has no launcher
    # the game page's ⋯ menu carries the same twin
    assert browser.eval("!!document.querySelector('#repair-files')")
    browser.eval("document.querySelector('#repair-files').click()")
    assert _wait(browser, "document.getElementById('app-dialog')", 5)
    d = _dialog(browser)
    assert d["title"] == "Repair files" and "Repair in Steam" in d["buttons"], d
    OPENED.clear()
    browser.eval("document.querySelector('#app-dialog [data-v=\"__ok\"]').click()")
    assert _wait(browser, "!document.getElementById('app-dialog')", 5)
    deadline = time.time() + 5
    while not OPENED and time.time() < deadline:
        time.sleep(0.1)
    assert OPENED == ["steam://validate/2000003"]


def _paste(browser, text, target="document.body"):
    return browser.eval(f"""(() => {{ const dt = new DataTransfer(); dt.setData('text/plain', {text!r});
      const ev = new ClipboardEvent('paste', {{clipboardData: dt, bubbles: true, cancelable: true}});
      {target}.dispatchEvent(ev); return ev.defaultPrevented; }})()""")


def test_pasting_a_key_outside_a_field_opens_the_redeem_dialog(browser, app_url):
    assert _goto(browser, f"{app_url}/#/game/3", "document.querySelector('.game-cta')")
    assert _paste(browser, KEY) is True
    assert _wait(browser, "document.getElementById('app-dialog')", 5)
    d = _dialog(browser)
    assert d["title"] == "That's a Steam key", d
    assert "7XK2P-•••••-•••••" in d["msg"] and KEY not in d["msg"], d
    BROWSED.clear()
    browser.eval("document.querySelector('#app-dialog [data-v=\"steam\"]').click()")
    deadline = time.time() + 5
    while not BROWSED and time.time() < deadline:
        time.sleep(0.1)
    assert BROWSED == [f"https://store.steampowered.com/account/registerkey?key={KEY}"]

    # inside a text field Ctrl+V is just a paste; lower-case words are not a key
    browser.eval("(() => { const i = document.createElement('input'); i.id = 'probe-in';"
                 " document.body.append(i); i.focus(); })()")
    assert _paste(browser, KEY, "document.getElementById('probe-in')") is False
    browser.eval("document.getElementById('probe-in').remove()")
    assert _paste(browser, "hello-world-again") is False
    time.sleep(0.4)
    assert _dialog(browser) is None
