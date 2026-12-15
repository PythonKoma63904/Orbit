"""The grouped wall, in a real engine: the wall under headings, the A–Z
strip, Your mods on the game page, and "Out of Early Access" on Home and in
the bell.

What a static test cannot see, and these measure:

  * a sticky group heading paints OVER the wall (z 3), so a hovered cover in
    the row under it must still lift into room of its own — at every cover
    size, and after the A–Z strip SCROLLS a row there (padding-top pays only
    for the resting row; scroll-padding pays for the scrolled one);
  * "Nothing" is the wall the user approved — no section, no heading, cells straight
    in #grid;
  * one more toolbar control must not push Pick for me and ⋯ under the tabs
    (the backwards wrap library-toolbar.css exists to prevent);
  * the quiet notice kind really never toasts while a shop's freebie does.

Hover is forced with CSS.forcePseudoState (the real :hover rules), never by
injecting styles. Every assertion reads computed style or painted boxes, never
the `hidden` attribute. Skips loudly without Edge.
"""
import json
import threading
import time
from datetime import datetime, timedelta, timezone

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the Group by / A–Z / mods / Early Access net "
    "DID NOT RUN. Check by hand: All games → Group by Store, scroll — each "
    "store's heading stays at the top; hover a cover right under a heading (it "
    "lifts clear of it); press M on the strip twice (it walks store to store); "
    "open tModLoader's page (Your mods lists them); a game that left Early "
    "Access leads Home's banner and sits in the bell without a pop-up."))

N = 150
DATA = {}                # the module server's data dir, for tests that reset state
STORES = ("steam", "gog", "epic")
LIFT_ROOM = 0.0          # a hovered cover's top may touch, never pass, the heading


def _seed(data_dir, places_root):
    from app import config, db, notices
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data_dir / "library.db")
    letters = "ABCDEFGHIJKLMNOPRSTUVW"
    now = datetime.now(timezone.utc)
    for i in range(1, N + 1):
        title = f"{letters[i % len(letters)]}{i:03d} Game"
        provider = STORES[i % 3]
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " installed, owned, release_date, added_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 1, ?, 'x', 'x')",
            (i, title, title.lower(), provider, f"p{i}", int(i % 4 == 0),
             f"{2010 + i % 12}-05-01"))
    # tModLoader, with the user's mods in a fake Documents (app.config MOD_PLACES)
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        " owned, added_at, updated_at) VALUES (500, 'tModLoader', 'tmodloader',"
        " 'steam', '1281930', 1, 'x', 'x')")
    # a game that reached 1.0 yesterday, with art so it can lead the banner
    yday = (now - timedelta(days=1)).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        " owned, account_playtime_secs, early_access, left_early_access_at,"
        " background_path, cover_path, added_at, updated_at) VALUES (501,"
        " 'Dead Cells', 'dead cells', 'steam', '7118423', 1, 3600, 0, ?,"
        " 'heroes/501.png', 'covers/501.png', 'x', 'x')", (yday,))
    conn.commit()
    # the quiet one FIRST: the tick delivers unseen notices in id order and
    # shows one toast at a time, so a tick that wrongly popped it would put it
    # on screen ahead of the control (filed second, it would only queue)
    notices.add(conn, "early_access", "501", title="Dead Cells is out of Early Access",
                body="The full release is out — a good day to come back",
                url="#/game/501")
    notices.add(conn, "freebie", "control", title="Free on Epic: Control Game",
                body="claim it", url="https://example.invalid/")
    conn.close()
    from PIL import Image
    for sub, size in (("heroes", (1920, 620)), ("covers", (600, 900))):
        (data_dir / "media" / sub).mkdir(parents=True, exist_ok=True)
        Image.new("RGB", size, (90, 60, 40)).save(data_dir / "media" / sub / "501.png")
    mods_dir = places_root / "Documents" / "My Games" / "Terraria" / "tModLoader" / "Mods"
    mods_dir.mkdir(parents=True)
    (mods_dir / "enabled.json").write_text(json.dumps(
        ["CalamityFables", "FargowiltasSouls", "MagicStorage"]))


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import mods
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("groupsdata")
    DATA["dir"] = data_dir
    places_root = tmp_path_factory.mktemp("places")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["MOD_PLACES"] = mods.Places(
        documents=places_root / "Documents", appdata=places_root / "Roaming",
        localappdata=places_root / "Local", steam_libraries=lambda: [])
    _seed(data_dir, places_root)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1440, 900)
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


def _ev(browser, js):
    return json.loads(browser.eval(f"JSON.stringify((() => {{ {js} }})())"))


def _library(browser, app_url, group="none"):
    assert _goto(browser, f"{app_url}/#/library",
                 "document.querySelectorAll('#grid .poster:not(.skeleton)').length > 20")
    browser.eval(f"""(() => {{ const s = document.querySelector('#group');
      s.value = {json.dumps(group)}; s.dispatchEvent(new Event('change', {{bubbles: true}})); }})()""")
    time.sleep(0.5)


class Hover:
    """CSS.forcePseudoState on one node — the REAL :hover rules, kept by id."""

    def __init__(self, browser, selector, index):
        self.b = browser
        browser.ws.call("DOM.enable")
        browser.ws.call("CSS.enable")
        doc = browser.ws.call("DOM.getDocument", {"depth": -1})["result"]["root"]["nodeId"]
        self.node = browser.ws.call("DOM.querySelectorAll", {
            "nodeId": doc, "selector": selector})["result"]["nodeIds"][index]

    def __enter__(self):
        self.b.ws.call("CSS.forcePseudoState", {"nodeId": self.node,
                                                "forcedPseudoClasses": ["hover"]})
        time.sleep(0.45)                    # the .18s lift has landed
        return self

    def __exit__(self, *exc):
        self.b.ws.call("CSS.forcePseudoState", {"nodeId": self.node,
                                                "forcedPseudoClasses": []})


_PARK_GROUP = """
const v = document.getElementById('view');
const s = document.querySelectorAll('.lib-group')[%d];
v.scrollTop += s.getBoundingClientRect().top - v.getBoundingClientRect().top;
return [...document.querySelectorAll('.poster')].indexOf(s.querySelector('.poster'));
"""

_UNDER_HEADING = """
const p = document.querySelectorAll('.poster')[%d];
const h = p.closest('.lib-group').querySelector('.lib-group-head');
const v = document.getElementById('view');
return {clearance: p.getBoundingClientRect().top - h.getBoundingClientRect().bottom,
        headTop: h.getBoundingClientRect().top - v.getBoundingClientRect().top,
        lifted: getComputedStyle(p).transform !== 'none'};
"""


# ---- the wall under headings -------------------------------------------------------

def test_nothing_is_the_approved_wall(browser, app_url):
    _library(browser, app_url, "none")
    got = _ev(browser, """const g = document.getElementById('grid');
      return {grouped: g.classList.contains('grouped'), sections: g.querySelectorAll('.lib-group').length,
              heads: g.querySelectorAll('.lib-group-head').length,
              direct: [...g.children].every(c => c.classList.contains('cell')),
              display: getComputedStyle(g).display};""")
    assert got == {"grouped": False, "sections": 0, "heads": 0, "direct": True,
                   "display": "grid"}


@pytest.mark.parametrize("group,first", [("store", "Epic Games"), ("year", "2021"),
                                         ("installed", "Installed")])
def test_each_grouping_puts_the_wall_under_its_headings(browser, app_url, group, first):
    _library(browser, app_url, group)
    got = _ev(browser, """return [...document.querySelectorAll('.lib-group')].map(s => ({
        name: s.querySelector('.lib-group-name').textContent,
        n: +s.querySelector('.lib-group-n').textContent,
        covers: s.querySelectorAll('.poster').length,
        tracks: getComputedStyle(s.querySelector('.lib-group-grid')).gridAutoRows}));""")
    assert got[0]["name"] == first
    assert sum(g["covers"] for g in got) == sum(g["n"] for g in got) >= N
    assert all(g["covers"] == g["n"] for g in got)
    assert all(g["tracks"].endswith("px") for g in got)        # every track is a pixel value


def test_a_heading_stays_at_the_top_while_its_part_scrolls(browser, app_url):
    _library(browser, app_url, "store")
    browser.eval(_PARK_GROUP.replace("return", "void") % 1)
    browser.eval("document.getElementById('view').scrollTop += 600")
    time.sleep(0.3)
    got = _ev(browser, """const v = document.getElementById('view');
      const h = document.querySelectorAll('.lib-group-head')[1];
      return {top: h.getBoundingClientRect().top - v.getBoundingClientRect().top,
              sticky: getComputedStyle(h).position, sideways: v.scrollWidth - v.clientWidth};""")
    assert got["sticky"] == "sticky" and abs(got["top"]) < 1
    assert got["sideways"] == 0


@pytest.mark.parametrize("size", ["s", "m", "l"])
@pytest.mark.parametrize("w,h", [(1920, 1080), (1280, 720), (1024, 720)])
def test_a_hovered_cover_under_a_heading_lifts_into_room_of_its_own(
        browser, app_url, size, w, h):
    """The Backlog's lesson: an opaque bar over a wall eats a lift exactly as
    a clipping scroller does. The group grid reserves --card-lift on top."""
    browser.resize(w, h)
    try:
        _library(browser, app_url, "store")
        browser.eval(f"document.querySelector('.size-btn[data-size=\"{size}\"]').click()")
        time.sleep(0.4)
        idx = _ev(browser, _PARK_GROUP % 1)
        time.sleep(0.3)
        with Hover(browser, ".poster", idx):
            got = _ev(browser, _UNDER_HEADING % idx)
        assert got["lifted"], "the forced hover did not reach the cover"
        assert abs(got["headTop"]) < 1, "the heading is not stuck at the top"
        assert got["clearance"] >= LIFT_ROOM, (
            f"{size} cover at {w}x{h}: its lift went {-got['clearance']:.1f}px "
            f"under the group heading")
    finally:
        browser.eval("document.querySelector('.size-btn[data-size=\"m\"]')?.click()")
        browser.resize(1440, 900)


def test_group_by_never_pushes_the_actions_under_the_tabs(browser, app_url):
    """With one more control the row ran out at 1024px and Pick for me and ⋯
    dropped to the second line while Filter stayed up — the backwards wrap.
    Group by now drops WITH the tabs."""
    for w in (1024, 1280, 1600, 1920):
        browser.resize(w, 900)
        _library(browser, app_url, "store")
        # a row is compared by its MIDDLE: a 40px pill and a 36px one share a row
        got = _ev(browser, """const mid = (s) => { const r = document.querySelector(s).getBoundingClientRect();
            return Math.round((r.top + r.bottom) / 2); };
          return {filter: mid('#filter-btn'), pick: mid('#whattoplay'), more: mid('#more-btn'),
                  group: mid('.group-wrap'), tabs: mid('#sections'),
                  label: getComputedStyle(document.querySelector('.group-wrap')).fontSize};""")
        row = lambda a, b: abs(got[a] - got[b]) <= 8
        assert row("pick", "filter") and row("more", "filter"), (w, got)
        assert got["group"] <= got["tabs"] + 8, (w, got)      # never below the tabs
        assert got["label"] != "0px", f"'Group by' lost its label at {w}px"
    browser.resize(1440, 900)


# ---- the A–Z strip ---------------------------------------------------------------------

def _press(browser, letter):
    browser.eval(f"document.querySelector('#az-strip button[data-letter=\"{letter}\"]').click()")
    time.sleep(1.0)


_PARKED = """
const v = document.getElementById('view'); const vt = v.getBoundingClientRect().top;
const pad = parseFloat(getComputedStyle(v).scrollPaddingTop) || 0;
const at = [...document.querySelectorAll('#grid [data-letter]')]
  .filter(c => Math.abs(c.getBoundingClientRect().top - vt - pad) <= 1.5);
return at.map(c => [c.dataset.letter, c.closest('[data-group]') ? c.closest('[data-group]').dataset.group : '']);
"""


def test_the_strip_shows_only_while_the_wall_is_in_title_order(browser, app_url):
    _library(browser, app_url, "none")
    shown = lambda: browser.eval("getComputedStyle(document.getElementById('az-strip')).display")
    assert shown() == "flex"
    browser.eval("""(() => { const s = document.querySelector('#sort'); s.value = 'playtime';
      s.dispatchEvent(new Event('change', {bubbles: true})); })()""")
    time.sleep(0.4)
    assert shown() == "none"
    browser.eval("""(() => { const s = document.querySelector('#sort'); s.value = 'title';
      s.dispatchEvent(new Event('change', {bubbles: true})); })()""")
    browser.eval("""(() => { const s = document.querySelector('#search'); s.value = 'game';
      s.dispatchEvent(new Event('input', {bubbles: true})); })()""")
    time.sleep(0.4)
    assert shown() == "none", "a search orders by relevance — there is nothing to jump between"
    browser.eval("""(() => { const s = document.querySelector('#search'); s.value = '';
      s.dispatchEvent(new Event('input', {bubbles: true})); })()""")
    time.sleep(0.4)
    assert shown() == "flex"
    off = browser.eval("JSON.stringify([...document.querySelectorAll('#az-strip button:disabled')].map(b => b.dataset.letter))")
    assert set(json.loads(off)) == {"#", "Q", "X", "Y", "Z"}   # nothing starts with them


def test_a_letter_parks_its_run_and_pressing_again_walks_store_to_store(browser, app_url):
    _library(browser, app_url, "store")
    seen = []
    for _ in range(4):
        _press(browser, "M")
        parked = _ev(browser, _PARKED)
        assert ["M", parked[0][1]] in [list(p) for p in parked], parked
        seen.append(next(g for letter, g in parked if letter == "M"))
    assert seen == ["epic", "gog", "steam", "epic"]       # A–Z by store name, then round


def test_a_row_the_strip_scrolls_to_still_lifts_clear_of_the_heading(browser, app_url):
    """padding-top pays only for the resting first row; a jump parks a row
    against the stuck heading, where only #view's scroll-padding helps."""
    _library(browser, app_url, "store")
    _press(browser, "K")
    idx = _ev(browser, """const v = document.getElementById('view'); const vt = v.getBoundingClientRect().top;
      const pad = parseFloat(getComputedStyle(v).scrollPaddingTop);
      const c = [...document.querySelectorAll('#grid [data-letter="K"]')]
        .find(c => Math.abs(c.getBoundingClientRect().top - vt - pad) <= 1.5);
      return [...document.querySelectorAll('.poster')].indexOf(c.querySelector('.poster'));""")
    assert idx >= 0
    with Hover(browser, ".poster", idx):
        got = _ev(browser, """const p = document.querySelectorAll('.poster')[%d];
          const v = document.getElementById('view'); const vt = v.getBoundingClientRect().top;
          const stuck = [...document.querySelectorAll('.lib-group-head')]
            .find(h => Math.abs(h.getBoundingClientRect().top - vt) < 1);
          return {clearance: p.getBoundingClientRect().top - stuck.getBoundingClientRect().bottom};""" % idx)
    assert got["clearance"] >= LIFT_ROOM, got


def test_the_strip_sits_in_the_gutter_beside_the_last_column(browser, app_url):
    for w, h in ((1920, 1080), (1024, 720)):
        browser.resize(w, h)
        _library(browser, app_url, "none")
        got = _ev(browser, """const s = document.getElementById('az-strip').getBoundingClientRect();
          const last = Math.max(...[...document.querySelectorAll('#grid .poster')].map(p => p.getBoundingClientRect().right));
          const b = [...document.querySelectorAll('#az-strip button')].map(x => x.getBoundingClientRect());
          return {gap: s.left - last, right: innerWidth - s.right, top: s.top, bottom: innerHeight - s.bottom,
                  stacked: b.every((r, i) => !i || r.top >= b[i - 1].bottom - 0.5)};""")
        # a hovered last-column cover grows 4% (3.6–4.4px) to each side
        assert got["gap"] >= 5, got
        assert got["right"] >= 10 and got["top"] > 0 and got["bottom"] > 0, got
        assert got["stacked"], got
    browser.resize(1440, 900)


# ---- Your mods ----------------------------------------------------------------------------

def test_tmodloaders_page_lists_user_mods_and_another_page_shows_no_section(browser, app_url):
    assert _goto(browser, f"{app_url}/#/game/500",
                 "getComputedStyle(document.getElementById('mods-section') || document.body)"
                 ".display !== 'none' && document.querySelector('#mods-list .mod-chip')")
    got = _ev(browser, """const s = document.getElementById('mods-section');
      return {chips: [...s.querySelectorAll('.mod-name')].map(x => x.textContent),
              head: s.querySelector('h2').textContent.replace(/\\s+/g, ' ').trim()};""")
    assert got["chips"] == ["Calamity Fables", "Fargowiltas Souls", "Magic Storage"]
    assert "3 switched on" in got["head"]
    assert _goto(browser, f"{app_url}/#/game/1", "document.getElementById('mods-section')")
    time.sleep(1.0)
    assert browser.eval("getComputedStyle(document.getElementById('mods-section')).display") == "none"


# ---- Out of Early Access ----------------------------------------------------------------

def test_a_game_that_left_early_access_leads_homes_banner_and_says_why(browser, app_url):
    assert _goto(browser, f"{app_url}/#/",
                 "document.querySelector('#home-hero .home-hero-content')")
    got = _ev(browser, """const box = document.getElementById('home-hero');
      const eb = box.querySelector('.home-hero-eyebrow');
      return {game: box.dataset.gameId, eyebrow: eb && eb.textContent.trim(),
              shown: eb && getComputedStyle(eb).display};""")
    assert got == {"game": "501", "eyebrow": "Out of Early Access", "shown": "flex"}


def test_the_bell_keeps_it_quietly_while_a_freebie_still_pops(browser, app_url):
    """The toast tick runs 5 s after load. The control (a freebie) proves it
    ran; the Early Access line must not have been delivered — it stays unread
    for the bell."""
    # every page an earlier test opened ran the tick too, and showing the
    # control toast acked it: make both unread again, so this test stands alone
    from app import db
    conn = db.connect(DATA["dir"] / "library.db")
    conn.execute("UPDATE notices SET seen_at = NULL")
    conn.commit()
    conn.close()
    assert _goto(browser, f"{app_url}/#/",
                 "document.querySelector('#home-hero .home-hero-content')")
    deadline = time.time() + 12
    toasts = []
    while time.time() < deadline and not toasts:
        toasts = json.loads(browser.eval("JSON.stringify([...document.querySelectorAll('.app-toast-title')].map(t => t.textContent))"))
        time.sleep(0.3)
    assert toasts, "the tick never ran"
    assert not any("Early Access" in t for t in toasts), toasts
    assert any("Control Game" in t for t in toasts), toasts
    unseen = json.loads(browser.eval("""(async () => JSON.stringify(
        (await (await fetch('/api/notices')).json()).unseen.map(n => n.kind)))()""",
        await_promise=True))
    assert "early_access" in unseen
    browser.eval("document.getElementById('bell').click()")
    deadline = time.time() + 8
    row = None
    while time.time() < deadline and not row:
        row = json.loads(browser.eval("""JSON.stringify((() => {
          const g = [...document.querySelectorAll('#bell-panel .bell-group')]
            .find(x => x.textContent.startsWith('Out of Early Access'));
          const r = [...document.querySelectorAll('#bell-panel .bell-item')]
            .find(x => x.textContent.includes('Dead Cells'));
          return g && r ? {group: g.textContent, display: getComputedStyle(r).display} : null; })())"""))
        time.sleep(0.2)
    assert row and row["display"] != "none", row
    browser.eval("""[...document.querySelectorAll('#bell-panel .bell-item')]
      .find(x => x.textContent.includes('Dead Cells')).click()""")
    time.sleep(0.6)
    assert browser.eval("location.hash") == "#/game/501"      # in orbit, not a browser
