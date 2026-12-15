"""Couch's Settings, the PC's battery, the running task and the launch answer

Settings is drawn from ONE model (app/web/js/settings-model.js). On the pad:
Up/Down moves the section list (and the rows of the section under focus show at
once), Right or A moves into the rows, A changes a row. A row that needs a
Windows window says "Finish this on the desktop" and its one button lands on the
desktop Settings tab the model names.

The battery sits right after the clock, only on a PC that has one, and turns red
at 15 % (battery-derive LOW_AT). A Play that did not start brings couch back with
its answer as a couch layer (`orbit:launch-outcome`, once at module level).

Every guard here drives a real couch in headless Edge (tests/cdp_driver.py) on a
COPY of the test library; the battery is a fake the app is given (conftest makes
the real call raise).
"""
import json
import threading
import time
import urllib.request

import pytest

from app import battery
from tests import node_suites
from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import _frames, _key, open_couch
from tests.test_ui_couch import _seed, _seed_couch_extras

EDGE = find_edge()
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch Settings suite DID NOT RUN. Check by hand: "
    "couch mode, Menu → Settings…, every section opens on Down, a toggle flips, "
    "a 'Finish this on the desktop' row opens the desktop tab."))

SHELLS = ["rail", "bands", "guide"]

_DUMP = """
import { readFileSync } from "node:fs";
const src = readFileSync(process.argv[1], "utf8");
const M = await import("data:text/javascript," + encodeURIComponent(src));
process.stdout.write(JSON.stringify(M.SECTIONS.map((s) => [s.id, s.rows.length, s.rows])));
"""


@pytest.fixture(scope="module")
def model():
    """(section id, row count, rows) of every section, from the model itself."""
    if node_suites.NODE is None:
        pytest.skip(node_suites.SKIP_REASON)
    import subprocess
    from pathlib import Path
    root = Path(__file__).resolve().parents[1]
    out = subprocess.run([node_suites.NODE, "--input-type=module", "-e", _DUMP,
                          str(root / "app" / "web" / "js" / "settings-model.js")],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


@pytest.fixture(scope="module")
def app_env(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchsettings")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield app, f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_env):
    _, url = app_env
    b = Browser(EDGE)
    b.goto(f"{url}/?t={time.time():.6f}#/")
    yield b
    b.close()


def _js(browser, expr):
    return browser.eval(expr)


def _json(browser, expr):
    return json.loads(browser.eval(f"JSON.stringify({expr})"))


def _open_settings(browser):
    browser.eval("window.__couch.go('settings')")
    _frames(browser, 3)
    assert "settings" in _json(browser, "window.__couch.kinds()"), (
        "Settings did not open on the stage")


def _section(browser):
    return _js(browser, "(() => { const b = document.querySelector('.fs-set-body');"
                        " return b ? b.dataset.section : null; })()")


def _focused_row(browser):
    return _js(browser, "(() => { const r = document.querySelector('.fs-set-row.focus');"
                        " return r ? r.dataset.path : null; })()")


def _go_section(browser, sid, limit=20):
    """Down the section list (as a pad does) until `sid` is the section shown."""
    for _ in range(limit):
        if _section(browser) == sid:
            return
        _key(browser, "ArrowDown", wait=0.12)
    raise AssertionError(f"Down never reached section {sid!r} (on {_section(browser)!r})")


def _go_row(browser, path, limit=30):
    """Right into the rows, then Down until the focused row is `path`."""
    _key(browser, "ArrowRight", wait=0.12)
    for _ in range(limit):
        if _focused_row(browser) == path:
            return
        _key(browser, "ArrowDown", wait=0.12)
    raise AssertionError(f"Down never focused the row {path!r} (on {_focused_row(browser)!r})")


def _server_setting(url, dotted):
    with urllib.request.urlopen(f"{url}/api/settings", timeout=10) as r:
        value = json.load(r)
    for k in dotted.split("."):
        value = value[k]
    return value


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_every_settings_section_is_reachable_on_the_pad(browser, app_env, model, shell):
    """Down the section list reaches every section of the model, and each one
    draws every one of its rows. The pad needs nothing but Up, Down, Right, A."""
    _, url = app_env
    open_couch(browser, url, shell, "1280x800", False)
    _open_settings(browser)
    for i, (sid, count, _rows) in enumerate(model):
        if i:
            _key(browser, "ArrowDown", wait=0.12)
        assert _section(browser) == sid, f"section {i} is {_section(browser)!r}, want {sid!r}"
        drawn = _js(browser, "document.querySelectorAll('.fs-set-row').length")
        assert drawn == count, f"{sid}: drew {drawn} rows, the model has {count}"


@pytest_edge
def test_a_couch_toggle_writes_the_key_the_desktop_writes(browser, app_env, model):
    """A toggle in couch changes the same settings.json key the desktop's own
    switch changes (both go through couch-prefs setPref: display.couch.*)."""
    _, url = app_env
    open_couch(browser, url, "guide", "1280x800", False)
    _open_settings(browser)
    _go_section(browser, "couch")
    before = _server_setting(url, "display.couch.sounds")
    _go_row(browser, "display.couch.sounds")
    _key(browser, "Enter", wait=0.6)
    after = _server_setting(url, "display.couch.sounds")
    assert after is (not before), f"the key stayed {before!r} after A"
    shown = _js(browser, "document.querySelector('.fs-set-row.focus .fs-set-val').textContent")
    assert shown == ("On" if after else "Off"), f"the row says {shown!r}, the key is {after!r}"
    # put it back, so the next test starts from the default
    _key(browser, "Enter", wait=0.6)
    assert _server_setting(url, "display.couch.sounds") is before


@pytest_edge
def test_a_hand_off_lands_on_that_desktop_tab(browser, app_env):
    """'Finish this on the desktop' → its one button leaves couch for the desktop
    Settings tab the model names (sign-in is the Connections tab)."""
    _, url = app_env
    open_couch(browser, url, "guide", "1280x800", False)
    _open_settings(browser)
    _go_section(browser, "accounts")
    _key(browser, "ArrowRight", wait=0.12)
    for _ in range(10):
        if _focused_row(browser) == "sign_in":
            break
        _key(browser, "ArrowDown", wait=0.12)
    assert _focused_row(browser) == "sign_in"
    assert "Finish this on the desktop" in _js(
        browser, "document.querySelector('.fs-set-row.focus').textContent")
    _key(browser, "Enter", wait=0.8)
    assert _js(browser, "location.hash") == "#/settings/connections"


@pytest_edge
def test_the_battery_sits_by_the_clock_only_on_a_pc_with_one(browser, app_env):
    """No battery (flag 128): no PC battery at all. A battery: its figure sits in
    the clock's own row, straight after the clock."""
    app, url = app_env
    app.config["BATTERY"] = lambda: {"BatteryFlag": 128, "BatteryLifePercent": 255, "ACLineStatus": 1}
    open_couch(browser, url, "guide", "1280x800", False)
    assert _js(browser, "getComputedStyle(document.querySelector('#fs-pcbatt')).display") == "none"
    assert _js(browser, "document.querySelector('#fs-clock').nextElementSibling"
                        ".contains(document.querySelector('#fs-pcbatt'))") is True

    app.config["BATTERY"] = lambda: {"BatteryFlag": 1, "BatteryLifePercent": 64, "ACLineStatus": 0}
    open_couch(browser, url, "guide", "1280x800", False)
    assert _js(browser, "getComputedStyle(document.querySelector('#fs-pcbatt')).display") != "none"
    assert _js(browser, "document.querySelector('#fs-pcbatt').textContent") == "64 %"
    assert _js(browser, "document.querySelector('#fs-clock').nextElementSibling"
                        ".contains(document.querySelector('#fs-pcbatt'))") is True
    app.config["BATTERY"] = battery.status_real


@pytest_edge
def test_it_turns_red_at_15(browser, app_env):
    """15 % and under is red (computed colour); 16 % is the ordinary grey."""
    app, url = app_env
    red = "rgb(229, 72, 77)"
    app.config["BATTERY"] = lambda: {"BatteryFlag": 1, "BatteryLifePercent": 15, "ACLineStatus": 0}
    open_couch(browser, url, "guide", "1280x800", False)
    assert _js(browser, "getComputedStyle(document.querySelector('#fs-pcbatt')).color") == red
    app.config["BATTERY"] = lambda: {"BatteryFlag": 1, "BatteryLifePercent": 16, "ACLineStatus": 0}
    open_couch(browser, url, "guide", "1280x800", False)
    assert _js(browser, "getComputedStyle(document.querySelector('#fs-pcbatt')).color") != red
    app.config["BATTERY"] = battery.status_real


@pytest_edge
def test_a_failed_couch_play_shows_its_answer_in_couch(browser, app_env):
    """`orbit:launch-outcome` (what couch_return dispatches after a Play that did
    not start) shows the answer as a couch layer, in plain words, with what to do
    next — not the desktop's dialog."""
    _, url = app_env
    open_couch(browser, url, "guide", "1280x800", False)
    browser.eval(
        "(() => { window.__realFetch = window.__realFetch || window.fetch;"
        " window.fetch = (u, o) => String(u).includes('/api/launch-outcome/take')"
        " ? Promise.resolve(new Response(JSON.stringify({state: 'crashed', failed: true,"
        " message: 'Test Game closed by itself (error code 0x1).',"
        " next: 'Press Play to try again.', repair: false}),"
        " {headers: {'Content-Type': 'application/json'}}))"
        " : window.__realFetch(u, o); })()")
    try:
        assert _js(browser, "document.querySelector('#fs-outcome')") is None
        browser.eval("window.dispatchEvent(new CustomEvent('orbit:launch-outcome'))")
        _frames(browser, 4)
        assert "outcome" in _json(browser, "window.__couch.kinds()")
        text = _js(browser, "document.querySelector('#fs-outcome').textContent")
        assert "Test Game closed by itself (error code 0x1)." in text
        assert "Press Play to try again." in text
        assert _js(browser, "!document.querySelector('.dlg')") is True
        assert _js(browser, "getComputedStyle(document.querySelector('#fs-outcome')).display") != "none"
    finally:
        browser.eval("if (window.__realFetch) window.fetch = window.__realFetch")
