"""Couch's Rail shell — the default layout.

Rail is an icon rail in the desktop sidebar's order, a labelled panel that
folds out over it (View, or Left at a page's left edge), page tabs in the
header on LB/RB, the clock and battery at the rail's foot and the orbit mark
at its top. The walk net (tests/couch_shell_net.py) is the shared proof that
every destination Rail reaches is whole and that B lands where it should.

Rail is a shipped shell (shells/index.js READY). These suites pin it in their
seed with pin_layout, and open_couch writes `display.couch.layout` per test.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import _frames, _key, open_couch, walk
from tests.test_ui_couch import _seed, _seed_couch_extras, pin_layout

EDGE = find_edge()
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the Rail net DID NOT RUN. Check by hand: couch mode in "
    "Rail, press View, Left at the wall's left edge, B closes the panel, every place "
    "in the rail opens its page."))


def _give_art(data_dir):
    """The attract slideshow shows only games with a background picture, and the
    couch seed has none. Four games get one (the file need not exist: the slide
    is what the clock test measures), so the screensaver can start here."""
    from app import db
    conn = db.connect(data_dir / "library.db")
    conn.execute("UPDATE games SET background_path = 'backgrounds/rail.jpg'"
                 " WHERE id IN (SELECT id FROM games ORDER BY id LIMIT 4)")
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchrail")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    _give_art(data_dir)
    pin_layout(data_dir, "rail")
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


def _display(browser, sel):
    """The computed display of the first element matching `sel`.
    assert on computed display, never on the element merely existing."""
    return browser.eval(
        f"(() => {{ const e = document.querySelector({json.dumps(sel)});"
        " return e ? getComputedStyle(e).display : 'missing'; })()")


@pytest_edge
@pytest.mark.parametrize("size", ["1280x800", "1280x720", "1920x1080", "1536x864", "1707x1067"])
@pytest.mark.parametrize("touch", [False, True], ids=["pad", "touch"])
def test_the_rail_shell_net(browser, app_url, size, touch):
    """Every destination Rail reaches is whole at every couch size, by pad and
    by touch, and B lands on the kind under it (tests/couch_shell_net.py)."""
    walked = walk(browser, app_url, "rail", size, touch)
    for dest in ("home", "store", "wall:all", "wall:favorites", "achievements",
                 "genres", "search", "menu", "overlay", "game"):
        assert dest in walked, f"the walk never reached {dest}: {walked}"


@pytest_edge
def test_a_stored_layout_draws_its_shell(browser, app_url):
    """The layout stored in `display.couch.layout` is the shell that draws. A
    value no shell answers to draws Guide, the approved TV couch (shellFor)."""
    for layout, shell in (("rail", "rail"), ("bands", "bands"),
                          ("guide", "guide"), ("nonsense", "guide")):
        open_couch(browser, app_url, layout, "1920x1080", False)
        got = browser.eval("window.__couch.shell()")
        assert got == shell, f"layout {layout!r} drew {got!r}, want {shell!r}"


@pytest_edge
def test_view_and_the_left_edge_open_the_panel_and_b_closes_it(browser, app_url):
    """View (`v` here) and Left at the wall's left edge open the labelled panel
    as the `nav` layer; B closes it and leaves the wall under it as it was."""
    open_couch(browser, app_url, "rail", "1920x1080", False)
    assert browser.eval("window.__couch.shell()") == "rail"
    browser.eval("window.__couch.go('wall:all')")
    _frames(browser)
    assert _display(browser, "#fs-panel") == "none", "the panel is open before anyone asked"

    # Left at the wall's first card is the page's left edge: the panel opens
    _key(browser, "ArrowLeft")
    assert "nav" in browser.eval("window.__couch.kinds()"), (
        f"Left at the left edge did not open the panel: {browser.eval('window.__couch.kinds()')}")
    assert _display(browser, "#fs-panel") != "none"

    # B closes it, back to the wall, and the panel is hidden again
    _key(browser, "Escape")
    assert "nav" not in browser.eval("window.__couch.kinds()")
    assert browser.eval("window.__couch.kinds()")[-1] == "wall"
    assert _display(browser, "#fs-panel") == "none"

    # View opens it from anywhere the stage is, and View again closes it
    _key(browser, "v")
    assert "nav" in browser.eval("window.__couch.kinds()")
    assert _display(browser, "#fs-panel") != "none"
    _key(browser, "v")
    assert "nav" not in browser.eval("window.__couch.kinds()")
    assert _display(browser, "#fs-panel") == "none"


@pytest_edge
def test_the_rail_and_the_panel_list_the_same_places(browser, app_url):
    """The icon rail and the labelled panel are two projections of ONE list
    (couch-nav-derive.destinations): every pinned place on the rail is a row of
    the panel's main section, every panel row is a place the shell can go to,
    and the All games count is the library's own."""
    open_couch(browser, app_url, "rail", "1920x1080", False)
    _key(browser, "v")          # the panel's rows are drawn when it opens
    rail = _json(browser, "[...document.querySelectorAll('#fs-rail-list [data-rail]')]"
                 ".map((e) => e.dataset.rail)")
    panel_main = _json(browser, "[...document.querySelectorAll('#fs-panel [data-nav][data-main]')]"
                       ".map((e) => e.dataset.nav)")
    panel_all = _json(browser, "[...document.querySelectorAll('#fs-panel [data-nav]')]"
                      ".map((e) => e.dataset.nav)")
    dests = _json(browser, "window.__couch.dests()")

    assert rail, "the rail shows no places"
    # Settings is a pinned rail place in the derive's unheaded "pages" section,
    # which the panel draws as flat rows beside Main: every rail icon is a panel
    # row, and every Main row is a rail icon.
    assert set(rail) <= set(panel_all), (
        f"the rail shows places the panel does not list: {sorted(set(rail) - set(panel_all))}")
    assert set(panel_main) <= set(rail), (
        f"the panel's main section has rows the rail lacks: {sorted(set(panel_main) - set(rail))}")
    assert set(panel_all) <= set(dests), (
        f"the panel lists places the shell cannot go to: {sorted(set(panel_all) - set(dests))}")
    assert set(rail) <= set(dests)

    counts = json.loads(browser.eval(
        "(async () => { const g = await (await fetch('/api/games')).json();"
        " const row = document.querySelector('#fs-panel [data-nav=\"wall:all\"] .fs-prow-count');"
        " return JSON.stringify([row ? row.textContent.trim() : null, String(g.length)]); })()",
        await_promise=True))
    shown, real = counts
    assert shown == real, f"All games shows {shown}, the library has {real}"
    _key(browser, "Escape")


_CLOCK_ON = """(sel) => { const c = document.querySelector('#fs-clock').getBoundingClientRect();
  const hits = [...document.querySelectorAll(sel)].filter((e) => e.getClientRects().length);
  return hits.map((e) => { const r = e.getBoundingClientRect();
    return !(c.right <= r.left || c.left >= r.right || c.bottom <= r.top || c.top >= r.bottom); }); }"""


def _top_right(browser, size, layer):
    """The clock sits in the window's top-right corner, not in the rail's (the
    rail is the clock's own parent, so an unpositioned clock lands bottom-left
    or, positioned against the rail, top-left under the touch Back pill)."""
    box = _json(browser, "(() => { const c = document.querySelector('#fs-clock').getBoundingClientRect();"
                " return [c.left, c.top, c.right, innerWidth]; })()")
    left, top, right, width = box
    assert left > width / 2 and abs(right - (width - 40)) <= 3 and top < 40, (
        f"{size}: under {layer} the clock is at {box}, not the top-right corner")


@pytest_edge
@pytest.mark.parametrize("size", ["1280x720", "1280x800", "1920x1080"])
def test_the_rail_clock_never_lands_on_a_full_layer(browser, app_url, size):
    """Rail's clock lives in the rail's foot, bottom-left. An overlay (the game
    page's bar: facts at 64px) and the attract slideshow (its logo, bottom-left)
    cover the whole window, the rail included, so the clock painted ON their
    text: 3px of the facts' first letter and the CELESTE logo at 720 tall
    (sweep, 2026-12-15). While either layer is up the clock takes the top-right
    corner, where Guide and Bands keep it, and it is clear of the text there."""
    open_couch(browser, app_url, "rail", size, False)
    browser.eval("window.__couch.go('home')")
    _frames(browser)
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("window.__couch.go('overlay')")
    time.sleep(0.8)
    _frames(browser)
    assert _json(browser, "window.__couch.kinds().slice(-1)[0]") == "overlay"
    facts = _json(browser, f"({_CLOCK_ON})('.fs-ov-facts, .fs-ov-play')")
    assert facts and not any(facts), f"{size}: the clock is on the game page's text {facts}"
    _top_right(browser, size, "the game page")

    # the attract slideshow: the screensaver's logo sits where the rail's clock does
    browser.eval("fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},"
                 " body: JSON.stringify({display: {couch: {attractIdleMins: 0.001}}})}).then(() => true)",
                 await_promise=True)
    try:
        open_couch(browser, app_url, "rail", size, False)
        deadline = time.time() + 12
        while time.time() < deadline and not browser.eval(
                "!!document.querySelector('.fs-attract .fs-att-slide')"):
            time.sleep(0.2)
        assert browser.eval("!!document.querySelector('.fs-attract .fs-att-slide')"), \
            f"{size}: the attract slideshow never started"
        art = _json(browser, f"({_CLOCK_ON})('.fs-att-logo, .fs-att-title')")
        assert art and not any(art), f"{size}: the clock is on the attract logo {art}"
        _top_right(browser, size, "the attract slideshow")
    finally:
        browser.eval("fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},"
                     " body: JSON.stringify({display: {couch: {attractIdleMins: 4}}})}).then(() => true)",
                     await_promise=True)
