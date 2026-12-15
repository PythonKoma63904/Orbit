"""The shell's own plumbing, driven in a real engine.

Router, sidebar, dialogs, Escape, the palette, the bell, the dropdown, the
taskbar toast and the two Ctrl+Alt popup pages. None of it is visible in a
still frame and none of it is reachable from a Node unit test, which is how all
of it shipped broken behind a green suite:

* the Stats and Achievements pages built the sidebar WITHOUT `goLibrary`, so
  every library row threw "goLibrary is not a function" — and stayed dead on
  every page after them, because the sidebar is only filled once;
* two navigations inside one frame left the FIRST page on screen with the
  second one's hash in the address bar;
* a second dialog silently dropped the first one's promise;
* one Escape closed every overlay at once, and the palette's Escape closed the
  window it had been opened over;
* the session toast's "orbit's own timing" fallback never ran.

Each case starts from a fresh document (`?t=` BEFORE the fragment) and moves
around INSIDE the SPA by hash, because a reload rebuilds the sidebar and hides
exactly the state bugs this file is for.
Nothing here launches a game: the popup pages are only typed into, never
confirmed with Enter.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the shell-plumbing net DID NOT RUN. Check by "
    "hand before trusting this build: open Stats, then click All games in the "
    "sidebar; press Esc with two pop-ups open (only the top one may close); "
    "press Ctrl+K over a dialog and Esc (only the palette may close); open the "
    "bell and press Esc; and type a title with an apostrophe into the Ctrl+Alt "
    "launcher."))

VIEW = (1600, 1000)
WALL = "document.querySelectorAll('#grid .poster').length >= 12"
GIFT = "\U0001F381"        # what three of the user's stored freebie notices begin with


def _png(path, width, height, rgb):
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (width, height), rgb).save(path)


def _seed(data_dir):
    """32 owned games — enough to fill and overflow the library wall, to give
    the launcher popup more than eight hits, and two titles with an apostrophe
    (the user's real library has twelve such titles)."""
    from app import config, db

    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    _png(data_dir / "media" / "covers" / "1.jpg", 120, 180, (40, 44, 60))
    conn = db.connect(data_dir / "library.db")
    titles = [f"Game {i:02d}" for i in range(30)] + [
        "Baldur's Gate 3", "Lantern's Rest"]
    for i, title in enumerate(titles):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, igdb_id, cover_path, total_playtime_secs,"
            " last_played_at, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, ?, ?, 'covers/1.jpg', ?, ?,"
            " '2026-01-01', '2026-01-01')",
            (title, title.lower(), f"s{i}", i % 2, 9000 + i, 3600 * (i % 8),
             f"2026-02-{(i % 27) + 1:02d}T10:00:00+00:00"))
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("shellinfra")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(*VIEW)
    yield b
    b.close()


def _until(browser, expr, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({expr})"):
                return
        except RuntimeError:
            pass                      # the document is being replaced
        time.sleep(0.2)
    pytest.fail(f"never became true within {timeout:.0f}s: {expr}")


def _go(browser, url, ready):
    """Fresh document per case — the cache-buster goes BEFORE the fragment, or
    it lands inside the route and silently renders Home."""
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    _until(browser, ready, 25.0)


def _js(browser, body):
    """Run an async function body in the page and return its JSON result."""
    out = browser.eval(
        "(async () => {" + body + "})().then((v) => JSON.stringify(v ?? null))",
        await_promise=True)
    return json.loads(out) if out else None


def _key(browser, key, vk, text=None):
    """A real key press. A button is activated by Enter on the `keypress` that
    follows the keydown, and CDP only generates one when the keyDown carries
    `text` — without it Enter reaches `keydown` listeners and does nothing
    else, which looks exactly like a control that ignores the keyboard."""
    for kind in ("keyDown", "keyUp"):
        msg = {"type": kind, "key": key, "code": key,
               "windowsVirtualKeyCode": vk}
        if text and kind == "keyDown":
            msg.update(text=text, unmodifiedText=text)
        browser.ws.call("Input.dispatchKeyEvent", msg)


HOME = "document.querySelector('#view') && document.querySelector('#nav .nav-item')"

# ---------------------------------------------------------------------------
# FE-1  the sidebar a page builds for itself must work
# ---------------------------------------------------------------------------

# The page's OWN sidebar has landed once no row is highlighted: the library's
# nav marks "All games", Stats' and Achievements' mark nothing. Waiting only
# for "rows exist" would click the LIBRARY's still-working sidebar and pass.
OWN_NAV = ("document.querySelectorAll('#nav .nav-item').length > 3"
           " && !document.querySelector('#nav .nav-item.active')")


def _click_row(browser, label):
    return _js(browser, f"""
      window.__errs = [];
      const row = [...document.querySelectorAll('#nav .nav-item')]
        .find((x) => x.textContent.includes({json.dumps(label)}));
      if (!row) return {{missing: {json.dumps(label)}}};
      row.click();
      await new Promise((r) => setTimeout(r, 700));
      return {{hash: location.hash, errs: window.__errs.slice(0, 3)}};""")


@pytest.mark.parametrize("route,page", [("stats", ".sx2"),
                                        ("achievements", ".ach-page")])
def test_library_rows_work_after_visiting_a_page_that_builds_its_own_sidebar(
        browser, app_url, route, page):
    _go(browser, f"{app_url}/#/library", WALL)
    for label in ("All games", "Installed", "Steam"):
        browser.eval(f"location.hash = '#/{route}'")   # inside the SPA
        _until(browser, f"document.querySelector('#view {page}')")
        _until(browser, OWN_NAV)
        got = _click_row(browser, label)
        assert got == {"hash": "#/library", "errs": []}, (
            f"clicking {label!r} on #/{route}: {got}")


def test_the_sidebar_stays_alive_on_pages_that_inherit_it_from_stats(
        browser, app_url):
    """`ensureSidebarNav` does nothing once rows exist, so the page after Stats
    (Settings builds none of its own) wears Stats' sidebar — and Stats' rows
    were the broken ones."""
    _go(browser, f"{app_url}/#/library", WALL)
    browser.eval("location.hash = '#/stats'")
    _until(browser, "document.querySelector('#view .sx2')")
    _until(browser, OWN_NAV)
    browser.eval("location.hash = '#/settings'")
    _until(browser, "document.querySelector('#view .settings-page')")
    got = _click_row(browser, "Favorites")
    assert got == {"hash": "#/library", "errs": []}, got


# ---------------------------------------------------------------------------
# FE-3 / FE-16  the router
# ---------------------------------------------------------------------------

# The first hop is a CONTROL, not a repro: both `hashchange` events are queued
# after the script ends and by then `location.hash` already reads the final
# value, so both navigations render Settings and nothing can go wrong. Only a
# hop in a LATER task has a real intermediate page to get stuck on.
@pytest.mark.parametrize("hops", [
    "location.hash = '#/stats'; location.hash = '#/settings';",
    "location.hash = '#/wishlist';"
    " setTimeout(() => { location.hash = '#/settings'; }, 4);",
], ids=["same task (control)", "four ms apart"])
def test_two_navigations_in_one_frame_leave_the_last_page_on_screen(
        browser, app_url, hops):
    """Under a view transition the swap runs LATER, and both navigations had
    captured the same `#view`: the first replaced it, the second then called
    `.replaceWith()` on a node that was already gone and painted into thin air.
    The hash said Settings, the screen said Stats, and clicking Settings again
    did nothing because the hash had not changed."""
    _go(browser, f"{app_url}/#/library", WALL)
    browser.eval(hops + " 1")
    _until(browser, "document.querySelector('#view .settings-page')", 10.0)
    time.sleep(0.8)                       # the first page's late render, if any
    got = _js(browser, """return {
      hash: location.hash,
      views: document.querySelectorAll('main#view').length,
      stats: !!document.querySelector('#view .sx2'),
      settings: !!document.querySelector('#view .settings-page')};""")
    assert got == {"hash": "#/settings", "views": 1, "stats": False,
                   "settings": True}, got


def _scroll_round_trip(browser, app_url, interfere):
    """Library scrolled 600px -> Settings -> Back. Returns scrollTop a moment
    after the page is back, having done `interfere` (a JS statement run on
    #view) the instant it lands."""
    browser.resize(VIEW[0], 500)
    try:
        _go(browser, f"{app_url}/#/library", WALL)
        room = browser.eval("(() => { const v = document.getElementById('view');"
                            " return v.scrollHeight - v.clientHeight; })()")
        assert room > 700, f"the wall only scrolls {room}px — seed too thin"
        browser.eval("document.getElementById('view').scrollTop = 600")
        browser.eval("location.hash = '#/settings'")
        _until(browser, "document.querySelector('#view .settings-page')")
        browser.eval("history.back()")
        _until(browser, WALL)
        if interfere:
            browser.eval(interfere + "; document.getElementById('view')"
                         ".scrollTop = 100; 1")
        time.sleep(1.5)                   # past the last of the 900 ms pins
        return browser.eval("document.getElementById('view').scrollTop")
    finally:
        browser.resize(*VIEW)


def test_back_returns_to_the_exact_spot(browser, app_url):
    """Control for the cases below: without it, 'the user scrolled and it stayed' is
    also what a restore that never happens looks like."""
    assert _scroll_round_trip(browser, app_url, None) == 600


@pytest.mark.parametrize("event", [
    "new KeyboardEvent('keydown', {key: 'PageDown', bubbles: true})",
    "new PointerEvent('pointerdown', {bubbles: true})",
    "new WheelEvent('wheel', {deltaY: 120, bubbles: true})",
], ids=["keyboard", "scrollbar drag", "wheel"])
def test_scrolling_yourself_stops_the_restore(browser, app_url, event):
    """The restore re-pins the old spot for 900 ms because late images keep
    moving the layout; it stopped for the wheel and touch only, so a keyboard
    scroll or a scrollbar drag in that window was yanked back to the old spot."""
    got = _scroll_round_trip(
        browser, app_url, f"document.getElementById('view').dispatchEvent({event})")
    assert got == 100, f"the restore fought the user's own scroll: {got}"


# ---------------------------------------------------------------------------
# FE-9  the session toast
# ---------------------------------------------------------------------------

PLAYING = r"""
  const realFetch = window.fetch.bind(window);
  const J = (o) => new Response(JSON.stringify(o),
    {status: 200, headers: {'Content-Type': 'application/json'}});
  window.__np = {game: {id: 1, title: 'Probe Game', cover_path: null}};
  window.__sessions = [];
  window.__shift = 0;
  const realNow = Date.now.bind(Date);
  Date.now = () => realNow() + window.__shift;
  window.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes('/api/now-playing')) return J(window.__np);
    if (/\/api\/games\/(1|2)$/.test(u))
      return J({id: 1, title: 'Probe Game', sessions: window.__sessions,
                total_playtime_secs: 0});
    return realFetch(url, opts);
  };
  window.__poll = (await import('/js/taskbar.js'))._testHooks.pollNowPlaying;
"""


def _toast_titles(browser, timeout=12.0):
    _until(browser, "document.querySelector('.app-toast-title')", timeout)
    return browser.eval("[...document.querySelectorAll('.app-toast-title')]"
                        ".map((t) => t.textContent)")


def test_the_session_toast_falls_back_to_orbits_own_timing(browser, app_url):
    """The server writes the session row a moment after the game exits; until
    it lands the toast is meant to say what orbit itself timed. It never did:
    `playingSince` was already reset by the time the awaited settings call
    came back, so the fallback read 0 and the toast was swallowed."""
    _go(browser, f"{app_url}/#/library", WALL)
    _js(browser, PLAYING + """
      await window.__poll();                        // sees Probe Game start
      window.__shift = 2 * 3600 * 1000;             // two hours later…
      window.__np = {game: null};                   // …it exits; no session row yet
      await window.__poll();
      return 1;""")
    titles = _toast_titles(browser)
    assert titles and "added to Probe Game" in titles[0], titles
    assert titles[0].lstrip().startswith("2"), titles


def test_switching_straight_to_another_game_announces_the_first(
        browser, app_url):
    _go(browser, f"{app_url}/#/library", WALL)
    _js(browser, PLAYING + """
      window.__sessions = [];
      await window.__poll();                        // Probe Game is running
      window.__shift = 3600 * 1000;
      window.__sessions = [{ended_at: new Date(Date.now()).toISOString(),
                            duration_secs: 3600}];
      window.__np = {game: {id: 2, title: 'Other Game', cover_path: null}};
      await window.__poll();                        // …and another takes over
      return 1;""")
    titles = _toast_titles(browser)
    assert titles and "added to Probe Game" in titles[0], titles


def test_a_window_made_again_after_the_game_still_announces_it(
        browser, app_url):
    """With "Close the hidden window while I play" on, the page that
    watched the game is gone; the new one asks the server once which game
    ended while it was away (POST /api/window/just-ended) and must say "2 h
    added" all the same."""
    _go(browser, f"{app_url}/#/library", WALL)
    _js(browser, PLAYING + """
      window.__sessions = [{ended_at: new Date(Date.now()).toISOString(),
                            duration_secs: 7200}];
      const inner = window.fetch;
      window.fetch = async (url, opts) => String(url).includes(
          '/api/window/just-ended')
        ? new Response(JSON.stringify({game: {id: 1, title: 'Probe Game',
                                              cover_path: null}}),
                       {status: 200, headers: {'Content-Type': 'application/json'}})
        : inner(url, opts);
      (await import('/js/taskbar.js'))._testHooks.announceEndedWhileAway();
      return 1;""")
    titles = _toast_titles(browser)
    assert titles and titles[0].startswith("2 h")         and titles[0].endswith("added to Probe Game"), titles


# ---------------------------------------------------------------------------
# FE-10 / FE-12 / O2 / O7 / O8  dialogs, Escape, focus
# ---------------------------------------------------------------------------

def test_a_second_dialog_answers_the_first_instead_of_dropping_it(
        browser, app_url):
    _go(browser, f"{app_url}/#/", HOME)
    got = _js(browser, """
      const m = await import('/js/dialogs.js');
      let first = 'pending';
      m.appConfirm('first?').then((v) => { first = v; });
      await new Promise((r) => setTimeout(r, 60));
      m.appAlert('second');
      await new Promise((r) => setTimeout(r, 120));
      return {first, open: document.querySelectorAll('#app-dialog').length,
              text: document.querySelector('#app-dialog .dlg-msg').textContent};""")
    assert got == {"first": False, "open": 1, "text": "second"}, got


def test_escape_closes_only_the_topmost_overlay(browser, app_url):
    _go(browser, f"{app_url}/#/", HOME)
    got = _js(browser, """
      const d = await import('/js/dialogs.js');
      const art = await import('/js/edit-art.js');
      const r = {alert: 'pending', picker: 'pending'};
      d.appAlert('under').then(() => { r.alert = 'closed'; });
      await new Promise((x) => setTimeout(x, 80));
      art.openArtPicker({title: 'over', choices: []})
        .then((v) => { r.picker = 'closed:' + v; });
      await new Promise((x) => setTimeout(x, 150));
      document.activeElement.blur();                 // the global handler's path
      document.body.dispatchEvent(
        new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
      await new Promise((x) => setTimeout(x, 300));
      return {r, painted: [...document.querySelectorAll('.overlay')]
        .filter((o) => getComputedStyle(o).display !== 'none')
        .map((o) => o.id)};""")
    assert got == {"r": {"alert": "pending", "picker": "closed:null"},
                   "painted": ["app-dialog"]}, got


def test_escape_in_the_palette_closes_the_palette_and_nothing_under_it(
        browser, app_url):
    _go(browser, f"{app_url}/#/", HOME)
    got = _js(browser, """
      const d = await import('/js/dialogs.js');
      let under = 'pending';
      d.appConfirm('under?').then((v) => { under = 'closed:' + v; });
      await new Promise((x) => setTimeout(x, 80));
      const out = {};
      const cmdk = () => document.getElementById('cmdk');
      const ctrlK = () => document.body.dispatchEvent(new KeyboardEvent(
        'keydown', {key: 'k', ctrlKey: true, bubbles: true}));
      // focus in the palette's own input
      ctrlK();
      await new Promise((x) => setTimeout(x, 500));
      out.opened = !cmdk().hidden;
      const input = document.querySelector('.cmdk-input');
      input.dispatchEvent(new KeyboardEvent(
        'keydown', {key: 'Escape', bubbles: true}));
      await new Promise((x) => setTimeout(x, 250));
      out.afterInput = {palette: cmdk().hidden, under,
        dialogs: document.querySelectorAll('#app-dialog').length};
      // …and with focus somewhere else entirely
      ctrlK();
      await new Promise((x) => setTimeout(x, 500));
      document.activeElement.blur();
      document.body.dispatchEvent(
        new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
      await new Promise((x) => setTimeout(x, 250));
      out.afterBody = {palette: cmdk().hidden, under,
        dialogs: document.querySelectorAll('#app-dialog').length};
      return out;""")
    still = {"palette": True, "under": "pending", "dialogs": 1}
    assert got == {"opened": True, "afterInput": still,
                   "afterBody": still}, got


def test_a_long_path_in_an_alert_wraps_inside_the_dialog(browser, app_url):
    """`appAlert(err.message)` is how a failed save or scan reaches the user, and
    those messages carry a Windows path with no space to break at."""
    path = "C:\\Users\\me\\AppData\\Local\\" + "Deeply" * 14 + "\\game.exe"
    _go(browser, f"{app_url}/#/", HOME)
    got = _js(browser, f"""
      const m = await import('/js/dialogs.js');
      m.appAlert({json.dumps("Couldn't open " + path)});
      await new Promise((x) => setTimeout(x, 150));
      const msg = document.querySelector('#app-dialog .dlg-msg');
      const modal = document.querySelector('#app-dialog .modal');
      return {{over: msg.scrollWidth - msg.clientWidth,
               spill: Math.round(msg.getBoundingClientRect().right
                                 - modal.getBoundingClientRect().right)}};""")
    assert got["over"] <= 0 and got["spill"] <= 0, got


def test_closing_a_dialog_or_the_palette_gives_keyboard_focus_back(
        browser, app_url):
    _go(browser, f"{app_url}/#/", HOME)
    got = _js(browser, """
      const b = document.createElement('button');
      b.id = 'probe-btn'; b.textContent = 'probe';
      document.body.append(b);
      const out = {};
      b.focus();
      const d = await import('/js/dialogs.js');
      const p = d.appConfirm('?');
      await new Promise((x) => setTimeout(x, 80));
      out.inDialog = !!document.activeElement.closest('#app-dialog');
      document.activeElement.dispatchEvent(
        new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}));
      await p;
      out.afterDialog = document.activeElement.id;
      b.focus();
      const m = await import('/js/command-palette.js');
      await m.openPalette();
      await new Promise((x) => setTimeout(x, 200));
      out.inPalette = document.activeElement.className;
      m.close();
      out.afterPalette = document.activeElement.id;
      return out;""")
    assert got == {"inDialog": True, "afterDialog": "probe-btn",
                   "inPalette": "cmdk-input",
                   "afterPalette": "probe-btn"}, got


# ---------------------------------------------------------------------------
# FE-8 / FE-14 / FE-21  the palette
# ---------------------------------------------------------------------------

def test_the_what_should_i_play_row_draws_its_icon_not_its_markup(
        browser, app_url):
    _go(browser, f"{app_url}/#/", HOME)
    got = _js(browser, """
      const m = await import('/js/command-palette.js');
      await m.openPalette();
      await new Promise((x) => setTimeout(x, 300));
      const row = [...document.querySelectorAll('.cmdk-row')]
        .find((li) => /What should I play/.test(li.textContent));
      const hint = row.querySelector('.cmdk-hint');
      return {svgs: hint.querySelectorAll('svg').length, text: hint.textContent};""")
    assert got == {"svgs": 1, "text": ""}, got


def test_the_palette_does_not_offer_home_when_home_is_switched_off(
        browser, app_url):
    _go(browser, f"{app_url}/#/library", WALL)
    saved = _js(browser, """
      const api = await import('/js/api.js');
      await api.saveDisplay({nav: {home: false}});
      return 1;""")
    assert saved == 1
    try:
        _go(browser, f"{app_url}/#/library", WALL)
        got = _js(browser, """
          const m = await import('/js/command-palette.js');
          await m.openPalette();
          await new Promise((x) => setTimeout(x, 300));
          return [...document.querySelectorAll('.cmdk-row .cmdk-label')]
            .map((l) => l.textContent);""")
        assert "Library" in got, got
        assert "Home" not in got, f"Home is off but the palette offers it: {got}"
    finally:
        _js(browser, """
          const api = await import('/js/api.js');
          await api.saveDisplay({nav: {home: null}});   // null = the default
          return 1;""")


# ---------------------------------------------------------------------------
# FE-11  the custom dropdown
# ---------------------------------------------------------------------------

def test_the_dropdown_stays_open_while_its_own_list_scrolls(browser, app_url):
    """It closed on ANY scroll, including the list's own — wheeling through a
    long list shut it, and so did scrolling the selected option into view."""
    _go(browser, f"{app_url}/#/", HOME)
    got = _js(browser, """
      const sel = document.createElement('select');
      for (let i = 0; i < 60; i++) sel.append(new Option('Option ' + i, i));
      document.body.append(sel);
      await new Promise((x) => setTimeout(x, 400));   // upgraded on the next frame
      sel.parentElement.querySelector('.sel-btn').click();
      await new Promise((x) => setTimeout(x, 100));
      const pop = document.querySelector('.sel-pop');
      const opened = !pop.hidden;
      pop.scrollTop = 150;
      await new Promise((x) => setTimeout(x, 250));
      return {opened, scrolled: pop.scrollTop > 0, stillOpen: !pop.hidden};""")
    assert got == {"opened": True, "scrolled": True, "stillOpen": True}, got


# ---------------------------------------------------------------------------
# FE-19  the sidebar's ＋
# ---------------------------------------------------------------------------

def test_the_sidebar_plus_is_a_real_button_the_keyboard_can_use(browser, app_url):
    _go(browser, f"{app_url}/#/", "document.querySelector('#nav .nav-folder-add')")
    got = _js(browser, """
      const adds = [...document.querySelectorAll('#nav .nav-folder-add')];
      return {n: adds.length, tags: [...new Set(adds.map((a) => a.tagName))],
              nested: adds.some((a) => !!a.parentElement.closest('button'))};""")
    assert got["n"] >= 2 and got["tags"] == ["BUTTON"] and not got["nested"], got
    browser.eval("document.querySelector("
                 "'#nav [data-folder=collections] .nav-folder-add').focus()")
    _key(browser, "Enter", 13, text="\r")
    _until(browser, "document.querySelector('#app-dialog .dlg-input')", 5.0)


# ---------------------------------------------------------------------------
# O3 / O5 / O6  the notification bell
# ---------------------------------------------------------------------------

NOTICES = r"""
  const realFetch = window.fetch.bind(window);
  const J = (o) => new Response(JSON.stringify(o),
    {status: 200, headers: {'Content-Type': 'application/json'}});
  window.fetch = async (url, opts) => {
    const u = String(url);
    if (u.includes('/api/notices/history')) return J({notices: [
      {id: 1, kind: 'freebie', title: '\u{1F381} Free: Probe Game',
       body: 'Epic Games Store', url: null, image: null, seen_at: null,
       created_at: '2026-10-01T10:00:00+00:00'},
      {id: 2, kind: 'release', title: 'Probe Game 2 is out', body: '',
       url: null, image: null, seen_at: '2026-10-02',
       created_at: '2026-10-02T10:00:00+00:00'},
      {id: 3, kind: 'achievement',
       title: 'Achievement unlocked — Automation Activation',
       body: 'Activate 6 turrets in a single run', url: null, image: null,
       seen_at: '2026-10-03', created_at: '2026-10-03T10:00:00+00:00'}]});
    if (u.includes('/api/notices/ack-all')) return J({ok: true});
    return realFetch(url, opts);
  };
"""


def _open_bell(browser, app_url, cover=False):
    _go(browser, f"{app_url}/#/", "document.getElementById('bell')")
    return _js(browser, NOTICES + ("""
      // what the Backlog's sticky filter bar, the library filter panel (z 50)
      // and the toolbar popovers are: page elements far above the sidebar
      const cover = document.createElement('div');
      cover.style.cssText = 'position:fixed;left:0;top:0;width:100vw;'
        + 'height:100vh;z-index:45;background:#f0f';
      document.getElementById('view').append(cover);""" if cover else "") + """
      document.getElementById('bell').click();
      await new Promise((x) => setTimeout(x, 600));
      const panel = document.getElementById('bell-panel');
      const r = panel.getBoundingClientRect();
      const hit = document.elementFromPoint(r.left + r.width / 2, r.top + 40);
      return {parent: panel.parentElement.tagName,
              shown: getComputedStyle(panel).display !== 'none',
              hitInPanel: !!hit && panel.contains(hit),
              text: panel.textContent};""")


def test_the_bell_panel_paints_above_the_page(browser, app_url):
    got = _open_bell(browser, app_url, cover=True)
    assert got["shown"], got
    # the behaviour first: what is painted at the panel's own centre
    assert got["hitInPanel"], (
        "a page element (z-index 45) is painted over the bell panel — it "
        f"lives in {got['parent']}, inside the sidebar's z-index-5 stacking "
        "context")
    assert got["parent"] == "BODY", got["parent"]


def test_the_bell_panel_shows_no_emoji(browser, app_url):
    """Windows emoji are banned in the UI. Three of the user's stored freebie notices
    were saved with a gift emoji at the front of the title."""
    got = _open_bell(browser, app_url)
    assert "Free: Probe Game" in got["text"], got["text"]
    assert GIFT not in got["text"], got["text"]


def test_an_achievement_row_in_the_bell_shows_the_achievement_name(browser, app_url):
    """Every achievement row read "Achievement unlocked ..." — the
    stored prefix filled the one ellipsised line and the NAME was what got cut."""
    _open_bell(browser, app_url)
    got = _js(browser, """
      const b = document.querySelector('#bell-panel .bell-item.tone-ach .bell-txt b');
      return b && {text: b.textContent, sw: b.scrollWidth, cw: b.clientWidth,
                   sh: b.scrollHeight, ch: b.clientHeight};""")
    assert got, "no achievement row in the bell panel"
    assert "Automation Activation" in got["text"], got
    assert got["sw"] <= got["cw"] + 1 and got["sh"] <= got["ch"] + 1, (
        f"the achievement's name is cut off in the bell: {got}")


def test_escape_closes_the_bell_panel(browser, app_url):
    got = _open_bell(browser, app_url)
    assert got["shown"]
    browser.eval("document.body.dispatchEvent(new KeyboardEvent('keydown',"
                 " {key: 'Escape', bubbles: true})); 1")
    time.sleep(0.3)
    assert browser.eval(
        "getComputedStyle(document.getElementById('bell-panel')).display") == "none"


# ---------------------------------------------------------------------------
# O9  buttons that put themselves back after an await
# ---------------------------------------------------------------------------

def test_scan_my_launchers_comes_back_after_the_scan(browser, app_url):
    """`ev.currentTarget` is null once the handler has awaited; the `finally`
    that re-enabled the button threw instead, on EVERY scan."""
    _go(browser, f"{app_url}/#/welcome", "document.querySelector('#ob-start')")
    browser.eval("document.querySelector('#ob-start').click()")
    _until(browser, "document.querySelector('#ob-keys-skip')")
    browser.eval("document.querySelector('#ob-keys-skip').click()")
    _until(browser, "document.querySelector('#ob-scan')")
    got = _js(browser, r"""
      const realFetch = window.fetch.bind(window);
      window.fetch = async (url, opts) => String(url).includes('/api/providers/scan')
        ? new Response('{}', {status: 200,
            headers: {'Content-Type': 'application/json'}})
        : realFetch(url, opts);
      window.__errs = [];
      document.querySelector('#ob-scan').click();
      await new Promise((x) => setTimeout(x, 600));
      return {disabled: document.querySelector('#ob-scan').disabled,
              status: document.querySelector('#ob-scan-status').textContent,
              errs: window.__errs.slice(0, 3)};""")
    assert got["status"].startswith("Done"), got
    assert got["disabled"] is False and got["errs"] == [], got


def test_a_folder_linked_in_settings_is_in_the_sidebar_at_once(
        browser, app_url, tmp_path):
    """Settings says a linked folder "shows up as its own category in the
    sidebar" — and it did not until the user left the page: the sidebar was painted
    again from the games list it already had, which has none of the new
    folder's games (the sidebar's own ＋ did the same). Outside the app window
    "Add folder" asks for the path in orbit's own dialog, as here."""
    root = tmp_path / "Probe Games"
    (root / "Probe Quest").mkdir(parents=True)
    (root / "Probe Quest" / "ProbeQuest.exe").write_bytes(b"")
    _go(browser, f"{app_url}/#/settings/folders",
        "document.querySelector('#fld-add') && document.querySelector('#nav .nav-item')")
    got = _js(browser, f"""
      const wait = async (f) => {{
        for (let i = 0; i < 80 && !f(); i++) await new Promise((x) => setTimeout(x, 100));
        return f(); }};
      document.querySelector('#fld-add').click();
      await wait(() => document.querySelector('.dlg-input'));
      document.querySelector('.dlg-input').value = {json.dumps(str(root))};
      document.querySelector('[data-v="__ok"]').click();
      await wait(() => document.querySelector('.review-add'));
      document.querySelector('.review-add').click();
      await wait(() => /^Added/.test(document.querySelector('#fld-status').textContent));
      const inNav = await wait(() => [...document.querySelectorAll('#nav .nav-item')]
        .some((a) => a.textContent.includes('Probe Games')));
      return {{inNav, status: document.querySelector('#fld-status').textContent}};""")
    assert got["status"].startswith("Added 1"), got
    assert got["inNav"], got


def test_folder_review_add_comes_back_after_a_failed_add(browser, app_url):
    _go(browser, f"{app_url}/#/", HOME)
    got = _js(browser, r"""
      const realFetch = window.fetch.bind(window);
      window.fetch = async (url, opts) => String(url).includes('/api/folders/confirm')
        ? new Response(JSON.stringify({error: 'That folder is gone.'}),
            {status: 400, headers: {'Content-Type': 'application/json'}})
        : realFetch(url, opts);
      const m = await import('/js/folder-review.js');
      m.reviewFolderCandidates([{title: 'Probe',
                                 exe_path: 'C:\\Games\\Probe\\probe.exe'}]);
      await new Promise((x) => setTimeout(x, 100));
      window.__errs = [];
      document.querySelector('.review-add').click();
      await new Promise((x) => setTimeout(x, 600));
      return {disabled: document.querySelector('.review-add').disabled,
              status: document.querySelector('.review-status').textContent,
              errs: window.__errs.slice(0, 3)};""")
    assert got["status"] == "That folder is gone.", got
    assert got["disabled"] is False and got["errs"] == [], got


# ---------------------------------------------------------------------------
# O11 / O12  the Ctrl+Alt launcher popup
# ---------------------------------------------------------------------------

def _summon(browser, app_url, query, body):
    """Open the launcher page at the popup's own 560x460 and type `query`."""
    browser.resize(560, 460)
    try:
        _go(browser, f"{app_url}/hotkey/summon", "document.getElementById('q')")
        return _js(browser, f"""
          const q = document.getElementById('q');
          for (let i = 0; i < 100; i++) {{     // the page fetches /api/games itself
            q.value = {json.dumps(query)};
            q.dispatchEvent(new Event('input'));
            if (document.querySelectorAll('#list .row').length) break;
            await new Promise((x) => setTimeout(x, 100));
          }}
          {body}""")
    finally:
        browser.resize(*VIEW)


@pytest.mark.parametrize("query,title", [("baldur", "Baldur's Gate 3"),
                                         ("lantern", "Lantern's Rest")])
def test_the_launcher_shows_a_title_with_an_apostrophe_as_written(
        browser, app_url, query, title):
    """`esc()` DELETED & < > " ' instead of escaping them, so the launcher
    listed "Baldurs Gate 3" and "Lanterns Rest" (twelve titles in a real library)."""
    got = _summon(browser, app_url, query, """
      return [...document.querySelectorAll('#list .row b')]
        .map((b) => b.textContent);""")
    assert got == [title], got


def test_the_launcher_selection_stays_on_the_rows_that_are_drawn(browser, app_url):
    """Only 8 rows are drawn but the arrows walked the whole hit list: after a
    few Downs nothing was highlighted and Enter would launch a game that was
    not on screen. And 8 rows did not fit the popup's list either."""
    got = _summon(browser, app_url, "game", """
      const rows = () => [...document.querySelectorAll('#list .row')];
      const out = {drawn: rows().length};
      for (let i = 0; i < 20; i++)
        window.dispatchEvent(new KeyboardEvent('keydown', {key: 'ArrowDown'}));
      const list = document.getElementById('list');
      const sel = rows().filter((r) => r.classList.contains('sel'));
      out.selected = sel.length;
      out.selectedIndex = rows().findIndex((r) => r.classList.contains('sel'));
      out.overflow = list.scrollHeight - list.clientHeight;
      if (sel.length) {
        const a = sel[0].getBoundingClientRect(), b = list.getBoundingClientRect();
        out.visible = a.top >= b.top - 1 && a.bottom <= b.bottom + 1;
      }
      return out;""")
    assert got == {"drawn": 8, "selected": 1, "selectedIndex": 7,
                   "overflow": 0, "visible": True}, got


# ---------------------------------------------------------------------------
# qa30-coll-names  a cut-off sidebar name shows in full on hover — only then
# ---------------------------------------------------------------------------

LONG_NAME = "The Elder Scrolls Anthology and Every Expansion Ever Made"


def test_a_cut_off_collection_name_shows_in_full_on_hover_and_only_then(
        browser, app_url):
    """The sidebar clamps a name to two lines, and "THE LORD OF…" was all the user
    could read of the user's collection. Hovering a row that is cut shows the full
    name (the one `[data-tip]` card); a row that fits carries no tip at all."""
    _go(browser, f"{app_url}/#/", "document.querySelector('#nav .nav-item')")
    _js(browser, f"""
      for (const name of [{json.dumps(LONG_NAME)}, 'Co-op'])
        await fetch('/api/user-collections', {{method: 'POST',
          headers: {{'Content-Type': 'application/json'}},
          body: JSON.stringify({{name}})}});""")
    _go(browser, f"{app_url}/#/", "document.querySelector('#nav [data-folder=collections]')")
    browser.eval("(() => { const f = document.querySelector('#nav [data-folder=collections]');"
                 " if (!f.classList.contains('open')) f.querySelector('.nav-folder-cap').click(); })()")
    row = ("[...document.querySelectorAll('#nav [data-folder=collections] .nav-item')]"
           ".find((r) => r.textContent.includes({}))")
    _until(browser, row.format(json.dumps("Co-op")))

    def hover(name):
        box = _js(browser, f"const r = {row.format(json.dumps(name))}"
                           ".querySelector('.nav-label').getBoundingClientRect();"
                           " return {x: r.left + r.width / 2, y: r.top + r.height / 2};")
        for x in (box["x"] - 40, box["x"]):
            browser.ws.call("Input.dispatchMouseEvent", {
                "type": "mouseMoved", "x": x, "y": box["y"] - 60})
        browser.ws.call("Input.dispatchMouseEvent", {
            "type": "mouseMoved", "x": box["x"], "y": box["y"]})

    long_row = row.format(json.dumps(LONG_NAME[:20]))
    assert browser.eval(f"(() => {{ const l = {long_row}.querySelector('.nav-label');"
                        " return l.scrollHeight > l.clientHeight; })()"), (
        "the seed's long name is not cut — this case proves nothing")
    hover(LONG_NAME[:20])
    _until(browser, "(() => { const c = document.querySelector('.hcard');"
                    " return c && !c.hidden && getComputedStyle(c).display !== 'none'"
                    f" && c.textContent.trim() === {json.dumps(LONG_NAME)}; }})()", 5.0)
    assert browser.eval(f"{long_row}.dataset.tip") == LONG_NAME
    hover("Co-op")
    time.sleep(0.8)
    assert browser.eval(f"{row.format(json.dumps('Co-op'))}.hasAttribute('data-tip')") is False, (
        "a name that fits must not get a tooltip repeating it")
