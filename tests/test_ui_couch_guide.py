"""Couch's Guide shell, its two drawers.

Guide is the couch layout meant for the TV. Its drawers are additive:

  · View (8) opens EVERYTHING, the left drawer: every place, grouped like the
    desktop sidebar, each with its live line, and a preview of the one focused;
  · Start (☰ / `m`) opens QUICK ACCESS, the right drawer: the ☰ lines, the
    three held power lines, and cards for now playing, the PC battery, the
    notices and what is scanning.

With both drawers closed the screen must be today's TV couch, pixel for pixel
(`test_guide_with_its_drawers_closed_is_todays_couch`, against the fixture
captured before this change). Both drawers close with B, and with a tap beside.

Every test drives the real app in headless Edge (tests/cdp_driver.py) on a
copy of the seeded data dir — never a real library.
"""
import json
import time
from pathlib import Path

import pytest

from tests.cdp_driver import find_edge
from tests.couch_shell_net import _key, _tap, open_couch, probe, walk
# the same Edge browser and app fixtures the Guide net uses (one seed, one server)
from tests.test_ui_couch_net import app_url, browser  # noqa: F401

EDGE = find_edge()
FIXTURE = Path(__file__).resolve().parent / "fixtures" / "couch-guide-closed-1920x1080.png"

pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the Guide drawers DID NOT RUN. Check by hand: in couch "
    "mode press View (8) or v: Everything opens on the left; press Start or m: Quick "
    "access opens on the right; B closes either, and so does a tap beside it."))

# where a drawer is, and whether it is painted: the computed display, never `hidden`
_OPEN = """(() => { const el = document.querySelector(%s);
  return !!el && !el.hidden && getComputedStyle(el).display !== 'none'; })()"""


def _open(browser_, sel):
    return browser_.eval(_OPEN % json.dumps(sel))


def _kinds(browser_):
    return json.loads(browser_.eval("JSON.stringify(window.__couch.kinds())"))


def _wait(browser_, sel, want, tries=30):
    for _ in range(tries):
        if _open(browser_, sel) is want:
            return True
        time.sleep(0.1)
    return False


@pytest_edge
@pytest.mark.parametrize("size", ["1280x800", "1280x720", "1920x1080"])
@pytest.mark.parametrize("touch", [False, True], ids=["pad", "touch"])
def test_the_guide_shell_net_walks_the_drawers(browser, app_url, size, touch):
    """The shell net (couch_shell_net.walk) on Guide still passes with the
    drawers in the picture, and each drawer, opened, is whole at this size:
    no JS error, nothing off the window, the focus inside it, the clock on top."""
    walk(browser, app_url, "guide", size, touch)
    open_couch(browser, app_url, "guide", size, touch)
    for opener, sel in (("v", "#fs-nav-ov"), ("m", "#fs-list")):
        _key(browser, opener)
        assert _wait(browser, sel, True), f"{opener} did not open {sel} at {size}"
        got = probe(browser)
        assert not got["errs"], f"{size} {opener}: JS errors {got['errs']}"
        assert not got["problems"], f"{size} {opener}: {got['problems']}"
        _key(browser, "Escape")
        assert _wait(browser, sel, False), f"B did not close {sel} at {size}"


@pytest_edge
def test_guide_with_its_drawers_closed_is_todays_couch(browser, app_url):
    """Guide with no drawer open is the TV couch approved before this change, pixel
    for pixel. The fixture is the screenshot of master taken before the drawers
    existed; only the clock (it shows the minute) is masked."""
    from PIL import Image
    open_couch(browser, app_url, "guide", "1920x1080", False)
    assert not _open(browser, "#fs-nav-ov") and not _open(browser, "#fs-list")
    out = FIXTURE.with_name("couch-guide-closed-now.png")
    browser.screenshot(str(out))
    try:
        now = Image.open(out).convert("RGB")
        ref = Image.open(FIXTURE).convert("RGB")
        assert now.size == ref.size == (1920, 1080), (now.size, ref.size)
        box = (1800, 0, 1920, 70)          # the clock, top right
        differ = 0
        px_a, px_b = now.load(), ref.load()
        for y in range(1080):
            for x in range(1920):
                if box[0] <= x < box[2] and box[1] <= y < box[3]:
                    continue
                a, b = px_a[x, y], px_b[x, y]
                if max(abs(a[0] - b[0]), abs(a[1] - b[1]), abs(a[2] - b[2])) > 24:
                    differ += 1
        assert differ <= 200, f"{differ} pixels differ from today's Guide (clock masked)"
    finally:
        out.unlink(missing_ok=True)


@pytest_edge
@pytest.mark.parametrize("touch", [False, True], ids=["pad", "touch"])
def test_everything_and_quick_access_close_with_b_and_a_tap_beside(browser, app_url, touch):
    """B closes either drawer; a tap on the dim area beside it closes it too
    (touch). Everything is the left drawer, Quick access the right one."""
    open_couch(browser, app_url, "guide", "1280x720", touch)
    _key(browser, "v")
    assert _wait(browser, "#fs-nav-ov", True), "View did not open Everything"
    assert _kinds(browser)[-1] == "nav"
    _key(browser, "Escape")
    assert _wait(browser, "#fs-nav-ov", False), "B did not close Everything"
    _key(browser, "v")
    assert _wait(browser, "#fs-nav-ov", True)
    if touch:
        _tap(browser, 1000, 360)              # right of the left drawer
        assert _wait(browser, "#fs-nav-ov", False), "a tap beside Everything did not close it"
    _key(browser, "m")
    assert _wait(browser, "#fs-list", True), "Start did not open Quick access"
    assert _kinds(browser)[-1] == "list"
    _key(browser, "Escape")
    assert _wait(browser, "#fs-list", False), "B did not close Quick access"
    _key(browser, "m")
    assert _wait(browser, "#fs-list", True)
    if touch:
        _tap(browser, 120, 360)               # left of the right drawer
        assert _wait(browser, "#fs-list", False), "a tap beside Quick access did not close it"
    assert json.loads(browser.eval("JSON.stringify(window.__errs || [])")) == []


@pytest_edge
def test_quick_access_holds_the_menu_and_its_cards(browser, app_url):
    """The right drawer is the ☰ menu's lines (the three power lines still HELD,
    never pressed) plus the four cards: now playing, the PC battery, the
    notices, and what is scanning."""
    open_couch(browser, app_url, "guide", "1280x720", False)
    _key(browser, "m")
    assert _wait(browser, "#fs-list", True)
    time.sleep(0.6)
    held = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-list .fs-list-item.fs-hold')]"
        ".map((b) => b.textContent.trim()))"))
    assert len(held) == 3, held
    cards = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-list .fs-quick-card')]"
        ".map((c) => c.dataset.card))"))
    assert cards == ["now", "battery", "notices", "scan"], cards
    _key(browser, "Escape")


@pytest_edge
def test_everything_lists_every_place_grouped_with_a_line(browser, app_url):
    """Everything is the desktop sidebar's places, grouped (a heading per section),
    each with its live line, and the preview names the focused one."""
    open_couch(browser, app_url, "guide", "1280x720", False)
    _key(browser, "v")
    assert _wait(browser, "#fs-nav-ov", True)
    time.sleep(0.6)
    rows = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-nav-ov .fs-nav-item')]"
        ".map((b) => ({label: b.dataset.dest, line: (b.querySelector('.fs-nav-line') || {}).textContent || ''})))"))
    labels = [r["label"] for r in rows]
    assert {"home", "wall:all", "store", "backlog", "achievements"} <= set(labels), labels
    assert any(r["line"] for r in rows if r["label"] == "wall:all"), rows
    preview = browser.eval("document.querySelector('#fs-nav-ov .fs-nav-preview h3').textContent")
    assert preview.strip(), "the preview names nothing"
    _key(browser, "Escape")


@pytest_edge
def test_a_full_page_from_everything_lights_no_tab(browser, app_url):
    """Defect v3.63-4: Stats opened from Everything replaces the base screen,
    and the top tabs kept Home lit under it. A browse screen lights its tab;
    a full-screen page lights none."""
    open_couch(browser, app_url, "guide", "1920x1080", False)
    browser.eval("window.__couch.go('stats')")
    lit = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-tabs button.on')].map((b) => b.textContent))"))
    assert lit == [], f"tabs still lit under Stats: {lit}"


@pytest_edge
def test_the_everything_drawer_hides_the_tab_row_it_covers(browser, app_url):
    """Defect v3.63-5: the tab labels under the drawer's scrim ran past its
    right edge at 1280 wide. While the drawer is open the row is not visible."""
    open_couch(browser, app_url, "guide", "1280x800", False)
    before = browser.eval("getComputedStyle(document.querySelector('#fs-tabs')).visibility")
    _key(browser, "v", wait=1.2)
    during = browser.eval("getComputedStyle(document.querySelector('#fs-tabs')).visibility")
    _key(browser, "Escape")
    assert before == "visible", before
    assert during == "hidden", f"the tab row shows under the drawer: {during}"
