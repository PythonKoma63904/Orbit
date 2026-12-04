"""Settings -> Appearance -> "Frosted glass on covers" (`display.glass_badges`).

The small labels and buttons that sit ON cover art (store badge, controller
badge, heart, time-to-beat chip, unlock count, the hover Play/Install pill) are
frosted glass: `backdrop-filter: blur()`. On All games that is ~5
compositor layers per cover, and unblurring them saves ~12% of a core whenever
anything animates. The user gets the choice; the shipped look is ON and stays
exactly as it was.

The painted half asserts the COMPUTED `backdrop-filter` in real Edge — never the
root attribute — because a rule that is written but loses the cascade (or is
spelled for a class nothing renders) is the failure this guards against.
Skips loudly without Edge.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()
needs_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the frosted-glass net DID NOT RUN. Check by "
    "hand: Settings -> Appearance, untick 'Frosted glass on covers', open All "
    "games — the badges on the covers must lose their blur and keep their "
    "place; restart orbit — still off."))

# Every badge the wall below renders. `.poster-play` is in the DOM at rest
# (opacity 0) so its computed style is measurable without a hover.
BADGES = [".src-badge", ".ctrl-badge", ".hltb-chip", ".poster-fav",
          ".poster-play"]
WALL_READY = ("document.querySelectorAll('#grid .poster').length >= 12 && "
              "document.querySelector('#grid .hltb-chip')")
_DATA = {}


# ---- the setting ------------------------------------------------------------

def test_the_glass_is_on_by_default():
    from app import config
    assert config.DEFAULT_SETTINGS["display"]["glass_badges"] is True


def test_a_settings_file_from_before_the_switch_reads_as_on(tmp_path):
    from app import config
    old = {**config.DEFAULT_SETTINGS,
           "display": {k: v for k, v in config.DEFAULT_SETTINGS["display"].items()
                       if k != "glass_badges"}}
    (tmp_path / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    config.forget_cached_settings()
    assert config.load_settings(tmp_path)["display"]["glass_badges"] is True


def test_put_the_looks_back_resets_it():
    """It is how orbit DRAWS the covers, so the Appearance reset owns it."""
    from pathlib import Path
    looks = (Path(__file__).resolve().parent.parent / "app" / "web" / "js"
             / "looks.js").read_text(encoding="utf-8")
    reset = looks.split("export const RESET_KEYS", 1)[1].split("];", 1)[0]
    assert '"glass_badges"' in reset


# ---- the painted half -------------------------------------------------------

@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("glass")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    conn = db.connect(data_dir / "library.db")
    for i in range(24):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, hltb_main_secs, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, ?, ?, '2026-01-01', '2026-01-01')",
            (f"Game {i:02d}", f"game {i:02d}", f"s{i}", i % 2, 3600 * (i + 2)))
    conn.commit()
    conn.close()
    _DATA["dir"] = data_dir
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1920, 1080)
    yield b
    b.close()


def _go(browser, url, ready, timeout=25.0):
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({ready})"):
                return
        except Exception:
            pass
        time.sleep(0.25)
    pytest.fail(f"{url}: {ready} never became true")


def _glass(browser):
    """{selector: [computed backdrop-filter, rect]} for the first of each."""
    return json.loads(browser.eval("JSON.stringify(Object.fromEntries(%s.map("
        "(s) => { const el = document.querySelector('#grid ' + s);"
        " if (!el) return [s, null];"
        " const r = el.getBoundingClientRect();"
        " return [s, [getComputedStyle(el).backdropFilter,"
        " [r.left, r.top, r.width, r.height].map(Math.round)]]; })))"
        % json.dumps(BADGES)))


def _on_disk():
    from app import config
    config.forget_cached_settings()
    return config.load_settings(_DATA["dir"])


@needs_edge
def test_switching_the_glass_off_unblurs_every_cover_badge_and_it_sticks(
        browser, app_url):
    _go(browser, f"{app_url}/#/library", WALL_READY)
    on = _glass(browser)
    missing = [s for s, v in on.items() if v is None]
    assert not missing, f"the seed rendered none of {missing}"
    for sel, (bf, _rect) in on.items():
        assert "blur" in bf, f"{sel} lost its glass with the switch ON: {bf!r}"

    _go(browser, f"{app_url}/#/settings/appearance",
        "document.querySelector('#glass-badges')")
    assert browser.eval("document.querySelector('#glass-badges').checked"), \
        "the switch does not show the default (on)"
    browser.eval("document.querySelector('#glass-badges').click()")
    deadline = time.time() + 12
    while time.time() < deadline and _on_disk()["display"]["glass_badges"]:
        time.sleep(0.3)
    assert _on_disk()["display"]["glass_badges"] is False, "the click was not saved"

    # Live: back to the wall in the SAME document — no reload.
    browser.eval("location.hash = '#/library'")
    deadline = time.time() + 15
    while time.time() < deadline and not browser.eval(f"!!({WALL_READY})"):
        time.sleep(0.2)
    off = _glass(browser)
    for sel, (bf, rect) in off.items():
        assert bf == "none", f"{sel} still frosted with the switch OFF: {bf!r}"
        assert rect == on[sel][1], (
            f"{sel} moved when the glass went: {on[sel][1]} -> {rect}")

    # A fresh document reads it from settings.json.
    _go(browser, f"{app_url}/#/library", WALL_READY)
    for sel, (bf, _rect) in _glass(browser).items():
        assert bf == "none", f"{sel} came back frosted after a reload: {bf!r}"

    # ...and back on restores the shipped look.
    from app import config
    config.update_settings(_DATA["dir"],
                           lambda s: s["display"].update(glass_badges=True))
    _go(browser, f"{app_url}/#/library", WALL_READY)
    for sel, (bf, _rect) in _glass(browser).items():
        assert "blur" in bf, f"{sel} stayed plain with the switch back ON: {bf!r}"
