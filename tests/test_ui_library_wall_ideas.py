"""All games wall: the four approved r30-QA ideas (2026-12-03).

  * Ctrl+click on a cover starts multi-select (it used to open the game — the
    QA run's P02-F01 expected selection and landed on a game page),
  * "Clear all" filters offers Undo through the one undo bar (js/undo-bar.js),
  * a back-to-top control at the end of a wall long enough to need it,
  * the no-results state names the search term.

Every interaction is a REAL CDP input event (Input.dispatchMouseEvent /
dispatchKeyEvent), never `el.click()`: a synthetic click carries no Ctrl key
and lands on whatever the script names rather than what is under the pointer.
Each test was red-checked against the pre-fix frontend.

Skips loudly without Edge, like the other nets.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the All games wall net DID NOT RUN. Check by "
    "hand: Ctrl+click two covers (both get ticked, no game page opens); filter, "
    "press Clear all, press Undo (the filters come back); scroll to the end of "
    "the wall and press Back to top; search 'zzzz' (it says No games match "
    "“zzzz”)."))

N_GAMES = 150          # several screens of wall at every size in the sweep


def _seed(data_dir):
    from app import config, db
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data_dir / "library.db")
    for i in range(1, N_GAMES + 1):
        title = f"Wall Game {i:03d}"
        provider = "gog" if i % 3 == 0 else "steam"
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " installed, owned, igdb_id, added_at, updated_at)"
            " VALUES (?, ?, ?, ?, ?, ?, 1, ?, ?, ?)",
            (i, title, title.lower(), provider, f"p{i}", int(i % 2 == 0),
             9000 + i, "2026-01-01T00:00:00+00:00",
             "2026-01-01T00:00:00+00:00"))
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("walldata")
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
    b.resize(1280, 800)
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


def _until(browser, expr, timeout=10.0, why=""):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({expr})"):
                return
        except Exception:
            pass
        time.sleep(0.1)
    pytest.fail(f"timed out after {timeout:.0f}s: {why or expr}")


def _library(browser, app_url):
    assert _goto(browser, f"{app_url}/#/library",
                 "document.querySelectorAll('#grid .poster').length > 20")


def _center(browser, selector, index=0):
    """Scroll the element into view and return its on-screen centre."""
    box = json.loads(browser.eval(f"""JSON.stringify((() => {{
      const el = document.querySelectorAll({json.dumps(selector)})[{index}];
      if (!el) return null;
      el.scrollIntoView({{block: 'center'}});
      const r = el.getBoundingClientRect();
      return [r.left + r.width / 2, r.top + r.height / 2];
    }})())"""))
    assert box, f"nothing matches {selector}[{index}]"
    time.sleep(0.15)
    return box


def _click(browser, x, y, ctrl=False):
    mods = 2 if ctrl else 0
    browser.ws.call("Input.dispatchMouseEvent",
                    {"type": "mouseMoved", "x": x, "y": y, "modifiers": mods})
    for kind in ("mousePressed", "mouseReleased"):
        browser.ws.call("Input.dispatchMouseEvent",
                        {"type": kind, "x": x, "y": y, "button": "left",
                         "clickCount": 1, "modifiers": mods})


def _click_el(browser, selector, index=0, ctrl=False):
    x, y = _center(browser, selector, index)
    _click(browser, x, y, ctrl=ctrl)


def _key(browser, key, code, vk):
    for kind in ("keyDown", "keyUp"):
        browser.ws.call("Input.dispatchKeyEvent",
                        {"type": kind, "key": key, "code": code,
                         "windowsVirtualKeyCode": vk})


def _type(browser, text):
    browser.eval("document.getElementById('search').focus()")
    browser.ws.call("Input.insertText", {"text": text})


STATE = """JSON.stringify({
  hash: location.hash,
  selecting: document.getElementById('grid')?.classList.contains('selecting'),
  picked: [...document.querySelectorAll('#grid .poster.picked')]
    .map((p) => p.dataset.gid),
  bar: document.querySelector('#bulk-bar .bulk-count')?.textContent || null})"""


# ── 1. Ctrl+click starts multi-select ───────────────────────────────────

def test_ctrl_click_on_a_cover_starts_multi_select_and_toggles(browser, app_url):
    _library(browser, app_url)
    gids = browser.eval("[...document.querySelectorAll('#grid .poster')]"
                        ".slice(0, 3).map((p) => p.dataset.gid)")

    _click_el(browser, "#grid .poster", 0, ctrl=True)
    _until(browser, "document.querySelector('#bulk-bar')",
           why="Ctrl+click on a cover did not open the bulk bar")
    s = json.loads(browser.eval(STATE))
    assert s["hash"] == "#/library", f"Ctrl+click opened a game: {s}"
    assert s["selecting"] and s["picked"] == [gids[0]], s
    assert s["bar"] == "1 selected", s
    # the ⋯ menu's Select multiple reads as on, so Done/Escape have a reason
    assert browser.eval(
        "document.getElementById('select-toggle').classList.contains('active')")

    _click_el(browser, "#grid .poster", 1, ctrl=True)
    time.sleep(0.3)
    assert json.loads(browser.eval(STATE))["picked"] == gids[:2]

    _click_el(browser, "#grid .poster", 0, ctrl=True)       # toggles off
    time.sleep(0.3)
    assert json.loads(browser.eval(STATE))["picked"] == [gids[1]]

    # in select mode a plain click keeps its current job: it ticks
    _click_el(browser, "#grid .poster", 2)
    time.sleep(0.3)
    s = json.loads(browser.eval(STATE))
    assert s["hash"] == "#/library" and s["picked"] == [gids[1], gids[2]], s

    # Escape leaves select mode exactly as it does today
    _key(browser, "Escape", "Escape", 27)
    _until(browser, "!document.getElementById('grid').classList"
           ".contains('selecting')", why="Escape did not leave select mode")
    s = json.loads(browser.eval(STATE))
    assert s["picked"] == [] and s["bar"] is None, s

    # …and out of select mode a plain click opens the game, as always
    _click_el(browser, "#grid .poster", 0)
    _until(browser, "location.hash.startsWith('#/game/')",
           why="a plain click no longer opens the game")


# ── 2. Undo after Clear all ─────────────────────────────────────────────

FILTERS = """JSON.stringify({
  chips: [...document.querySelectorAll('#filter-bar .filter-chip')]
    .map((c) => c.textContent.replace('×', '').trim()),
  search: document.getElementById('search').value,
  shown: document.querySelectorAll('#grid .poster').length})"""


def _filter_to_gog_installed(browser):
    _click_el(browser, "#filter-btn")
    _until(browser, "!document.getElementById('filter-panel').hidden",
           why="the filter panel did not open")
    _click_el(browser, '#filter-panel input[data-facet="providers"][value="gog"]')
    time.sleep(0.2)
    _click_el(browser, '#filter-panel input[name="installed"][value="yes"]')
    time.sleep(0.3)
    _key(browser, "Escape", "Escape", 27)                  # close the panel
    _type(browser, "Game 0")
    time.sleep(0.4)


def test_clear_all_offers_undo_that_restores_the_exact_filters(browser, app_url):
    _library(browser, app_url)
    _filter_to_gog_installed(browser)
    before = json.loads(browser.eval(FILTERS))
    assert len(before["chips"]) == 2 and before["search"] == "Game 0", before

    _click_el(browser, "#filt-clear-bar")
    _until(browser, "document.querySelector('#bulk-undo [data-undo]')",
           why="Clear all offered no Undo")
    cleared = json.loads(browser.eval(FILTERS))
    assert cleared["chips"] == [], cleared
    assert browser.eval("document.querySelectorAll('.undo-bar').length") == 1

    _click_el(browser, "#bulk-undo [data-undo]")
    _until(browser, "document.querySelectorAll('#filter-bar .filter-chip')"
           ".length === 2", why="Undo did not bring the filter chips back")
    time.sleep(0.3)
    assert json.loads(browser.eval(FILTERS)) == before
    assert browser.eval("!document.getElementById('bulk-undo')")


def test_the_panels_clear_all_undoes_the_search_too(browser, app_url):
    _library(browser, app_url)
    _filter_to_gog_installed(browser)
    before = json.loads(browser.eval(FILTERS))
    _click_el(browser, "#filter-btn")
    _until(browser, "!document.getElementById('filter-panel').hidden",
           why="the filter panel did not open")
    _click_el(browser, "#filt-clear")
    _until(browser, "document.querySelector('#bulk-undo [data-undo]')",
           why="the panel's Clear all offered no Undo")
    assert json.loads(browser.eval(FILTERS))["search"] == ""
    _click_el(browser, "#bulk-undo [data-undo]")
    _until(browser, "document.getElementById('search').value === 'Game 0'",
           why="Undo did not bring the search back")
    time.sleep(0.3)
    assert json.loads(browser.eval(FILTERS)) == before
    # the panel shows the restored model, not the cleared one
    if browser.eval("document.getElementById('filter-panel').hidden"):
        _click_el(browser, "#filter-btn")
        _until(browser, "!document.getElementById('filter-panel').hidden",
               why="the filter panel did not reopen")
    assert browser.eval("document.querySelector('#filter-panel "
                        "input[data-facet=\"providers\"][value=\"gog\"]').checked")


# ── 3. Back to top ──────────────────────────────────────────────────────

def _to_top_shown(browser):
    return browser.eval("(() => { const b = document.querySelector('#to-top');"
                        " return !!b && getComputedStyle(b).display !== 'none'; })()")


def test_a_long_wall_ends_with_back_to_top_that_scrolls_home(browser, app_url):
    _library(browser, app_url)
    _until(browser, "!!document.querySelector('#to-top')"
           " && getComputedStyle(document.querySelector('#to-top')).display"
           " !== 'none'", why="a 150-game wall has no Back to top")
    # it sits at the END of the wall: below the last cover
    below = browser.eval("""(() => {
      const ps = document.querySelectorAll('#grid .poster');
      return document.getElementById('to-top').getBoundingClientRect().top
        >= ps[ps.length - 1].getBoundingClientRect().bottom; })()""")
    assert below, "Back to top is not after the last cover"
    _click_el(browser, "#to-top")
    _until(browser, "document.getElementById('view').scrollTop === 0",
           timeout=5, why="Back to top did not scroll to the top")


def test_back_to_top_is_instant_under_reduce_motion(browser, app_url):
    """Headless Edge finishes even a smooth scroll within the frame (measured:
    scrollTop 8118 -> 0 one rAF after the click either way), so the scroll
    position cannot tell the two apart. What orbit ASKS for can: record the
    `behavior` of every scrollTo the click makes."""
    _library(browser, app_url)
    _until(browser, "!!document.querySelector('#to-top')"
           " && !document.querySelector('#to-top').hidden",
           why="no Back to top")
    browser.eval("""window.__scrolls = [];
      const real = Element.prototype.scrollTo;
      Element.prototype.scrollTo = function (...a) {
        window.__scrolls.push(a[0] && a[0].behavior || 'auto');
        return real.apply(this, a); };""")
    for reduce, want in (("off", "smooth"), ("on", "auto")):
        browser.eval("document.documentElement.setAttribute("
                     f"'data-reduce-motion', '{reduce}'); window.__scrolls = [];")
        _click_el(browser, "#to-top")
        _until(browser, "document.getElementById('view').scrollTop === 0",
               timeout=5, why="Back to top did not scroll to the top")
        got = browser.eval("window.__scrolls")
        assert got == [want], f"Reduce motion {reduce}: scrolled with {got}"


def test_a_short_wall_has_no_back_to_top(browser, app_url):
    _library(browser, app_url)
    _type(browser, "Wall Game 150")                   # a handful: one screen
    _until(browser, "document.querySelectorAll('#grid .poster').length <= 5",
           why="the search did not narrow the wall")
    time.sleep(0.3)
    assert not _to_top_shown(browser), "a one-screen wall offers Back to top"


# ── 4. The no-results state names the term ──────────────────────────────

def test_no_results_names_the_search_term_escaped(browser, app_url):
    _library(browser, app_url)
    _type(browser, "zz<b>q")
    _until(browser, "!document.getElementById('empty').hidden",
           why="no empty state for a search that matches nothing")
    out = json.loads(browser.eval("""JSON.stringify({
      text: document.getElementById('empty').textContent.replace(/\\s+/g, ' '),
      bold: !!document.querySelector('#empty b')})"""))
    assert "No games match “zz<b>q”" in out["text"], out
    assert not out["bold"], "the search term was injected as HTML"
    # the way out is still there
    _click_el(browser, "#clear-filters")
    _until(browser, "document.querySelectorAll('#grid .poster').length > 20",
           why="Clear them did not bring the wall back")


# ── found on the way: the filter bar painted UNDER the hero band ────────

def test_the_filter_bar_paints_above_the_hero_band(browser, app_url):
    """The All page's hero band (.lib-hero, positioned, z-index 0) painted over
    the unpositioned filter bar beneath the toolbar, so the chips, "Showing N
    of M · clear filters" and "Clear all" sat under 70% black. Hit-testing
    follows paint order, so let the band take the pointer for a moment and ask
    what is on top at the centre of each control."""
    _library(browser, app_url)
    _type(browser, "Wall Game 1")
    _until(browser, "document.querySelector('#filter-bar .filter-count')",
           why="a search did not show the 'Showing N of M' line")
    hits = json.loads(browser.eval("""JSON.stringify((() => {
      const hero = document.getElementById('lib-hero');
      hero.hidden = false;                       // the seed has no art
      hero.style.pointerEvents = 'auto';
      const band = hero.getBoundingClientRect();
      const out = [...document.querySelectorAll(
          '#filter-bar .filter-count, #filter-bar .chip-clear')].map((e) => {
        const r = e.getBoundingClientRect();
        if (r.bottom > band.bottom) return 'below the band';
        const top = document.elementFromPoint(r.left + r.width / 2,
                                              r.top + r.height / 2);
        return e === top || e.contains(top) ? 'ok'
          : top && top.closest('#lib-hero') ? 'under the hero' : String(top?.tagName);
      });
      hero.style.pointerEvents = '';
      return out; })())"""))
    assert hits and set(hits) == {"ok"}, hits
