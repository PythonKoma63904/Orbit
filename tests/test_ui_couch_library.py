"""Couch's shared library pages (cl-library).

The wall's sources, its tools sheet (sort · filter · group · view · pick
several · add a game · scan), the bulk actions on the ticked games, saved views
and the Collections page — driven through the REAL pad (RT opens the tools,
A/B/Up/Down move in them) in every shell that can reach them: Rail, Bands and
Guide. The derive is tests/js/couch-library-derive.test.mjs.

Each shell is drawn through the real `display.couch.layout` setting (open_couch).
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import _frames, open_couch
from tests.test_ui_couch import _pad_press, _seed, _seed_couch_extras

EDGE = find_edge()
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the library net DID NOT RUN. Check by hand in couch mode: "
    "press RT (or Menu > Tools) on the wall, Sort, Order, Group, Favorites only, "
    "Pick several, tick two games, then Favorite them."))

SHELLS = ["rail", "bands", "guide"]
# the button map (standard pad): A 0 · B 1 · X 2 · Y 3 · LB 4 · RB 5 · RT 7 · View 8
A, B, RT = 0, 1, 7
DOWN, RIGHT = 13, 15   # the standard mapping's D-pad (Up 12, Down 13, Left 14, Right 15)

# The tools sheet's lines, in order (couch/pages/wall.js toolItems): the index of
# each one is what Down presses reach from the top.
LINE = {"sort": 0, "order": 1, "group": 2, "store": 3, "status": 4, "installed": 5,
        "favorites": 6, "view": 7, "pick": 8}


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchlibrary")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.goto(f"{app_url}/?t={time.time():.6f}#/")
    yield b
    b.close()


def _json(browser, expr):
    return json.loads(browser.eval(f"JSON.stringify({expr})"))


def _ajson(browser, expr):
    """`expr` is a promise (a fetch): wait for it, then hand back its JSON."""
    return json.loads(browser.eval(f"(async () => JSON.stringify(await ({expr})))()",
                                   await_promise=True))


def _key(browser, key, wait=0.35):
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent(new KeyboardEvent("
                 "'keydown', {key: %s, bubbles: true, cancelable: true}))" % json.dumps(key))
    time.sleep(wait)


def _titles(browser):
    """The titles on the wall on screen, in the order they are painted."""
    return _json(browser, "[...document.querySelectorAll('.fs2 #fs-wall .fs-card .fs-card-cap span')]"
                 ".map((e) => e.textContent)")


def _favourite_titles(browser):
    """The titles the SERVER says are favorites (the desktop's own heart)."""
    return _ajson(browser, "fetch('/api/games').then(r => r.json()).then(gs => "
                  "gs.filter(g => g.favorite).map(g => g.title).sort())")


def _set_favorites(browser, titles, on):
    js = ("(async () => { const gs = await (await fetch('/api/games')).json();"
          " for (const g of gs) if (TITLES.includes(g.title))"
          " await fetch('/api/games/' + g.id, {method: 'PATCH',"
          " headers: {'Content-Type': 'application/json'},"
          " body: JSON.stringify({favorite: __ON__})}); return true; })()")
    js = js.replace("TITLES", json.dumps(list(titles))).replace("__ON__", "true" if on else "false")
    browser.eval(js, await_promise=True)


def _kinds(browser):
    return _json(browser, "window.__couch.kinds()")


def _open_tools(browser):
    _pad_press(browser, RT)
    assert "list" in _kinds(browser), f"RT did not open the tools sheet: {_kinds(browser)}"


def _sheet_press(browser, times_down, press_a=True):
    """Move down the tools sheet `times_down` lines, then A (or nothing)."""
    for _ in range(times_down):
        _pad_press(browser, DOWN, hold_frames=4)
    if press_a:
        _pad_press(browser, A)
        _frames(browser, 4)


def _go_place(browser, shell, dest, label):
    """Open a place the way the shell's own panel does. Rail and Bands take the
    door (`go`); Guide's Everything is a drawer, so its row is clicked."""
    if shell == "guide":
        _key(browser, "v")
        sel = json.dumps(f'#fs-nav-ov .fs-nav-item[data-dest="{dest}"]')
        # Everything loads its live lines (the saved views among them) after it opens
        deadline = time.time() + 8
        while time.time() < deadline and not browser.eval(f"!!document.querySelector({sel})"):
            time.sleep(0.15)
        assert browser.eval(f"!!document.querySelector({sel})"), (
            f"Everything has no row for {dest} ({label})")
        browser.eval(f"document.querySelector({sel}).click()")
    else:
        browser.eval("window.__couch.go(%s)" % json.dumps(dest))
    _frames(browser, 6)


def _wall_dest(shell):
    return "wall:all"       # Rail's and Bands' destination id, and Everything's row for it


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_sort_filter_and_group_reach_the_wall_on_the_pad(browser, app_url, shell):
    """Sort, Favorites only and Group, set on the tools sheet with the pad,
    change what the wall paints; B closes the sheet and the wall keeps them."""
    _set_favorites(browser, ["Beta Blade", "Gamma Gate"], True)
    try:
        open_couch(browser, app_url, shell, "1920x1080", False)
        assert browser.eval("window.__couch.shell()") == shell
        _go_place(browser, shell, _wall_dest(shell), "All games")
        before = _titles(browser)
        assert before and before[0] == "Alpha Quest", f"unexpected wall: {before[:4]}"

        _open_tools(browser)
        _sheet_press(browser, LINE["order"])            # Order: Z to A
        _pad_press(browser, B)                          # B closes the sheet
        assert "list" not in _kinds(browser)
        assert _titles(browser)[0] == "Umbra Union", (
            f"Order did not reach the wall: {_titles(browser)[:3]}")

        _open_tools(browser)
        _sheet_press(browser, LINE["favorites"])        # Favorites only: On
        _pad_press(browser, B)
        favs = _titles(browser)
        assert sorted(favs) == ["Beta Blade", "Gamma Gate"], (
            f"Favorites only did not narrow the wall: {favs}")

        _open_tools(browser)
        _sheet_press(browser, LINE["group"])            # Group: Year
        _pad_press(browser, B)
        assert browser.eval("document.querySelectorAll('#fs-wall .fs-wall-head').length") >= 1, (
            "Group by Year drew no headings")
        assert _titles(browser)[0] in ("Beta Blade", "Gamma Gate")
    finally:
        _set_favorites(browser, ["Beta Blade", "Gamma Gate"], False)


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_bulk_select_acts_on_every_ticked_game(browser, app_url, shell):
    """Pick several, tick three games with A, then Favorite them from the same
    sheet: every ticked game is a favorite on the SERVER, and no other is."""
    _set_favorites(browser, ["Alpha Quest", "Beta Blade", "Gamma Gate"], False)
    try:
        open_couch(browser, app_url, shell, "1920x1080", False)
        _go_place(browser, shell, _wall_dest(shell), "All games")
        _open_tools(browser)
        _sheet_press(browser, LINE["pick"])             # Pick several: On
        _pad_press(browser, B)
        # tick the first three cards: A, Right, A, Right, A
        for i in range(3):
            _pad_press(browser, A)
            if i < 2:
                _pad_press(browser, RIGHT, hold_frames=4)
        ticked = _json(browser, "[...document.querySelectorAll('#fs-wall .fs-card.picked')]"
                       ".map((e) => e.querySelector('.fs-card-cap span').textContent)")
        assert ticked == ["Alpha Quest", "Beta Blade", "Gamma Gate"], f"ticks: {ticked}"

        _open_tools(browser)
        # the ticked lines come after the base ones; find "Favorite them" by its
        # words (a fixed index broke when the Show line was added to the sheet)
        fav_at = browser.eval(
            "[...document.querySelectorAll('#fs-list .fs-list-item')]"
            ".findIndex((e) => e.textContent.includes('Favorite them'))")
        assert fav_at > 0, "the tools sheet has no 'Favorite them' line after ticking"
        _sheet_press(browser, fav_at)
        _frames(browser, 10)
        favs = _favourite_titles(browser)
        assert favs == ["Alpha Quest", "Beta Blade", "Gamma Gate"], (
            f"Favorite them did not act on every ticked game: {favs}")
    finally:
        _set_favorites(browser, ["Alpha Quest", "Beta Blade", "Gamma Gate"], False)


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_a_saved_view_opens_the_wall_it_saved(browser, app_url, shell):
    """A saved view is a place: it opens the games it filtered and in the order
    it saved (here: manual games only, Z to A — Alpha Quest is Steam's)."""
    view_name = f"Manual only {shell}"
    browser.eval("fetch('/api/views', {method: 'POST', headers: {'Content-Type': 'application/json'},"
                 " body: JSON.stringify({name: %s, filter: {v: 1, filter: {providers: ['manual']},"
                 " sort: {by: 'title', dir: -1}}, sort: {}})}).then(r => r.json())"
                 % json.dumps(view_name), await_promise=True)
    view_id = _ajson(browser, "fetch('/api/views').then(r => r.json()).then(vs => "
                     "vs.find(v => v.name === %s).id)" % json.dumps(view_name))
    open_couch(browser, app_url, shell, "1920x1080", False)
    _go_place(browser, shell, f"wall:view:{view_id}", view_name)
    titles = _titles(browser)
    assert titles, f"the saved view opened an empty wall ({view_name})"
    assert "Alpha Quest" not in titles, f"a Steam game leaked into a manual-only view: {titles[:4]}"
    assert titles[0] == "Umbra Union", f"the saved order did not open: {titles[:3]}"


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_collections_page_opens_a_collection_as_a_wall(browser, app_url, shell):
    """Collections is a page in every shell; A on a collection opens its games
    as a sub-wall, and B comes back to the list (not to Home)."""
    open_couch(browser, app_url, shell, "1920x1080", False)
    _go_place(browser, shell, "collections", "Collections")
    assert "collections" in _kinds(browser), f"Collections did not open: {_kinds(browser)}"
    assert browser.eval("!!document.querySelector('#fs-colls .fs-coll-row')"), "no collection rows"
    _pad_press(browser, A)
    _frames(browser, 6)
    kinds = _kinds(browser)
    assert kinds[-1] == "wall" and "collections" in kinds, f"A did not open the collection: {kinds}"
    assert "Alpha Quest" in _titles(browser), "the collection's wall is missing its games"
    _pad_press(browser, B)
    assert _kinds(browser)[-1] == "collections", f"B did not come back to the list: {_kinds(browser)}"
