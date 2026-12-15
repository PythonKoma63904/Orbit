"""The top bar (topbar-nav): one slim bar across the top holds every place the
rail holds, when Settings → Appearance → Navigation says "Top bar".

Driven in real headless Edge (tests/cdp_driver.py) against a server on a
throwaway copy of the seeded library — never the user's real one. What is asserted:

  * the default is the rail, and the bar is not on screen;
  * the bar lists every place the rail lists (labels, group captions, and the
    tools by their own names), read by opening every dropdown;
  * every place opens its own route;
  * at 1024 wide the places that do not fit fold into More ▾, and More lists
    every one of them — none vanishes silently;
  * switching back restores the rail exactly as it was (same width, same rows);
  * nothing overflows sideways at any size in the grid;
  * no JS error on any of it.

If headless Edge is missing this suite SKIPS LOUDLY — the reason tells the user
what to check by hand.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_ui_couch import _add_second_store_copy, _seed, _seed_couch_extras

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the top bar suite DID NOT RUN. Check by hand: "
    "Settings → Appearance → Navigation → Top bar puts every place along the "
    "top, each place opens its page, More ▾ holds what does not fit at 1024 "
    "wide, and switching back brings the sidebar back as it was."))

# Javascript that reads the bar's own list: its inline places, every opened
# dropdown's rows and headings, More's rows, and the tools' names. Dropdowns are
# opened with a click and closed with Escape, exactly as a person would.
_BAR_NAMES = r"""
(async () => {
  const wait = (ms) => new Promise((r) => setTimeout(r, ms));
  const out = new Set();
  const text = (el) => (el.textContent || '').replace(/\s+/g, ' ').trim();
  for (const el of document.querySelectorAll('#navbar-places .nb-place')) {
    out.add(text(el));
  }
  for (const el of document.querySelectorAll('#navbar-tools [aria-label]')) {
    out.add(el.getAttribute('aria-label'));
  }
  out.add(text(document.getElementById('navbar-add')));
  const more = document.getElementById('navbar-more');
  const openers = [...document.querySelectorAll('#navbar-places .nb-place[aria-haspopup]')];
  if (!more.hidden) openers.push(more);
  for (const b of openers) {
    b.click();
    await wait(40);
    for (const el of document.querySelectorAll('.nb-menu .nb-row-label, .nb-menu .ctx-sub, .nb-menu [role=menuitem] span')) {
      out.add(text(el));
    }
    document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
    await wait(20);
  }
  return [...out];
})()
"""

_RAIL_NAMES = r"""
[...new Set([
  ...[...document.querySelectorAll('#nav .nav-item .nav-label')].map((e) => e.textContent.trim()),
  ...[...document.querySelectorAll('#nav .nav-folder-label')].map((e) => e.textContent.trim()),
  ...[...document.querySelectorAll('#sidebar-footer .nav-item')].map((e) => e.textContent.trim()),
])]
"""


def _wait(browser, expr, timeout=20.0):
    end = time.time() + timeout
    while time.time() < end:
        try:
            if browser.eval(expr):
                return
        except RuntimeError:
            pass
        time.sleep(0.2)
    raise AssertionError(f"timed out waiting for: {expr}")


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    """The real app on a throwaway data dir, every fetcher stubbed empty."""
    from waitress.server import create_server

    from app.server import create_app
    from tests.wallpaper_fake import FakeDesktop

    data_dir = tmp_path_factory.mktemp("topbardata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["WALLPAPER_DESKTOP"] = FakeDesktop()
    _seed(data_dir)
    _seed_couch_extras(data_dir)   # a franchise: the Collections dropdown has rows
    # one game on two stores: All games counts it once, so the bar's search
    # placeholder must too (a raw row count can run well above the number of games)
    _add_second_store_copy(data_dir)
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


def _open(browser, app_url, route):
    browser.goto(f"{app_url}/{route}")
    _wait(browser, "!!document.querySelector('#nav .nav-item')"
          " && document.querySelectorAll('#navbar-places .nb-place').length > 0")


def _set_nav_style(browser, app_url, style):
    """Choose the navigation through the real Settings control, then wait until
    the page has applied it."""
    _open(browser, app_url, "#/settings/appearance")
    # wait and set in ONE page-side step: the Settings view re-renders as it
    # settles, so a select found by one call can be gone by the next
    browser.eval(
        "(async () => { for (let i = 0; i < 100; i++) {"
        " const s = document.getElementById('nav-style');"
        f" if (s) {{ s.value = '{style}'; s.dispatchEvent(new Event('change')); return s.value; }}"
        " await new Promise((r) => setTimeout(r, 100)); }"
        " throw new Error('the Navigation control never drew'); })()", await_promise=True)
    _wait(browser, f"document.documentElement.getAttribute('data-nav') === '{style}'")


# The bar measures itself in a ResizeObserver, a frame after the window changed,
# so a check that runs at once reads the layout BEFORE the fold — the first
# probe of this suite saw 104px of overflow at 1600 that settled to zero a
# frame later. Every size is therefore waited for, never slept for.
_SETTLED = ("(() => { const r = document.getElementById('navbar-places');"
            " return r.scrollWidth <= r.clientWidth + 1; })()")


def _shown(browser, sel):
    """True when the element is on screen (computed display, never the attribute)."""
    return browser.eval(
        f"(() => {{ const e = document.querySelector({json.dumps(sel)});"
        " return !!e && getComputedStyle(e).display !== 'none'; })()")


def test_the_default_is_the_rail_and_the_bar_is_not_on_screen(browser, app_url):
    _open(browser, app_url, "#/library")
    assert browser.eval("document.documentElement.getAttribute('data-nav')") == "sidebar"
    assert _shown(browser, "#sidebar"), "the rail is the default and must be on screen"
    assert not _shown(browser, "#navbar"), "the bar is off until the user chooses it"
    assert browser.eval("window.__errs") == []


def test_the_bar_lists_every_place_the_rail_lists(browser, app_url):
    _set_nav_style(browser, app_url, "topbar")
    _open(browser, app_url, "#/library")
    assert _shown(browser, "#navbar") and not _shown(browser, "#sidebar")
    bar = set(browser.eval(_BAR_NAMES, await_promise=True))
    rail = browser.eval(_RAIL_NAMES)
    assert rail, "the seeded library must give the rail some places"
    # the rail's "Hidden" caption is the bar's "Hidden games" row inside Library
    # ▾, and the rail's "Fullscreen" row is the bar's "Couch mode" tool
    renamed = {"Fullscreen": "Couch mode", "Hidden": "Hidden games"}
    missing = [n for n in rail if n not in bar and renamed.get(n) not in bar]
    assert not missing, f"the bar does not list: {missing}"
    assert browser.eval("window.__errs") == []


def test_every_place_opens_its_route(browser, app_url):
    _set_nav_style(browser, app_url, "topbar")
    _open(browser, app_url, "#/library")
    expect = {"home": "#/", "store": "#/store", "backlog": "#/backlog",
              "wishlist": "#/wishlist", "stats": "#/stats"}
    for place, hash_ in expect.items():
        browser.eval(f"document.querySelector('#navbar-places [data-place=\"{place}\"]').click()")
        _wait(browser, f"location.hash === '{hash_}'")
    # the tools are links to their own pages
    for label, hash_ in (("Achievements", "#/achievements"), ("Wallpaper", "#/wallpaper"),
                         ("Settings", "#/settings")):
        href = browser.eval(
            f"document.querySelector('#navbar-tools [aria-label=\"{label}\"]').getAttribute('href')")
        assert href == hash_
    # Library ▾ opens its shelves: All games is the library page
    browser.eval("document.querySelector('#navbar-places [data-place=\"library\"]').click()")
    _wait(browser, "!!document.querySelector('.nb-menu')")
    browser.eval("[...document.querySelectorAll('.nb-menu .nb-row')]"
                 ".find((b) => b.textContent.includes('All games')).click()")
    _wait(browser, "location.hash === '#/library'")
    # Collections ▾ opens a collection, by its row
    _open(browser, app_url, "#/library")
    browser.eval("document.querySelector('#navbar-places [data-place=\"collections\"]').click()")
    _wait(browser, "!!document.querySelector('.nb-menu .nb-row')")
    browser.eval("document.querySelector('.nb-menu .nb-row').click()")
    _wait(browser, "location.hash.startsWith('#/collection/')")
    assert browser.eval("window.__errs") == []


def test_more_catches_what_does_not_fit_at_1024(browser, app_url):
    _set_nav_style(browser, app_url, "topbar")
    _open(browser, app_url, "#/library")
    browser.resize(1024, 720)
    # folded means: some place is hidden, and the row has settled to fit
    _wait(browser, "[...document.querySelectorAll('#navbar-places .nb-place')]"
          ".some((e) => e.hidden) && " + _SETTLED)
    shown = browser.eval(
        "[...document.querySelectorAll('#navbar-places .nb-place')]"
        ".filter((e) => !e.hidden).map((e) => e.dataset.place)")
    folded = browser.eval(
        "[...document.querySelectorAll('#navbar-places .nb-place')]"
        ".filter((e) => e.hidden).map((e) => e.textContent.trim())")
    assert folded, "at 1024 wide some places must fold into More"
    # what is inline fits: the row does not overflow and does not run under the tools
    fits = browser.eval(
        "(() => { const r = document.getElementById('navbar-places');"
        " const t = document.getElementById('navbar-tools');"
        " return r.scrollWidth <= r.clientWidth + 1"
        " && r.getBoundingClientRect().right <= t.getBoundingClientRect().left + 1; })()")
    assert fits, f"the inline places overflow at 1024 (shown: {shown})"
    # More lists every folded place, under its own name
    browser.eval("document.getElementById('navbar-more').click()")
    _wait(browser, "!!document.querySelector('.nb-menu')")
    more = browser.eval(
        "[...document.querySelectorAll('.nb-menu .ctx-sub, .nb-menu .nb-row-label')]"
        ".map((e) => e.textContent.trim())")
    nothing = [f for f in folded if f not in more]
    assert not nothing, f"More does not list: {nothing} (More shows {more})"
    browser.eval("document.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }))")
    assert browser.eval("window.__errs") == []
    browser.resize(1440, 900)


def test_switching_back_restores_the_rail_as_it_was(browser, app_url):
    _set_nav_style(browser, app_url, "sidebar")
    _open(browser, app_url, "#/library")
    before = browser.eval(
        "({ w: document.getElementById('sidebar').getBoundingClientRect().width,"
        "   rows: document.querySelectorAll('#nav .nav-item').length })")
    _set_nav_style(browser, app_url, "topbar")
    assert not _shown(browser, "#sidebar")
    # the content gets the whole width: the view starts at the window's left edge
    left = browser.eval("document.getElementById('view').getBoundingClientRect().left")
    assert left == 0, f"the page must take the full width, starts at {left}"
    _set_nav_style(browser, app_url, "sidebar")
    _open(browser, app_url, "#/library")
    after = browser.eval(
        "({ w: document.getElementById('sidebar').getBoundingClientRect().width,"
        "   rows: document.querySelectorAll('#nav .nav-item').length })")
    assert _shown(browser, "#sidebar") and not _shown(browser, "#navbar")
    assert after == before, f"the rail changed: {before} -> {after}"
    assert browser.eval("window.__errs") == []


GRID = [(w, h) for w in (1920, 1600, 1440, 1280, 1024) for h in (1080, 900, 800, 720)]


def test_nothing_overflows_sideways_at_any_size(browser, app_url):
    _set_nav_style(browser, app_url, "topbar")
    _open(browser, app_url, "#/library")
    problems = []
    for w, h in GRID:
        browser.resize(w, h)
        _wait(browser, _SETTLED, timeout=5.0)
        got = browser.eval(
            "(() => { const bar = document.getElementById('navbar');"
            " const r = document.getElementById('navbar-places');"
            " return { page: document.documentElement.scrollWidth - innerWidth,"
            "   bar: bar.scrollWidth - bar.clientWidth,"
            "   places: r.scrollWidth - r.clientWidth,"
            "   barH: bar.getBoundingClientRect().height,"
            "   visible: [...r.children].filter((e) => !e.hidden).length"
            "     + (document.getElementById('navbar-more').hidden ? 0 : 1),"
            "   total: r.children.length }; })()")
        if got["page"] > 0 or got["bar"] > 0 or got["places"] > 1:
            problems.append((w, h, got))
        if got["barH"] != 56:
            problems.append((w, h, "bar height", got["barH"]))
        if got["visible"] < 1:
            problems.append((w, h, "no place shown"))
    browser.resize(1440, 900)
    assert not problems, problems
    assert browser.eval("window.__errs") == []


def test_the_default_setting_is_the_sidebar():
    from app.config import DEFAULT_SETTINGS
    assert DEFAULT_SETTINGS["display"]["nav_style"] == "sidebar"


def test_the_search_placeholder_counts_what_all_games_counts(browser, app_url):
    """One question, one count: the bar's "Search your N games" is the number the
    All games row shows (the merged pool), not the raw row count."""
    _set_nav_style(browser, app_url, "topbar")
    _open(browser, app_url, "#/library")
    _wait(browser, "document.querySelector('#navbar-search .nb-search-ph')?.textContent.startsWith('Search your')")
    placeholder = browser.eval("document.querySelector('#navbar-search .nb-search-ph').textContent")
    all_games = browser.eval(
        "[...document.querySelectorAll('#nav .nav-item')]"
        ".find((e) => e.querySelector('.nav-label')?.textContent.trim() === 'All games')"
        "?.querySelector('.nav-count')?.textContent.trim()")
    assert all_games, "the rail has no All games row with a count"
    assert placeholder == f"Search your {all_games} games", (
        f"placeholder says {placeholder!r}, All games says {all_games}")
    assert browser.eval("window.__errs") == []
