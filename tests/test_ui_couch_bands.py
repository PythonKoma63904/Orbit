"""Couch's Bands shell (`cl-bands`).

Bands is the group bar along the top (Play · Library · Store · You · System,
LB/RB walks them), the page row under it (Up reaches it, Left/Right switch the
page live, Down comes back), the map of every page under View (A jumps straight
to a page), and the clock and battery top right. Its look is
the approved concept.

Bands is a shipped shell (shells/index.js READY). This module pins it in its
seed with pin_layout, and open_couch writes `display.couch.layout` per test.
"""
import json
import threading
import time
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import _key, _frames, open_couch, walk
from tests.test_ui_couch import _seed, _seed_couch_extras, pin_layout

EDGE = find_edge()

pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the Bands NET DID NOT RUN. Check by hand: open "
    "couch in Bands, LB/RB through the "
    "groups, Up to the page row, View to the map, X on a game page."))


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchbands")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    pin_layout(data_dir, "bands")
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


def _kinds(browser):
    return json.loads(browser.eval("JSON.stringify(window.__couch.kinds())"))


def _row_focus(browser):
    """The page row's focused page id, or None when the row has no focus."""
    return browser.eval("(() => { const b = document.querySelector("
                        "'#fsb-pages button.focus'); return b ? b.dataset.id : null; })()")


@pytest_edge
@pytest.mark.parametrize("size", ["1280x800", "1280x720", "1920x1080"])
@pytest.mark.parametrize("touch", [False, True], ids=["pad", "touch"])
def test_bands_net(browser, app_url, size, touch):
    """Every destination Bands can open, through the same walk as Guide: whole,
    and B lands on the screen under it — by pad, and by a finger."""
    walked = walk(browser, app_url, "bands", size, touch)
    for dest in ("home", "store", "achievements", "genres", "search", "menu", "overlay", "game"):
        assert dest in walked, f"the walk never reached {dest}: {walked}"


@pytest_edge
def test_up_reaches_the_page_row_and_down_comes_back(browser, app_url):
    open_couch(browser, app_url, "bands", "1280x800", False)
    # Play: Home's top shelf. Up leaves the shelf for the page row.
    _key(browser, "ArrowUp")
    assert _row_focus(browser) == "home", "Up from the top shelf did not reach the page row"
    _key(browser, "ArrowDown")
    assert _row_focus(browser) is None, "Down did not come back to the page"
    assert browser.eval("!!document.querySelector('.fs-card.focus')"), (
        "Down from the page row left no card focused")
    # Library (LB/RB walks the groups): Up to the row, Right switches the page live.
    _key(browser, "Tab")
    assert _kinds(browser)[-1] == "wall", "Tab did not walk to the Library group"
    _key(browser, "ArrowUp")
    assert _row_focus(browser) == "wall:all"
    _key(browser, "ArrowRight")
    assert _kinds(browser)[-1] == "wall", "Right on the page row left the wall"
    assert _row_focus(browser) == "wall:favorites", "Right did not switch the page live"
    _key(browser, "ArrowDown")
    assert _row_focus(browser) is None


@pytest_edge
def test_the_map_reaches_every_page_in_one_press(browser, app_url):
    open_couch(browser, app_url, "bands", "1280x800", False)
    shell_dests = [d for d in json.loads(browser.eval("JSON.stringify(window.__couch.dests())"))
                   if d not in ("achievements", "genres", "search", "menu", "overlay", "game")]
    browser.eval("window.__couch.go('home')")
    _key(browser, "v")                                   # View opens the map
    assert _kinds(browser)[-1] == "nav", "View did not open the map"
    cells = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fsb-nav [data-id]')]"
        ".map((b) => ({id: b.dataset.id, kind: b.dataset.kind, col: +b.dataset.col, row: +b.dataset.row})))"))
    map_ids = [c["id"] for c in cells]
    assert sorted(map_ids) == sorted(shell_dests), (
        f"the map lists {sorted(map_ids)}, the shell can open {sorted(shell_dests)}")
    for cell in cells:
        browser.eval("window.__couch.go('home')")
        _frames(browser)
        _key(browser, "v")
        assert _kinds(browser)[-1] == "nav"
        here = json.loads(browser.eval(
            "JSON.stringify((() => { const b = document.querySelector('#fsb-nav .focus');"
            " return b ? {col: +b.dataset.col, row: +b.dataset.row} : {col: 0, row: 0}; })())"))
        # one key at a time, reading where the ring is: a group with no page is skipped
        for _ in range(12):
            here = json.loads(browser.eval(
                "JSON.stringify((() => { const b = document.querySelector('#fsb-nav .focus');"
                " return b ? {col: +b.dataset.col, row: +b.dataset.row} : {col: -1, row: -1}; })())"))
            if here == {"col": cell["col"], "row": cell["row"]}:
                break
            if here["col"] != cell["col"]:
                _key(browser, "ArrowRight" if cell["col"] > here["col"] else "ArrowLeft", 0.15)
            else:
                _key(browser, "ArrowDown" if cell["row"] > here["row"] else "ArrowUp", 0.15)
        assert here == {"col": cell["col"], "row": cell["row"]}, f"{cell['id']}: focus stuck at {here}"
        _key(browser, "Enter")                           # A: one press, straight there
        kinds = _kinds(browser)
        assert "nav" not in kinds, f"{cell['id']}: the map stayed open after A: {kinds}"
        assert kinds[-1] == cell["kind"], f"{cell['id']}: A landed on {kinds}, not {cell['kind']}"


@pytest_edge
def test_the_two_bars_fit_in_108px_at_720_tall(browser, app_url):
    for touch in (False, True):
        open_couch(browser, app_url, "bands", "1280x720", touch)
        span = browser.eval(
            "(() => { const b = document.querySelector('#fsb-bar').getBoundingClientRect();"
            " const p = document.querySelector('#fsb-pages').getBoundingClientRect();"
            " return [innerHeight, Math.round(b.top), Math.round(p.bottom)]; })()")
        height, top, bottom = span
        assert height == 720
        assert bottom - top <= 108, f"the two bars take {bottom - top}px (touch={touch}), budget 108"


@pytest_edge
def test_a_focus_scroll_cannot_push_the_group_bar_off_the_top(browser, app_url):
    """Defect v3.63-1: the couch root was overflow:hidden, which still takes a
    scroll position from a focus scroll; the ambient art's -48px bleed made it
    scrollable, and the bar went to -48. The root must have no scroll position."""
    for dest in ("store", "stats", "settings"):
        open_couch(browser, app_url, "bands", "1280x800", False)
        browser.eval(f"window.__couch.go('{dest}')")
        browser.eval("document.querySelector('.fs2').scrollTop = 48; true")
        top = browser.eval("Math.round(document.querySelector('#fsb-bar').getBoundingClientRect().top)")
        assert top == 0, f"{dest}: the group bar moved to {top}px after a 48px root scroll"


@pytest_edge
def test_x_on_a_game_page_jumps_to_its_manage_tab(browser, app_url):
    open_couch(browser, app_url, "bands", "1280x800", False)
    browser.eval("window.__couch.go('home')")
    _key(browser, "ArrowRight")                          # a real game under the focus
    browser.eval("window.__couch.go('game')")
    _frames(browser)
    assert _kinds(browser)[-1] == "detail"
    _key(browser, "x")
    assert browser.eval("window.__couch.tab()") == "manage", "X did not jump to Manage"
    assert _kinds(browser)[-1] == "detail", "X left the game page"


_GENRE_TILES = r"""JSON.stringify([...document.querySelectorAll('#fs-genre-grid .fs-genre-tile')].map((t) => {
  const tr = t.getBoundingClientRect();
  const n = t.querySelector('.fs-genre-name').getBoundingClientRect();
  const c = t.querySelector('.fs-genre-count').getBoundingClientRect();
  return { name: t.querySelector('.fs-genre-name').textContent.trim(),
    tile: [tr.left, tr.top, tr.right, tr.bottom], name_box: [n.left, n.top, n.right, n.bottom],
    count: [c.left, c.top, c.right, c.bottom] }; }))"""


@pytest_edge
@pytest.mark.parametrize("size", ["1280x720", "1280x800", "1536x864"])
def test_every_genre_tile_keeps_its_count_and_its_name_inside_its_box(browser, app_url, size):
    """The Browse genres tile is 240x66 px. A long name wraps to two or three
    lines and the count (a flex item that had no floor) was squeezed into the
    name: "16" ran into "Hack And Slash/Beat 'Em Up", and the three-line "4x (…)"
    ran past the tile's bottom edge and was cut (sweep, Bands at
    720-864 tall). Every name stays inside the tile and clear of its count."""
    open_couch(browser, app_url, "bands", size, False)
    browser.eval("window.__couch.go('genres')")
    _frames(browser)
    # the seed's genres are short: put the real long names (the library has them)
    # on the first two tiles, with a two-digit count, and measure the grid
    browser.eval("(() => { const ts = document.querySelectorAll('#fs-genre-grid .fs-genre-tile');"
                 " const long = [\"4x (Explore, Expand, Exploit, And Exterminate)\","
                 " \"Hack And Slash/Beat 'Em Up\"];"
                 " long.forEach((n, i) => { if (ts[i]) { ts[i].querySelector('.fs-genre-name').textContent = n;"
                 " ts[i].querySelector('.fs-genre-count').textContent = '16'; } }); return true; })()")
    tiles = json.loads(browser.eval(_GENRE_TILES))
    assert len(tiles) >= 8, f"{size}: the genre grid drew {len(tiles)} tiles"
    bad = []
    for t in tiles:
        _, tt, tr_, tb = t["tile"]
        _, nt, nr, nb = t["name_box"]
        cl, _, cr, _ = t["count"]
        if nb > tb + 1 or nt < tt - 1:
            bad.append(f"{t['name']!r}: its name runs out of the tile vertically")
        if cl - nr < 8:
            bad.append(f"{t['name']!r}: its count sits on, or touches, the name")
        if cr > tr_ + 1:
            bad.append(f"{t['name']!r}: its count runs out of the tile")
    assert not bad, f"{size}: " + "; ".join(bad[:6])
