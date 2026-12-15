"""Couch search finds everything: a game, a place, a
Settings row and a wishlist item, typed on the on-screen keyboard, and opening
the hit lands on the thing it names — in every shell.

Earlier, the search read the games only: "Couch mode" or "Someday Sequel"
found nothing, and the way to a Settings row was the ☰ menu's long list.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import _frames, open_couch
from tests.test_ui_couch import _seed, _seed_couch_extras

EDGE = find_edge()
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch search NET DID NOT RUN. Check by hand: in couch "
    "mode press Y, type 'theme' (the on-screen keyboard), and find 'App theme' among the "
    "results; A opens that Settings row. Type 'someday' and A opens the wishlist item."))


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchsearch")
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
    yield b
    b.close()


def _type(browser, text):
    """Press the on-screen keyboard's keys for `text`, as a finger would."""
    for ch in text:
        ok = browser.eval("(() => { const b = [...document.querySelectorAll('.fs-key')]"
                          ".find((k) => k.textContent.trim() === %s); if (!b) return false;"
                          " b.click(); return true; })()" % json.dumps(ch))
        assert ok, f"the on-screen keyboard has no {ch!r} key"
        time.sleep(0.2)
    _frames(browser)


def _hits(browser):
    return json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-search-results .fs-hit')]"
        ".map((h) => ({ title: h.querySelector('.fs-hit-t').textContent.trim(),"
        " sub: h.querySelector('.fs-hit-s').textContent.trim() })))"))


def _click_hit(browser, title):
    ok = browser.eval("(() => { const h = [...document.querySelectorAll('#fs-search-results .fs-hit')]"
                      ".find((x) => x.querySelector('.fs-hit-t').textContent.trim() === %s);"
                      " if (!h) return false; h.click(); return true; })()" % json.dumps(title))
    assert ok, f"no search hit named {title!r} to open"
    time.sleep(0.8)
    _frames(browser)


def _kinds(browser):
    return json.loads(browser.eval("JSON.stringify(window.__couch.kinds())"))


@pytest_edge
@pytest.mark.parametrize("shell", ["rail", "bands", "guide"])
def test_couch_search_finds_settings_places_and_wishlist_in_every_shell(browser, app_url, shell):
    open_couch(browser, app_url, shell, "1920x1080", False)
    browser.eval("window.__couch.go('search')")
    _frames(browser)

    _type(browser, "theme")
    hits = _hits(browser)
    settings_hit = [h for h in hits if h["title"] == "App theme"]
    assert settings_hit, f"a Settings row was not found by 'theme': {hits}"
    assert settings_hit[0]["sub"].startswith("Settings"), settings_hit
    _click_hit(browser, "App theme")
    assert _kinds(browser)[-1] == "settings", f"the Settings hit opened {_kinds(browser)}"
    assert "App theme" in browser.eval("document.querySelector('#fs-stage').innerText"), (
        "the Settings hit did not open the row it names")

    open_couch(browser, app_url, shell, "1920x1080", False)
    browser.eval("window.__couch.go('search')")
    _frames(browser)
    _type(browser, "stats")
    place = [h for h in _hits(browser) if h["title"] == "Stats"]
    assert place and place[0]["sub"] == "Place", f"the Stats place was not a hit: {place}"
    _click_hit(browser, "Stats")
    assert _kinds(browser)[-1] == "stats", f"the Stats hit opened {_kinds(browser)}"

    open_couch(browser, app_url, shell, "1920x1080", False)
    browser.eval("window.__couch.go('search')")
    _frames(browser)
    _type(browser, "someday")
    wish = [h for h in _hits(browser) if h["title"] == "Someday Sequel"]
    assert wish and wish[0]["sub"] == "Wishlist", f"the wishlist item was not a hit: {wish}"
    _click_hit(browser, "Someday Sequel")
    assert _kinds(browser)[-1] == "wishlist-game", f"the wishlist hit opened {_kinds(browser)}"
