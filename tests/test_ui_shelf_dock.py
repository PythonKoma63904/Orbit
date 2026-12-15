"""The now-playing dock and the Shelf.

With a game running, the dock floats centred over the window's bottom edge. The
Shelf's scrubber and details strip sit on the stage's bottom edge, so before this
fix the dock painted over them. The probe is the real app in headless Edge: a seeded
copy of a data dir, and a watcher that reports game 1 as running (the same seam
tests/test_hotkeys.py uses). Asserted by rectangles, never by a pixel count:

  * the dock is on screen (its computed display is not none);
  * the scrubber's bottom edge and the info block's bottom edge are both at or
    above the dock's top edge, at the two desktop sizes that are most cramped.

Skips loudly without Edge, like the other UI nets.
"""
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_ui_shelf_desktop import _seed, _library, _focus_stage, _wait

EDGE = find_edge()

pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the DOCK-OVER-SHELF NET DID NOT RUN. Check by hand: "
    "start a game, open the Library on View → Shelf: the dock must sit BELOW the "
    "scrubber and the info block, not over them."))

SIZES = [(1920, 1080), (1280, 720)]


class _Running:
    """A watcher that reports one game running (what the dock reads)."""

    def __init__(self, ids):
        self._ids = ids

    def active_game_ids(self):
        return self._ids


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app
    from tests.wallpaper_fake import FakeDesktop

    data_dir = tmp_path_factory.mktemp("shelfdock")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["WALLPAPER_DESKTOP"] = FakeDesktop()
    app.config["WATCHER"] = _Running([1])
    _seed(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    import threading
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.ws.call("Emulation.setEmulatedMedia",
              {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]})
    yield b
    b.close()


_RECTS = """(() => {
  const dock = document.getElementById('np-dock');
  const st = document.querySelector('#shelf-host .shelf-stage');
  if (!dock || getComputedStyle(dock).display === 'none' || !st) return null;
  const d = dock.getBoundingClientRect();
  const s = st.querySelector('.shelf-scrub').getBoundingClientRect();
  const i = st.querySelector('.shelf-info').getBoundingClientRect();
  return JSON.stringify({ dockTop: d.top, scrubBottom: s.bottom, infoBottom: i.bottom,
                          stageBottom: st.getBoundingClientRect().bottom });
})()"""


@pytest_edge
@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_the_dock_sits_below_the_shelf_scrubber_and_info(browser, app_url, size):
    import json
    w, h = size
    browser.resize(w, h)
    _library(browser, app_url, "shelf")
    _focus_stage(browser)
    assert _wait(browser, "document.getElementById('np-dock')"), (
        "no dock: the running game (watcher seam) never reached the Library")
    time.sleep(0.5)
    r = json.loads(browser.eval(_RECTS) or "null")
    assert r is not None, "the dock or the Shelf stage is not on screen"
    assert r["scrubBottom"] <= r["dockTop"] + 0.5, (
        f"{w}x{h}: the scrubber (bottom {r['scrubBottom']:.0f}) is under the dock "
        f"(top {r['dockTop']:.0f})")
    assert r["infoBottom"] <= r["dockTop"] + 0.5, (
        f"{w}x{h}: the info block (bottom {r['infoBottom']:.0f}) is under the dock "
        f"(top {r['dockTop']:.0f})")
