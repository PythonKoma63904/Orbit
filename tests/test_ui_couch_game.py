"""Couch's game page (`cl-gamepage`).

The game page is one module (`couch/pages/game.js`) drawn three ways: Rail and
Bands as tabs (Overview · Your time · Achievements · Extras · Manage), Guide as
one scroll. Every rare action lives on the More sheet, which every shell opens
(Rail and Guide with X, Bands' X jumps to its Manage tab, §14.4); the hint
"More" on the action bar opens it on all three.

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
SHELLS = ["guide", "rail", "bands"]
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch game page DID NOT RUN. Check by hand: open a "
    "game in couch in each layout, press X (Rail, Guide: the More sheet; Bands: the "
    "Manage tab), open More from the action bar, change a status, a rating and the hours."))

# The fetch the page makes for Play. Recorded, never sent: a test must not start a game.
_FAKE_LAUNCH = """(() => {
  window.__launches = [];
  const real = window.fetch.bind(window);
  window.fetch = (u, o) => {
    if (String(u).includes('/launch') && o && o.method === 'POST') {
      window.__launches.push(String(o.body || ''));
      return Promise.resolve(new Response('{}', {headers: {'Content-Type': 'application/json'}}));
    }
    return real(u, o);
  };
  return true;
})()"""


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchgame")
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


def _open_game(browser, app_url, shell):
    """Couch in `shell`, the first game's page open (the same door the walk uses)."""
    open_couch(browser, app_url, shell, "1280x800", False)
    browser.eval("window.__couch.go('home')")
    _frames(browser)
    _key(browser, "ArrowRight", 0.2)
    browser.eval("window.__couch.go('game')")
    time.sleep(0.6)
    _frames(browser)
    assert browser.eval("window.__couch.kinds().slice(-1)[0]") == "detail", (
        "the game page did not open")
    return int(browser.eval("window.__couch.focusedId()"))


def _more_sheet_open(browser):
    return browser.eval("(() => { const l = document.querySelector('#fs-list');"
                        " return !!l && !l.hidden && !!l.querySelector('.fs-list-item'); })()")


def _open_more(browser):
    """The More sheet, by the action bar's own hint (every shell draws it)."""
    browser.eval("document.querySelector('#fs-actbar [data-act=\"more\"]').click()")
    _frames(browser, 3)
    assert _more_sheet_open(browser), "the More hint did not open the More sheet"


def _click_line(browser, label):
    """Press the sheet's line with this text, the way a tap does."""
    found = browser.eval(
        "(() => { const b = [...document.querySelectorAll('#fs-list .fs-list-item')]"
        f" .find((x) => x.textContent.trim() === {json.dumps(label)});"
        " if (b) b.click(); return !!b; })()")
    assert found, f"no line {label!r} on the sheet"
    _frames(browser, 4)


def _game(browser, gid):
    return json.loads(browser.eval(
        f"fetch('/api/games/{gid}').then((r) => r.json()).then((g) => JSON.stringify(g))",
        await_promise=True))


def _patch(browser, gid, body):
    browser.eval(
        f"fetch('/api/games/{gid}', {{method: 'PATCH', headers: {{'Content-Type': 'application/json'}},"
        f" body: JSON.stringify({json.dumps(body)})}}).then(() => true)", await_promise=True)


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_every_game_action_is_reachable_from_the_more_sheet(browser, app_url, shell):
    """Every action the game page builds (game-actions-derive, with the page's own
    context) is a line on the More sheet, and every line names its action."""
    _open_game(browser, app_url, shell)
    built = json.loads(browser.eval("JSON.stringify(window.__couch.gameActions())"))
    assert len(built) >= 20, f"the page built only {built}"
    _open_more(browser)
    lines = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-list .fs-list-item')]"
        ".map((b) => b.dataset.act || null))"))
    assert None not in lines, f"{shell}: a More line has no action name: {lines}"
    missing = sorted(set(built) - set(lines))
    assert not missing, f"{shell}: these actions are not on the More sheet: {missing}"


@pytest_edge
def test_x_opens_more_on_rail_and_guide_and_manage_on_bands(browser, app_url):
    """§14.4: Rail and Guide open the More sheet with X; Bands jumps to Manage."""
    _open_game(browser, app_url, "rail")
    _key(browser, "x")
    assert _more_sheet_open(browser), "X on Rail's game page did not open More"
    _open_game(browser, app_url, "bands")
    _key(browser, "x")
    assert not _more_sheet_open(browser), "X on Bands' game page opened More"
    assert browser.eval("window.__couch.tab()") == "manage", "X on Bands did not reach Manage"


@pytest_edge
def test_play_from_couch_says_via_couch(browser, app_url):
    """Play from couch sends `via: "couch"` (couch_return brings couch back)."""
    _open_game(browser, app_url, "rail")
    browser.eval(_FAKE_LAUNCH)
    _open_more(browser)
    _click_line(browser, "Play")
    _frames(browser, 4)
    bodies = json.loads(browser.eval("JSON.stringify(window.__launches || [])"))
    assert bodies, "Play did not POST a launch"
    assert any(json.loads(b or "{}").get("via") == "couch" for b in bodies), (
        f"the launch from couch did not say via couch: {bodies}")


@pytest_edge
def test_status_rating_and_hours_pick_write_the_desktops_fields(browser, app_url):
    """The sheet's choices write the same fields the desktop game page writes:
    completion_status, user_rating and playtime_pick (game-actions-derive)."""
    gid = _open_game(browser, app_url, "rail")
    # a typed hours figure gives the "Counts everywhere" pick a choice to make
    _patch(browser, gid, {"manual_playtime_secs": 3 * 3600})
    gid = _open_game(browser, app_url, "rail")

    _open_more(browser)
    _click_line(browser, "Set status")
    _click_line(browser, "Completed")
    assert _game(browser, gid)["completion_status"] == "completed", "status did not write"

    _open_more(browser)
    _click_line(browser, "Your rating")
    _click_line(browser, "★★★★")
    assert _game(browser, gid)["user_rating"] == 4, "rating did not write"

    _open_more(browser)
    _click_line(browser, "Counts everywhere")
    _click_line(browser, "Added by you")
    assert _game(browser, gid).get("playtime_pick") == "manual", "the hours pick did not write"


@pytest_edge
def test_bands_shows_the_game_tabs_in_its_page_row_and_the_pad_switches_them(browser, app_url):
    """Bands has no tab strip of its own: a game page's tabs take the page row,
    and LB/RB (or Left/Right on that row) walk them."""
    _open_game(browser, app_url, "bands")
    labels = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fsb-pages [data-tab]')].map((b) => b.dataset.tab))"))
    assert labels == ["overview", "time", "achievements", "extras", "manage"], labels
    _key(browser, "Tab")
    assert browser.eval("window.__couch.tab()") == "time", "LB/RB did not switch the game's tab"
    assert browser.eval("document.querySelector('#fsb-pages .on').dataset.tab") == "time"
