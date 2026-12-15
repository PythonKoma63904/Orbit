"""The Shelf on the couch wall.

The couch wall can draw the Shelf instead of its cover grid. The choice is
`display.couch.wall_view` (`cards` default | `shelf`), and the style the Shelf
draws is `display.couch.shelf_style` (glide default | orbit | spines). Both are
read by pages/wall.js in all three layouts (Rail, Bands, Guide). The shell,
the stage stack and the button map do not change: LB/RB, B and A are the
wall's own, and the Shelf adds no flag beside the stack.

Each test drives the real couch in headless Edge (tests/couch_shell_net.py),
on a seed that is big enough to overflow a shelf (tests/test_ui_couch.py).
"""
import json
import pathlib
import re
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import COUCH_SIZES, _frames, _key, open_couch, probe
from tests.test_ui_couch import _seed, _seed_couch_extras, _set_couch_pref

EDGE = find_edge()
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch Shelf DID NOT RUN. Check by hand: couch mode, "
    "the tools sheet's Show as: Shelf, Left and Right move one cover, A opens, B goes back."))

LAYOUTS = ("rail", "bands", "guide")
STYLES = ("glide", "orbit", "spines")
SIZES = ["1280x800", "1280x720", "1920x1080", "1536x864", "1707x1067"]
WALL = pathlib.Path(__file__).resolve().parents[1] / "app" / "web" / "js" / "couch" / "pages" / "wall.js"


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchshelf")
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


def _open_shelf(browser, app_url, layout, style, size="1920x1080", touch=False):
    """Couch in `layout`, the wall on the Shelf in `style`, the wall on stage."""
    open_couch(browser, app_url, layout, size, touch)
    _set_couch_pref(browser, "wall_view", "shelf")
    _set_couch_pref(browser, "shelf_style", style)
    open_couch(browser, app_url, layout, size, touch)     # couch reads its prefs on load
    browser.eval("window.__couch.go('wall:all')")
    _frames(browser)
    assert _json(browser, "window.__couch.kinds()")[-1] == "wall", (
        f"the wall is not on stage: {browser.eval('window.__couch.kinds()')}")


def _lit_gid(browser):
    return browser.eval("(() => { const e = document.querySelector('#fs-stage .shelf-cover.is-lit');"
                        " return e ? e.dataset.gid : null; })()")


def _cover_rects(browser):
    return _json(browser, "[...document.querySelectorAll('#fs-stage .shelf-cover')].map((e) => {"
                 " const r = e.getBoundingClientRect(); return [e.dataset.gid, Math.round(r.left * 10) / 10,"
                 " Math.round(r.top * 10) / 10, Math.round(r.width * 10) / 10, Math.round(r.height * 10) / 10]; })")


def _rect(browser, sel):
    return _json(browser, "(() => { const e = document.querySelector(" + json.dumps(sel) + ");"
                 " if (!e) return null; const r = e.getBoundingClientRect();"
                 " return [r.left, r.top, r.width, r.height]; })()")


@pytest_edge
def test_couch_wall_draws_the_shelf_in_every_layout(browser, app_url):
    """With wall_view = shelf, the wall draws the Shelf of the chosen style in
    Rail, Bands and Guide alike, and no cover card is drawn."""
    for layout in LAYOUTS:
        for style in STYLES:
            _open_shelf(browser, app_url, layout, style)
            drawn = _json(browser, "(() => ({ covers: document.querySelectorAll('#fs-stage .shelf-cover').length,"
                          " cards: document.querySelectorAll('#fs-stage .fs-card').length,"
                          " style: (document.querySelector('#fs-stage [data-style]') || {}).dataset?.style || null }))()")
            assert drawn["covers"] > 0, f"{layout}/{style}: no Shelf covers drawn"
            assert drawn["cards"] == 0, f"{layout}/{style}: the cover grid was drawn too"
            assert drawn["style"] == style, f"{layout}/{style}: the Shelf drew {drawn['style']!r}"


def test_the_shelf_adds_no_flag_beside_the_stack():
    """Source guard: wall.js keeps its state on the stage stack or in the module,
    never as a new true/false property on an entry or a screen (the
    couch stage stack). The Shelf's focus is the engine's, read through a
    getter, not a flag."""
    src = WALL.read_text(encoding="utf-8")
    flags = re.findall(r"\.\w+\s*=\s*(?:true|false)\b", src)
    assert flags == [], f"wall.js writes a boolean onto something: {flags}"
    assert not re.search(r"stack\.(?:push|open|tab)\(\{[^}]*\b(?:shelf|wallView)\w*\s*:\s*(?:true|false)", src)


@pytest_edge
def test_pad_left_right_moves_focus_and_b_still_goes_back(browser, app_url):
    """Left and Right move the lit cover one game each way, the pad's Left at the
    first game is the page's edge, A opens the game's overlay, and B goes back
    under it to the Shelf with the same game under focus."""
    _open_shelf(browser, app_url, "rail", "glide")
    first = _lit_gid(browser)
    assert first is not None, "no cover is lit: nothing has focus"
    _key(browser, "ArrowRight")
    second = _lit_gid(browser)
    assert second is not None and second != first, f"Right did not move focus: {first} -> {second}"
    _key(browser, "ArrowLeft")
    assert _lit_gid(browser) == first, "Left did not move focus back"
    _key(browser, "Enter")
    assert "overlay" in _json(browser, "window.__couch.kinds()"), "A did not open the game"
    _key(browser, "Escape")
    kinds = _json(browser, "window.__couch.kinds()")
    assert kinds[-1] == "wall", f"B did not go back to the Shelf: {kinds}"
    assert _lit_gid(browser) == first, "B came back to a different game"


@pytest_edge
def test_couch_shelf_is_the_same_with_and_without_touch(browser, app_url):
    """The touch style may not move a Shelf cover: the rectangles are the
    same with the `touch` class on the couch and off."""
    _open_shelf(browser, app_url, "rail", "glide", touch=False)
    pad = _cover_rects(browser)
    assert pad, "no Shelf covers to compare"
    _open_shelf(browser, app_url, "rail", "glide", touch=True)
    assert browser.eval("!!document.querySelector('.fs2.touch')"), "touch was not switched on"
    touch = _cover_rects(browser)
    assert touch == pad, "touch moved a Shelf cover"


@pytest_edge
def test_a_shelf_style_never_changes_the_clock_or_battery_position(browser, app_url):
    """The shell's clock (and the battery beside it) sit in the same place
    whichever style the Shelf draws."""
    rects = {}
    for style in STYLES:
        _open_shelf(browser, app_url, "rail", style)
        assert browser.eval("document.querySelectorAll('#fs-stage .shelf-cover').length") > 0, (
            f"the Shelf did not draw in {style}")
        rects[style] = (_rect(browser, "#fs-clock"), _rect(browser, "#fs-batt"))
    assert rects["glide"][0] is not None, "no clock on the couch"
    assert rects["orbit"] == rects["glide"] and rects["spines"] == rects["glide"], rects


@pytest_edge
@pytest.mark.parametrize("size", SIZES)
def test_every_couch_size_fits_each_style(browser, app_url, size):
    """At each couch size every style is whole: the couch's own probe finds no
    problem (sideways scroll, the action bar, the clock, the focus), and the lit
    cover lies inside the window."""
    for layout in ("rail", "guide"):
        for style in STYLES:
            _open_shelf(browser, app_url, layout, style, size=size)
            state = probe(browser)
            assert state["problems"] == [], f"{layout}/{style} at {size}: {state['problems']}"
            # the stage is the window the Shelf draws in: the lit cover must sit inside it
            stage = _rect(browser, "#fs-stage")
            lit = _rect(browser, "#fs-stage .shelf-cover.is-lit")
            assert lit is not None, f"{layout}/{style} at {size}: no lit cover"
            sl, st, sw, sh = stage
            left, top, cw, ch = lit
            assert left >= sl - 1 and top >= st - 1 and left + cw <= sl + sw + 1 and top + ch <= st + sh + 1, (
                f"{layout}/{style} at {size}: the lit cover leaves the stage {stage}: {lit}")


@pytest_edge
def test_the_shelf_offers_no_pick_several_line(browser, app_url):
    """The Shelf has no ticks (A opens a cover there), so its Tools sheet does
    not offer Pick several at all; the covers wall still does."""
    from tests.test_ui_couch import _pad_press
    from tests.couch_shell_net import _frames as frames
    _open_shelf(browser, app_url, "rail", "glide")
    _pad_press(browser, 7)                                       # RT: the Tools sheet
    frames(browser, 4)
    labels = _json(browser, "[...document.querySelectorAll('#fs-list .fs-list-item')]"
                   ".map((e) => e.textContent)")
    assert labels, "the Tools sheet did not open on the Shelf"
    assert not [t for t in labels if "Pick several" in t], (
        f"the Shelf offers a pick line it cannot honour: {labels}")
    assert any("Show: Shelf" in t for t in labels), labels
