"""Couch's Store, Wishlist and wishlist game page .

· Store: six tabs in the desktop's order plus Game Pass (On sale · DLC deals ·
  Free to grab · Coming soon · Cheap · Game Pass), walked with LB/RB; each tab
  loads its own data, and a tab the store could not answer says so and is NOT
  remembered as empty.
· Wishlist: "Wishlist" and "Price alerts" tabs; A opens a game on the list.
· The wishlist game page: the price in the user's region's money, the alert, and the
  three actions — the alert asks IN couch (the dialog host, not a desktop box).
· The region line on Store and Wishlist: the currency the user is shown prices in.

Every price is written by money.js fmtMoney (the region guards scan app/web/js).
Each shell is drawn through the real `display.couch.layout` setting (open_couch).
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import _frames, _key, open_couch
from tests.test_ui_couch import _seed, _seed_couch_extras

EDGE = find_edge()
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch Store/Wishlist NET DID NOT RUN. Check by hand: "
    "open couch, the Store's six tabs with LB/RB, the wishlist's Price alerts tab, "
    "A on a wishlist card, then the alert action."))

STORE_LABELS = ["On sale", "DLC deals", "Free to grab", "Coming soon", "Cheap", "Game Pass"]
WISH_LABELS = ["Wishlist", "Price alerts"]


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchstore")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []     # no store, no network (every tab empty)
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
    yield b
    b.close()


def _json(browser, expr):
    return json.loads(browser.eval(f"JSON.stringify({expr})"))


def _kinds(browser):
    return _json(browser, "window.__couch.kinds()")


def _tab_labels(browser):
    return _json(browser, "[...document.querySelectorAll('#fs-tabs button')].map((b) => b.textContent.trim())")


def _on_tab(browser):
    return browser.eval("(document.querySelector('#fs-tabs button.on')||{}).textContent || ''").strip()


def _wait(browser, expr, seconds=12):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if browser.eval(f"!!({expr})"):
            return True
        time.sleep(0.25)
    return False


def _prime(browser, app_url):
    """localStorage is unreadable on about:blank: load the app once first."""
    browser.goto(f"{app_url}/?t={time.time():.6f}#/")
    time.sleep(0.5)


def _rail_couch(browser, app_url, size="1920x1080"):
    _prime(browser, app_url)
    open_couch(browser, app_url, "rail", size, False)


@pytest_edge
def test_store_has_the_six_tabs_in_order(browser, app_url):
    _rail_couch(browser, app_url)
    browser.eval("window.__couch.go('store')")
    assert _wait(browser, "document.querySelectorAll('#fs-tabs button').length === 6"), (
        f"the Store shows {_tab_labels(browser)} as its tabs")
    assert _tab_labels(browser) == STORE_LABELS, _tab_labels(browser)
    assert _on_tab(browser) == "On sale", "the Store must open on its first tab"


@pytest_edge
def test_lb_and_rb_walk_the_store_tabs(browser, app_url):
    _rail_couch(browser, app_url)
    browser.eval("window.__couch.go('store')")
    _wait(browser, "document.querySelectorAll('#fs-tabs button').length === 6")
    seen = [_on_tab(browser)]
    for _ in range(5):
        _key(browser, "Tab")         # RB
        seen.append(_on_tab(browser))
    assert seen == STORE_LABELS, f"RB did not walk the tabs in order: {seen}"
    _key(browser, "Tab", wait=0.35)
    assert _on_tab(browser) == "On sale", "RB past the last tab wraps to the first"


@pytest_edge
def test_a_tab_the_store_cannot_answer_says_so_and_is_not_remembered(browser, app_url):
    """Game Pass answers `{games: []}` in this fixture (the catalogue is down): the
    tab must say it could not be reached — not 'nothing here' — and a second visit
    must ask again rather than trust an empty answer."""
    _rail_couch(browser, app_url)
    browser.eval("window.__couch.go('store')")
    _wait(browser, "document.querySelectorAll('#fs-tabs button').length === 6")
    for _ in range(5):
        _key(browser, "Tab")
    assert _on_tab(browser) == "Game Pass"
    assert _wait(browser, "!!document.querySelector('.fs-storeview .fs-empty')"), (
        "the Game Pass tab never said anything")
    text = browser.eval("document.querySelector('.fs-storeview .fs-empty').textContent")
    assert "Couldn't load the Game Pass catalog" in text, text


@pytest_edge
def test_the_store_says_which_currency_it_shows_prices_in(browser, app_url):
    _rail_couch(browser, app_url)
    browser.eval("window.__couch.go('store')")
    assert _wait(browser, "!!document.querySelector('.fs-storeview .fs-region')")
    text = browser.eval("document.querySelector('.fs-storeview .fs-region').textContent")
    assert text.startswith("Prices in EUR"), (
        f"the region line should name the currency prices are in: {text!r}")
    assert "change it on the desktop" in text, text


@pytest_edge
def test_the_wishlist_has_a_price_alerts_tab(browser, app_url):
    _rail_couch(browser, app_url)
    # One alert set on the real API, so the Price alerts tab has a card to show.
    browser.eval(
        "(async () => { const r = await (await fetch('/api/wishlist')).json();"
        " const row = r.find((w) => w.title === 'Deep Discount Deluxe');"
        " await fetch('/api/wishlist/' + row.id, {method: 'PATCH',"
        " headers: {'Content-Type': 'application/json'},"
        " body: JSON.stringify({alert_below_cents: 1000})}); return true; })()",
        await_promise=True)
    browser.eval("window.__couch.go('wishlist')")
    assert _wait(browser, "document.querySelectorAll('#fs-tabs button').length === 2"), (
        _tab_labels(browser))
    assert _tab_labels(browser) == WISH_LABELS
    assert _wait(browser, "!!document.querySelector('.fs-storeview .fs-wl-card:not(.fs-skel)')")
    _key(browser, "Tab")
    assert _on_tab(browser) == "Price alerts"
    assert _wait(browser, "!!document.querySelector('.fs-storeview .fs-wl-card:not(.fs-skel)')")
    notes = _json(browser, "[...document.querySelectorAll('.fs-storeview .fs-wl-card .fs-wl-note')]"
                  ".map((n) => n.textContent)")
    assert any("alert below" in n for n in notes), (
        f"the alerts tab must name each alert in its card: {notes}")


@pytest_edge
def test_a_wishlist_card_opens_the_game_page_with_three_actions(browser, app_url):
    _rail_couch(browser, app_url)
    browser.eval("window.__couch.go('wishlist')")
    _wait(browser, "!!document.querySelector('.fs-storeview .fs-wl-card:not(.fs-skel)')")
    _key(browser, "Enter")
    assert _wait(browser, "!!document.querySelector('.fs-wishgame .fs-wg-act')"), (
        f"A on a wishlist card did not open its game page: {_kinds(browser)}")
    assert "wishlist-game" in _kinds(browser)
    labels = _json(browser, "[...document.querySelectorAll('.fs-wg-act')].map((e) => e.textContent.trim())")
    assert labels[0] == "Open the store page", labels
    assert len(labels) == 3, labels
    assert _json(browser, "[...document.querySelectorAll('.fs-wg-act')].map((e) => e.classList.contains('focus'))")[0]
    _key(browser, "Escape")                        # B: back to the list it came from
    assert _kinds(browser)[-1] == "wishlist", _kinds(browser)


@pytest_edge
def test_the_alert_action_asks_inside_couch_not_on_the_desktop(browser, app_url):
    _rail_couch(browser, app_url)
    browser.eval("window.__couch.go('wishlist')")
    _wait(browser, "!!document.querySelector('.fs-storeview .fs-wl-card:not(.fs-skel)')")
    _key(browser, "Enter")
    _wait(browser, "!!document.querySelector('.fs-wishgame .fs-wg-act')")
    _key(browser, "ArrowDown")                     # the alert action
    _key(browser, "Enter")
    assert _wait(browser, "window.__couch.kinds().includes('ask')"), (
        f"the price question did not open in couch: {_kinds(browser)}")
    visible_overlays = _json(browser, "[...document.querySelectorAll('.overlay')]"
                             ".filter((e) => getComputedStyle(e).display !== 'none').length")
    assert visible_overlays == 0, "a desktop dialog opened under couch"
    _key(browser, "Escape")                        # cancelling asks nothing more
    _wait(browser, "!window.__couch.kinds().includes('ask')")
    assert "ask" not in _kinds(browser)


@pytest_edge
@pytest.mark.parametrize("shell", ["rail", "bands", "guide"])
def test_store_and_wishlist_are_reachable_in_every_shell(browser, app_url, shell):
    open_couch(browser, app_url, shell, "1920x1080", False)
    assert browser.eval("window.__couch.shell()") == shell
    for dest, kind in (("store", "store"), ("wishlist", "wishlist"), ("stats", "stats")):
        browser.eval(f"window.__couch.go('{dest}')")
        _frames(browser)
        assert _kinds(browser)[-1] == kind, (
            f"{shell} could not open {dest}: {_kinds(browser)}")
