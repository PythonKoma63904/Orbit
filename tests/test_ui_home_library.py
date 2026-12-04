"""Home + library interaction net: real headless Edge on a SEEDED library.

The always-on net in test_ui_interaction.py runs on an EMPTY data dir, so
nothing that needs actual cards ever executes there. These are the 2026-08-06
audit finds, each first red-checked against the pre-fix frontend:

  * the hero re-bound its "click the banner to open the game" listener on
    every slide, so after a few auto-advances one click pushed several
    history entries and Back walked backwards through the slides,
  * the bulk-edit bar was appended to <body> and only removed from inside the
    library, so it floated over Home / Settings / the game page — with a live
    Hide button,
  * select-multiple mode was module state that survived leaving the view: you
    came back to a library where clicking a cover selected instead of opening
    and Play/♥ were gone, with nothing on screen to explain it,
  * Home built every shelf off the raw rows, ignoring the app-wide "merge the
    same game owned on several stores" setting the library honours,
  * "No games yet — hit Scan launchers" was shown whenever a FILTER matched
    nothing, to someone with a full library.

Skips loudly without Edge, like the other nets.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the home/library interaction net DID NOT RUN. "
    "Check by hand before trusting this build: let the Home banner advance a "
    "few slides, click it, press Back once (must land back on Home); tick two "
    "games in the library's select mode and navigate away (the dark bulk bar "
    "must go with you); a search that matches nothing must say so instead of "
    "'No games yet'."))


def _seed(data_dir):
    """Six games with cover art (so the hero carousel has slides), one of them
    owned on TWO stores under the same igdb_id (the merge case)."""
    from app import config, db
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data_dir / "library.db")
    rows = [
        ("Alpha Quest", "steam", "s1", 4001),
        ("Beta Blade", "steam", "s2", 4002),
        ("Gamma Gate", "steam", "s3", 4003),
        ("Delta Drift", "steam", "s4", 4004),
        ("Echo Engine", "steam", "s5", 4005),
        # the same game on four stores (a real case) — one shelf used to
        # fill up with copies of it
        ("Twice Owned", "steam", "s6", 4006),
        ("Twice Owned", "epic", "e6", 4006),
        ("Twice Owned", "gog", "g6", 4006),
        ("Twice Owned", "xbox", "x6", 4006),
    ]
    for i, (title, provider, pid, igdb) in enumerate(rows, 1):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " installed, igdb_id, cover_path, background_path, added_at,"
            " updated_at) VALUES (?, ?, ?, ?, 1, ?, ?, ?, ?, ?)",
            (title, title.lower(), provider, pid, igdb,
             f"covers/{i}.jpg", f"backgrounds/{i}.jpg",
             "2026-01-01T00:00:00+00:00", "2026-01-01T00:00:00+00:00"))
    conn.commit()
    conn.close()


class FakeWatcher:
    """A game the test can stop, to drive the running → gone transition the
    "time landed" notice hangs off. (Everything polls the watcher, so a
    call-counting fake would flip at an unpredictable moment.)"""

    def __init__(self, game_id):
        self.game_id = game_id
        self.running = True

    def active_game_ids(self):
        return [self.game_id] if self.running else []

    def session_started_at(self, game_id):
        return None


WATCHER = FakeWatcher(1)
_DATA = {}  # the module server's data dir, for tests that file a session mid-test


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("hldata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data_dir)
    _record_session(data_dir)
    _DATA["dir"] = data_dir
    app.config["WATCHER"] = WATCHER
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


def _record_session(data_dir, ended=None, secs=8040):
    """A finished session for game 1 (2 h 14 min unless told otherwise, ending
    now unless told otherwise), so the notice has something real to report."""
    from datetime import datetime, timedelta, timezone

    from app import db
    from app.db import games_repo
    conn = db.connect(data_dir / "library.db")
    ended = ended or datetime.now(timezone.utc)
    games_repo.record_session(conn, 1,
                              (ended - timedelta(seconds=secs)).isoformat(),
                              ended.isoformat(), secs)
    conn.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


def _goto(browser, url, ready, timeout=25.0):
    """Load a route in a FRESH document and wait for `ready` (a JS boolean).

    The unique query string forces a real document load instead of a
    same-document hash change, so no test can inherit the previous one's
    view, timers or in-flight requests (that coupling made this file flaky
    roughly one run in three).
    """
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


def _until(browser, expr, timeout=10.0, why=""):
    """Poll a JS boolean until true, or FAIL with `why`. The fixed sleeps this
    replaced were each a guess about how long the page or the server needs; a
    guess that is right on an idle machine and wrong inside a full suite run
    (a dozen Edge sessions competing) is exactly how this file used to flake.
    A promise-returning expression is awaited."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"Promise.resolve({expr}).then((v) => !!v)",
                            await_promise=True):
                return
        except Exception:
            pass
        time.sleep(0.1)
    pytest.fail(f"timed out after {timeout:.0f}s: {why or expr}")


def _display_until(browser, js_pred, why):
    """Wait until the SERVER's saved `display` satisfies `js_pred(d)`."""
    _until(browser,
           f"fetch('/api/settings').then(r => r.json())"
           f".then((s) => ({js_pred})(s.display || {{}}))",
           why=why)


def test_clicking_the_hero_after_a_few_slides_pushes_one_history_entry(
        browser, app_url):
    assert _goto(browser, f"{app_url}/#/",
                 "document.querySelector('#home-hero .home-hero-content')")
    out = json.loads(browser.eval("""JSON.stringify((() => {
      for (let n = 0; n < 3; n++) {
        document.querySelector('.hero-nav.next')?.click();
      }
      const before = history.length;
      document.getElementById('home-hero').click();
      return {grew: history.length - before, hash: location.hash};
    })())"""))
    assert out["grew"] == 1, out          # was 4: one per slide rendered
    assert out["hash"].startswith("#/game/")


def test_home_shelves_merge_a_game_owned_on_two_stores(browser, app_url):
    """Per shelf: the owned-four-times report — one game filled half a row."""
    # The hero pick is RANDOM per visit and its game is excluded from the
    # shelves, so when it lands on the merged game the subject vanishes from the
    # page entirely — measured on one load in three (round 23). `Math.max(0, …)`
    # then returned 0 and `worst <= 1` passed with nothing on screen, doing the
    # same job as `assert len(x) >= 0`. Reload until the subject is actually
    # there, and say so plainly if it never is.
    counts = []
    for _ in range(8):
        assert _goto(browser, f"{app_url}/#/",
                     "document.querySelector('.mini-poster')")
        counts = browser.eval(
            "[...document.querySelectorAll('.home-strip')].map("
            "(s) => [...s.querySelectorAll('.mini-cap')].filter("
            "(c) => c.textContent.trim() === 'Twice Owned').length)")
        if sum(counts) >= 1:
            break
    assert sum(counts) >= 1, (
        "'Twice Owned' never appeared in a Home shelf across eight loads, so "
        "this test measured nothing. It is the subject of the assertion below.")
    worst = max(counts)
    # <= 1 because the hero pick (random per visit) is excluded from the
    # shelves; without merging, three of the four copies would still be there
    assert worst <= 1, f"'Twice Owned' appears {worst}× in one Home shelf"


def _hop(browser, hash_route, ready, timeout=20.0):
    """Navigate INSIDE the running app (a hash change, no reload) — the whole
    point of this test is what the SPA router tears down, and a fresh document
    would wipe the evidence for free."""
    browser.eval(f"location.hash = {json.dumps(hash_route)}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval(f"!!({ready})"):
            time.sleep(0.4)
            return True
        time.sleep(0.25)
    return False


def test_the_bulk_bar_and_select_mode_do_not_survive_leaving_the_library(
        browser, app_url):
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.poster')")
    browser.eval("document.querySelector('#select-toggle').click()")
    time.sleep(0.4)
    browser.eval("document.querySelector('.poster').click()")
    time.sleep(0.4)
    assert browser.eval("!!document.getElementById('bulk-bar')"), (
        "precondition: selecting a card should show the bulk bar")

    assert _hop(browser, "#/settings", "document.querySelector('#view .panel')")
    assert browser.eval("!document.getElementById('bulk-bar')"), (
        "the bulk bar followed you to Settings")

    assert _hop(browser, "#/library", "document.querySelector('.poster')")
    state = json.loads(browser.eval("""JSON.stringify({
      selecting: document.getElementById('grid').classList.contains('selecting'),
      picked: document.querySelectorAll('.poster.picked').length,
      bar: !!document.getElementById('bulk-bar')})"""))
    assert state == {"selecting": False, "picked": 0, "bar": False}, state


def test_the_time_played_is_reported_when_a_game_closes(browser, app_url):
    """Round 6: quitting a game said nothing at all, so there was no sign the
    session had been saved (and it silently wasn't, twice).

    The session is filed as the game quits, the way the watcher files it —
    AFTER the page has seen the game running. (This used to reuse the module
    seed's session, finished before the page ever saw the game: exactly the
    "evening before" that the next test must NOT see announced again.)"""
    WATCHER.running = True
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.poster')")
    # the page has now seen the game running ONLY once it paints the dock; a
    # fixed second was a guess at its poll, and quitting before the poll saw
    # the game made the "closed" transition never happen
    _until(browser, "document.getElementById('np-dock')",
           why="the page never saw the game running (no #np-dock)")
    _record_session(_DATA["dir"])
    WATCHER.running = False
    browser.eval("document.dispatchEvent(new Event('visibilitychange'))")
    assert "2 h 14 min added to" in _toast_title(browser, 9000)


def _toast_title(browser, wait_ms):
    return browser.eval(
        "new Promise((res) => { const t = setInterval(() => {"
        "  const el = document.querySelector('.app-toast-title');"
        "  if (el) { clearInterval(t); res(el.textContent); }"
        f"}}, 200); setTimeout(() => {{ clearInterval(t); res(''); }}, {wait_ms}); }})",
        await_promise=True)


def test_a_launch_that_hands_off_does_not_re_announce_the_last_evening(
        browser, app_url):
    """A launcher stub (Riot, Ubisoft, EA) shows the game running for a moment
    and hands off. The watcher now HOLDS that stub instead of filing it as a
    0-second row, so the newest sitting on the game is the evening before —
    which the notice took for "just ended" and announced a second time."""
    from datetime import datetime, timedelta, timezone
    _record_session(_DATA["dir"], secs=1800,
                    ended=datetime.now(timezone.utc) - timedelta(minutes=3))
    WATCHER.running = True
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.poster')")
    _until(browser, "document.getElementById('np-dock')",
           why="the page never saw the stub running (no #np-dock)")
    WATCHER.running = False             # the stub is gone; nothing new filed
    browser.eval("document.dispatchEvent(new Event('visibilitychange'))")
    title = _toast_title(browser, 6000)
    assert "added to" not in title, title


def test_bulk_undo_puts_the_games_back(browser, app_url):
    """Hiding twenty games at once had no way back except the Hidden folder."""
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.poster')")
    before = browser.eval("document.querySelectorAll('.poster').length")
    browser.eval("document.querySelector('#select-toggle').click()")
    time.sleep(0.4)
    browser.eval("""(() => { const p = document.querySelectorAll('.poster');
      p[0].click(); p[1].click(); })()""")
    time.sleep(0.5)
    browser.eval("document.querySelector('#bulk-bar [data-op=\"hide\"]').click()")
    hidden = browser.eval(
        "new Promise((res) => { const t = setInterval(() => {"
        "  if (document.getElementById('bulk-undo'))"
        "    { clearInterval(t); res(document.querySelectorAll('.poster').length); }"
        "}, 200); setTimeout(() => { clearInterval(t); res(-1); }, 8000); })",
        await_promise=True)
    assert hidden == before - 2, f"expected two fewer posters, got {hidden}"

    browser.eval("document.querySelector('#bulk-undo [data-undo]').click()")
    back = browser.eval(
        "new Promise((res) => { const t = setInterval(() => {"
        "  const n = document.querySelectorAll('.poster').length;"
        f"  if (n === {before}) {{ clearInterval(t); res(n); }}"
        "}, 200); setTimeout(() => { clearInterval(t);"
        "  res(document.querySelectorAll('.poster').length); }, 8000); })",
        await_promise=True)
    assert back == before, f"undo left {back} posters, expected {before}"


def test_hide_from_home_keeps_a_game_off_home(browser, app_url):
    """The Home half of "one hide, three meanings" (idea-one-hide).

    Same mechanism as before (`display.home_excluded`), reached through the one
    hide row and the choice it opens rather than its own top-level entry — so
    the test drives the dialog, which is now the only way there.
    """
    assert _goto(browser, f"{app_url}/#/", "document.querySelector('.mini-poster')")
    title = browser.eval(
        "(() => { const c = document.querySelector('.mini-poster .mini-cap');"
        " return c ? c.textContent.trim() : ''; })()")
    assert title
    browser.eval("""(() => {
      document.querySelector('.mini-poster').dispatchEvent(
        new MouseEvent('contextmenu', {bubbles: true, clientX: 200, clientY: 200}));
    })()""")
    _until(browser, "document.querySelector('.ctx-menu button')",
           why="the context menu never opened")
    clicked = browser.eval(
        "(() => { const b = [...document.querySelectorAll('.ctx-menu button')]"
        ".find((x) => /^Hide|^Hidden/.test(x.textContent.trim()));"
        " if (!b) return false; b.click(); return true; })()")
    assert clicked, "the context menu had no hide entry"
    _until(browser, "document.querySelector('#app-dialog .dlg-row button')",
           why="the hide choice dialog never opened")
    picked = browser.eval(
        "(() => { const dlg = document.getElementById('app-dialog');"
        " if (!dlg) return 'no dialog';"
        " const b = [...dlg.querySelectorAll('.dlg-row button')]"
        "   .find((x) => x.textContent.trim() === 'Hide from Home');"
        " if (!b) return [...dlg.querySelectorAll('.dlg-row button')]"
        "   .map((x) => x.textContent.trim()).join(' | ');"
        " b.click(); return 'ok'; })()")
    assert picked == "ok", f"the hide choice did not offer Home: {picked}"
    # the SERVER holds the choice before Home is reloaded; a fixed 1.2 s read
    # it back too early whenever the machine was busy
    _display_until(browser, "(d) => (d.home_excluded || []).length > 0",
                   "the Home hide never reached settings.json")
    assert _goto(browser, f"{app_url}/#/", "document.querySelector('.mini-poster')")
    still = browser.eval(
        "[...document.querySelectorAll('.mini-poster .mini-cap')]"
        f".some((c) => c.textContent.trim() === {json.dumps(title)})")
    assert still is False, f"{title} is still on Home"


def test_the_list_view_can_start_a_game(browser, app_url):
    """The list was the one library surface where you had to open a game's
    page before you could play it (round 6)."""
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.poster')")
    browser.eval("document.querySelector('#view-list').click()")
    _until(browser, "document.querySelector('#list .row-play')",
           why="the list view never rendered its Play buttons")
    state = json.loads(browser.eval("""JSON.stringify({
      rows: document.querySelectorAll('#list tbody tr').length,
      buttons: document.querySelectorAll('#list .row-play').length,
      label: (document.querySelector('#list .row-play') || {}).textContent })"""))
    assert state["rows"] > 0 and state["buttons"] == state["rows"], state
    assert "Play" in (state["label"] or ""), state
    # and it starts the game instead of opening its page
    browser.eval("window.__launched = null;")
    launched = browser.eval(
        "(() => { const orig = window.fetch;"
        " window.fetch = (u, o) => { if (String(u).includes('/launch'))"
        "   { window.__launched = String(u);"
        "     return Promise.resolve(new Response('{}', {status: 200})); }"
        "   return orig(u, o); };"
        " document.querySelector('#list .row-play').click();"
        " return true; })()")
    assert launched
    _until(browser, "window.__launched", why="no launch call")
    assert "/launch" in (browser.eval("window.__launched") or ""), "no launch call"
    assert browser.eval("location.hash").endswith("/library"), \
        "clicking Play must not open the game page"

    # Put the wall back to grid. Since v3.28.0 the View popover's grid/list
    # button WRITES `display.library_view` — it used to be forgotten the moment
    # you navigated. `_goto` opens a fresh document, so a test that leaves the
    # setting on "list" hands the next one a library with no `.poster` in it at
    # all, and its wait times out looking for one. That is the setting working;
    # the leak is ours. A test that flips a persistent setting restores it.
    browser.eval("document.querySelector('#view-grid').click()")
    # hand the next test a SAVED "grid" (poll the server, not the clock)
    _display_until(browser, "(d) => d.library_view === 'grid'",
                   "library_view never went back to grid on the server")


def test_a_filter_that_matches_nothing_says_so(browser, app_url):
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('.poster')")
    browser.eval("""(() => {
      const box = document.getElementById('search');
      box.value = 'zzzznothingmatchesthis';
      box.dispatchEvent(new Event('input', {bubbles: true}));
    })()""")
    time.sleep(0.5)
    text = browser.eval("document.getElementById('empty').textContent")
    # it names the search (r30 QA) — "Nothing matches these filters" before
    assert "No games match" in text and "zzzznothingmatchesthis" in text, text
    assert "No games yet" not in text
    # and the offered way out actually works
    browser.eval("document.getElementById('clear-filters').click()")
    time.sleep(0.5)
    assert browser.eval("document.querySelectorAll('.poster').length") > 0


def test_three_quick_settings_clicks_all_survive(browser, app_url):
    """Rapid successive setting writes must not eat each other.

    Every control on the Appearance pane sends the WHOLE `display` object, and
    the local copy used to be updated in the PUT's `.then()`. So while one save
    was in flight, the next checkbox still read the pre-save value and wrote it
    straight back: untick Store, Favorites and Backlog in one go and only the
    last one stuck. It mattered little at three checkboxes and a lot at eight
    (v3.28.0), and the same shape cost the library's View popover its
    grid/list choice whenever a sort followed it within a second.

    Measured, not theorised: the headless check for v3.28.0 saved exactly one
    of three toggles against the pre-fix code.
    """
    assert _goto(browser, f"{app_url}/#/settings/appearance",
                 "document.querySelector('.nav-toggle')")
    # one synchronous burst — the worst case, and what a fast hand produces
    browser.eval("""(() => {
      for (const key of ['store', 'favorites', 'backlog']) {
        const el = document.querySelector(`.nav-toggle[data-nav="${key}"]`);
        el.checked = false;
        el.dispatchEvent(new Event('change', { bubbles: true }));
      }
    })()""")
    # POLL, don't sleep a fixed time. A fixed wait made this guard pass on an
    # idle machine and fail inside a full suite run — which was the bug talking
    # (the writes still raced at the server), but a timing-shaped guard cannot
    # tell you that. Settled state, or a timeout: never a guess.
    nav = {}
    deadline = time.time() + 12
    while time.time() < deadline:
        nav = json.loads(browser.eval(
            "(async () => JSON.stringify("
            "  (await (await fetch('/api/settings')).json()).display.nav))()",
            await_promise=True))
        if not any(nav.get(k) for k in ("store", "favorites", "backlog")):
            break
        time.sleep(0.4)
    assert nav["store"] is False, nav
    assert nav["favorites"] is False, nav
    assert nav["backlog"] is False, nav

    # put them back so the rest of the module sees its usual sidebar
    browser.eval("""(() => {
      for (const el of document.querySelectorAll('.nav-toggle')) {
        if (!el.checked) { el.checked = true;
          el.dispatchEvent(new Event('change', { bubbles: true })); }
      }
    })()""")
    deadline = time.time() + 12
    while time.time() < deadline:
        nav = json.loads(browser.eval(
            "(async () => JSON.stringify("
            "  (await (await fetch('/api/settings')).json()).display.nav))()",
            await_promise=True))
        if all(nav.get(k) for k in ("store", "favorites", "backlog")):
            break
        time.sleep(0.4)
    assert all(nav.get(k) for k in ("store", "favorites", "backlog")), \
        f"the sidebar sections did not come back: {nav}"


@pytest.mark.parametrize("width,height", [(1280, 800), (1600, 900), (1920, 1080)])
def test_a_full_home_shelf_keeps_its_cards_at_their_design_size(
        browser, app_url, width, height):
    """The size of a cover is the user's choice, not the layout's.

    `fit()` used to divide a row's leftover width among the CARDS, which made
    every card bigger than designed — and worse, the fewer columns fit, the more
    each one grew. Measured on a real Home with `.wide-card` (320x180 by design):

        2560 wide -> 365px   (1.14x)
        1920 wide -> 395px   (1.23x)
        1280 wide -> 485px   (1.52x)

    A narrower window producing BIGGER cards is backwards, and 1.14x is the very
    ratio the no-stretching-track rule was written about (a stretching track pushed 180px covers
    to 206px). It was reported as "the game cards on home row being enlarged
    again". The leftover goes into the gaps now.

    `fitShort` shelves are exempt: filling a short row is an approved, opt-in
    feature with its own 2x ceiling, and it has been in use for many rounds.
    """
    import json
    browser.resize(width, height)
    assert _goto(browser, f"{app_url}/#/", "document.querySelector('.home-strip')")
    # fit() stamps data-nat-w on every shelf it has laid out; until then the
    # strips are unmeasured and `natW = 0` made every ratio 0 — this test
    # passed vacuously whenever it looked before fit() ran
    _until(browser, "[...document.querySelectorAll('.home-strip')]"
           ".every((s) => parseFloat(s.dataset.natW) > 0)",
           why="fit() never stamped data-nat-w on every Home shelf")
    rows = json.loads(browser.eval(r"""JSON.stringify(
      [...document.querySelectorAll('.home-strip')].map((s) => {
        const kid = s.children[0];
        if (!kid) return null;
        const natW = parseFloat(s.dataset.natW) || 0;
        const w = kid.getBoundingClientRect().width;
        return {kind: kid.className.split(' ')[0], n: s.children.length,
                natW, w: Math.round(w),
                ratio: natW ? +(w / natW).toFixed(3) : 0,
                overflowing: s.scrollWidth - s.clientWidth > 1};
      }).filter(Boolean))"""))
    assert rows, "no Home shelves rendered — this test measured nothing"
    assert all(r["natW"] > 0 for r in rows), (
        f"a shelf was never fitted (natW 0), so its ratio proves nothing: {rows}")
    # A shelf that overflows has MORE cards than fit, so it is never the
    # short-shelf case and must sit at its design size.
    stretched = [r for r in rows if r["overflowing"] and r["ratio"] > 1.02]
    assert stretched == [], (
        f"{width}x{height}: full shelves stretched their cards past the design "
        f"size: {stretched}")
    # and nothing anywhere may exceed the documented 2x ceiling
    over = [r for r in rows if r["ratio"] > 2.0]
    assert over == [], f"{width}x{height}: past the 2x ceiling: {over}"


def test_the_sidebar_counts_the_games_the_wall_shows(browser, app_url):
    """A game owned on two stores is ONE cover on the wall, so the sidebar may
    not count two: a real sidebar said "All games 120" over a wall of 112 and
    "Installed 40" over 37, while Backlog and Finished beside them already
    counted the merged pool. Read off the screen, not the API, because the
    bug was two surfaces disagreeing about the same library."""
    assert _goto(browser, f"{app_url}/#/library",
                 "document.querySelectorAll('.poster').length > 0")
    got = json.loads(browser.eval("""JSON.stringify((() => {
      const n = (label) => {
        const row = [...document.querySelectorAll('#nav .nav-item')].find(
          (b) => b.querySelector('.nav-label')?.textContent === label);
        return row ? +row.querySelector('.nav-count')?.textContent : null;
      };
      return { all: n('All games'),
               wall: document.querySelectorAll('.poster').length,
               rows: null };
    })())"""))
    rows = browser.eval(
        "fetch('/api/games').then(r => r.json()).then(g => g.length)",
        await_promise=True)
    assert rows > got["wall"], (
        f"the seed must own a game twice or this proves nothing: {rows} rows, "
        f"{got['wall']} covers")
    assert got["all"] == got["wall"], (
        f"sidebar says {got['all']}, the wall shows {got['wall']}")


def test_the_sidebar_lights_the_page_you_are_on_not_the_last_one(browser, app_url):
    """Wishlist, Achievements, Stats and Settings are links in the sidebar's
    footer, and they never lit: open Wishlist from the Backlog and the sidebar
    still said BACKLOG (found by the open-source readiness check, round 25).
    Whatever the previous page highlighted must go, and the footer link of the
    page on screen must light."""
    # A fresh load of the Backlog lights BACKLOG — this half was the race:
    # the sidebar's fallback painter could finish last and paint no highlight.
    assert _goto(browser, f"{app_url}/#/backlog",
                 "document.querySelector('#nav .nav-item.active')"), (
        "a fresh load of #/backlog lit nothing in the sidebar")
    lit = ("[...document.querySelectorAll('#nav .nav-item.active,"
           " #sidebar-footer .nav-item.active')]"
           ".map((a) => (a.querySelector('.nav-label') ?? a).textContent.trim())")
    for page, label in (("wishlist", "Wishlist"), ("settings", "Settings"),
                        ("wishlist", "Wishlist")):
        browser.eval(f"location.hash = '#/{page}'")
        _until(browser, f"location.hash === '#/{page}' &&"
                        " document.querySelector('#view')?.childElementCount",
               why=f"#/{page} never rendered")
        time.sleep(0.3)        # the sidebar is filled after the view settles
        got = browser.eval(f"JSON.stringify({lit})")
        assert json.loads(got) == [label], (
            f"on #/{page} the sidebar lights {got}, not just {label!r}")


def test_dragging_the_window_edge_at_125_percent_raises_no_resize_loop(
        browser, app_url):
    """QA r30 (P01-VF01): "ResizeObserver loop completed with undelivered
    notifications". A shelf's observer called `fit()` INSIDE its callback, and
    `fit()` resizes the cards — so the strip it watched changed size while it
    was being reported. At 125% display scaling (fractional device pixels, a
    common Windows setting) that hit a column-count boundary every few pixels of a drag:
    measured 29 widths between 1000 and 640. Swept here a pixel at a time."""
    def size(w):
        browser.ws.call("Emulation.setDeviceMetricsOverride", {
            "width": w, "height": 600, "deviceScaleFactor": 1.25,
            "mobile": False})
    try:
        size(1000)
        assert _goto(browser, f"{app_url}/#/",
                     "document.querySelector('.home-strip')")
        _until(browser, "[...document.querySelectorAll('.home-strip')]"
               ".every((s) => parseFloat(s.dataset.natW) > 0)",
               why="the Home shelves were never fitted")
        for w in range(1000, 640, -1):
            size(w)
            time.sleep(0.03)
        time.sleep(0.5)
        loops = browser.eval(
            "window.__errs.filter((e) => e.includes('ResizeObserver')).length")
        assert loops == 0, (
            f"{loops} ResizeObserver loop error(s) while dragging 1000->640 "
            "at 125% scaling")
    finally:
        browser.resize(1400, 900)
