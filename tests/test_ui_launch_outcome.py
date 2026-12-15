"""The desktop's "Couldn't start" message reads the launch-outcome detector's
answer — in a real page.

Headless Edge over CDP on a throwaway data dir: Play on the game page is
accepted, then the server's detector (a stub here, built from the real
`explain()` words) answers. A crash shows the SAME dialog the 409 path shows
— its title, the detector's message and what to do next, "Repair files…" for
a launcher that has one — and a game that started shows nothing. Checked at
1920x1080 and 1024x720: the dialog is open (computed display, not a class
found in the DOM), whole inside the window, and the page raised no error.
Red-checked by file copy against game.js without `followLaunch(g)`.
"""
import os
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the launch-outcome dialog net DID NOT RUN. "
    "Check by hand: Play a Steam game while Steam is closed; within ~2 minutes "
    "orbit says \"<game> didn't start: Steam isn't running.\""))


class StubOutcomes:
    """Answers like LaunchOutcomes once a Play began: `answer` per game."""

    def __init__(self, answers):
        self.answers, self.begun = answers, set()

    def begin(self, game, **kw):
        self.begun.add(game["id"])

    def get(self, gid):
        if gid not in self.begun:
            return {"game_id": gid, "state": "none", "failed": False}
        return {"game_id": gid, **self.answers[gid]}

    def take(self):
        return {}


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.api import routes
    from app.launch_outcome import explain
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("lout")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["STORE_EXTRAS_FETCHER"] = lambda *a, **k: {}
    app.config["DLC_RESOLVER"] = lambda *a, **k: []
    app.config["LAUNCH_OUTCOMES"] = StubOutcomes({
        1: explain("crashed", "Crumbfield", exit_code=0xC0000005, secs=3,
                   repairable=True),
        2: explain("started", "Celeste"),
    })
    conn = db.connect(data_dir / "library.db")
    for gid, title in ((1, "Crumbfield"), (2, "Celeste")):
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " installed, owned, install_dir, launch_uri, added_at, updated_at)"
            " VALUES (?, ?, ?, 'steam', ?, 1, 1, ?, ?, '2026-01-01', '2026-01-01')",
            (gid, title, title.lower(), str(1000 + gid), rf"C:\Games\{title}",
             f"steam://rungameid/{1000 + gid}"))
    conn.commit()
    conn.close()
    mp = pytest.MonkeyPatch()
    mp.setattr(routes, "launch_game", lambda game, **kw: True)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()
    mp.undo()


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


OPEN = ("(() => { const d = document.getElementById('app-dialog');"
        " return d && getComputedStyle(d).display !== 'none'; })()")

READ = """(() => {
  const d = document.getElementById('app-dialog');
  const m = d.querySelector('.modal').getBoundingClientRect();
  return {title: d.querySelector('h2')?.textContent || '',
          msg: d.querySelector('.dlg-msg')?.textContent || '',
          buttons: [...d.querySelectorAll('button')].map((b) => b.textContent.trim()),
          inside: m.left >= 0 && m.top >= 0 && m.right <= innerWidth && m.bottom <= innerHeight,
          errs: window.__errs || []};
})()"""


def _play(browser, url, gid):
    browser.goto(f"{url}/?t={time.time():.6f}#/game/{gid}")
    assert _wait(browser, "document.getElementById('play')", 25)
    browser.eval("document.getElementById('play').click()")


@pytest.mark.parametrize("w,h", [(1920, 1080), (1024, 720)])
def test_a_play_that_crashed_says_so_in_the_couldnt_start_dialog(browser, app_url, w, h):
    browser.resize(w, h)
    _play(browser, app_url, 1)
    assert _wait(browser, OPEN, 12), "no dialog after the detector answered"
    got = browser.eval(READ)
    if os.environ.get("LOUT_SHOTS"):        # a folder: eyeball the dialog
        time.sleep(0.6)                      # its entrance
        browser.screenshot(os.path.join(os.environ["LOUT_SHOTS"], f"lout-{w}x{h}.png"))
    assert got["title"] == "Couldn't start Crumbfield"
    assert got["msg"].startswith(
        "Crumbfield closed by itself 3 seconds after it started "
        "(error code 0xC0000005). Press Play to try again.")
    assert "Repair files…" in got["buttons"]
    assert got["inside"], got
    assert got["errs"] == []


def test_a_play_that_started_shows_nothing(browser, app_url):
    browser.resize(1440, 900)
    _play(browser, app_url, 2)
    time.sleep(7)                       # two of followLaunch's 3 s asks
    assert not browser.eval(OPEN)
    assert browser.eval("window.__errs || []") == []
