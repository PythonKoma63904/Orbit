"""Driven checks for round 24's three controls — real headless Edge, real
clicks, real writes.

None of this is visible in a static screenshot: an amnesty is a mode you enter,
a selection you build, a dialog you confirm and an undo you may press; a
per-collection sort is a value that has to still be there when you come back;
the backup line only changes once a backup exists. "A feature that can't be
SEEN must be DRIVEN" (audit 2026-07-08).

Skips loudly without Edge, like the other UI nets.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the amnesty / per-collection-sort / backup-diff "
    "net DID NOT RUN. Check by hand before trusting this build: (a) Backlog → "
    "Clear out… → tick a few covers → Not for me: the dialog must name how many "
    "and which, the covers must leave the pile, and Undo must bring them back; "
    "(b) open a hand-made collection, change Sort by, leave the page and come "
    "back — it must still be the sort you chose; (c) Settings → Backup & data "
    "must carry a line saying what has changed since your last backup."))

PILE = 12          # games in the pile
COLL = 12          # games in the hand-made collection


def _seed(data_dir):
    from app import config, db
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data_dir / "library.db")
    db.migrate(conn)
    for i in range(PILE):
        # small playtimes and a known length: over ~20 h with no length a game
        # is an "adopted main" and never reaches the pile at all
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, igdb_id, cover_path, total_playtime_secs,"
            " hltb_main_secs, completion_status, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, 1, ?, 'covers/1.jpg', ?, 36000,"
            " ?, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
            (f"Pile {i:02d}", f"pile {i:02d}", f"p{i}", 500 + i, 600 * i,
             "plan" if i == 1 else "unset"))
    # …and a hand-made collection whose order is visibly different per sort.
    # No cover art on these on purpose: the placeholder prints the title, which
    # is how the test can read the ORDER back out of the DOM.
    for i in range(COLL):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, igdb_id, total_playtime_secs, user_rating,"
            " release_date, completion_status, added_at, updated_at)"
            " VALUES (?, ?, 'gog', ?, 1, 0, ?, ?, ?, ?, 'unset',"
            " '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
            (f"Coll {i:02d}", f"coll {i:02d}", f"c{i}", 900 + i,
             3600 * i, (i % 5) + 1, f"20{10 + i:02d}-01-01"))
    conn.execute("INSERT INTO user_collections (name, created_at)"
                 " VALUES ('Weekend pile', '2026-01-01T00:00:00+00:00')")
    cid = conn.execute("SELECT id FROM user_collections").fetchone()[0]
    gog = [r[0] for r in conn.execute("SELECT id FROM games WHERE provider = 'gog'")]
    for gid in gog:
        conn.execute("INSERT INTO user_collection_games (collection_id, game_id)"
                     " VALUES (?, ?)", (cid, gid))
    # …and a SMALL one. Three members is the `few` layout — big feature cards,
    # a different render path from the cover strip above, and the one a real
    # library's small collections actually get (a handful of games each).
    conn.execute("INSERT INTO user_collections (name, created_at)"
                 " VALUES ('Just three', '2026-01-01T00:00:00+00:00')")
    small = conn.execute("SELECT id FROM user_collections WHERE name = 'Just three'"
                         ).fetchone()[0]
    for gid in gog[:3]:
        conn.execute("INSERT INTO user_collection_games (collection_id, game_id)"
                     " VALUES (?, ?)", (small, gid))
    conn.commit()
    conn.close()
    return cid


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("amnestydata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    cid = _seed(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}", cid
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1600, 1000)
    yield b
    b.close()


def _go(browser, base, route, ready, timeout=25.0):
    """Fresh document per case. The cache-buster goes BEFORE the fragment —
    after it, the route name becomes `backlog?t=…` and nothing matches."""
    browser.goto(f"{base}?t={time.time():.6f}#{route}")
    _until(browser, ready, timeout, f"{route}: {ready} never became true")
    time.sleep(0.4)


def _until(browser, expr, timeout=15.0, why=""):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({expr})"):
                return
        except RuntimeError:
            pass
        time.sleep(0.2)
    pytest.fail(why or f"{expr} never became true")


def _api(browser, path):
    """Read the server back through the page (same origin, no second client)."""
    return json.loads(browser.eval(
        f"fetch({json.dumps(path)}).then(r => r.text())", await_promise=True))


def _errors(browser):
    return browser.eval("JSON.stringify(window.__errs || [])")


def _api_until(browser, path, key, want, timeout=10.0):
    """Wait until the SERVER holds a value. The reads this replaced were
    preceded by `_until(browser, "true", 0.5)`, which is no wait at all — the
    expression is true on the first poll — so they raced their own PATCH and
    lost whenever the machine was busy (failed once under a full suite run
    with ~20 other Edge sessions going, passed alone)."""
    deadline = time.time() + timeout
    got = None
    while time.time() < deadline:
        got = _api(browser, path).get(key)
        if got == want:
            return
        time.sleep(0.2)
    pytest.fail(f"{path}: {key} stayed {got!r}, expected {want!r}")


def _visible(browser, sel):
    """Computed display, never the `hidden` attribute."""
    return browser.eval(
        "(()=>{const e=document.querySelector(%s);if(!e)return null;"
        "return getComputedStyle(e).display;})()" % json.dumps(sel))


# ---------------------------------------------------------------- amnesty

def test_amnesty_marks_many_games_at_once_and_undo_puts_them_back(browser, app_url):
    base, _ = app_url
    _go(browser, base, "/backlog", "document.querySelectorAll('.bl-tile').length")
    before = browser.eval("document.querySelectorAll('.bl-tile').length")
    assert before >= 4, f"seed too thin to test a bulk action: {before} tiles"

    browser.eval("document.querySelector('#bl-amnesty').click()")
    # Pick BY NAME, not by position: "Pile 01" is the one seeded as "plan", and
    # the undo below is about it specifically. (The wall opens best-rated
    # first, so position 0 is whatever the seed rated highest.)
    picked = browser.eval(
        "(()=>{const want=['Pile 00','Pile 01','Pile 02'];"
        "const t=[...document.querySelectorAll('.bl-tile')]"
        ".filter(e=>want.includes(e.getAttribute('aria-label')));"
        "t.forEach(e=>e.click());return t.map(e=>+e.dataset.id);})()")
    assert len(picked) == 3
    assert browser.eval(
        "document.querySelector('#bulk-bar .bulk-count').textContent") \
        == "3 selected"
    # the mode has to STOP the covers opening game pages, or picking three is
    # three trips to a game page
    assert browser.eval("location.hash").endswith("/backlog")

    browser.eval("document.querySelector('[data-amn=\"abandoned\"]').click()")
    _until(browser, "document.querySelector('#app-dialog')")
    assert _visible(browser, "#app-dialog") != "none"
    said = browser.eval("document.querySelector('#app-dialog').textContent")
    assert "3 games" in said, said            # how many
    assert "Pile 00" in said, said            # WHICH
    assert "Not for me" in said, said         # what gets recorded
    assert "Nothing is deleted" in said, said

    browser.eval("document.querySelector('#app-dialog [data-v=\"__ok\"]').click()")
    _until(browser, f"document.querySelectorAll('.bl-tile').length === {before - 3}",
           why="the three picked covers never left the pile")
    games = {g["id"]: g for g in _api(browser, "/api/games")}
    assert all(games[i]["completion_status"] == "abandoned" for i in picked)

    # …and it is reversible, to the status each game held BEFORE — "Pile 01"
    # was "plan", and an undo that flattened it to "unset" would be a second
    # unrequested edit wearing the word Undo.
    _until(browser, "document.querySelector('#bulk-undo [data-undo]')")
    browser.eval("document.querySelector('#bulk-undo [data-undo]').click()")
    _until(browser, f"document.querySelectorAll('.bl-tile').length === {before}",
           why="Undo did not bring the covers back")
    after = {g["title"]: g["completion_status"] for g in _api(browser, "/api/games")}
    assert after["Pile 00"] == "unset"
    assert after["Pile 01"] == "plan"
    assert _errors(browser) == "[]"


def test_the_amnesty_confirm_shows_the_covers_and_keeps_its_buttons_inside(
        browser, app_url):
    """The round-24 note on this exact dialog, in its order.

    "The Pop up of the Final 'do you really want to take them off' should be
    better Formmated with a Picture to the Game, Title Next to it and then the
    general Description Below abit separated where also the Final buttons are
    also Make them Centered."

    So four things: cover, title BESIDE it (not under), description BELOW the
    covers with separation, buttons centred.

    And a fifth nobody asked for, which the first four created: `.modal` is
    `max-height: 80vh` with overflow VISIBLE, so a header of covers pushes the
    button row out of the panel rather than being clipped by it. Measured at a
    720px window before `.dlg-items` was allowed to scroll: the row landed 81px
    below the panel and "Mark as…" 9px off the bottom of the screen — the same
    failure the tall year-image preview shipped one surface over. Every height
    the deck is verified at is swept here for that reason; 1920x1080 alone
    looked perfect throughout.
    """
    base, _ = app_url
    for win_h in (1080, 900, 800, 720):
        browser.resize(1920, win_h)
        _go(browser, base, "/backlog",
            "document.querySelectorAll('.bl-tile').length > 5")
        browser.eval("document.querySelector('#bl-amnesty').click()")
        # ALL of them, not a convenient two: the cap and the "and N more" line
        # only exist in the crowded case, and so does the overflow.
        n = browser.eval("(() => { const t = "
                         "[...document.querySelectorAll('.bl-tile')];"
                         " t.forEach(e => e.click()); return t.length; })()")
        assert n > 5, f"seed too thin to crowd the dialog: {n}"
        browser.eval("""document.querySelector('[data-amn="abandoned"]').click()""")
        _until(browser, "document.querySelector('#app-dialog .dlg-items')",
               why="the confirm never showed the games it is about")
        m = json.loads(browser.eval(r"""JSON.stringify((() => {
          const dlg = document.querySelector('#app-dialog .modal');
          const R = (el) => { if (!el) return null;
            const q = el.getBoundingClientRect();
            return {x: q.x, y: q.y, w: q.width, h: q.height,
                    right: q.right, bottom: q.bottom,
                    midY: q.y + q.height / 2}; };
          const rows = [...dlg.querySelectorAll('.dlg-item')].map((it) => ({
            art: R(it.querySelector('.dlg-item-art')),
            title: R(it.querySelector('.dlg-item-title'))}));
          const box = R(dlg.querySelector('.dlg-items'));
          const msg = R(dlg.querySelector('.dlg-msg'));
          const row = dlg.querySelector('.dlg-row');
          const rowBox = R(row);
          const btns = [...row.querySelectorAll('button')].map(R);
          const ok = R(dlg.querySelector('[data-v="__ok"]'));
          return {rows, box, msg, rowBox, panel: R(dlg), ok,
                  cluster: {l: Math.min(...btns.map((b) => b.x)),
                            r: Math.max(...btns.map((b) => b.right))},
                  winH: innerHeight};
        })())"""))
        where = f"at a {win_h}px window"
        assert m["rows"], f"the confirm drew no cover rows {where}"
        for i, r in enumerate(m["rows"]):
            assert r["art"] and r["title"], f"row {i} has no art or no title {where}"
            assert r["title"]["x"] > r["art"]["right"] - 1, (
                f"row {i}: the title is not BESIDE the cover {where} "
                f"(title x={r['title']['x']}, cover ends {r['art']['right']})")
            assert abs(r["art"]["midY"] - r["title"]["midY"]) <= 4, (
                f"row {i}: cover and title are not on one line {where}")
        assert m["msg"]["y"] >= m["box"]["bottom"] - 1, (
            f"the description is not below the covers {where}")
        assert m["msg"]["y"] - m["box"]["bottom"] >= 8, (
            f"the description is not SEPARATED from the covers {where} — "
            f"only {m['msg']['y'] - m['box']['bottom']:.0f}px between them")
        left = m["cluster"]["l"] - m["rowBox"]["x"]
        right = m["rowBox"]["right"] - m["cluster"]["r"]
        assert abs(left - right) <= 2, (
            f"the buttons are not centred {where} ({left:.0f}px left, "
            f"{right:.0f}px right)")
        # the one that only a height sweep can see
        assert m["rowBox"]["bottom"] <= m["panel"]["bottom"] + 1, (
            f"the button row is painted {m['rowBox']['bottom'] - m['panel']['bottom']:.0f}px "
            f"BELOW the dialog panel {where} — .modal does not clip, it spills")
        assert m["ok"]["bottom"] <= m["winH"] + 1, (
            f"the confirm button is off the bottom of the window {where} "
            f"({m['ok']['bottom']:.0f} > {m['winH']})")
        browser.eval("""document.querySelector('#app-dialog [data-v="__cancel"]').click()""")
    browser.resize(1280, 900)
    assert _errors(browser) == "[]"


def _press_escape(browser):
    browser.eval("document.activeElement.dispatchEvent(new KeyboardEvent("
                 "'keydown',{key:'Escape',bubbles:true}))")


def test_escape_leaves_both_pick_several_modes(browser, app_url):
    """Esc closes the top layer (app.js), and a pick-several bar IS the top
    layer when nothing floats over it. QA r30: Backlog's "Clear out…" and the
    library's "Select multiple" both ignored Escape — the global handler
    stopped at the filter panel, and returned even when that was already shut,
    so only the bar's own "Done" left the mode."""
    base, _ = app_url
    _go(browser, base, "/backlog", "document.querySelectorAll('.bl-tile').length")
    browser.eval("document.querySelector('#bl-amnesty').click()")
    browser.eval("document.querySelector('.bl-tile').click()")
    _until(browser, "document.querySelector('#bulk-bar')")
    _press_escape(browser)
    _until(browser, "!document.querySelector('#bulk-bar')",
           why="Escape did not leave the Backlog's Clear out mode")
    assert not browser.eval(
        "document.querySelector('#bl-amnesty').classList.contains('on')")
    # …and the wall is a wall again: a cover opens its game
    browser.eval("document.querySelector('.bl-tile').click()")
    _until(browser, "location.hash.includes('/game/')",
           why="after Escape the Backlog covers still picked instead of opening")

    _go(browser, base, "/library", "document.querySelectorAll('.poster').length")
    browser.eval("document.querySelector('#select-toggle').click()")
    browser.eval("document.querySelector('.poster').click()")
    _until(browser, "document.querySelector('#bulk-bar')")
    _press_escape(browser)
    _until(browser, "!document.querySelector('#bulk-bar')",
           why="Escape did not leave the library's Select multiple mode")
    assert not browser.eval(
        "document.querySelector('#select-toggle').classList.contains('active')")
    assert _errors(browser) == "[]"


def test_the_delete_confirm_names_the_game_it_deletes(browser, app_url):
    """QA r31 P15. It read "Delete 1 game(s)? This can't be undone." — no name,
    with the selection hidden under the scrim. One game is named; several are
    "N games"; both show the covers. Nothing is deleted: every dialog is
    cancelled."""
    import sys
    base, _ = app_url
    _go(browser, base, "/library", "document.querySelectorAll('.poster').length")
    made = json.loads(browser.eval("""(async () => {
      const ids = [];
      for (const title of ['Doomed Alpha', 'Doomed Beta']) {
        const r = await fetch('/api/games/manual', {method: 'POST',
          headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({title, exe_path: %s})});
        ids.push((await r.json()).id);
      }
      return JSON.stringify(ids); })()""" % json.dumps(sys.executable),
        await_promise=True))
    assert all(isinstance(i, int) for i in made), made
    _go(browser, base, "/library",
        f"document.querySelector('.poster[data-gid=\"{made[1]}\"]')")

    def confirm_text(pick):
        browser.eval("document.querySelector('#select-toggle').click()")
        for gid in pick:
            browser.eval(f"document.querySelector('.poster[data-gid=\"{gid}\"]').click()")
        _until(browser, "document.querySelector('#bulk-bar [data-op=\"delete\"]')")
        browser.eval("document.querySelector('#bulk-bar [data-op=\"delete\"]').click()")
        _until(browser, "[...document.querySelectorAll('#app-dialog')]"
                        ".some((d) => getComputedStyle(d).display !== 'none')")
        got = json.loads(browser.eval("""JSON.stringify((() => {
          const d = [...document.querySelectorAll('#app-dialog')]
            .find((x) => getComputedStyle(x).display !== 'none');
          return {msg: d.querySelector('.dlg-msg').textContent,
                  items: [...d.querySelectorAll('.dlg-item-title')].map((e) => e.textContent)};
        })())"""))
        browser.eval("""document.querySelector('#app-dialog [data-v="__cancel"]').click()""")
        _press_escape(browser)
        _until(browser, "!document.querySelector('#bulk-bar')")
        return got

    one = confirm_text(made[:1])
    assert "Doomed Alpha" in one["msg"] and "(s)" not in one["msg"], one
    assert one["items"] == ["Doomed Alpha"], one
    two = confirm_text(made)
    assert "2 games" in two["msg"] and "(s)" not in two["msg"], two
    assert sorted(two["items"]) == ["Doomed Alpha", "Doomed Beta"], two
    left = {g["id"] for g in _api(browser, "/api/games")}
    assert set(made) <= left, "a cancelled confirm deleted a game"
    assert _errors(browser) == "[]"


def test_with_the_mode_off_a_cover_still_opens_its_game(browser, app_url):
    """The mode may not leave the wall unclickable behind it — this is the only
    route from the Backlog to a game page."""
    base, _ = app_url
    _go(browser, base, "/backlog", "document.querySelectorAll('.bl-tile').length")
    browser.eval("document.querySelector('#bl-amnesty').click()")   # on
    browser.eval("document.querySelector('#bl-amnesty').click()")   # …and off
    assert _visible(browser, "#bulk-bar") in (None, "none")
    browser.eval("document.querySelector('.bl-tile').click()")
    _until(browser, "location.hash.includes('/game/')",
           why="a cover stopped opening its game page after leaving the mode")


# ------------------------------------------------------- per-collection sort

def test_a_collection_remembers_the_sort_you_picked(browser, app_url):
    base, cid = app_url
    route = f"/collection/user:{cid}"
    _go(browser, base, route, "document.querySelector('#coll-sort')")
    titles = "[...document.querySelectorAll('#games .mini-poster .ph span')]" \
             ".map(e => e.textContent)"
    assert browser.eval(f"{titles}[0]") == "Coll 00"        # title order

    browser.eval("(()=>{const s=document.querySelector('#coll-sort');"
                 "s.value='playtime';"
                 "s.dispatchEvent(new Event('change',{bubbles:true}));})()")
    _until(browser, f"{titles}[0] === 'Coll 11'",
           why="the wall did not re-order when the sort changed")
    _api_until(browser, f"/api/user-collections/{cid}", "sort", "playtime")

    # come back to it: the choice is the collection's, not the page's
    _go(browser, base, route, "document.querySelector('#coll-sort')")
    assert browser.eval("document.querySelector('#coll-sort').value") == "playtime"
    assert browser.eval(f"{titles}[0]") == "Coll 11"
    assert _errors(browser) == "[]"


def test_the_sort_control_is_visible_without_hovering_anything(browser, app_url):
    """It sits in its own row, not in the hero's hover-only edit row — a
    control you can only find by hovering the banner is a control a user will
    never find."""
    base, cid = app_url
    _go(browser, base, f"/collection/user:{cid}", "document.querySelector('#coll-sort')")
    box = browser.eval(
        "(()=>{const e=document.querySelector('.coll-bar');"
        "if(!e)return null;const r=e.getBoundingClientRect();"
        "return {op:+getComputedStyle(e).opacity, w:r.width, h:r.height,"
        " right:r.right, inner:innerWidth};})()")
    assert box and box["op"] == 1, box
    assert box["w"] > 0 and box["h"] > 0, box
    assert box["right"] <= box["inner"] + 1, f"the sort row runs off-screen: {box}"


def test_a_three_game_collection_sorts_too(browser, app_url):
    """The small layout is a different render path (big feature cards, not a
    cover strip) and it is the one small real collections mostly get."""
    base, _ = app_url
    _go(browser, base, "/collection/user:2", "document.querySelector('#coll-sort')")
    cards = "document.querySelectorAll('#games .coll-feature').length"
    assert browser.eval(cards) == 3, browser.eval(cards)
    browser.eval("(()=>{const s=document.querySelector('#coll-sort');"
                 "s.value='release';"
                 "s.dispatchEvent(new Event('change',{bubbles:true}));})()")
    _until(browser, f"{cards} === 3",
           why="the feature cards did not survive a re-sort")
    _api_until(browser, "/api/user-collections/2", "sort", "release")
    assert _errors(browser) == "[]"


# ------------------------------------------------------------- backup diff

def test_the_backup_screen_says_what_has_changed_since_the_last_zip(browser, app_url):
    base, _ = app_url
    _go(browser, base, "/settings/data", "document.querySelector('#bk-diff')")
    _until(browser, "!document.querySelector('#bk-diff').hidden")
    assert _visible(browser, "#bk-diff") != "none"
    assert "No backup yet" in browser.eval(
        "document.querySelector('#bk-diff').textContent")

    # make one through the real route, then re-open the screen
    browser.eval("fetch('/api/backup/export',{method:'POST',"
                 "headers:{'Content-Type':'application/json'},body:'{}'})"
                 ".then(r=>r.text())", await_promise=True)
    _go(browser, base, "/settings/data", "document.querySelector('#bk-diff')")
    _until(browser, "!document.querySelector('#bk-diff').hidden")
    line = browser.eval("document.querySelector('#bk-diff').textContent")
    assert "Nothing has changed since your last backup" in line, line
    assert _errors(browser) == "[]"
