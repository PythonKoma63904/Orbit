"""A game with NO cover art on the desktop Shelf draws its slot's size.

The report: a no-art game (the drawn placeholder from js/cover-fallback.js) looked
wrong beside the focused cover in Glide and Orbit. The measurement says its layout
box equals its slot in all three styles, but this guard keeps it that way: the
real Library CSS is loaded (the desktop app, a seeded copy), one game has no
artwork, and its placeholder's LAYOUT size (offsetWidth/offsetHeight, untouched by
the 3D transform) must equal its slot's, and the focused cover's.

The seeded game is the focused neighbour's next door, so the placeholder is drawn
on the window's edge in every style.
"""
import json
import threading
import time
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_ui_shelf_desktop import _focus_stage, _key, _library, _seed, _wait

EDGE = find_edge()
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the NO-ART SHELF NET DID NOT RUN. Check by hand: find a "
    "game without cover art on View → Shelf in each style: its box must be its slot's size."))


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import db
    from app.server import create_app
    from tests.wallpaper_fake import FakeDesktop

    data_dir = tmp_path_factory.mktemp("shelfnoart")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["WALLPAPER_DESKTOP"] = FakeDesktop()
    _seed(data_dir)
    conn = db.connect(Path(data_dir) / "library.db")
    conn.execute("UPDATE games SET cover_path = NULL, background_path = NULL WHERE id = 2")
    conn.commit()
    conn.close()
    server = create_server(app, host="127.0.0.1", port=0)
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


_PROBE = """(() => {
  const st = document.querySelector('#shelf-host .shelf-stage');
  const ph = st && st.querySelector('.cover-fallback');
  if (!ph) return null;
  const slot = ph.closest('.shelf-cover');
  const lit = st.querySelector('.shelf-cover.is-lit');
  return JSON.stringify({ ph: [ph.offsetWidth, ph.offsetHeight],
                          slot: [slot.offsetWidth, slot.offsetHeight],
                          focus: lit ? [lit.offsetWidth, lit.offsetHeight] : null });
})()"""


@pytest_edge
@pytest.mark.parametrize("style", ["glide", "orbit", "spines"])
def test_a_no_art_cover_fills_its_slot_in_every_style(browser, app_url, style):
    _library(browser, app_url, "shelf")
    browser.eval(f"document.querySelector('#view').dataset && 0")
    # the style is read when the Library opens: pick it through Settings' own key
    browser.eval(
        "fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},"
        " body: JSON.stringify({display: {shelf_style: %s}})}).then(() => true)" % json.dumps(style),
        await_promise=True)
    _library(browser, app_url, "shelf")
    _focus_stage(browser)
    _key(browser, "Home")
    found = None
    for _ in range(60):
        raw = browser.eval(_PROBE)
        if raw:
            found = json.loads(raw)
            if found["ph"] != [0, 0] and found["focus"] and found["focus"] != found["ph"]:
                break
        _key(browser, "ArrowRight")
    assert found is not None, "the no-art game never reached the window"
    assert found["ph"] == found["slot"], f"{style}: placeholder {found['ph']} != slot {found['slot']}"
    assert found["ph"] == found["focus"] or abs(found["ph"][0] - found["focus"][0]) <= 1, (
        f"{style}: placeholder {found['ph']} differs from the focused cover {found['focus']}")
