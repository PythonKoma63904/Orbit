"""Settings writes in the REAL page: the three proven races, plus the Settings
audit's on-screen fixes. Headless Edge over CDP, on a seeded data dir.

The races (FE-4 / PERS-12 / S1 / S2) were all one shape — a control sending a
whole `display` it had read earlier, so whatever another control saved in
between went back to its old value:
  * drag the sidebar, then tick a box in Settings → the old width came back,
  * tick two Home rows quickly → the second write put the first row back,
  * pick a couch preference, then the launch-splash box → the couch pick undone.
Each test ends by reading settings.json ITSELF (through the server), polling
rather than sleeping a guessed time.

Skips loudly without Edge, like the other nets.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the settings-writes net DID NOT RUN. Check by "
    "hand: drag the sidebar wider, then tick 'Nothing on the artwork' in "
    "Settings → Appearance and restart orbit — the width must stay; tick two "
    "Home rows off quickly — both must stay off after a restart."))

_DATA = {}


class _Conn:
    """A connected account for the Connections tab: `error` makes its sync fail."""
    auth_kind = "oauth"
    syncs_live = True

    def __init__(self, cid, name, owned=(), error=None):
        self.id, self.display_name = cid, name
        self._owned, self._error = list(owned), error

    def status(self):
        return "connected"

    def fetch_owned(self):
        if self._error:
            raise self._error
        return self._owned

    def login_url(self):
        return "https://example.invalid/login"


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app
    from app.sync.base import ConnectorError, OwnedGame

    data_dir = tmp_path_factory.mktemp("swdata")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    conn = db.connect(data_dir / "library.db")
    for i, title in enumerate(["Alpha Quest", "Beta Blade", "Gamma Gate"], 1):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " installed, owned, added_at, updated_at) VALUES (?, ?, 'steam', ?,"
            " 1, 1, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
            (title, title.lower(), f"s{i}"))
    conn.commit()
    conn.close()
    app.config["CONNECTORS"] = [
        _Conn("epic", "Epic Games", owned=[OwnedGame("e1", "Delta Drift")]),
        _Conn("gog", "GOG", error=ConnectorError("GOG turned the sign-in down")),
    ]
    _DATA["dir"] = data_dir
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


def _goto(browser, url, ready, timeout=25.0):
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({ready})"):
                time.sleep(0.4)
                return True
        except Exception:
            pass
        time.sleep(0.25)
    return False


def _on_disk():
    from app import config
    config.forget_cached_settings()
    return config.load_settings(_DATA["dir"])


def _until(check, timeout=12.0):
    """Poll settings.json until `check(settings)` holds; return the last read."""
    deadline = time.time() + timeout
    s = _on_disk()
    while time.time() < deadline and not check(s):
        time.sleep(0.3)
        s = _on_disk()
    return s


def _reset(**display):
    from app import config
    config.update_settings(_DATA["dir"], lambda s: s["display"].update(display))


def test_a_sidebar_drag_then_a_toggle_in_settings_keeps_both(browser, app_url):
    _reset(sidebar_w=230, clean_covers=False)
    assert _goto(browser, f"{app_url}/#/settings/appearance",
                 "document.querySelector('#clean-covers') && "
                 "document.querySelector('.sb-grip')")
    browser.eval("""(() => {
      const g = document.querySelector('.sb-grip');
      const at = (x) => ({ clientX: x, clientY: 300, bubbles: true, pointerId: 1 });
      g.dispatchEvent(new PointerEvent('pointerdown', at(230)));
      window.dispatchEvent(new PointerEvent('pointermove', at(300)));
      window.dispatchEvent(new PointerEvent('pointerup', at(300)));
      const box = document.querySelector('#clean-covers');   // straight after
      box.checked = true;
      box.dispatchEvent(new Event('change', { bubbles: true }));
    })()""")
    s = _until(lambda s: s["display"]["sidebar_w"] == 300
               and s["display"]["clean_covers"] is True)
    assert s["display"]["sidebar_w"] == 300, (
        f"the toggle's write put the old sidebar width back: {s['display']['sidebar_w']}")
    assert s["display"]["clean_covers"] is True


def test_a_cancelled_drag_ends_the_drag(browser, app_url):
    """FE-15: no `pointercancel` handler — Windows cancelling the pointer left
    the page in its resizing state (no text selection, clicks swallowed)."""
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.sb-grip')")
    # The cancel SAVES the drawn width, through the window's one settings
    # queue. Wait for that queue to drain: left in flight, the write reached
    # the server just after the next test's reset and put this width back
    # (the held-arrow test then read 300 + 64 = 364 instead of 230 + 64).
    left = browser.eval("""(async () => {
      const g = document.querySelector('.sb-grip');
      const at = (x) => ({ clientX: x, clientY: 300, bubbles: true, pointerId: 1 });
      g.dispatchEvent(new PointerEvent('pointerdown', at(230)));
      window.dispatchEvent(new PointerEvent('pointercancel', at(230)));
      const resizing = document.body.classList.contains('sb-resizing');
      const { patchSettings } = await import('/js/api.js');
      await patchSettings(null);          // runs after every write queued before it
      return resizing;
    })()""", await_promise=True)
    assert left is False


def test_held_arrow_keys_save_the_width_once(browser, app_url):
    _reset(sidebar_w=230)
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.sb-grip')")
    puts = browser.eval("""(async () => {
      let n = 0;
      const real = window.fetch;
      window.fetch = (u, o) => { if (o && o.method === 'PUT') n++; return real(u, o); };
      const g = document.querySelector('.sb-grip');
      for (let i = 0; i < 4; i++) g.dispatchEvent(new KeyboardEvent('keydown',
        { key: 'ArrowRight', bubbles: true }));
      await new Promise((r) => setTimeout(r, 1200));
      window.fetch = real;
      return n;
    })()""", await_promise=True)
    assert puts == 1, f"{puts} writes for one held key — the keyboard is a drag too"
    assert _until(lambda s: s["display"]["sidebar_w"] == 294)["display"]["sidebar_w"] == 294


def test_the_rail_never_takes_more_than_its_share_of_a_small_window(browser, app_url):
    """O14: 420px of rail at the 960px minimum window left the covers 540."""
    _reset(sidebar_w=420)
    try:
        browser.resize(960, 800)
        assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.sb-grip')")
        small = browser.eval("parseInt(getComputedStyle(document.documentElement)"
                             ".getPropertyValue('--sidebar-w'))")
        browser.resize(1600, 900)
        time.sleep(0.6)
        big = browser.eval("parseInt(getComputedStyle(document.documentElement)"
                           ".getPropertyValue('--sidebar-w'))")
    finally:
        browser.resize(1600, 900)
        _reset(sidebar_w=230)
    assert small <= 960 * 0.3, small
    assert big == 420, f"growing the window back must bring the user's width back: {big}"


def test_two_quick_home_row_toggles_both_stick(browser, app_url):
    _reset(home_rows={**_on_disk()["display"]["home_rows"], "deals": True, "free": True})
    assert _goto(browser, f"{app_url}/#/settings/home",
                 "document.querySelector('.home-row-toggle')")
    browser.eval("""(() => {
      for (const row of ['deals', 'free']) {
        const el = document.querySelector(`.home-row-toggle[data-row="${row}"]`);
        el.checked = false;
        el.dispatchEvent(new Event('change', { bubbles: true }));
      }
    })()""")
    rows = _until(lambda s: not s["display"]["home_rows"]["deals"]
                  and not s["display"]["home_rows"]["free"])["display"]["home_rows"]
    assert rows["deals"] is False and rows["free"] is False, rows
    assert rows["added"] is True, "an untouched row changed"


def test_the_splash_box_after_a_couch_preference_keeps_both(browser, app_url):
    _reset(launch_splash=True, couch={**_on_disk()["display"]["couch"],
                                      "openOn": "resume"})
    assert _goto(browser, f"{app_url}/#/settings/automation",
                 "document.querySelector('#launch-splash')")
    browser.eval("""(() => {
      const sel = document.querySelector('#couch-open-on');
      sel.value = 'lasttab';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
      const box = document.querySelector('#launch-splash');
      box.checked = false;
      box.dispatchEvent(new Event('change', { bubbles: true }));
    })()""")
    s = _until(lambda s: s["display"]["couch"]["openOn"] == "lasttab"
               and s["display"]["launch_splash"] is False)
    assert s["display"]["couch"]["openOn"] == "lasttab", (
        "the splash box wrote the couch preference back to what it was")
    assert s["display"]["launch_splash"] is False


def test_a_hotkey_orbit_cannot_use_is_refused_under_its_field(browser, app_url):
    assert _goto(browser, f"{app_url}/#/settings/automation",
                 "document.querySelector('#hk-journal')")
    got = json.loads(browser.eval("""(async () => {
      const inp = document.querySelector('#hk-journal');
      inp.value = 'f9';
      inp.dispatchEvent(new Event('change', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 700));
      const err = document.querySelector('#hk-journal-error');
      const shown = getComputedStyle(err).display !== 'none';
      const status = document.querySelector('#as-status').textContent;
      inp.value = '';
      inp.dispatchEvent(new Event('change', { bubbles: true }));
      await new Promise((r) => setTimeout(r, 700));
      return JSON.stringify({ shown, text: err.textContent, status,
        invalid: inp.getAttribute('aria-invalid'), after: inp.value,
        errGone: getComputedStyle(err).display === 'none' });
    })()""", await_promise=True))
    assert got["shown"] and "f9" in got["text"], got
    assert "Saved" not in got["status"], got
    assert got["after"] == "ctrl+alt+j", "a cleared field must show the default it saved"
    assert got["errGone"], got
    assert _on_disk()["hotkeys"]["journal"] == "ctrl+alt+j"


def test_an_unknown_settings_tab_opens_general_and_says_so(browser, app_url):
    assert _goto(browser, f"{app_url}/#/settings/nonsense",
                 "document.querySelector('#igdb-id')")
    lit = browser.eval("[...document.querySelectorAll('.settings-tab.active')]"
                       ".map((a) => a.getAttribute('href'))")
    assert lit == ["#/settings/general"], lit


def test_putting_the_looks_back_puts_them_on_screen_too(browser, app_url):
    """S3: the reset wrote sidebar width, wall-only and clean covers to the
    file and left the old ones on screen until a restart."""
    _reset(sidebar_w=330, clean_covers=True, theme="oled")
    assert _goto(browser, f"{app_url}/#/settings/appearance", "document.querySelector('#look-reset')")
    browser.eval("document.querySelector('#look-reset').click()")
    deadline = time.time() + 8
    while time.time() < deadline and not browser.eval(
            "!!document.querySelector('#app-dialog [data-v]')"):
        time.sleep(0.2)
    text = browser.eval("document.querySelector('#app-dialog .dlg-msg').textContent")
    browser.eval("document.querySelector('#app-dialog [data-v=\"__ok\"]').click()")
    s = _until(lambda s: s["display"]["sidebar_w"] == 230
               and not s["display"]["clean_covers"])
    time.sleep(0.5)
    live = json.loads(browser.eval("""JSON.stringify({
      w: getComputedStyle(document.documentElement).getPropertyValue('--sidebar-w').trim(),
      clean: document.documentElement.getAttribute('data-clean-covers'),
      theme: document.documentElement.getAttribute('data-theme')})"""))
    assert s["display"]["sidebar_w"] == 230 and s["display"]["clean_covers"] is False
    assert live == {"w": "230px", "clean": "off", "theme": "midnight"}, live
    for words in ("sidebar", "wall-only", "notifications", "artwork"):
        assert words in text.lower(), f"the dialog doesn't say it resets {words}"


def test_sync_all_says_which_account_failed_and_counts_only_the_rest(browser, app_url):
    """S7: one failing account vanished and the button said "✓ N new"; S11:
    the failing card then said why, and offers Disconnect behind a question."""
    assert _goto(browser, f"{app_url}/#/settings/connections",
                 "!document.querySelector('#sync-all').hidden")
    got = json.loads(browser.eval("""(async () => {
      document.querySelector('#sync-all').click();
      for (let i = 0; i < 60; i++) {
        await new Promise((r) => setTimeout(r, 200));
        const f = document.querySelector('#conn-flash');
        if (f && !f.hidden && f.textContent) break;
      }
      await new Promise((r) => setTimeout(r, 600));
      const f = document.querySelector('#conn-flash');
      const cards = [...document.querySelectorAll('.conn-card')];
      const gog = cards.find((c) => /GOG/.test(c.querySelector('h2').textContent));
      return JSON.stringify({
        flash: f.textContent, warn: f.classList.contains('warn'),
        button: document.querySelector('#sync-all').textContent.trim(),
        reason: gog?.querySelector('.conn-reason')?.textContent || '',
        disconnect: !!gog?.querySelector('.conn-disconnect') });
    })()""", await_promise=True))
    assert "GOG" in got["flash"] and "turned the sign-in down" in got["flash"], got
    assert got["warn"], got
    assert got["button"].startswith("1 new"), got
    assert "turned the sign-in down" in got["reason"], got
    assert got["disconnect"], got
    browser.eval("""[...document.querySelectorAll('.conn-card')].find((c) =>
      /GOG/.test(c.querySelector('h2').textContent))
      .querySelector('.conn-disconnect').click()""")
    time.sleep(0.5)
    assert browser.eval("!!document.querySelector('#app-dialog')"), (
        "Disconnect deleted the sign-in without asking")
    browser.eval("document.querySelector('#app-dialog [data-v=\"__cancel\"]')?.click()")


def test_the_rescan_field_shows_the_hours_that_were_saved(browser, app_url):
    """Typing 999, -3 or 7.5 into "Re-scan every N hours" saved
    168, 0 and 7 — and the field went on showing 999, -3 and 7.5, so what the
    user read was not what orbit would do. "Keep N snapshots" always snapped back."""
    assert _goto(browser, f"{app_url}/#/settings/automation",
                 "document.querySelector('#as-interval')")
    for typed, saved in (("999", 168), ("-3", 0), ("7.5", 7), ("12", 12)):
        browser.eval(f"""(() => {{
          const f = document.querySelector('#as-interval');
          f.value = {json.dumps(typed)};
          f.dispatchEvent(new Event('change', {{ bubbles: true }}));
        }})()""")
        s = _until(lambda s: s["auto_scan"]["interval_hours"] == saved)
        assert s["auto_scan"]["interval_hours"] == saved, (typed, s["auto_scan"])
        shown = browser.eval("document.querySelector('#as-interval').value")
        assert shown == str(saved), (
            f"typed {typed}, saved {saved}, but the field still shows {shown!r}")


def test_couch_library_picked_on_the_desktop_is_saved_as_the_couch_key(browser, app_url):
    """The desktop's "Couch library" row (the same setting as the couch page's
    Show: line) writes display.couch.wall_view and nothing else."""
    _reset(couch={**_on_disk()["display"]["couch"], "wall_view": "cards"})
    assert _goto(browser, f"{app_url}/#/settings/automation",
                 "document.querySelector('#couch-wall-view')")
    browser.eval("""(() => {
      const sel = document.querySelector('#couch-wall-view');
      sel.value = 'shelf';
      sel.dispatchEvent(new Event('change', { bubbles: true }));
    })()""")
    s = _until(lambda s: s["display"]["couch"]["wall_view"] == "shelf")
    assert s["display"]["couch"]["wall_view"] == "shelf", (
        "the desktop's Couch library row did not save display.couch.wall_view")
    assert s["display"]["couch"]["openOn"] == _on_disk()["display"]["couch"]["openOn"]
