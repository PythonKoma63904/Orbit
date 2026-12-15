"""Settings → Automation → While gaming → "Start launchers quietly", in
real Edge. The tick starts ON for a new install, and turning it off saves
`launch_quietly: false` to settings.json and nothing else.
"""
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()
pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the quiet-launch tick DID NOT RUN. Check by "
    "hand: Settings → Automation → While gaming shows 'Start launchers quietly', "
    "ticked."))

_DATA = {}
READY = "document.querySelector('#launch-quiet')"


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("launchquiet")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _DATA.update(dir=data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


def _wait(browser, cond, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({cond})"):
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


def _open(browser, app_url):
    browser.goto(f"{app_url}/?t={time.time():.6f}#/settings/automation")
    assert _wait(browser, READY), "the Automation panel never showed the tick"
    _wait(browser, "!document.documentElement.matches("
                   "':active-view-transition')", 5.0)


def _settings():
    from app import config
    config.forget_cached_settings()
    return config.load_settings(_DATA["dir"])


def test_the_tick_starts_on_and_sits_under_the_splash_box(browser, app_url):
    _open(browser, app_url)
    got = browser.eval("""(() => {
      const rows = [...document.querySelectorAll('label.check-row')];
      const i = rows.findIndex((r) => r.querySelector('#launch-quiet'));
      return {on: document.querySelector('#launch-quiet').checked,
              after: rows[i - 1]?.querySelector('input')?.id};
    })()""")
    assert got == {"on": True, "after": "launch-splash"}, got


def test_turning_it_off_saves_only_its_own_key(browser, app_url):
    _open(browser, app_url)
    browser.eval("document.querySelector('#launch-quiet').click()")
    assert _wait(browser, "document.querySelector('#as-status').textContent"
                          ".includes('Saved')")
    deadline = time.time() + 5
    while time.time() < deadline and _settings().get("launch_quietly") is not False:
        time.sleep(0.1)
    s = _settings()
    assert s["launch_quietly"] is False
    assert s["close_launchers"] == {"epic": True, "ubisoft": True,
                                    "battlenet": True, "steam": False}
