"""Couch-mode interaction net: real headless Edge driving couch mode with a
SEEDED library (the always-on net in test_ui_interaction.py runs on an empty
one, so couch's game-dependent flows never execute there).

Regression nets for a set of couch bugs — each first FAILED against
the pre-fix fullscreen.js (red-checked):
  * search → open a result → Esc left the couch in a phantom state (the stage
    still showed the search view while `mode` said home/wall; arrows died and
    the NEXT Esc popped the exit-confirm),
  * couch hero/detail facts were HTML-escaped twice, so a genre like
    "Hack and slash/Beat 'em up" painted a literal &#39; on screen,
  * the detail page's trailer never mounted when the page was opened with X
    from a wall (the settle-guard read the null overlayGame, not detailGame),
  * leaving couch by a plain hash change (mouse back button, a toast click)
    skipped teardown, leaking the clock/battery/attract intervals forever.

Skips loudly without Edge, like the main net.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch interaction net DID NOT RUN. "
    "Check by hand before trusting this build: in couch mode, search for a "
    "game, open a result, press B twice (must NOT ask to exit); a genre "
    "with an apostrophe must not show &#39;; opening a game's details with "
    "X from a wall must start its trailer."))


def _ach_snapshot(n, unlocked):
    """A cached Steam achievement snapshot with `n` items, `unlocked` of them
    ticked — the shape `achievements.progress_by_game` reads."""
    return json.dumps({"items": [
        {"api_name": f"ACH_{i}", "name": f"Achievement number {i}",
         "desc": f"Do the {i}th thing", "icon": "", "unlocked": i < unlocked,
         "unlocked_at": "2026-08-01T10:00:00+00:00" if i < unlocked else None}
        for i in range(n)], "total": n, "unlocked": unlocked})


def _seed(data_dir):
    """A small library: every game has a trailer id; the newest-added one
    carries an apostrophe genre so it fronts the couch hero.

    Seeded for the TV features, so they have something real to render:
    Alpha Quest is a STEAM row (so its achievement list resolves an appid) and
    is the last-PLAYED game (so it is also the resume target the hero must land
    on); two of the three named games have a cached achievement list and the
    third has none — a game with no list must never reach the wall. Two wishlist
    rows, one of them on sale with a tier, feed the couch Store screen.

    Fourteen filler games follow them, because three could not
    exercise couch's own shape. A shelf caps at twelve before it grows a "Show
    all" card, and the genre picker only exists once the library has more genre
    terms than the nav can carry — with three games neither screen could be
    reached at all, so nothing tested what B does from either. They sort AFTER
    "gamma gate" and carry no play history, so the wall's first card and the
    resume target are still Alpha Quest.
    """
    from app import db
    conn = db.connect(data_dir / "library.db")
    rows = [
        # (title, sort, added_at, genres, provider, provider_game_id, played)
        ("Alpha Quest", "alpha quest", "2026-01-03T00:00:00+00:00",
         '["Hack and slash/Beat \'em up", "Action"]', "steam", "400",
         "2026-08-10T20:00:00+00:00"),
        ("Beta Blade", "beta blade", "2026-01-02T00:00:00+00:00",
         '["Adventure"]', "manual", "couch-2", None),
        ("Gamma Gate", "gamma gate", "2026-01-01T00:00:00+00:00",
         '["Strategy"]', "manual", "couch-3", None),
    ]
    filler = ["Halcyon Hold", "Iron Isle", "Jade Jump", "Kite Keep",
              "Lumen Line", "Mirror March", "Nomad Nine", "Onyx Order",
              "Prism Path", "Quarry Quest", "Rust Ridge", "Solace Span",
              "Tidal Tower", "Umbra Union"]
    genres = ['["Shooter"]', '["Puzzle"]', '["Platform"]', '["Racing"]',
              '["Simulator"]', '["Sport"]', '["Action"]', '["Adventure"]']
    for n, name in enumerate(filler):
        rows.append((name, name.lower(), f"2025-12-{(n % 28) + 1:02d}T00:00:00+00:00",
                     genres[n % len(genres)], "manual", f"couch-f{n}", None))
    for title, sort_title, added, genres, prov, pid, played in rows:
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " installed, genres, videos, added_at, updated_at, last_played_at,"
            " total_playtime_secs)"
            " VALUES (?, ?, ?, ?, 1, ?, '[\"dQw4w9WgXcQ\"]', ?, ?, ?, ?)",
            (title, sort_title, prov, pid, genres, added, added, played,
             7200 if played else 0))
    ids = {r["title"]: r["id"]
           for r in conn.execute("SELECT id, title FROM games")}
    # Alpha 2/4 = 50% on a short list, Beta 1/10 = 10% on a longer one: the
    # derived "closest to done" score puts Alpha first. Gamma gets NO row.
    for title, total, got in (("Alpha Quest", 4, 2), ("Beta Blade", 10, 1)):
        conn.execute(
            "INSERT INTO achievements_cache (game_id, json, fetched_at)"
            " VALUES (?, ?, ?)",
            (ids[title], _ach_snapshot(total, got), "2026-08-12T10:00:00+00:00"))
    # The couch Store screen's first row. The sale row carries the widest price
    # this app can print, beside a tier chip — the worst case for the number.
    conn.execute(
        "INSERT INTO wishlist (title, url, added_at, last_price_cents,"
        " last_price_cut, last_price_shop, tier)"
        " VALUES ('Deep Discount Deluxe', 'https://store.steampowered.com/app/1/',"
        " '2026-08-01T00:00:00+00:00', 12345, 75, 'Steam', 'must')")
    conn.execute(
        "INSERT INTO wishlist (title, url, added_at, tier)"
        " VALUES ('Someday Sequel', 'https://store.steampowered.com/app/2/',"
        " '2026-08-02T00:00:00+00:00', 'someday')")
    conn.commit()
    conn.close()


def pin_layout(data_dir, layout):
    """Pin `display.couch.layout` in a suite's seed, the same way pin_guide does.
    A suite that tests one shell pins it here; `open_couch` writes the same
    real setting again for each test that picks a shell."""
    from app import config
    settings = config.load_settings(data_dir)
    settings["display"]["couch"]["layout"] = layout
    config.save_settings(data_dir, settings)


def pin_guide(data_dir):
    """The TV couch is Guide, so every couch
    suite pins `display.couch.layout` to "guide" in its seed. The default is
    Rail, and a suite that quietly drew Rail would be testing a different screen."""
    pin_layout(data_dir, "guide")


def _seed_couch_extras(data_dir):
    """Two games sharing a franchise, so couch Home grows
    its Collections row (whose cards are not games), and the
    multiplayer column's REAL domain — lan|lan_online|online|none|unknown,
    never empty, so "is it multiplayer?" can't be asked as truthiness.
    Kept out of `_seed`, which three other suites borrow."""
    from app import db
    pin_guide(data_dir)
    conn = db.connect(data_dir / "library.db")
    conn.execute(
        "UPDATE games SET franchises = ? WHERE title IN ('Alpha Quest', 'Quarry Quest')",
        ('[{"kind": "franchise", "id": 77, "name": "Quest Saga"}]',))
    for title, mp in (("Beta Blade", "none"), ("Gamma Gate", "online"),
                      ("Halcyon Hold", "unknown")):
        conn.execute("UPDATE games SET multiplayer = ? WHERE title = ?", (mp, title))
    # Player count: two one-screen games (a four-seat and a
    # two-seat), an online-only eight, and a co-op game IGDB had no number for
    # (same_screen is answered) — the "?" the user types once.
    for title, online, local, same in (("Iron Isle", 4, 4, 1), ("Jade Jump", 2, 2, 1),
                                       ("Kite Keep", 8, None, 0),
                                       ("Lumen Line", None, None, 0)):
        conn.execute(
            "UPDATE games SET players_online = ?, players_local = ?, same_screen = ?,"
            " coop = 1, multiplayer = 'online', igdb_id = 9000 + id WHERE title = ?",
            (online, local, same, title))
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchdata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    # Couch mode is a TELEVISION UI — say so, rather than inheriting whatever
    # the browser happens to be. This suite sized nothing for a long time and
    # headless Edge quietly stopped honouring `--window-size`, so a 10-foot
    # layout was being checked in a 500x450 window: the achievements wall put
    # its cards one per row and "press Right, nothing moves" was the truth.
    b.resize(1920, 1080)
    yield b
    b.close()


def _set_couch_pref(browser, name, value):
    """Set one couch preference the way the app does — through settings.

    These lived in localStorage until 2026-08-18 and moved into settings.json so
    they would survive a backup, a new PC and a cleared browser profile
    (`knobs-couch`). A test that still poked localStorage would pass or fail for
    reasons unrelated to what it is checking, so it writes the real setting and
    lets the next page load read it.
    """
    import json as _json
    browser.eval(
        "(async () => {"
        " const s = await (await fetch('/api/settings')).json();"
        " const couch = { ...(s.display?.couch || {}),"
        f" {name}: {_json.dumps(value)} }};"
        " await fetch('/api/settings', { method: 'PUT',"
        "   headers: { 'Content-Type': 'application/json' },"
        "   body: JSON.stringify({ display: { ...s.display, couch } }) });"
        " return true; })()", await_promise=True)


def _settle_couch(browser, timeout=10.0):
    """Wait until the couch shell + a hero/wall painted (or errors showed)."""
    probe = ("JSON.stringify({errs: window.__errs || [], "
             "ok: !!document.querySelector('.fs2 .fs-card')})")
    deadline = time.time() + timeout
    while True:
        state = json.loads(browser.eval(probe))
        if state["errs"] or state["ok"] or time.time() > deadline:
            # the entrance has finished: every FINITE animation done (a flat
            # 0.5 s was a guess at the longest of them; 8 bare frames was too
            # few — the clock was still sliding in under elementFromPoint)
            browser.eval(
                "Promise.race([Promise.all(document.getAnimations()"
                ".filter((a) => a.effect && a.effect.getComputedTiming()"
                ".iterations !== Infinity).map((a) => a.finished.catch(() => 0))),"
                " new Promise((r) => setTimeout(r, 2500))]).then(() => true)",
                await_promise=True)
            _frames(browser, 4)
            return json.loads(browser.eval(probe))
        time.sleep(0.05)


ESC = ("document.querySelector('.fs2').dispatchEvent("
       "new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")


def test_couch_renders_with_games_and_no_js_errors(browser, app_url):
    browser.goto(f"{app_url}/#/fullscreen")
    state = _settle_couch(browser)
    assert state["errs"] == [], f"couch JS errors: {state['errs']}"
    assert state["ok"], "couch mode painted no game cards"


def test_couch_hero_facts_not_double_escaped(browser, app_url):
    """'Beat 'em up' must read with a real apostrophe, never a literal &#39;."""
    browser.goto(f"{app_url}/#/fullscreen")
    _settle_couch(browser)
    facts = browser.eval(
        "(document.querySelector('.fs-hero-facts') || {textContent:''}).textContent")
    assert "&#39;" not in facts, f"double-escaped hero facts: {facts!r}"
    assert "em up" in facts, f"expected the apostrophe genre in: {facts!r}"


def test_couch_search_result_overlay_back_returns_to_search(browser, app_url):
    """Search → open a result → Esc must return TO SEARCH (matching the DOM
    still on stage); the second Esc closes search — it must never treat the
    phantom 'home' as real and pop the exit-confirm."""
    browser.goto(f"{app_url}/#/fullscreen")
    _settle_couch(browser)
    browser.eval("document.querySelector('#fs-search').click()")
    time.sleep(0.3)
    browser.eval(
        "[...document.querySelectorAll('.fs-key')]"
        ".find((b) => b.textContent.trim() === 'a').click()")
    time.sleep(0.3)
    opened = browser.eval(
        "(() => { const c = document.querySelector('#fs-search-results .fs-card');"
        " if (!c) return 'no-results'; c.click(); return 'ok'; })()")
    assert opened == "ok", "search produced no result card to open"
    time.sleep(0.3)
    # `#fs-overlay` is created once and reused via `ov.hidden = true/false`, so
    # it is a permanently-present node — the `#changelog-modal` shape that had
    # three probes reporting on a dialog nobody opened. Assert the paint.
    assert browser.eval(
        "(() => { const o = document.querySelector('#fs-overlay');"
        " if (!o) return false;"
        " const r = o.getBoundingClientRect();"
        " return getComputedStyle(o).display !== 'none'"
        "        && r.width > 40 && r.height > 40; })()"), "overlay did not open"
    browser.eval(ESC)                       # close the overlay → back to search
    time.sleep(0.3)
    state = json.loads(browser.eval(
        "JSON.stringify({search: !!document.querySelector('.fs-searchview'),"
        " confirm: !!document.getElementById('fs-exit-confirm')})"))
    assert state["search"], "stage no longer shows the search view"
    assert not state["confirm"], "exit-confirm popped after closing the overlay"
    browser.eval(ESC)                       # second Esc: close search, go home
    time.sleep(0.4)
    state = json.loads(browser.eval(
        "JSON.stringify({home: !!document.querySelector('.fs-home'),"
        " confirm: !!document.getElementById('fs-exit-confirm')})"))
    assert not state["confirm"], (
        "second Esc popped the exit-confirm — couch was left in a phantom "
        "mode after closing a search result's overlay")
    assert state["home"], "second Esc should land back on couch home"


def test_couch_detail_from_wall_mounts_trailer(browser, app_url):
    """X on a wall game opens the in-couch detail page; its trailer must
    mount (pre-fix the settle-guard read overlayGame=null and bailed)."""
    browser.goto(f"{app_url}/#/fullscreen")
    _settle_couch(browser)
    browser.eval(
        "[...document.querySelectorAll('#fs-tabs button[data-i]')]"
        ".find((b) => b.textContent.trim() === 'Library').click()")
    time.sleep(0.5)
    assert browser.eval("!!document.querySelector('.fs-wallview')"), \
        "Library tab did not open as a wall"
    browser.eval(
        "document.querySelector('.fs2').dispatchEvent("
        "new KeyboardEvent('keydown', {key: 'x', bubbles: true}))")
    time.sleep(0.4)
    assert browser.eval("!!document.querySelector('.fs-dp-hero')"), \
        "X did not open the couch detail page"
    time.sleep(1.6)                          # trailer debounce is 1.1s
    assert browser.eval("!!document.querySelector('.fs-dp-hero .fs-trailer')"), (
        "detail page trailer never mounted when entered via X from a wall "
        "(the settle-guard must read detailGame, not the null overlayGame)")


# --------------------------------------------------------------------------
# The four TV features. Each of these first FAILED against
# the couch view from before the feature (checked by running the old one): there was no Achievements tab, no
# Store tab, no button that could heart a game, and couch always opened on the
# first card of the last tab.
# --------------------------------------------------------------------------

def _open_tab(browser, label):
    ok = browser.eval(
        "(() => { const b = [...document.querySelectorAll("
        "'#fs-tabs button[data-i]')].find(x => x.textContent.trim() === %s);"
        " if (!b) return false; b.click(); return true; })()" % json.dumps(label))
    assert ok, f"couch mode has no {label!r} tab"
    time.sleep(1.6)


def _open_menu_item(browser, label, exact=True):
    """The Quick menu (☰) → an entry by its label (or its opening words, for
    the toggles that print their own state: "Navigation sounds: Off")."""
    browser.eval("document.querySelector('#fs-menu').click()")
    deadline = time.time() + 10      # the list mounts, then take two frames to focus
    while time.time() < deadline and not browser.eval(
            "!!document.querySelector('.fs-list-item')"):
        time.sleep(0.05)
    _frames(browser, 3)
    match = "=== %s" % json.dumps(label) if exact \
        else ".startsWith(%s)" % json.dumps(label)
    ok = browser.eval(
        "(() => { const b = [...document.querySelectorAll('.fs-list-item')]"
        ".find(x => x.textContent.trim()%s);"
        " if (!b) return false; b.click(); return true; })()" % match)
    assert ok, f"the couch Quick menu has no {label!r} entry"
    time.sleep(1.6)


def _frames(browser, n):
    """Wait for `n` real animation frames IN THE PAGE (a 3 s wall-clock cap, so
    a throttled tab fails the next assertion instead of hanging the run)."""
    browser.eval(
        "new Promise((res) => { let n = %d; const done = setTimeout(res, 3000);"
        " const f = () => { if (--n <= 0) { clearTimeout(done); res(); }"
        "   else requestAnimationFrame(f); }; requestAnimationFrame(f); })" % n,
        await_promise=True)


def _pad_press(browser, button, hold_frames=8,
               pad_id="Xbox 360 Controller (probe)"):
    """Press one gamepad button for real, through `navigator.getGamepads`.

    couch polls the pad on rAF and edge-triggers, so the button has to READ as
    pressed for a few FRAMES and then released — a single-frame spike is
    indistinguishable from noise to `gamepadEvent()`. The hold is counted in
    in-page frames, not wall-clock: a 260 ms `sleep` is ~15 frames on an idle
    machine and 2-3 on a loaded one (or none, if the tab was throttled), which
    is how a press could be missed in a full-suite run and never in isolation.
    """
    browser.eval("""(() => {
      const pad = {id: %s, index: 0, connected: true,
        mapping: 'standard', axes: [0, 0, 0, 0],
        buttons: Array.from({length: 17}, () => ({pressed: false, value: 0}))};
      window.__pad = pad;
      navigator.getGamepads = () => [pad, null, null, null];
      window.dispatchEvent(new Event('gamepadconnected'));
    })()""" % json.dumps(pad_id))
    _frames(browser, 4)                    # let couch's poll see the new pad
    browser.eval(f"__pad.buttons[{button}] = {{pressed: true, value: 1}}")
    _frames(browser, hold_frames)
    browser.eval(f"__pad.buttons[{button}] = {{pressed: false, value: 0}}")
    _frames(browser, 4)                    # ...and see it released


def _favourite_on_server(browser, gid):
    return browser.eval(
        f"fetch('/api/games/{gid}').then(r => r.json())"
        ".then(g => String(!!g.favorite))", await_promise=True)


def _favourite_until(browser, gid, want, timeout=10.0):
    """Poll the SERVER for the heart (the PATCH lands some time after the
    keypress; five fixed 1.2-1.5 s sleeps used to guess how long)."""
    deadline = time.time() + timeout
    got = None
    while time.time() < deadline:
        got = _favourite_on_server(browser, gid)
        if got == want:
            return got
        time.sleep(0.15)
    return got


def test_couch_favourite_button_writes_the_same_heart_the_desktop_writes(
        browser, app_url):
    """B: one heart, one list. The pad's favourite button must PATCH the same
    `favorite` field the desktop poster writes — not paint a badge locally —
    and the action bar must name the button so it is discoverable from a sofa.

    `f` is LT's keyboard twin. The keyboard half is driven first, then the pad
    itself: `navigator.getGamepads` is overridden so button 6 (LT / L2) reads as
    pressed for one poll, which walks the real
    `gamepadEvent() → ev.lt → toggleFavorite()` path. Until 2026-08-16 nothing
    in the suite pressed that button — a one-line slip in the button map (LT
    read as RT, the map the project calls a hard rule) would have shipped green."""
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    gid = browser.eval(
        "(document.querySelector('.fs-card.focus')||{dataset:{}}).dataset.id")
    assert gid, "no focused couch card to favourite"
    assert "LT" in browser.eval(
        "document.querySelector('#fs-actbar').textContent"), (
        "the action bar never names the favourite button — on a TV a control "
        "nobody can see is a control nobody has")
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent("
                 "new KeyboardEvent('keydown', {key: 'f', bubbles: true}))")
    assert _favourite_until(browser, gid, "true") == "true", (
        "the heart never reached the server")
    _frames(browser, 4)                    # the badge paints after the PATCH
    assert browser.eval(
        f"!!document.querySelector('.fs-card[data-id=\"{gid}\"] .fs-fav-badge')"), \
        "the heart badge did not appear on the couch card"
    assert browser.eval(
        "!!document.querySelector('.fs-hero-meta .fs-fav-chip')"), \
        "the hero did not pick up the favourite"
    saved = browser.eval(
        f"fetch('/api/games/{gid}').then(r => r.json())"
        ".then(g => String(!!g.favorite))", await_promise=True)
    assert saved == "true", (
        "the pad's heart never reached the server — a second code path is "
        "exactly what 'one heart, one list' forbids")
    # and back off again, through the same one field
    browser.eval("document.querySelector('.fs2').dispatchEvent("
                 "new KeyboardEvent('keydown', {key: 'f', bubbles: true}))")
    assert _favourite_until(browser, gid, "false") == "false"

    # --- and now the BUTTON, not its keyboard twin.
    _pad_press(browser, 6)                 # LT / L2
    assert _favourite_until(browser, gid, "true") == "true", (
        "LT on the pad did not favourite the focused game. `f` still works, so "
        "the keyboard twin is fine and the BUTTON MAP is what broke — the one "
        "thing the project pins down about couch mode.")
    # RT is the symbols button, not a second heart — the pad's two triggers must
    # not be the same control (`padStyle`/`glyphSet` exist for exactly this).
    _pad_press(browser, 7)                 # RT / R2
    # a NEGATIVE ("nothing changes") cannot be polled for: give a wrong binding
    # the same second the positive path used to get, then read the server
    assert _favourite_until(browser, gid, "false", timeout=1.5) == "true", (
        "RT un-favourited the game — the right trigger is bound to the left "
        "trigger's job")
    _pad_press(browser, 6)                 # ...and LT takes it off again
    assert _favourite_until(browser, gid, "false") == "false"


def test_couch_achievements_screen_uses_the_shared_derive_order(browser, app_url):
    """A: the TV wall is the same derived order as the desktop screen — closest
    to finished first — orbit's own nine sit in their OWN section, and a game
    with no list is left off entirely (a screen of empty cards is this page's
    failure mode).

    It opens from the Quick menu, NOT the tab row: achievements belong in the menu, not beside the genres."""
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    tabs = browser.eval("[...document.querySelectorAll('#fs-tabs button')]"
                        ".map(b => b.textContent.trim())")
    assert not any("Achievements" in t for t in tabs), (
        f"Achievements is back in the tab row — it was asked for in the menu: {tabs}")
    _open_menu_item(browser, "Achievements")
    for _ in range(20):
        if browser.eval("!!document.querySelector('#fs-ach-wall .fs-card')"):
            break
        time.sleep(0.5)
    state = json.loads(browser.eval("""JSON.stringify({
      errs: window.__errs || [],
      titles: [...document.querySelectorAll('#fs-ach-wall .fs-ach-ttl')]
                .map(e => e.textContent),
      counts: [...document.querySelectorAll('#fs-ach-wall .fs-ach-num')]
                .map(e => e.textContent),
      orbit: document.querySelectorAll('.fs-orbit-tile').length,
      orbitInWall: document.querySelectorAll('#fs-ach-wall .fs-orbit-tile').length,
      focus: document.querySelectorAll('#fs-ach-wall .fs-card.focus').length })"""))
    assert state["errs"] == [], f"achievements screen JS errors: {state['errs']}"
    assert state["titles"] == ["Alpha Quest", "Beta Blade"], (
        "the couch wall must be ordered closest-to-finished by the SHARED "
        f"achievements-derive module, and must drop listless games: {state}")
    assert state["counts"][0] == "2 of 4 · 50%", state["counts"]
    assert state["orbit"] > 0, "orbit's own achievements are missing"
    assert state["orbitInWall"] == 0, (
        "orbit's own achievements are library-wide and must never be blended "
        "into the games wall")
    assert state["focus"] == 1, "the wall must open with exactly one card focused"

    # The rule for a new surface: a WALL reserves its lift too. On a TV
    # the top-left card is focused the moment the screen opens, so its lift is
    # this page's RESTING state — measured at 4.4px under the heading before
    # the reserve was paid in full.
    gap = browser.eval("""(() => {
      const h = [...document.querySelectorAll('.fs-ach-sec h3')].pop();
      const c = document.querySelector('#fs-ach-wall .fs-card.focus');
      return Math.round((c.getBoundingClientRect().top
                         - h.getBoundingClientRect().bottom) * 10) / 10;
    })()""")
    assert gap >= 12, (
        f"a focused card in the top row sits {gap}px under its own heading — "
        "the wall is not reserving the focus lift")

    # A on a card opens that game's list; B comes back to the wall.
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('#fs-ach-wall .fs-card').click()")
    time.sleep(2.0)
    detail = json.loads(browser.eval("""JSON.stringify({
      screen: !!document.querySelector('.fs-achgame'),
      items: document.querySelectorAll('.fs-achg-item').length,
      unlocked: document.querySelectorAll('.fs-achg-item:not(.locked)').length })"""))
    assert detail["screen"], "A on a wall card did not open the game's list"
    assert detail["items"] == 4, detail
    assert detail["unlocked"] == 2, detail
    browser.eval("document.querySelector('.fs2').dispatchEvent("
                 "new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    time.sleep(1.0)
    assert browser.eval("!!document.querySelector('.fs-achview')"), \
        "B did not return from a game's list to the achievements wall"


def test_couch_achievements_returns_to_the_tab_you_opened_it_from(browser, app_url):
    """Because it is a menu entry rather than a tab, the achievements screen
    sits ON TOP of whichever tab you were on — so B must put you back exactly
    there. Deriving "where does B go?" from the active tab is what left couch
    in a phantom mode; the stage stack is the one answer."""
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    _open_tab(browser, "Library")
    assert browser.eval("!!document.querySelector('.fs-wallview')")
    _open_menu_item(browser, "Achievements")
    assert browser.eval("!!document.querySelector('.fs-achview')"), \
        "the Quick menu did not open the achievements screen"
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent("
                 "new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    time.sleep(1.2)
    state = json.loads(browser.eval("""JSON.stringify({
      wall: !!document.querySelector('.fs-wallview'),
      home: !!document.querySelector('.fs-home'),
      ach: !!document.querySelector('.fs-achview'),
      tab: (document.querySelector('#fs-tabs button.on')||{}).textContent,
      confirm: !!document.getElementById('fs-exit-confirm') })"""))
    assert state["wall"] and state["tab"] == "Library", (
        f"B from the achievements screen must land back on the tab it was "
        f"opened from, not Home: {state}")
    assert not state["confirm"], "B popped the exit prompt from a phantom mode"


def _arrow(browser, key="ArrowRight"):
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent(new "
                 "KeyboardEvent('keydown', {key: %s, bubbles: true}))"
                 % json.dumps(key))
    time.sleep(0.6)


# --------------------------------------------------------------------------
# Player count — how many people are playing tonight, and the sofa row. Both first FAILED
# against the fullscreen.js from before this feature (run on the old file): there was
# no row to find, and the poll never looked past the first pad.
# --------------------------------------------------------------------------

def _set_pads(browser, n):
    """`n` connected controllers, through the one door couch reads them by:
    `navigator.getGamepads()`. Every pad is stored on `window.__pads` so a test
    can press a button on ANY of them, not only the first."""
    browser.eval("""(() => {
      const mk = (i) => ({id: 'Xbox 360 Controller (probe ' + i + ')', index: i,
        connected: true, mapping: 'standard', axes: [0, 0, 0, 0],
        buttons: Array.from({length: 17}, () => ({pressed: false, value: 0}))});
      const old = window.__pads || [];
      window.__pads = Array.from({length: %d}, (_, i) => old[i] || mk(i));
      navigator.getGamepads = () =>
        [0, 1, 2, 3].map((i) => window.__pads[i] || null);
    })()""" % n)
    _frames(browser, 6)


SOFA = """JSON.stringify((() => {
  const shelf = [...document.querySelectorAll('.fs-shelf')]
    .find((s) => getComputedStyle(s).display !== 'none'
              && s.querySelector('h3').textContent.startsWith('Play together'));
  return {
    shown: !!shelf,
    heading: shelf ? shelf.querySelector('h3').textContent : '',
    games: shelf ? [...shelf.querySelectorAll('.fs-card[data-id] .fs-card-cap span')]
      .map((x) => x.textContent) : [],
    rows: [...document.querySelectorAll('.fs-shelf h3')].map((h) => h.firstChild.textContent),
    focus: (document.querySelector('.fs-card.focus .fs-card-cap span') || {}).textContent,
  };
})())"""


def test_a_second_controller_brings_the_sofa_row_and_takes_it_away(browser, app_url):
    """A second controller connecting in couch mode slides in a row of the
    games two or more can play on one screen. The row goes away when the second
    controller does. And the half that is easy to get wrong:
    couch COUNTS every pad but is still DRIVEN by the first — a press on pad 2
    must not move anything."""
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    _set_pads(browser, 1)
    one = json.loads(browser.eval(SOFA))
    assert not one["shown"], f"one controller is not a sofa: {one}"
    assert one["focus"] == "Alpha Quest", one

    _set_pads(browser, 2)
    two = json.loads(browser.eval(SOFA))
    assert two["shown"], f"a second controller brought no sofa row: {two}"
    assert two["games"] == ["Iron Isle", "Jade Jump"], (
        f"the sofa row must be the one-screen games, and only those: {two}")
    assert "2 controllers" in two["heading"], two
    assert two["rows"][:2] == ["Continue playing", "Play together on this screen"], (
        f"the row arrives right under what the user was playing: {two['rows']}")
    assert two["focus"] == "Alpha Quest", (
        f"a controller connecting moved the focus: {two}")
    assert browser.eval("!!document.querySelector('.fs-shelf.fs-sofa.arrive')"), (
        "the row is meant to slide in when it arrives")

    # pad 2 counts but does not drive: its d-pad Right moves nothing...
    browser.eval("__pads[1].buttons[15] = {pressed: true, value: 1}")
    _frames(browser, 8)
    browser.eval("__pads[1].buttons[15] = {pressed: false, value: 0}")
    _frames(browser, 4)
    assert json.loads(browser.eval(SOFA))["focus"] == "Alpha Quest", (
        "the SECOND controller steered couch mode — it may only be counted")
    # ...while pad 1's still does (the row under it is the sofa row)
    browser.eval("__pads[0].buttons[13] = {pressed: true, value: 1}")
    _frames(browser, 8)
    browser.eval("__pads[0].buttons[13] = {pressed: false, value: 0}")
    _frames(browser, 4)
    assert json.loads(browser.eval(SOFA))["focus"] == "Iron Isle", (
        "the first controller no longer drives couch mode")

    # a third pad: only the games that seat three are left
    _set_pads(browser, 3)
    three = json.loads(browser.eval(SOFA))
    assert three["games"] == ["Iron Isle"] and "3 controllers" in three["heading"], three
    assert three["focus"] == "Iron Isle", three

    # and it goes with the second controller, taking nobody's focus with it
    _set_pads(browser, 1)
    gone = json.loads(browser.eval(SOFA))
    assert not gone["shown"], f"the sofa row outstayed the second controller: {gone}"
    assert gone["focus"], f"the row left and took the focus with it: {gone}"
    assert not json.loads(browser.eval("JSON.stringify(window.__errs || [])"))


def test_tonight_we_are_four_brings_its_row_from_the_menu(browser, app_url):
    """"In couch mode there is a 'Tonight, 4 of you' row." The number comes from
    the ☰ menu (the pad's button map is full), cycles like every other line
    there, and the row shows what four can play — a known number only: a game
    IGDB has no number for is the "?" the user sees on the game page."""
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    _open_menu_item(browser, "Tonight we're: Just me")
    for want in ("Tonight we're: 3", "Tonight we're: 4"):
        ok = browser.eval(
            "(() => { const b = [...document.querySelectorAll('.fs-list-item')]"
            ".find(x => x.textContent.trim().startsWith(\"Tonight we're\"));"
            " if (!b) return false; b.click(); return true; })()")
        assert ok
        _frames(browser, 4)
        assert browser.eval(
            "[...document.querySelectorAll('.fs-list-item')]"
            ".some(x => x.textContent.trim() === %s)" % json.dumps(want)), want
    browser.eval(ESC)                       # close the menu
    _frames(browser, 4)
    rows = json.loads(browser.eval("""JSON.stringify([...document.querySelectorAll('.fs-shelf')]
      .map((s) => ({h: s.querySelector('h3').textContent,
                    g: [...s.querySelectorAll('.fs-card[data-id] .fs-card-cap span')]
                         .map((x) => x.textContent)})))"""))
    tonight = next((r for r in rows if r["h"] == "Tonight, 4 of you"), None)
    assert tonight, f"no 'Tonight, 4 of you' row: {[r['h'] for r in rows]}"
    assert tonight["g"] == ["Iron Isle", "Kite Keep"], (
        f"four of you: the four-seat and the eight-seat games, not the two-seat "
        f"one and not the '?': {tonight}")
    assert [r["h"] for r in rows][1] == "Tonight, 4 of you", rows
    assert browser.eval(
        "(document.querySelector('.fs-card.focus .fs-card-cap span')||{}).textContent"
    ) == "Alpha Quest", "picking a party size moved the focus"


def _ach_focus_index(browser):
    """Index of the focused card, or -1 if NOTHING is focused.

    Callers must reject -1 explicitly. Every arrow assertion here is
    `after != before`, so a regression that destroys the focus ring altogether
    reads as a successful move (0 -> -1) — the arrows "work" while the screen
    has no highlight at all.
    """
    return browser.eval(
        "[...document.querySelectorAll('#fs-ach-wall .fs-card')]"
        ".findIndex(c => c.classList.contains('focus'))")


def test_couch_arrows_still_work_after_a_game_page_and_a_menu(browser, app_url):
    """The screen on stage and the remembered screen must never disagree.

    Reproduced by the 2026-08-16 review with a controlled A/B: WITHOUT visiting
    a game page the arrows survive a menu open/close on the achievements wall,
    WITH one they die. `openAchievements()` replaces the stage but left
    `detailGame` set, so `closeList()` restored "detail" for a page that was no
    longer there — dead arrows, and LT hearting the game whose page you left.

    Both entrances are walked here: the game page reached with X from a wall,
    and the one reached with X from inside a game's achievement list.
    """
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)

    # --- control: no game page. This half passed before the fix too.
    _open_tab(browser, "Library")
    _open_menu_item(browser, "Achievements")
    for _ in range(20):
        if browser.eval("!!document.querySelector('#fs-ach-wall .fs-card')"):
            break
        time.sleep(0.5)
    browser.eval("document.querySelector('#fs-menu').click()")
    time.sleep(0.6)
    _arrow(browser, "Escape")
    before = _ach_focus_index(browser)
    _arrow(browser)
    assert _ach_focus_index(browser) != before, (
        "arrows are dead on the achievements wall even without a game page — "
        "this is the control half and it used to pass; something else broke")

    # --- the repro: X opens a game page FIRST, then the achievements screen.
    _open_tab(browser, "Library")
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent("
                 "new KeyboardEvent('keydown', {key: 'x', bubbles: true}))")
    time.sleep(1.6)
    assert browser.eval("!!document.querySelector('.fs-detailview')"), \
        "X on a wall card did not open the game page"
    _open_menu_item(browser, "Achievements")
    assert browser.eval("!!document.querySelector('.fs-achview')"), \
        "the Quick menu did not leave the game page for the achievements screen"
    browser.eval("document.querySelector('#fs-menu').click()")
    time.sleep(0.6)
    _arrow(browser, "Escape")          # close the menu again
    state = json.loads(browser.eval("""JSON.stringify({
      ach: !!document.querySelector('.fs-achview'),
      detail: !!document.querySelector('.fs-detailview'),
      errs: window.__errs || [] })"""))
    assert state["ach"] and not state["detail"], (
        f"closing the menu did not leave the achievements screen on stage: {state}")
    before = _ach_focus_index(browser)
    _arrow(browser)
    assert _ach_focus_index(browser) != before, (
        "the arrows are dead after a game page + a menu — couch is restoring a "
        "screen that is not on stage (the same class as the phantom-mode bug)")
    assert state["errs"] == [], state["errs"]

    # --- and the second door in: X from inside a game's achievement list.
    browser.eval("document.querySelector('#fs-ach-wall .fs-card').click()")
    time.sleep(2.0)
    assert browser.eval("!!document.querySelector('.fs-achgame')")
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent("
                 "new KeyboardEvent('keydown', {key: 'x', bubbles: true}))")
    time.sleep(1.6)
    assert browser.eval("!!document.querySelector('.fs-detailview')"), \
        "X inside a game's achievement list did not open its page"
    _arrow(browser, "Escape")          # B out of the page, back to the wall
    browser.eval("document.querySelector('#fs-menu').click()")
    time.sleep(0.6)
    _arrow(browser, "Escape")
    before = _ach_focus_index(browser)
    _arrow(browser)
    assert _ach_focus_index(browser) != before, (
        "the arrows are dead after a page opened from a game's achievement "
        "list — `achGame` outlived the screen it describes")


def test_couch_achievements_wall_keeps_its_focus_lift_once_it_scrolls(
        browser, app_url):
    """A reserve that only covers the RESTING top row is not a reserve.

    The achievements wall got `.fs-ach-wall` `padding-top: var(--fs-card-lift)`, which pays
    for the card that is focused when the screen opens. But the pad scrolls this
    wall with `scrollIntoView({block: 'nearest'})`, and moving focus UP parks the
    card flush against the scroller's top edge — where the reserve is behind you
    and only `scroll-padding-top` can help. `.fs-wall` has had it from the start;
    `.fs-ach-scroll` never did.

    Measured on a real library at 1920×1080 before the fix: **21.6px**
    of a focused card clipped, on every upward move, at every scroll position —
    the whole of `scale(1.09) translateY(-4.36px)`. On a TV that is the focus
    ring itself cut flat.
    """
    browser.resize(1280, 620)          # short enough that the wall must scroll
    try:
        browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
        _settle_couch(browser)
        _open_menu_item(browser, "Achievements")
        for _ in range(20):
            if browser.eval("!!document.querySelector('#fs-ach-wall .fs-card')"):
                break
            time.sleep(0.5)
        probe = r"""JSON.stringify((() => {
          const sc = document.querySelector('.fs-ach-scroll');
          const f = document.querySelector('#fs-ach-wall .fs-card.focus');
          if (!sc || !f) return {missing: true};
          const s = sc.getBoundingClientRect(), r = f.getBoundingClientRect();
          return {scrollTop: Math.round(sc.scrollTop),
                  scrollable: sc.scrollHeight > sc.clientHeight + 4,
                  clippedTop: Math.round(Math.max(0, s.top - r.top) * 10) / 10,
                  clippedBottom: Math.round(Math.max(0, r.bottom - s.bottom) * 10) / 10,
                  padTop: getComputedStyle(sc).scrollPaddingTop};
        })())"""
        assert json.loads(browser.eval(probe))["scrollable"], (
            "the wall does not scroll in this window — the probe cannot see the "
            "defect it exists for; make the seed or the window taller")
        worst = 0.0
        for keys in (["ArrowDown"] * 4, ["ArrowUp"] * 4,
                     ["ArrowDown"] * 2, ["ArrowUp"] * 3):
            for key in keys:
                _arrow(browser, key)
                st = json.loads(browser.eval(probe))
                if st.get("missing"):
                    continue
                worst = max(worst, st["clippedTop"], st["clippedBottom"])
        assert worst == 0, (
            f"driving the pad up and down the wall clipped {worst}px off the "
            f"focused card — `.fs-ach-scroll` is not reserving the lift where "
            f"the scroll actually lands it")
    finally:
        browser.resize(1920, 1080)     # NOT clear…() — that hands back 500x450


def test_couch_store_price_is_never_the_thing_that_gets_ellipsised(
        browser, app_url):
    """C: the widest price this app can print, on a card that also carries a
    cut badge and a tier chip. Half a price is a WRONG price that looks like a
    right one — a defect fixed earlier, now on a new surface. Also: no two
    pieces of card chrome may intersect."""
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    _open_tab(browser, "Store")
    for _ in range(30):
        if browser.eval("!!document.querySelector('.fs-wl-card')"):
            break
        time.sleep(0.5)
    state = json.loads(browser.eval("""JSON.stringify((() => {
      const card = [...document.querySelectorAll('.fs-wl-card')]
        .find(c => (c.querySelector('.fs-wl-ttl')||{}).textContent
                   === 'Deep Discount Deluxe');
      if (!card) return {found: false};
      const price = card.querySelector('.fs-wl-price');
      const box = (el) => { const r = el.getBoundingClientRect();
        return {l: r.left, r: r.right, t: r.top, b: r.bottom}; };
      const chrome = [...card.querySelectorAll(
        '.fs-wl-cut, .fs-wl-flag, .fs-wl-ttl, .fs-wl-price, .fs-wl-note')];
      const hits = [];
      for (let i = 0; i < chrome.length; i++)
        for (let j = i + 1; j < chrome.length; j++) {
          const a = box(chrome[i]), b = box(chrome[j]);
          const ox = Math.min(a.r, b.r) - Math.max(a.l, b.l);
          const oy = Math.min(a.b, b.b) - Math.max(a.t, b.t);
          if (ox > 2 && oy > 2)
            hits.push(chrome[i].className + ' x ' + chrome[j].className);
        }
      return {found: true, text: price.textContent.trim(),
              cut: price.scrollWidth > price.clientWidth + 1,
              flag: (card.querySelector('.fs-wl-flag')||{}).textContent,
              hasCut: !!card.querySelector('.fs-wl-cut'), hits};
    })())"""))
    assert state["found"], "the couch Store never rendered the wishlist row"
    assert state["text"] == "−75% €123.45", state
    assert not state["cut"], (
        f"the price {state['text']!r} is being cut off on the couch store card")
    assert state["hasCut"], "the discount badge is missing from a cut price"
    assert state["hits"] == [], f"couch store card chrome overlaps: {state['hits']}"


def test_couch_opens_on_the_game_the_user_last_played(browser, app_url):
    """D: the resume ROW already exists and was approved ("Continue playing",
    first on couch Home). What was missing is LANDING on it — couch restored
    the last TAB and always reset focus to the first card of the first row.

    Default: Home, focused on the last-played game, hero marked "Resume". The
    old behaviour stays available, because a change to what the user lands on
    is the user's to choose (`couch.openOn`)."""
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    state = json.loads(browser.eval("""JSON.stringify({
      tab: (document.querySelector('#fs-tabs button.on')||{}).textContent,
      row: (document.querySelector('.fs-shelf h3')||{}).textContent,
      card: (document.querySelector('.fs-card.focus .fs-card-cap span')||{}).textContent,
      resume: (document.querySelector('.fs-hero-resume')||{}).textContent || '' })"""))
    assert state["tab"] == "Home", state
    assert state["row"] == "Continue playing", (
        "the resume row is 'Continue playing' and it must stay the first row "
        f"of couch Home — a second one would be the same idea twice: {state}")
    assert state["card"] == "Alpha Quest", (
        f"couch did not open on the game last played: {state}")
    assert "Resume" in state["resume"], (
        f"the hero does not say it is a resume: {state}")

    # The assertions above cannot fail on their own: "Continue playing" is
    # ordered by last-played, so its first card IS the last-played game, and the
    # default focus is row 0 / col 0 anyway. Delete the whole resume feature and
    # they still pass. THIS is the discriminating case — the last tab was the
    # Library, so landing on Home + Alpha Quest can only be the resume target
    # doing it.
    # `openOn` is a SETTING now, not a localStorage key (it moved so it would
    # be in the backup — see tests/test_couch_prefs_js.py). `lastTab` stays
    # local on purpose: it is where you were, not something you chose.
    _set_couch_pref(browser, "openOn", "resume")
    browser.eval("localStorage.setItem('couch.lastTab', 'library')")
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    landed = json.loads(browser.eval("""JSON.stringify({
      tab: (document.querySelector('#fs-tabs button.on')||{}).textContent,
      home: !!document.querySelector('.fs-home'),
      card: (document.querySelector('.fs-card.focus .fs-card-cap span')||{}).textContent,
      resume: (document.querySelector('.fs-hero-resume')||{}).textContent || '' })"""))
    assert landed["home"] and landed["tab"] == "Home", (
        f"couch reopened the tab it was left on instead of the game last "
        f"played — `couch.openOn='resume'` did nothing: {landed}")
    assert landed["card"] == "Alpha Quest", landed
    assert "Resume" in landed["resume"], landed

    # ...and the old behaviour is still one setting away.
    _set_couch_pref(browser, "openOn", "lasttab")
    browser.eval("localStorage.setItem('couch.lastTab', 'library')")
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    assert browser.eval("!!document.querySelector('.fs-wallview')"), (
        "display.couch.openOn='lasttab' must restore the console-style "
        "behaviour of reopening the tab you left")
    _set_couch_pref(browser, "openOn", "resume")      # back to the default
    browser.eval("localStorage.removeItem('couch.lastTab')")


# --------------------------------------------------------------------------
# The STAGE STACK (2026-08-18). Couch used to answer "what is on the stage?"
# and "what does B go back to?" with six booleans that every screen had to keep
# in agreement by hand. These four walk the answers the structure gives instead.
# Each first FAILED against the pre-stack fullscreen.js — the failures are named
# in each docstring, and each one was measured, not guessed.
# --------------------------------------------------------------------------

# What is PAINTED, in the order the layers actually stack. Never the `hidden`
# attribute, and never a flag: a screen that "exists" proves nothing.
SCREEN = """(() => {
  const painted = (sel) => {
    const el = document.querySelector(sel);
    if (!el) return false;
    const s = getComputedStyle(el), r = el.getBoundingClientRect();
    return s.display !== 'none' && s.visibility !== 'hidden'
           && r.width > 40 && r.height > 20;
  };
  if (painted('#fs-exit-confirm')) return 'exit';
  if (painted('#fs-list')) return 'menu';
  if (painted('#fs-overlay')) return 'overlay';
  const c = (document.querySelector('#fs-stage') || {className: ''}).className;
  const sub = document.querySelector('.fs-subwall-title') ? '/sub' : '';
  for (const [cls, name] of [['fs-achgame', 'achgame'], ['fs-achview', 'ach'],
      ['fs-detailview', 'detail'], ['fs-searchview', 'search'],
      ['fs-genres', 'genres'], ['fs-storeview', 'store'],
      ['fs-wallview', 'wall'], ['fs-home', 'home']])
    if (c.split(' ').includes(cls)) return name + sub;
  return 'unknown:' + c;
})()"""


def _screen(browser):
    return browser.eval(SCREEN)


def _back(browser):
    _arrow(browser, "Escape")


def test_couch_back_pops_to_the_screen_underneath_from_every_layer(
        browser, app_url):
    """B takes down the screen on top and shows what it was covering — from
    every layer couch can stack, including the transient ones.

    The leg that could not pass before the stack: an overlay opened over
    search, then the ☰ menu over THAT. Closing the menu used to restore
    "whatever the tab shows" rather than the overlay it was actually covering,
    so the overlay stayed painted while the arrows drove the home shelves
    behind it, and the next B popped the exit prompt instead of closing it.
    Measured on 2026-08-18: menu → B left `#fs-overlay` painted with the HOME
    action bar under it, and B again gave `exit`.
    """
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)

    # --- the deepest chain couch has: tab → achievements → one game's list →
    # the ☰ menu over it. Then back out, one screen per press.
    _open_tab(browser, "Library")
    assert _screen(browser) == "wall"
    _open_menu_item(browser, "Achievements")
    for _ in range(20):
        if browser.eval("!!document.querySelector('#fs-ach-wall .fs-card')"):
            break
        time.sleep(0.5)
    assert _screen(browser) == "ach"
    browser.eval("document.querySelector('#fs-ach-wall .fs-card').click()")
    time.sleep(2.0)
    assert _screen(browser) == "achgame"
    browser.eval("document.querySelector('#fs-menu').click()")
    time.sleep(0.8)
    assert _screen(browser) == "menu"
    for expected in ("achgame", "ach", "wall", "home"):
        _back(browser)
        assert _screen(browser) == expected, (
            f"B did not land on {expected!r} — the stack and the paint disagree")

    # --- search, an overlay over it, and the ☰ menu over THAT.
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    browser.eval("document.querySelector('#fs-search').click()")
    time.sleep(0.6)
    assert _screen(browser) == "search"
    browser.eval("[...document.querySelectorAll('.fs-key')]"
                 ".find((b) => b.textContent.trim() === 'a').click()")
    time.sleep(0.6)
    assert browser.eval(
        "!!document.querySelector('#fs-search-results .fs-card')"), \
        "typing 'a' matched nothing — the seed cannot exercise this path"
    browser.eval("document.querySelector('#fs-search-results .fs-card').click()")
    time.sleep(0.8)
    assert _screen(browser) == "overlay"
    browser.eval("document.querySelector('#fs-menu').click()")
    time.sleep(0.8)
    assert _screen(browser) == "menu"
    for expected in ("overlay", "search", "home"):
        _back(browser)
        assert _screen(browser) == expected, (
            f"B did not land on {expected!r} — closing a layer must restore "
            "exactly what it covered, not what the active tab happens to show")

    # --- a "Show all" sub-wall, and the genre grid, both over Home.
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    opened = browser.eval(
        "(() => { const c = [...document.querySelectorAll('.fs-showall')].pop();"
        " if (!c) return false; c.click(); return true; })()")
    assert opened, "no shelf overflowed into a 'Show all' card — seed too thin"
    time.sleep(1.0)
    assert _screen(browser) == "wall/sub"
    _arrow(browser, "Enter")                    # a game's overlay over the sub-wall
    assert _screen(browser) == "overlay"
    for expected in ("wall/sub", "home"):
        _back(browser)
        assert _screen(browser) == expected, (
            f"B did not land on {expected!r} out of a sub-wall")
    _open_menu_item(browser, "Browse all genres…")
    assert _screen(browser) == "genres"
    _back(browser)
    assert _screen(browser) == "home"


def test_couch_a_screen_that_replaces_the_stage_takes_the_layers_down(
        browser, app_url):
    """An overlay, the ☰ menu and the lightbox paint ABOVE the stage. A screen
    that replaces the stage has to dismiss them, or it renders underneath one.

    Three call sites used to do this by hand and each forgot a different one.
    Measured before the stack, both at 1920×1080:
      * overlay open → ☰ → Achievements: the achievements wall rendered with
        `#fs-overlay` still painted full-screen on top of it,
      * ☰ open → click a tab: the new tab rendered with `#fs-list` still
        painted, and the arrows drove the wall behind the menu.
    """
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)

    _arrow(browser, "Enter")                    # a game's overlay over Home
    assert _screen(browser) == "overlay"
    _open_menu_item(browser, "Achievements")
    assert _screen(browser) == "ach", (
        "the achievements screen was rendered underneath the overlay that was "
        "open when the menu called it")
    _back(browser)
    assert _screen(browser) == "home"

    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    _arrow(browser, "Enter")
    _open_menu_item(browser, "Browse all genres…")
    assert _screen(browser) == "genres", (
        "the genre grid was rendered underneath a still-open overlay")

    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    browser.eval("document.querySelector('#fs-menu').click()")
    time.sleep(0.8)
    assert _screen(browser) == "menu"
    _open_tab(browser, "Library")
    assert _screen(browser) == "wall", (
        "a tab press left the ☰ menu painted over the tab it opened")


def test_couch_a_repaint_never_swaps_the_screen_you_are_standing_on(
        browser, app_url):
    """The ☰ toggles re-render the browse view under the menu. That repaint has
    to be of the screen that is ON THE STAGE, not of whatever the active tab
    would show — otherwise the menu closes onto a screen nobody asked for while
    the action bar still describes the one that was replaced.

    Measured before the stack: from the achievements wall, ☰ → "Hide
    keyboard-only games" replaced `.fs-achview` with `.fs-home` while the bar
    still read "A See the list"; from a game page it replaced `.fs-detailview`
    with the wall while the bar still read "A Select · Navigate".
    """
    for opened_with, expect in (("ach", "ach"), ("detail", "detail")):
        browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
        _settle_couch(browser)
        _open_tab(browser, "Library")
        if opened_with == "ach":
            _open_menu_item(browser, "Achievements")
            for _ in range(20):
                if browser.eval(
                        "!!document.querySelector('#fs-ach-wall .fs-card')"):
                    break
                time.sleep(0.5)
        else:
            browser.eval("document.querySelector('.fs2').focus()")
            browser.eval("document.querySelector('.fs2').dispatchEvent("
                         "new KeyboardEvent('keydown', {key: 'x', bubbles: true}))")
            time.sleep(1.6)
        assert _screen(browser) == expect
        # Toggled twice: it asserts the repaint both ways AND hands the shared
        # `couch.hideNoController` key back the way it was found, so the next
        # test does not open couch on a library filtered down to nothing.
        for _ in range(2):
            _open_menu_item(browser, "Hide keyboard-only games", exact=False)
            assert _screen(browser) == "menu"
            _back(browser)
            assert _screen(browser) == expect, (
                f"toggling a ☰ setting from {expect!r} left a different screen "
                "on the stage — the repaint asked the tab, not the stack")
    browser.eval("localStorage.removeItem('couch.hideNoController')")


def test_couch_the_exit_prompt_owns_the_input_while_it_is_up(browser, app_url):
    """While "Exit couch mode?" is on screen, A and B answer IT. Nothing else
    may act on the shelves behind it.

    The gamepad poll has always gated movement (`if (exitConfirm) … return`);
    the keyboard never did. Measured before the stack: with the prompt up,
    Right then Down walked the home focus from "Alpha Quest" to "Tau Tide" to
    "Phi Flux" behind it — the pad and the keyboard disagreeing about which
    screen was live, which is the whole class of bug this stack removes.
    """
    browser.goto(f"{app_url}/?t={time.time()}#/fullscreen")
    _settle_couch(browser)
    # WHERE the focus is, not which game it is on: couch Home's first row is
    # "Continue playing" and this seed has one game in it, so the title alone
    # reads the same on the row below and the probe could not fail.
    spot = """(() => {
      const all = [...document.querySelectorAll('#fs-shelves .fs-card')];
      const i = all.findIndex((c) => c.classList.contains('focus'));
      return i + ':' + (i < 0 ? '-' : all[i].closest('.fs-row').dataset.row);
    })()"""
    before = browser.eval(spot)
    assert not before.startswith("-1"), "no focused couch card to start from"
    _back(browser)                              # B on Home → the exit prompt
    assert _screen(browser) == "exit"
    _arrow(browser, "ArrowDown")
    _arrow(browser, "ArrowDown")
    assert browser.eval(spot) == before, (
        f"the arrows moved the shelf focus ({before} -> "
        f"{browser.eval(spot)}) behind the exit prompt")
    assert _screen(browser) == "exit", "an arrow dismissed the exit prompt"
    _back(browser)                              # B again cancels it
    assert _screen(browser) == "home"
    _arrow(browser, "ArrowDown")
    assert browser.eval(spot) != before, (
        "the arrows are dead after cancelling the exit prompt")


def test_couch_teardown_runs_on_plain_hash_leave(browser, app_url):
    """Leaving couch by ANY hash change (mouse back button, a toast click)
    must clear the couch intervals — not only the Exit button path."""
    browser.goto(f"{app_url}/#/settings")
    time.sleep(1.0)
    browser.eval(
        "window.__ints = [];"
        "window.__si = window.setInterval;"
        "window.setInterval = (f, t) => { const id = window.__si(f, t);"
        " window.__ints.push(id); return id; };"
        "window.__ci = window.clearInterval;"
        "window.clearInterval = (id) => { window.__ints ="
        " window.__ints.filter((x) => x !== id); return window.__ci(id); };")
    browser.eval("location.hash = '#/fullscreen'")
    _settle_couch(browser)
    leaked_in_couch = browser.eval("window.__ints.length")
    assert leaked_in_couch > 0, "couch started no intervals — probe is broken"
    browser.eval("location.hash = '#/settings'")
    time.sleep(1.0)
    leaked = browser.eval("window.__ints.length")
    assert leaked == 0, (
        f"{leaked} couch interval(s) kept running after a plain hash-change "
        "away from couch mode (clock/battery/attract leak)")


def test_the_clock_stays_visible_under_every_full_bleed_layer(browser, app_url):
    """Couch mode always shows the time.

    It didn't. The clock sat inside `.fs-nav` (z-index 6), and EVERY full-bleed
    layer in couch is appended to `.fs2` above it — the detail overlay (10),
    the ☰ list (20), the screenshot lightbox (30) and the attract screensaver
    (60). So the one screen you leave running on a TV hid the time the moment
    you opened anything. It is now a sibling of the header on its own layer.

    Paint order is the assertion, and `elementFromPoint` is the only honest way
    to ask it — a bounding box would have looked perfect the whole time the bug
    existed. The clock is `pointer-events: none` so it never eats a press, and
    that makes the hit test report what is UNDERNEATH; pointer-events does not
    affect painting, so the probe flips it for the measurement only.
    """
    import json
    browser.goto(f"{app_url}/#/fullscreen")
    _settle_couch(browser)
    state = json.loads(browser.eval(r"""JSON.stringify((() => {
      const c = document.getElementById('fs-clock');
      if (!c) return {missing: true};
      const layers = ['.fs-overlay', '.fs-list-ov', '.fs-shotbox', '.fs-attract'];
      // stack a stand-in for each real layer, exactly where the real ones go
      const made = layers.map((sel) => {
        const d = document.createElement('div');
        d.className = sel.slice(1);
        document.querySelector('.fs2').appendChild(d);
        return d;
      });
      const pe = c.style.pointerEvents; c.style.pointerEvents = 'auto';
      const r = c.getBoundingClientRect();
      const hit = document.elementFromPoint(
        Math.round(r.left + r.width / 2), Math.round(r.top + r.height / 2));
      c.style.pointerEvents = pe;
      const covered = !(hit === c || c.contains(hit));
      const by = covered && hit ? (hit.id || hit.className) : null;
      made.forEach((d) => d.remove());
      return {covered, by, z: +getComputedStyle(c).zIndex,
              inNav: !!c.closest('.fs-nav')};
    })())"""))
    assert not state.get("missing"), "no #fs-clock in couch mode"
    assert not state["inNav"], (
        "the clock is back inside .fs-nav, which every full-bleed layer covers")
    assert not state["covered"], (
        f"a full-bleed couch layer paints over the clock ({state['by']})")


def test_the_clock_sits_on_the_headers_own_line(browser, app_url):
    """Reported 2026-09-08: "Time looks extremely Offset and just 'put in'".

    That was a real defect read off the screen. Measured at 1920x1080 before
    the fix: the brand, the active tab, the last nav button and the nav row
    itself ALL centre on y=35, and the clock alone centred on y=28 — the one
    element in the header that was not on the header's line. It also sat at
    weight 400 in pure white beside neighbours at 600-800 in #e7e9f0.

    The clock is deliberately NOT a flex child of `.fs-nav` (the test above
    says why), so nothing puts it on that line for it — which is exactly why
    this has to be measured rather than assumed. Centres, not top edges: the
    boxes are different heights on purpose.
    """
    import json
    browser.resize(1920, 1080)
    browser.goto(f"{app_url}/#/fullscreen")
    _settle_couch(browser)
    m = json.loads(browser.eval(r"""JSON.stringify((() => {
      const mid = (el) => { if (!el) return null;
        const r = el.getBoundingClientRect(); return Math.round(r.y + r.height / 2); };
      const btns = [...document.querySelectorAll('.fs-navbtn')];
      const clock = document.getElementById('fs-clock');
      const cs = clock ? getComputedStyle(clock) : null;
      return {clock: mid(clock),
              brand: mid(document.querySelector('.fs-brand')),
              lastBtn: mid(btns[btns.length - 1]),
              weight: cs && cs.fontWeight,
              btnWeight: btns.length
                ? getComputedStyle(btns[btns.length - 1]).fontWeight : null};
    })())"""))
    assert m["clock"] is not None, "no clock in couch mode"
    for name in ("brand", "lastBtn"):
        assert m[name] is not None, f"couch header has no {name} to line up with"
        assert abs(m["clock"] - m[name]) <= 2, (
            f"the couch clock centres on y={m['clock']} while the header's "
            f"{name} centres on y={m[name]} — it is floating off the row it "
            "belongs to, which is what was seen as 'offset and just put in'")


def test_the_clock_goes_for_a_trailer_the_user_is_WATCHING_and_stays_for_wallpaper(
        browser, app_url):
    """The request: "maybe during Trailers Playing you could hide it? I mean in
    Places where you dont want it."

    The qualifier is the test. Couch mounts a trailer in three places and only
    ONE of them is a trailer being watched: `.fs-overlay`'s fills the stage at
    full opacity with nothing else on it, while Home's hero and the detail
    page's run at `opacity: .6` as wallpaper behind a logo and a block of
    facts. Hiding the clock for those would take it off screen nearly always
    and quietly break the rule that couch mode always shows the time — so
    a rule that just matched `.fs-trailer.on` would satisfy the request and
    break the feature. Both halves are asserted here for that reason.

    Also asserted: a CLOSED overlay that still holds its iframe must not keep
    the clock hidden. `:has()` matches structure, not paint, so the
    `:not([hidden])` in that selector is load-bearing and would otherwise be
    the kind of thing a later tidy-up deletes.
    """
    import json
    browser.goto(f"{app_url}/#/fullscreen")
    _settle_couch(browser)
    # Home's ambient hero trailer, planted the way the overlay's is below.
    # It used to be the seed's fake YouTube id, revealed on a timer; trailer.js
    # now reveals a player only once it is really PLAYING (YouTube's "not a
    # bot" wall, 2026-11-30), and a fake id never plays — so the test brings
    # its own playing trailer, in the hero box the app mounts it in.
    browser.eval("""(() => { const hero = document.getElementById('fs-hero');
      if (hero && !hero.querySelector('.fs-trailer.on')) {
        const v = document.createElement('video');
        v.className = 'fs-trailer on';
        hero.insertBefore(v, hero.querySelector('.fs-hero-scrim')); } })()""")
    time.sleep(0.9)
    # the stringify goes INSIDE the async function: wrapped around the call it
    # serialises the Promise and hands back "{}"
    m = json.loads(browser.eval(r"""(async () => {
      const op = () => +getComputedStyle(document.getElementById('fs-clock')).opacity;
      const wait = (ms) => new Promise((r) => setTimeout(r, ms));
      const out = {ambient: null, watching: null, afterClose: null, hiddenOv: null,
                   sawAmbientTrailer: !!document.querySelector('.fs-trailer.on')};
      out.ambient = op();
      // the full-screen one, in the container the app puts it in
      let ov = document.querySelector('#fs-overlay');
      if (!ov) { ov = document.createElement('div'); ov.id = 'fs-overlay';
                 ov.className = 'fs-overlay';
                 document.querySelector('.fs2').appendChild(ov); }
      ov.hidden = false;
      const f = document.createElement('iframe');
      f.className = 'fs-trailer on'; ov.appendChild(f);
      await wait(700); out.watching = op();
      // closed the way closeOverlay() closes it
      ov.hidden = true; ov.querySelector('.fs-trailer').remove();
      await wait(700); out.afterClose = op();
      // a closed overlay that still holds an iframe
      const f2 = document.createElement('iframe');
      f2.className = 'fs-trailer on'; ov.appendChild(f2); ov.hidden = true;
      await wait(700); out.hiddenOv = op();
      f2.remove();
      return JSON.stringify(out);
    })()""", await_promise=True))
    assert m["sawAmbientTrailer"], (
        "Home's ambient hero trailer never mounted, so 'the clock stays for "
        "wallpaper' would pass for the wrong reason")
    assert m["ambient"] > 0.9, (
        f"the clock faded out for Home's ambient hero trailer (opacity "
        f"{m['ambient']}). That is wallpaper behind the logo, not a trailer "
        "being watched — hiding it there means the time is almost never on "
        "screen, which is the opposite of the always-on clock.")
    assert m["watching"] < 0.1, (
        f"the clock stayed up over a full-screen overlay trailer (opacity "
        f"{m['watching']})")
    assert m["afterClose"] > 0.9, (
        f"the clock never came back after the trailer closed ({m['afterClose']})")
    assert m["hiddenOv"] > 0.9, (
        f"a HIDDEN overlay still holding an iframe kept the clock away "
        f"({m['hiddenOv']}) — the :not([hidden]) in that selector is doing "
        "real work; :has() matches structure, not paint")


def test_couch_card_size_is_a_setting_and_moves_every_card_and_track(
        browser, app_url):
    """idea-couch-card-size — approved as "Yes make it a Setting in the Menu".

    Three things have to move together or the wall breaks: the card's own box,
    the wide feature card, and the WALL'S GRID. A setting that resized the
    cards but left `grid-template-columns` at a hardcoded 256px would overlap
    or strand every row, and the tracks must stay explicit pixel lengths
    either way — so the computed track is read back, not
    just the card.
    """
    import json
    browser.resize(1920, 1080)
    seen = {}
    for stop in ("s", "l", "m"):          # end on the default, for later tests
        _set_couch_pref(browser, "cardSize", stop)
        # A REAL page load, and the cache-buster goes before the '#': couch
        # prefs are read once into a synchronous cache at boot, so navigating
        # by hash alone would keep measuring the size the page started with.
        browser.goto(f"{app_url}/?t={time.time():.6f}#/fullscreen")
        _settle_couch(browser)
        _open_tab(browser, "Library")
        seen[stop] = json.loads(browser.eval(r"""JSON.stringify((() => {
          const card = document.querySelector('.fs-card');
          const wall = document.querySelector('#fs-wall');
          const cs = wall && getComputedStyle(wall);
          const cc = card && getComputedStyle(card);
          return {w: cc && cc.width, h: cc && cc.height,
                  track: cs && cs.gridTemplateColumns.split(' ')[0],
                  row: cs && cs.gridAutoRows};
        })())"""))
    assert seen["s"]["w"] and seen["l"]["w"], f"no couch cards rendered: {seen}"
    assert seen["s"]["w"] != seen["m"]["w"] != seen["l"]["w"], (
        f"the card-size setting did not change the card: {seen}")
    for stop in ("s", "m", "l"):
        track, row = seen[stop]["track"], seen[stop]["row"]
        assert track.endswith("px") and row.endswith("px"), (
            f"the couch wall's track/row must resolve to pixels at every card "
            f"size — {stop} gave {track!r}/{row!r}")
        assert track == seen[stop]["w"], (
            f"at size {stop} the wall's column is {track} while a card is "
            f"{seen[stop]['w']} — the grid and the cards disagree")


# --------------------------------------------------------------------------
# Couch keeps its own look (idea-couch-own-look, display.couch.look).

def test_couch_wears_its_own_look_and_gives_the_desktop_its_own_back(
        browser, app_url):
    """The TV can stay black while the desktop is Daylight — and the desktop
    must not still be wearing the TV's theme after you leave.

    Both halves matter and only one of them is obvious: applying a theme on
    entry is a one-liner, and forgetting to put it back leaves the whole
    desktop repainted for the rest of the session by a setting whose entire
    promise was that the two screens are separate.
    """
    browser.goto(f"{app_url}/?t={time.time():.6f}#/settings")
    time.sleep(1.0)
    _set_couch_pref(browser, "look", "daylight")     # the light theme
    # reload: couch-prefs.js loads once at boot and is read synchronously
    # after that (a 60fps gamepad poll cannot await a fetch)
    browser.goto(f"{app_url}/?t={time.time():.6f}#/settings")
    time.sleep(1.2)
    desktop = browser.eval(
        "document.documentElement.getAttribute('data-theme')")
    assert desktop == "midnight", (
        f"the desktop should still be on its own theme, got {desktop!r}")

    browser.eval("location.hash = '#/fullscreen'")
    _settle_couch(browser)
    assert browser.eval(
        "document.documentElement.getAttribute('data-theme')") == "light", (
        "display.couch.look = 'daylight' did not repaint couch mode")

    browser.eval("location.hash = '#/settings'")
    time.sleep(1.2)
    back = browser.eval("document.documentElement.getAttribute('data-theme')")
    assert back == "midnight", (
        f"leaving couch left the desktop wearing the TV's theme ({back!r})")

    _set_couch_pref(browser, "look", "")             # back to the default


# --------------------------------------------------------------------------
# Every case below first
# FAILED against the pre-fix couch: fullscreen.js, fs-input.js and couch.css
# copied back from the last release, run, and copied out again.
# What each one saw before the fix is in its docstring.
# --------------------------------------------------------------------------

# Wraps `fetch` IN the page (after load — a navigation drops it): records every
# write with its body, refuses or delays what a test names, and never lets a
# launch reach the server, so no case can start a real game.
_FETCH_WRAP = r"""(() => {
  if (window.__realFetch) return true;
  window.__realFetch = window.fetch.bind(window);
  window.__writes = []; window.__fail = []; window.__delay = [];
  window.fetch = (url, opts = {}) => {
    const u = String(url && url.url || url), m = (opts.method || 'GET').toUpperCase();
    const line = m + ' ' + u;
    if (m !== 'GET') window.__writes.push(line + ' ' + (opts.body || ''));
    for (const re of window.__fail) if (new RegExp(re).test(line))
      return Promise.resolve(new Response(JSON.stringify({error: 'TEST: refused'}),
        {status: 500, headers: {'Content-Type': 'application/json'}}));
    for (const [re, ms] of window.__delay) if (new RegExp(re).test(line))
      return new Promise((r) => setTimeout(r, ms)).then(() => window.__realFetch(url, opts));
    if (m === 'POST' && /\/launch(\?|$)/.test(u))
      return Promise.resolve(new Response('{"ok":true}',
        {status: 200, headers: {'Content-Type': 'application/json'}}));
    return window.__realFetch(url, opts);
  };
  return true;
})()"""


def _open_couch(browser, app_url):
    browser.goto(f"{app_url}/?t={time.time():.6f}#/fullscreen")
    state = _settle_couch(browser)
    assert state["ok"], f"couch never painted: {state}"
    browser.eval(_FETCH_WRAP)


def _key(browser, key, wait=0.5):
    """A keydown on the couch root — the keyboard twin of every pad button."""
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent(new KeyboardEvent("
                 "'keydown', {key: %s, bubbles: true, cancelable: true}))" % json.dumps(key))
    time.sleep(wait)


def _writes(browser):
    return json.loads(browser.eval("JSON.stringify(window.__writes || [])"))


def _favourite_writes(browser):
    return [w for w in _writes(browser) if w.startswith("PATCH") and "favorite" in w]


def _hero_title(browser):
    return browser.eval(
        "(document.querySelector('#fs-hero-body') || {innerText: ''}).innerText"
        ".replace(/\\s+/g, ' ').trim()")


def test_a_menu_toggle_repaints_the_screen_under_it_with_its_own_game(browser, app_url):
    """☰ → "Hide keyboard-only games" re-renders the stage UNDER the
    menu, and that repaint asked the top of the stack — the menu — which game
    was focused. It got nothing: Home's hero read "No games yet.", the
    backdrop went black, and B closed the menu onto that.

    Before the fix: 'No games yet.' with the menu open AND after B."""
    _open_couch(browser, app_url)
    before = _hero_title(browser)
    assert "Alpha Quest" in before, f"couch did not open on its resume game: {before!r}"
    for _ in range(2):                  # twice, which also hands the pref back
        _open_menu_item(browser, "Hide keyboard-only games", exact=False)
        assert _screen(browser) == "menu"
        under = _hero_title(browser)
        assert "No games yet" not in under and "Alpha Quest" in under, (
            f"the hero repainted under the menu as {under!r}")
        _back(browser)
        assert _screen(browser) == "home"
        assert "Alpha Quest" in _hero_title(browser), (
            f"B closed the menu onto a blank hero: {_hero_title(browser)!r}")


def _prompts(browser):
    """How many exit prompts are PAINTED, and whether they all live in couch."""
    return json.loads(browser.eval("""JSON.stringify((() => {
      const all = [...document.querySelectorAll('#fs-exit-confirm')];
      const painted = all.filter((e) => getComputedStyle(e).display !== 'none'
        && e.getBoundingClientRect().width > 40);
      return {dom: all.length, painted: painted.length,
              inCouch: all.every((e) => !!e.closest('.fs2'))};
    })())"""))


def test_the_exit_prompt_is_a_layer_and_goes_with_the_screen_it_was_on(browser, app_url):
    """"Exit couch mode?" was a <body> child that only its own two
    buttons removed. A tab press reset the stack under it and left it painted
    — then A opened a game behind a live exit prompt — and Esc → Home → Esc
    made a SECOND one with the same id, of which Cancel removed only the first.

    Before the fix: keyboard Tab switched to Library with the prompt still
    painted over it, and the count reached two."""
    _open_couch(browser, app_url)
    _back(browser)
    assert _screen(browser) == "exit"
    _key(browser, "Tab", 0.8)                    # gated: the prompt owns the input
    assert _screen(browser) == "exit", "Tab took the stage out from under the prompt"
    assert browser.eval("(document.querySelector('#fs-tabs button.on')||{}).textContent") \
        == "Home", "Tab switched tabs while the exit prompt was up"
    p = _prompts(browser)
    assert p == {"dom": 1, "painted": 1, "inCouch": True}, (
        f"the exit prompt must be ONE layer inside couch mode: {p}")
    _open_tab(browser, "Library")               # a mouse click CAN reach a tab
    assert _prompts(browser)["dom"] == 0, (
        "a tab click replaced the stage and left the exit prompt behind")
    assert _screen(browser) == "wall"
    _key(browser, "Enter", 1.0)
    assert _screen(browser) == "overlay", "A on the wall did not open the game"
    _back(browser)                               # overlay → wall
    _back(browser)                               # wall → Home
    _back(browser)                               # Home → the prompt, ONE of it
    assert _screen(browser) == "exit"
    assert _prompts(browser) == {"dom": 1, "painted": 1, "inCouch": True}
    _back(browser)
    assert _screen(browser) == "home"
    assert _prompts(browser)["dom"] == 0


def _wall_focus(browser):
    return browser.eval("[...document.querySelectorAll('#fs-wall .fs-card')]"
                        ".findIndex((c) => c.classList.contains('focus'))")


def _search_key(browser, label):
    ok = browser.eval("(() => { const b = [...document.querySelectorAll('.fs-key')]"
                      ".find((k) => k.textContent.trim() === %s); if (!b) return false;"
                      " b.click(); return true; })()" % json.dumps(label))
    assert ok, f"the on-screen keyboard has no {label!r} key"
    time.sleep(0.4)


def test_search_comes_back_to_the_tab_and_the_card_it_was_opened_from(browser, app_url):
    """From the Library wall: Y, type, Done — a "Search: a"
    wall — and B must land on the LIBRARY with its focus where it was. The
    Done wall was a bare `{kind: "wall"}`, which looks like a tab's own wall,
    so B "went Home" and its title never painted. The other door — open a
    result, B, B — used to come back with the wall's focus moved to the
    result's index, because opening a result primed the wall with the results.

    Before the fix: B from the Done wall landed on Home; the second leg came
    back on card 1 instead of 2."""
    _open_couch(browser, app_url)
    _open_tab(browser, "Library")
    _key(browser, "ArrowRight", 0.4)
    _key(browser, "ArrowRight", 0.6)
    assert _wall_focus(browser) == 2
    _key(browser, "y", 0.8)
    assert _screen(browser) == "search"
    _search_key(browser, "a")
    _search_key(browser, "Done")
    assert _screen(browser) == "wall/sub", f"Done opened {_screen(browser)!r}"
    assert browser.eval("document.querySelector('.fs-subwall-title').textContent") \
        == "Search: a"
    _back(browser)
    assert _screen(browser) == "wall", f"B from the search wall went to {_screen(browser)!r}"
    assert browser.eval("(document.querySelector('#fs-tabs button.on')||{}).textContent") \
        == "Library"
    assert _wall_focus(browser) == 2, "the Library wall lost its focus to the search"

    _key(browser, "y", 0.8)                     # the query is still "a"
    _key(browser, "ArrowUp", 0.5)               # keyboard's top row → the results
    _key(browser, "ArrowRight", 0.5)
    _key(browser, "Enter", 1.0)
    assert _screen(browser) == "overlay"
    _back(browser)
    assert _screen(browser) == "search"
    _back(browser)
    assert _screen(browser) == "wall"
    assert _wall_focus(browser) == 2, (
        "opening a search result moved the wall's focus to the result's index")


def _row_of(browser, label):
    rows = browser.eval("[...document.querySelectorAll('#fs-shelves .fs-shelf h3')]"
                        ".map((h) => h.textContent.trim())")
    assert label in rows, f"couch Home has no {label!r} row: {rows}"
    return rows.index(label)


def _go_to_row(browser, label):
    want = _row_of(browser, label)
    now = int(browser.eval("+document.querySelector('#fs-shelves .fs-card.focus')"
                           ".closest('.fs-row').dataset.row"))
    for _ in range(abs(want - now)):
        _key(browser, "ArrowDown" if want > now else "ArrowUp", 0.3)
    time.sleep(0.4)


def _actbar(browser):
    return browser.eval("document.querySelector('#fs-actbar').innerText.replace(/\\s+/g, ' ')")


def test_lt_and_x_only_ever_act_on_a_game(browser, app_url):
    """A "Show all" card and a collection card are not
    games. On Show all, the hero's clamp (the row's last real game) leaked
    into LT and X: LT hearted the row's 12th, hidden game and X opened its
    page. On a collection, X opened a game page for the stand-in object —
    with a live Play button for id "coll". And B out of a Show-all wall threw
    Home's focus back to the first card.

    Before the fix: a favourite PATCH from the Show-all card, X → 'detail'
    from both, and the focus back on row 0 after B."""
    _open_couch(browser, app_url)
    _go_to_row(browser, "Recently added")
    for _ in range(14):
        _key(browser, "ArrowRight", 0.12)
    time.sleep(0.5)
    assert browser.eval("!!document.querySelector('#fs-shelves .fs-card.focus.fs-showall')"), \
        "the walk did not land on the row's Show all card"
    _key(browser, "f", 0.8)
    assert _favourite_writes(browser) == [], "LT on a Show all card hearted a game"
    _key(browser, "x", 1.0)
    assert _screen(browser) == "home", "X on a Show all card opened a game page"
    bar = _actbar(browser)
    assert "Details" not in bar and "Favorite" not in bar, (
        f"the hint row offers X/LT on a card where they do nothing: {bar}")
    row = browser.eval("+document.querySelector('#fs-shelves .fs-card.focus').closest('.fs-row').dataset.row")
    _key(browser, "Enter", 1.0)
    assert _screen(browser) == "wall/sub"
    _back(browser)
    assert _screen(browser) == "home"
    assert browser.eval("!!document.querySelector('#fs-shelves .fs-card.focus.fs-showall')") \
        and browser.eval("+document.querySelector('#fs-shelves .fs-card.focus')"
                         ".closest('.fs-row').dataset.row") == row, (
        "B out of the Show all wall did not come back to the card it was opened from")

    _go_to_row(browser, "Collections")
    assert browser.eval("!!document.querySelector('#fs-shelves .fs-card.focus.fs-collcard')")
    _key(browser, "x", 1.0)
    assert _screen(browser) == "home", "X on a collection card opened a game page"
    _key(browser, "f", 0.8)
    assert _favourite_writes(browser) == [], "LT on a collection card wrote a favourite"
    _key(browser, "Enter", 1.0)
    assert _screen(browser) == "wall/sub"
    assert browser.eval("document.querySelector('.fs-subwall-title').textContent") == "Quest Saga"


def test_a_real_keyboard_types_into_couch_search_and_lt_hearts_only_a_focused_result(
        browser, app_url):
    """In couch search only x, y and f did anything on a real keyboard
    — as the pad's ⌫, space and favourite — so typing "fifa" favourited a
    game twice and searched for nothing. And LT (or f) hearted `results[0]`
    while the focus was on the on-screen keyboard, a card the user was not on.

    Before the fix: typing "gate" left the query empty, and LT with the
    keyboard focused sent a favourite PATCH."""
    _open_couch(browser, app_url)
    _key(browser, "y", 0.8)
    for _ in range(4):
        _search_key(browser, "⌫")
    for ch in "gate":
        _key(browser, ch, 0.2)
    time.sleep(0.4)
    assert browser.eval("document.querySelector('.fs-search-box').innerText.trim()") \
        == "gate", "physical letters did not type into couch search"
    assert browser.eval("[...document.querySelectorAll('#fs-search-results .fs-card-cap')]"
                        ".some((c) => c.textContent.includes('Gamma Gate'))")
    _key(browser, "f", 0.5)                     # f TYPES now
    _key(browser, "Backspace", 0.5)
    assert browser.eval("document.querySelector('.fs-search-box').innerText.trim()") == "gate"
    assert _favourite_writes(browser) == [], "typing in search wrote a favourite"
    _pad_press(browser, 6)                      # LT with the KEYBOARD focused
    time.sleep(0.8)
    assert _favourite_writes(browser) == [], (
        "LT hearted a result while the focus was on the keyboard")
    for _ in range(5):                          # up off the keyboard's top row
        if browser.eval("!!document.querySelector('#fs-search-results .fs-card.focus')"):
            break
        _key(browser, "ArrowUp", 0.4)
    assert browser.eval("!!document.querySelector('#fs-search-results .fs-card.focus')"), \
        "the arrows never reached the results"
    time.sleep(0.3)                             # the focus transform's .14s
    cut = browser.eval("""(() => {
      const sc = document.querySelector('#fs-search-results');
      const f = sc.querySelector('.fs-card.focus');
      return Math.round((sc.getBoundingClientRect().top
                         - (f.getBoundingClientRect().top - 6.5)) * 10) / 10; })()""")
    assert cut <= 0, (
        f"the first row's focus ring is cut {cut}px by the results' top edge — "
        "the scroller must reserve what a focused card lifts")
    _pad_press(browser, 6)                      # now a result HAS the focus
    time.sleep(1.0)
    hearts = _favourite_writes(browser)
    assert len(hearts) == 1 and '"favorite":true' in hearts[0], hearts
    _pad_press(browser, 6)                      # and off again
    time.sleep(1.0)
    assert '"favorite":false' in _favourite_writes(browser)[-1]


_DUALSENSE = "DualSense Wireless Controller (STANDARD GAMEPAD Vendor: 054c Product: 0ce6)"


def test_a_playstation_pad_is_never_told_to_press_an_xbox_button(browser, app_url):
    """The hint row's bumpers and RT. The header's Search glyph was a
    literal "Y" that nothing re-rendered, and the hint row printed "LB·RB" and
    "RT" on every pad. Every button name couch paints now comes from glyphSet,
    and a pad-style change repaints all of them at once.

    Before the fix: #gly-y still read "Y" and the hint row "LB·RB"."""
    _open_couch(browser, app_url)
    _pad_press(browser, 13, pad_id=_DUALSENSE)   # d-pad: wakes the pad, moves once
    _pad_press(browser, 12, pad_id=_DUALSENSE)
    time.sleep(0.8)
    xbox = {"A", "B", "X", "Y", "LT", "RT", "LB·RB", "LB", "RB"}
    state = json.loads(browser.eval("""JSON.stringify({
      search: document.querySelector('#gly-y').textContent.trim(),
      glyphs: [...document.querySelectorAll('.fs2 .fs-gly, .fs2 [data-gly]')]
                .map((e) => e.textContent.trim()),
      pad: document.querySelector('.fs-padname').textContent })"""))
    assert "PlayStation" in state["pad"], state
    assert state["search"] == "△", f"the header tells a DualSense to press {state['search']!r}"
    wrong = sorted({g for g in state["glyphs"] if g in xbox})
    assert not wrong, f"a DualSense is told to press {wrong}: {state['glyphs']}"
    _back(browser)                               # the exit prompt names its buttons too
    names = browser.eval("[...document.querySelectorAll('#fs-exit-confirm kbd')]"
                         ".map((k) => k.textContent.trim())")
    assert names == ["✕", "○"], names
    _back(browser)


def test_a_screen_still_paints_when_its_data_lands_under_a_layer(browser, app_url):
    """Achievements and the Store load after they open. If the ☰ menu
    was opened before the data came back, "is my screen on top?" said no —
    the menu was — and the screen stayed on "Counting…" / "Loading the
    store…" for good, even after the menu closed.

    Before the fix: both screens still showed their loading line after B."""
    _open_couch(browser, app_url)
    browser.eval("window.__delay.push(['GET .*/api/achievements', 3000])")
    _open_menu_item(browser, "Achievements")
    browser.eval("document.querySelector('#fs-menu').click()")   # ☰ while it loads
    time.sleep(2.5)
    _back(browser)
    assert _screen(browser) == "ach"
    for _ in range(12):
        if browser.eval("!!document.querySelector('#fs-ach-wall .fs-card')"):
            break
        time.sleep(0.5)
    assert browser.eval("!!document.querySelector('#fs-ach-wall .fs-card')"), (
        "the achievements data landed under the menu and was never painted: "
        + browser.eval("(document.querySelector('.fs-achview .fs-empty')||{}).textContent"))

    _open_couch(browser, app_url)
    browser.eval("window.__delay.push(['GET .*/api/(wishlist|store)', 2500])")
    _open_tab(browser, "Store")
    browser.eval("document.querySelector('#fs-menu').click()")
    time.sleep(5.5)
    _back(browser)
    for _ in range(12):
        if browser.eval("!!document.querySelector('.fs-wl-card')"):
            break
        time.sleep(0.5)
    assert browser.eval("!!document.querySelector('.fs-wl-card')"), (
        "the store landed under the menu and stayed on: "
        + browser.eval("(document.querySelector('.fs-storeview .fs-empty')||{}).textContent"))


def test_leaving_couch_before_it_has_loaded_starts_nothing(browser, app_url):
    """Couch awaits the library and the collections before it builds
    anything. Leave during that — the mouse back button — and the rest still
    ran on a view nobody could see: the DESKTOP went to OS fullscreen and the
    clock, battery and attract intervals started for good.

    Before the fix: a POST /api/window/fullscreen {"on":true} after leaving,
    and three intervals left running."""
    browser.goto(f"{app_url}/?t={time.time():.6f}#/settings")
    time.sleep(1.2)
    browser.eval(_FETCH_WRAP)
    browser.eval("window.__delay.push(['GET .*/api/(games|collections)(\\\\?|$)', 1500])")
    browser.eval(
        "window.__ints = [];"
        "window.__si = window.setInterval;"
        "window.setInterval = (f, t) => { const id = window.__si(f, t);"
        " window.__ints.push(id); return id; };"
        "window.__ci = window.clearInterval;"
        "window.clearInterval = (id) => { window.__ints ="
        " window.__ints.filter((x) => x !== id); return window.__ci(id); };")
    base = browser.eval("window.__ints.length")
    browser.eval("location.hash = '#/fullscreen'")
    time.sleep(0.3)
    browser.eval("location.hash = '#/settings'")
    time.sleep(3.0)
    fs_on = [w for w in _writes(browser) if "/api/window/fullscreen" in w and '"on":true' in w]
    assert fs_on == [], f"couch asked for OS fullscreen after it had been left: {fs_on}"
    leaked = browser.eval("window.__ints.length") - base
    assert leaked == 0, f"{leaked} couch interval(s) started after couch had been left"
    assert not browser.eval("document.body.classList.contains('fs-active')")


def _attract_up(browser, timeout=14.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval("!!document.querySelector('.fs-attract')"):
            return True
        time.sleep(0.4)
    return False


def test_the_idle_slideshow_wakes_for_any_touch_and_stops_the_hero_trailer(browser, app_url):
    """The screensaver woke only for the buttons that DO something, so
    View, a stick click, Guide or the right stick left it running; it started
    over an overlay's (possibly unmuted) trailer whenever the ☰ menu sat on
    top; and the Home hero's looping YouTube trailer kept decoding under it.

    Before the fix: View and the right stick did not wake it, the hero's
    iframe stayed mounted under it, and it started over overlay + menu."""
    # The slideshow is made of key art, and this seed has none — so, for this
    # case only, the library reply gains a background path per game (the
    # images 404; the slides still exist). Removed again in `finally`.
    art = browser.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": r"""(() => {
      const real = window.fetch.bind(window);
      window.fetch = (url, opts) => {
        const u = String(url && url.url || url);
        if (!/\/api\/games(\?|$)/.test(u) || (opts && opts.method && opts.method !== 'GET'))
          return real(url, opts);
        return real(url, opts).then((r) => r.json()).then((gs) => new Response(
          JSON.stringify(gs.map((g) => ({...g, background_path: `backgrounds/${g.id}.png`}))),
          {status: 200, headers: {'Content-Type': 'application/json'}}));
      };
    })()"""})["result"]["identifier"]
    browser.goto(f"{app_url}/?t={time.time():.6f}#/settings")   # an origin to write from
    time.sleep(1.0)
    _set_couch_pref(browser, "attractIdleMins", 0.05)      # three seconds
    try:
        _open_couch(browser, app_url)
        time.sleep(1.6)                                    # the hero trailer mounts at 1.1s
        assert browser.eval("!!document.querySelector('.fs-hero .fs-trailer')"), (
            "the hero trailer never mounted — this case cannot see the leak")
        assert _attract_up(browser), "the slideshow never started"
        assert not browser.eval("!!document.querySelector('.fs-hero .fs-trailer')"), (
            "the hero's YouTube trailer is still decoding under the screensaver")
        _pad_press(browser, 8)                             # View: does nothing in couch
        assert not browser.eval("!!document.querySelector('.fs-attract')"), \
            "View did not wake the screensaver"
        time.sleep(1.8)
        assert browser.eval("!!document.querySelector('.fs-hero .fs-trailer')"), \
            "the hero trailer did not come back after the screensaver"
        assert _attract_up(browser)
        browser.eval("window.__pad.axes[2] = 0.9")         # the RIGHT stick
        time.sleep(0.4)
        browser.eval("window.__pad.axes[2] = 0")
        time.sleep(0.3)
        assert not browser.eval("!!document.querySelector('.fs-attract')"), \
            "the right stick did not wake the screensaver"
        _key(browser, "Enter", 0.8)                        # an overlay…
        browser.eval("document.querySelector('#fs-menu').click()")   # …and ☰ over it
        time.sleep(0.6)
        assert _screen(browser) == "menu"
        assert not _attract_up(browser, 10.0), (
            "the screensaver started over an overlay being watched")
    finally:
        browser.ws.call("Page.removeScriptToEvaluateOnNewDocument", {"identifier": art})
        _set_couch_pref(browser, "attractIdleMins", 4)


def test_picking_genres_from_more_adds_one_tab_not_one_per_pick(browser, app_url):
    """Every genre picked from More pushed a permanent tab onto the
    ring for the rest of the session. One slot now, and the next pick takes
    it. Before the fix: three picks, three more tabs."""
    _open_couch(browser, app_url)
    count = "document.querySelectorAll('#fs-tabs button[data-i]').length"
    before = browser.eval(count)
    picked = []
    for _ in range(3):
        browser.eval("document.querySelector('#fs-more').click()")
        time.sleep(0.8)
        picked.append(browser.eval("""(() => {
          const tabs = new Set([...document.querySelectorAll('#fs-tabs button[data-i]')]
            .map((b) => b.textContent.trim().toLowerCase()));
          const t = [...document.querySelectorAll('.fs-genre-tile')].find((x) =>
            !tabs.has(x.querySelector('.fs-genre-name').textContent.trim().toLowerCase()));
          if (!t) return null;
          t.click(); return t.querySelector('.fs-genre-name').textContent.trim(); })()"""))
        time.sleep(1.0)
    assert None not in picked, f"the seed ran out of overflow genres: {picked}"
    assert browser.eval(count) <= before + 1, (
        f"picking {picked} grew the tab ring from {before} to {browser.eval(count)}")
    assert browser.eval("(document.querySelector('#fs-tabs button.on')||{}).textContent") \
        == picked[-1]


def _open_library_card(browser, title):
    ok = browser.eval("(() => { const c = [...document.querySelectorAll('#fs-wall .fs-card')]"
                      ".find((x) => x.textContent.includes(%s)); if (!c) return false;"
                      " c.click(); return true; })()" % json.dumps(title))
    assert ok, f"no {title!r} on the Library wall"
    time.sleep(1.0)


def test_multiplayer_is_said_only_of_multiplayer_games(browser, app_url):
    """`multiplayer` is never empty — none/unknown are values — so the
    overlay's `g.multiplayer ? "Multiplayer"` said it of every game (dozens of
    single-player ones), and the game page's `!== "none"` still said it
    of every "unknown". Before the fix: Beta Blade ('none') and Halcyon Hold
    ('unknown') were both "Multiplayer" in the overlay."""
    for title, multiplayer in (("Beta Blade", False), ("Halcyon Hold", False),
                               ("Gamma Gate", True)):
        _open_couch(browser, app_url)
        _open_tab(browser, "Library")
        _open_library_card(browser, title)
        assert _screen(browser) == "overlay"
        ov = browser.eval("document.querySelector('.fs-ov-facts').textContent")
        _key(browser, "x", 1.2)
        assert _screen(browser) == "detail"
        dp = browser.eval("document.querySelector('.fs-dp-facts').textContent")
        for where, facts in (("overlay", ov), ("game page", dp)):
            assert ("Multiplayer" in facts) == multiplayer, (
                f"the {where} of {title} says {facts!r}")


def test_couch_scrolls_obey_the_reduce_motion_switch(browser, app_url):
    """Nine couch scrolls passed `behavior: "smooth"`, a JS option the
    stylesheet's reduced-motion rules can never reach, so they glided with
    "Reduce motion" on. Headless finishes a smooth scroll instantly, so this
    reads what the code ASKED for. Before the fix: 'smooth' with the switch on."""
    _open_couch(browser, app_url)
    browser.eval("""(() => {
      window.__scrolls = [];
      for (const fn of ['scrollTo', 'scrollBy', 'scrollIntoView']) {
        const real = Element.prototype[fn];
        Element.prototype[fn] = function (o) {
          window.__scrolls.push(o && typeof o === 'object' ? String(o.behavior) : 'auto');
          return real.apply(this, arguments);
        };
      }
      document.documentElement.setAttribute('data-reduce-motion', 'on');
    })()""")
    _key(browser, "ArrowDown", 0.4)                        # shelf + row scrolls
    _key(browser, "ArrowRight", 0.4)
    _open_tab(browser, "Library")
    _key(browser, "ArrowDown", 0.4)                        # wall scrollIntoView
    _key(browser, "x", 1.2)                                # the game page
    _key(browser, "ArrowDown", 0.4)
    _key(browser, "ArrowDown", 0.4)
    asked = json.loads(browser.eval("JSON.stringify(window.__scrolls)"))
    assert asked, "couch made no scroll calls — this case is not exercising anything"
    assert "smooth" not in asked, f"couch glided with Reduce motion on: {asked}"
    browser.eval("window.__scrolls = []; document.documentElement.setAttribute('data-reduce-motion', 'off')")
    _back(browser)
    _key(browser, "ArrowRight", 0.4)
    assert "smooth" in json.loads(browser.eval("JSON.stringify(window.__scrolls)")), (
        "with Reduce motion off couch should still glide — the switch decides, not a constant")


def test_a_couch_error_is_on_the_tv_and_leaves_the_pad_alone(browser, app_url):
    """A failed launch or save went to the desktop's appAlert:
    `.overlay` is z 150 and `.fs2` 500, so it opened UNDER couch — invisible
    on the TV, out of the pad's reach — took the keyboard focus off `.fs2`,
    and was waiting on the desktop after the user left. It is a toast now: above
    couch, no focus taken, and NOT on top of the Play button just pressed.

    Before the fix: a painted `.overlay` whose centre hit-tested to `.fs2`,
    and document.activeElement was the dialog's OK button."""
    _open_couch(browser, app_url)
    browser.eval("window.__fail.push('POST .*/launch', 'PATCH .*/api/games/')")
    _key(browser, "Enter", 1.0)                            # the resume game's overlay
    assert _screen(browser) == "overlay"
    _key(browser, "Enter", 1.5)                            # A = Play → refused
    probe = r"""JSON.stringify((() => {
      const box = (e) => e.getBoundingClientRect();
      const dialogs = [...document.querySelectorAll('.overlay')]
        .filter((o) => getComputedStyle(o).display !== 'none' && box(o).width > 0).length;
      const t = [...document.querySelectorAll('#toasts .app-toast')].pop();
      let onTop = false, onPlay = false;
      if (t) {
        const r = box(t), hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
        onTop = !!hit && t.contains(hit);
        const a = document.querySelector('.fs-ov-actions');
        if (a && getComputedStyle(a).display !== 'none') {
          const b = box(a);
          onPlay = !(r.right <= b.left || r.left >= b.right || r.bottom <= b.top || r.top >= b.bottom);
        }
      }
      return {dialogs, toast: t ? t.innerText.replace(/\s+/g, ' ') : null, onTop, onPlay,
              focusInCouch: !!(document.activeElement && document.activeElement.closest('.fs2'))};
    })())"""
    st = json.loads(browser.eval(probe))
    assert st["dialogs"] == 0, f"a desktop dialog opened under couch mode: {st}"
    assert st["toast"] and "start the game" in st["toast"], f"the failed launch said nothing: {st}"
    assert st["onTop"], f"the error is painted under something: {st}"
    assert not st["onPlay"], f"the error sits on the overlay's Play button: {st}"
    assert st["focusInCouch"], f"the error took the keyboard focus out of couch: {st}"
    _back(browser)
    assert _screen(browser) == "home", "B no longer reaches couch after an error"
    _key(browser, "f", 1.5)                                # a refused favourite
    st = json.loads(browser.eval(probe))
    assert st["dialogs"] == 0 and st["focusInCouch"], st


def test_couch_home_fits_a_1280x720_tv_at_every_card_size(browser, app_url):
    """A 1080p TV at 150% scaling is 1280×720 CSS px. There the tab
    row wrapped (the header grew 69 → 110px and the clock floated 20px above
    Search/Menu), the hero's 286px of content in a 240px box clipped its logo
    and its hint, and the focused card went under the action bar — 6, 81 and
    170px of its ring at Small, Medium and Large.

    Now: one line of tabs (the rest behind More), the clock on that line, the
    hero shrinking — and shedding lines — to the room the focused card
    leaves, and that card whole. And at 1920×1080 none of it is applied: the
    approved hero is untouched.

    Before the fix: two tab rows, and the ring under the bar at every size."""
    probe = r"""JSON.stringify((() => {
      const mid = (e) => { const r = e.getBoundingClientRect(); return r.top + r.height / 2; };
      const tabs = [...document.querySelectorAll('#fs-tabs button')]
        .filter((b) => getComputedStyle(b).display !== 'none');
      const hero = document.querySelector('#fs-hero'), body = document.querySelector('#fs-hero-body');
      const heroShown = !!hero && getComputedStyle(hero).display !== 'none';
      const f = document.querySelector('#fs-shelves .fs-card.focus');
      const bar = document.querySelector('#fs-actbar').getBoundingClientRect();
      const fr = f.getBoundingClientRect();
      const hr = heroShown ? hero.getBoundingClientRect() : null;
      const br = heroShown ? body.getBoundingClientRect() : null;
      return {
        tabLines: new Set(tabs.map((b) => Math.round(b.getBoundingClientRect().top))).size,
        clockOff: Math.abs(mid(document.getElementById('fs-clock')) - mid(document.getElementById('fs-menu'))),
        heroShown,
        bodyOut: heroShown ? Math.max(0, hr.top - br.top, br.bottom - hr.bottom) : 0,
        ringOverBar: (fr.bottom + 6.5) - bar.top,
        fitted: document.querySelector('.fs2').style.getPropertyValue('--fs-hero-h') || null,
        tier: document.querySelector('.fs2').dataset.hero || null};
    })())"""
    try:
        browser.goto(f"{app_url}/?t={time.time():.6f}#/settings")   # an origin to write from
        time.sleep(1.0)
        browser.resize(1280, 720)
        for stop in ("s", "m", "l"):
            _set_couch_pref(browser, "cardSize", stop)
            _open_couch(browser, app_url)
            # row 0 is "Continue playing", a POSTER row — the tallest card Home
            # can focus — and it is anchored exactly like any row below it
            assert browser.eval("!document.querySelector('#fs-shelves .fs-card.focus')"
                                ".closest('.fs-row').classList.contains('wide')")
            m = json.loads(browser.eval(probe))
            assert m["tabLines"] == 1, f"[{stop}] the tab row wrapped: {m}"
            assert m["clockOff"] <= 2, f"[{stop}] the clock is off the header's line: {m}"
            assert m["bodyOut"] <= 1, f"[{stop}] the hero's content is clipped by the hero: {m}"
            assert m["ringOverBar"] <= 0, (
                f"[{stop}] the focused card's ring is {m['ringOverBar']:.1f}px under the "
                f"action bar: {m}")
        browser.resize(1920, 1080)
        _set_couch_pref(browser, "cardSize", "m")
        _open_couch(browser, app_url)
        m = json.loads(browser.eval(probe))
        assert m["fitted"] is None and m["tier"] == "full", (
            f"the approved 1920×1080 hero is being resized: {m}")
        assert m["tabLines"] == 1 and m["ringOverBar"] <= 0, m
    finally:
        browser.resize(1920, 1080)
        _set_couch_pref(browser, "cardSize", "m")


def test_couch_grows_with_the_screen_and_looks_like_1080p(browser, app_url):
    """A 4K TV at 100% scaling is 3840x2160 CSS px; couch is drawn for 1080p, so
    tabs and cards came out half size (thirteen covers to a row). Now couch
    zooms by couchScale() — in ONE place, <html> — and a 4K screen lays out
    exactly like 1080p, only painted twice as big. A 4K TV at 200% (1920x1080
    CSS px, device scale 2) is untouched, and leaving couch gives the desktop
    its own size back.

    Before the fix: .fs2 was 3840 wide, a card 256 (not 512) px on screen, no
    zoom anywhere."""
    probe = r"""JSON.stringify((() => {
      const z = parseFloat(document.documentElement.style.zoom) || 1;
      const r = (e) => e.getBoundingClientRect();
      const tabs = [...document.querySelectorAll('#fs-tabs button')]
        .filter((b) => getComputedStyle(b).display !== 'none');
      const f = document.querySelector('#fs-shelves .fs-card.focus');
      const bar = r(document.querySelector('#fs-actbar'));
      const hero = document.querySelector('#fs-hero');
      return {z, layout: [document.querySelector('.fs2').offsetWidth, document.querySelector('.fs2').offsetHeight],
        cardOnScreen: Math.round(r(f).width / 1.09), tabLines: new Set(tabs.map((b) => Math.round(r(b).top))).size,
        ringOverBar: (r(f).bottom + 6.5 * z) - bar.top, tier: document.querySelector('.fs2').dataset.hero,
        heroOnScreen: Math.round(r(hero).height), sideScroll: document.documentElement.scrollWidth > innerWidth + 1,
        errs: window.__errs || []};
    })())"""
    try:
        seen = {}
        for name, (w, h, dsf) in {"1080": (1920, 1080, 1), "4k": (3840, 2160, 1),
                                   "4k@200%": (1920, 1080, 2), "1440": (2560, 1440, 1),
                                   "4k@150%": (2560, 1440, 1.5)}.items():
            browser.ws.call("Emulation.setDeviceMetricsOverride", {
                "width": w, "height": h, "deviceScaleFactor": dsf, "mobile": False})
            _open_couch(browser, app_url)
            seen[name] = m = json.loads(browser.eval(probe))
            assert m["errs"] == [] and not m["sideScroll"], f"[{name}] {m}"
            assert m["tabLines"] == 1 and m["tier"] == "full", f"[{name}] {m}"
            assert m["ringOverBar"] <= 0, f"[{name}] the focused card's ring is under the action bar: {m}"
            # a 3840x2160 screen is laid out as 1920x1080 and painted at 2x
            assert abs(m["layout"][0] * m["z"] - w) <= 1 and abs(m["layout"][1] * m["z"] - h) <= 1, f"[{name}] {m}"
        assert seen["1080"]["z"] == 1 and seen["4k@200%"]["z"] == 1, seen
        assert seen["4k"]["z"] == 2, seen["4k"]
        assert seen["1080"]["layout"] == seen["4k"]["layout"] == [1920, 1080], seen
        assert seen["4k"]["cardOnScreen"] == 2 * seen["1080"]["cardOnScreen"], seen
        assert abs(seen["4k"]["heroOnScreen"] - 2 * seen["1080"]["heroOnScreen"]) <= 4, seen
        assert 1 < seen["1440"]["z"] < 1.4, seen["1440"]
        # the decision was about 100%: a TV already scaled to 150% keeps its look
        assert seen["4k@150%"]["z"] == 1, seen["4k@150%"]
        # leaving couch hands the desktop its own size back
        browser.ws.call("Emulation.setDeviceMetricsOverride", {
            "width": 3840, "height": 2160, "deviceScaleFactor": 1, "mobile": False})
        _open_couch(browser, app_url)
        browser.eval("location.hash = '#/'")
        time.sleep(0.8)
        assert browser.eval("document.documentElement.style.zoom") == "",             "couch left the desktop zoomed"
    finally:
        browser.resize(1920, 1080)


def test_the_pad_b_that_opens_the_exit_prompt_does_not_also_close_it(browser, app_url):
    """The exit prompt is driven through the ONE shell poll. The B that
    opens it is still held on the next frames; only a release and a new press
    may cancel it — or it vanishes the frame it appears, or comes back
    on the B that cancelled it. This drives the real poll with a real pad, not
    a hand-written model that could not fail when fullscreen.js changed."""
    _open_couch(browser, app_url)
    _pad_press(browser, 13)                     # plug the pad in: d-pad down, one row
    assert _screen(browser) == "home"
    browser.eval("__pad.buttons[1] = {pressed: true, value: 1}")   # B, and HOLD it
    time.sleep(0.6)
    assert _screen(browser) == "exit", "pad B on Home did not ask to exit"
    time.sleep(0.4)
    assert _screen(browser) == "exit", "the B that opened the prompt also closed it"
    browser.eval("__pad.buttons[1] = {pressed: false, value: 0}")
    time.sleep(0.3)
    assert _screen(browser) == "exit"
    _pad_press(browser, 1)                      # a NEW press cancels…
    assert _screen(browser) == "home"
    time.sleep(0.6)
    assert _screen(browser) == "home", "the cancelling B re-opened the prompt"
    assert _prompts(browser)["dom"] == 0
    _pad_press(browser, 1)                      # …and A confirms
    assert _screen(browser) == "exit"
    _pad_press(browser, 0)
    time.sleep(0.8)
    assert not browser.eval("location.hash").startswith("#/fullscreen"), \
        "A on the exit prompt did not leave couch mode"


def test_the_keyboard_opens_and_closes_the_quick_menu(browser, app_url):
    """Every pad button had a keyboard twin except Start: the Quick
    menu (Achievements, genres, Back to desktop) needed a pad or a mouse. `m`
    is its twin, as `f` is LT's — and in search the letter still types."""
    _open_couch(browser, app_url)
    assert _screen(browser) == "home"
    _key(browser, "m")
    assert _screen(browser) == "menu", "m did not open the Quick menu"
    # Guide draws Start as the right-hand drawer, headed "Quick access"
    assert "Quick access" in browser.eval("document.querySelector('#fs-list h2').textContent")
    _key(browser, "m")
    assert _screen(browser) == "home", "m did not close the Quick menu again"
    _key(browser, "y")                                       # search
    assert _screen(browser) == "search"
    _key(browser, "m")
    assert _screen(browser) == "search", "m in search opened the menu instead of typing"
    assert browser.eval("JSON.stringify(window.__errs || [])") == "[]"


@pytest.fixture(scope="module")
def big_couch_url(tmp_path_factory):
    """A library of a couple of hundred games, so a wall is
    many screens long. The 17-game seed fits in one screen and cannot tell a
    wall built at once from one built in pieces."""
    from waitress.server import create_server

    from app import db
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchbig")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data_dir)
    pin_guide(data_dir)
    conn = db.connect(data_dir / "library.db")
    for n in range(180):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " installed, owned, genres, added_at, updated_at)"
            " VALUES (?, ?, 'manual', ?, 1, 1, '[\"Puzzle\"]',"
            " '2025-06-01T00:00:00+00:00', '2025-06-01T00:00:00+00:00')",
            (f"Wall Game {n:03d}", f"wall game {n:03d}", f"big-{n}"))
    conn.commit()
    conn.close()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


def test_a_big_wall_paints_its_first_screens_at_once_and_the_rest_after(
        browser, big_couch_url):
    """A tab switch built every card of the tab in one string — a
    few-hundred-card Library blocked the main thread long enough to swallow an LB/RB
    tap. The first screens go in at once, the rest over the next frames; focus,
    scrolling and clicks must not notice."""
    browser.goto(f"{big_couch_url}/?t={time.time():.6f}#/fullscreen")
    state = _settle_couch(browser)
    assert state["ok"] and not state["errs"], state
    total = browser.eval("""(async () => {
      const r = await fetch('/api/games'); return (await r.json()).length; })()""",
                         await_promise=True)
    assert total >= 190, total
    # ONE task: the Tab press and the count right after it, before any frame
    got = json.loads(browser.eval("""(() => {
      const fs = document.querySelector('.fs2');
      fs.focus();
      fs.dispatchEvent(new KeyboardEvent('keydown', {key: 'Tab', bubbles: true}));
      return JSON.stringify({wall: !!document.getElementById('fs-wall'),
        now: document.querySelectorAll('#fs-wall .fs-card').length}); })()"""))
    assert got["wall"], "the first Tab from Home did not open the Library wall"
    assert 0 < got["now"] < total, (
        f"the whole wall ({got['now']} of {total} cards) was built in the tab press")
    _until_true(browser, f"document.querySelectorAll('#fs-wall .fs-card').length === {total}",
                "the rest of the wall never arrived")
    # every card exactly once, in wallList order
    titles = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-wall .fs-card .fs-card-cap')]"
        ".map((e) => e.textContent.trim()))"))
    assert len(set(titles)) == len(titles) == total, "a card was painted twice or lost"


def test_focus_can_outrun_a_wall_that_is_still_arriving(browser, big_couch_url):
    """A held stick can move faster than the frames that add cards: the focused
    card must exist, be the only focused one, and be scrolled into view — and a
    card added late must still open on a click."""
    browser.goto(f"{big_couch_url}/?t={time.time():.6f}#/fullscreen")
    assert _settle_couch(browser)["ok"]
    got = json.loads(browser.eval("""(() => {
      const fs = document.querySelector('.fs2');
      fs.focus();
      const key = (k) => fs.dispatchEvent(new KeyboardEvent('keydown', {key: k, bubbles: true}));
      key('Tab');
      for (let i = 0; i < 25; i++) key('ArrowDown');
      const cards = [...document.querySelectorAll('#fs-wall .fs-card')];
      const f = document.querySelectorAll('#fs-wall .fs-card.focus');
      return JSON.stringify({focused: f.length, at: cards.indexOf(f[0]), n: cards.length}); })()"""))
    assert got["focused"] == 1, got
    assert got["at"] >= 25, f"25 presses of Down went nowhere: {got}"
    time.sleep(0.8)
    seen = json.loads(browser.eval("""JSON.stringify((() => {
      const w = document.getElementById('fs-wall').getBoundingClientRect();
      const r = document.querySelector('#fs-wall .fs-card.focus').getBoundingClientRect();
      return {inView: r.top >= w.top - 1 && r.bottom <= w.bottom + 1,
              focused: document.querySelectorAll('#fs-wall .fs-card.focus').length}; })())"""))
    assert seen == {"inView": True, "focused": 1}, seen
    browser.eval("[...document.querySelectorAll('#fs-wall .fs-card')].at(-1).click()")
    time.sleep(0.5)
    assert _screen(browser) == "overlay", "a card added after the first screens does not open"
    assert browser.eval("JSON.stringify(window.__errs || [])") == "[]"


def _until_true(browser, expr, why, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval(f"!!({expr})"):
            return
        time.sleep(0.05)
    pytest.fail(why)


def _add_second_store_copy(data_dir, title="Alpha Quest", igdb_id=4242):
    """The same game on a second store: one igdb_id on two rows. The merged
    pool (backlog-derive mergeCopies) folds them into one game everywhere."""
    from app import db
    conn = db.connect(data_dir / "library.db")
    conn.execute("UPDATE games SET igdb_id = ? WHERE title = ?", (igdb_id, title))
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id, installed,"
        " genres, videos, added_at, updated_at, igdb_id, completion_status)"
        " SELECT title, sort_title, 'epic', 'epic-copy', 0, genres, videos,"
        " added_at, updated_at, igdb_id, completion_status FROM games"
        " WHERE id = (SELECT MIN(id) FROM games WHERE title = ?)", (title,))
    conn.commit()
    conn.close()
