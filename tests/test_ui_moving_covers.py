"""Moving covers in real Edge: WHEN a cover moves, and that the
moving picture sits exactly where the still one is.

The server half (what is fetched, kept, remembered) is tests/test_moving_covers.py.
Here the page: a real pointer (CDP `Input.dispatchMouseEvent`, not a forced
:hover — the module listens for pointer events) and couch focus driven by real
key presses. Asserted as shapes, never as milliseconds:

  * off (the default): pointing at a cover asks nothing and adds nothing;
  * on: a cover the pointer RESTS on gets one animated layer whose box is the
    still's box (the wall's hover zoom included), it plays, and it leaves the
    page the moment the pointer does — a sweep across the wall asks for
    nothing;
  * asleep (idle.js), a game running, or motion reduced: nothing moves;
  * couch: the focused portrait card moves, the next one takes over on a move.

Skips loudly without Edge.
"""
import io
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()
pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the moving-covers net DID NOT RUN. Check by "
    "hand: Settings -> Appearance, tick 'Moving covers', rest the mouse on a "
    "cover of a game SteamGridDB has a moving cover for (Terraria) — it must "
    "start moving within a second, sit exactly where the still cover is, and "
    "go still the moment the mouse leaves; untick it and nothing moves."))

# idle.js's AWAY_MS, shortened (the same shim tests/test_ui_idle.py uses)
_FAST = """(() => {
  const st = window.setTimeout;
  window.setTimeout = (f, ms, ...a) => st(f, ms === 60000 ? 300 : ms, ...a);
})();"""
# every moving-cover request the page makes, counted in the page
_COUNT = """(() => {
  window.__mc = [];
  const f = window.fetch;
  window.fetch = (u, ...a) => {
    if (String(u).includes('/moving-cover')) window.__mc.push(String(u));
    return f(u, ...a);
  };
})();"""
_DATA = {}


def _png(color):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (600, 900), color).save(buf, "PNG")
    return buf.getvalue()


def _animated_webp():
    from PIL import Image
    frames = [Image.new("RGB", (600, 900), c) for c in ((230, 40, 40), (40, 40, 230))]
    buf = io.BytesIO()
    frames[0].save(buf, "WEBP", save_all=True, append_images=frames[1:],
                   duration=120, loop=0)
    return buf.getvalue()


class _FakeSGDB:
    def animated_grids(self, sgdb_id):
        return [{"url": f"https://cdn.test/{sgdb_id}.webp", "mime": "image/webp"}]


class _Watcher:
    """Stands in for the playtime watcher; `playing` is flipped by a test."""
    playing = None

    def active_game_ids(self):
        return [self.playing] if self.playing else []

    def secs_since_play(self):
        return 0.0 if self.playing else None

    def chores_may_run(self):
        return not self.playing

    def __getattr__(self, name):          # everything else the app may ask
        return lambda *a, **k: None


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db, moving_covers
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("moving")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    covers = data_dir / "media" / "covers"
    covers.mkdir(parents=True, exist_ok=True)
    conn = db.connect(data_dir / "library.db")
    for i in range(1, 31):
        (covers / f"{i}.png").write_bytes(_png((20 + i * 7, 120, 90)))
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " owned, installed, sgdb_id, cover_path, added_at, updated_at)"
            " VALUES (?, ?, ?, 'steam', ?, 1, ?, ?, ?, '2026-01-01', '2026-01-01')",
            (i, f"Game {i:02d}", f"game {i:02d}", f"s{i}", i % 2, 1000 + i,
             f"covers/{i}.png"))
    conn.commit()
    conn.close()
    anim = _animated_webp()

    class _R:
        status_code = 200
        headers = {"Content-Length": str(len(anim))}

        def iter_content(self, chunk_size=65536):
            yield anim

        def close(self):
            pass

    app.config["SGDB_FACTORY"] = lambda: _FakeSGDB()
    app.config["MOVING_COVERS"] = moving_covers.MovingCovers(
        data_dir, get=lambda *a, **k: _R())
    watcher = _Watcher()
    app.config["WATCHER"] = watcher
    _DATA.update(dir=data_dir, watcher=watcher)
    server = create_server(app, host="127.0.0.1", port=0, threads=8)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1600, 900)
    b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": _FAST + _COUNT})
    yield b
    b.close()


@pytest.fixture(autouse=True)
def _reset():
    _switch(True)
    _DATA["watcher"].playing = None
    yield


def _switch(on, **display):
    from app import config
    config.update_settings(_DATA["dir"], lambda s: s["display"].update(
        moving_covers=on, **display))


def _until(browser, expr, timeout=8.0, why=""):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval(f"!!({expr})"):
            return
        time.sleep(0.1)
    raise AssertionError(why or f"timed out waiting for {expr}")


def _open(browser, app_url, route, ready):
    browser.ws.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
    browser.goto("about:blank")
    time.sleep(0.2)
    browser.goto(f"{app_url}/?t={time.time():.6f}#{route}")
    _until(browser, ready, 15, f"{route} never rendered ({ready})")
    time.sleep(0.6)


def _mouse(browser, x, y):
    browser.ws.call("Input.dispatchMouseEvent",
                    {"type": "mouseMoved", "x": x, "y": y})


def _centre(browser, sel, i=0):
    return browser.eval(
        f"(() => {{ const r = document.querySelectorAll({json.dumps(sel)})[{i}]"
        ".getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2]; })()")


def _layers(browser):
    """Every moving layer in the page, with its box and its still's box."""
    return json.loads(browser.eval("""JSON.stringify([...document.querySelectorAll('.moving-cover')].map((m) => {
      const s = m.previousElementSibling, a = m.getBoundingClientRect(), b = s.getBoundingClientRect();
      const card = m.parentElement.getBoundingClientRect();
      return { on: m.classList.contains('on'), opacity: getComputedStyle(m).opacity,
               display: getComputedStyle(m).display, decoded: m.naturalWidth > 0,
               gid: m.parentElement.dataset.gid || m.parentElement.dataset.id,
               layer: [a.left, a.top, a.width, a.height], still: [b.left, b.top, b.width, b.height],
               card: [card.left, card.top, card.right, card.bottom],
               stillIsCover: s.tagName === 'IMG' && !s.classList.contains('moving-cover') }; }))"""))


def _assert_over_its_still(layer):
    assert layer["stillIsCover"], "the layer was not laid right after its still cover"
    for a, b in zip(layer["layer"], layer["still"]):
        assert abs(a - b) < 0.75, (
            f"the moving cover is not exactly over the still one: layer "
            f"{layer['layer']} vs still {layer['still']}")


WALL = "document.querySelectorAll('#grid .poster[data-gid] img.poster-art').length >= 12"


def test_off_pointing_at_a_cover_asks_nothing(browser, app_url):
    _switch(False)
    _open(browser, app_url, "/library", WALL)
    _mouse(browser, *_centre(browser, "#grid .poster[data-gid]", 3))
    time.sleep(1.2)
    assert browser.eval("window.__mc.length") == 0, "the switch is off and it asked"
    assert _layers(browser) == []


def test_a_cover_rested_on_moves_exactly_over_its_still_and_stops_when_left(
        browser, app_url):
    _open(browser, app_url, "/library", WALL)
    _mouse(browser, *_centre(browser, "#grid .poster[data-gid]", 4))
    _until(browser, "document.querySelector('#grid .poster .moving-cover.on')", 8,
           "a cover the pointer rested on never started moving")
    time.sleep(0.4)                       # the hover zoom and the fade settle
    layers = _layers(browser)
    assert len(layers) == 1, f"one cover at a time, found {len(layers)}"
    m = layers[0]
    assert m["decoded"] and m["opacity"] == "1" and m["display"] != "none"
    _assert_over_its_still(m)
    # inside its card (the card's overflow clips it; it adds nothing outside)
    l, t, w, h = m["layer"]
    cl, ct, cr, cb = m["card"]
    assert l >= cl - 20 and t >= ct - 20 and l + w <= cr + 20 and t + h <= cb + 20
    # the pointer leaves the wall: gone from the page, not just hidden
    _mouse(browser, 5, 5)
    _until(browser, "!document.querySelector('.moving-cover')", 3,
           "the moving cover stayed in the page after the pointer left")


def test_a_sweep_across_the_wall_asks_for_nothing(browser, app_url):
    _open(browser, app_url, "/library", WALL)
    for i in range(8):
        _mouse(browser, *_centre(browser, "#grid .poster[data-gid]", i))
        time.sleep(0.05)
    _mouse(browser, 5, 5)
    time.sleep(0.8)
    assert browser.eval("window.__mc.length") == 0, (
        "sweeping the pointer across the wall asked for moving covers: "
        + browser.eval("JSON.stringify(window.__mc)"))
    assert _layers(browser) == []


def test_asleep_the_moving_cover_goes(browser, app_url):
    _open(browser, app_url, "/library", WALL)
    _mouse(browser, *_centre(browser, "#grid .poster[data-gid]", 5))
    _until(browser, "document.querySelector('.moving-cover.on')", 8)
    browser.ws.call("Emulation.setFocusEmulationEnabled", {"enabled": False})
    # A page that has had CDP input keeps REAL focus in headless Edge once the
    # emulation lets go (hasFocus() stayed true here, unlike test_ui_idle.py,
    # which never moves the mouse) — so say what clicking into another app says.
    browser.eval("document.hasFocus = () => false;"
                 " window.dispatchEvent(new Event('blur')); 1")
    _until(browser, "document.documentElement.hasAttribute('data-asleep')", 5)
    _until(browser, "!document.querySelector('.moving-cover')", 3,
           "orbit went to sleep and the cover kept moving")


HOME = "document.querySelectorAll('.mini-poster[data-gid] > img').length >= 4"


def test_while_a_game_runs_nothing_moves(browser, app_url):
    # On Home, not the wall: the wall repaints every cover when a game starts
    # (its running glow is part of what it paints), which would take the layer
    # with it and prove nothing about the moving cover's own rule. Home's
    # cards are only re-classed, so the layer stays unless the module stops it.
    _open(browser, app_url, "/", HOME)
    _mouse(browser, *_centre(browser, ".mini-poster[data-gid]", 1))
    _until(browser, "document.querySelector('.moving-cover.on')", 8)
    _DATA["watcher"].playing = 30
    browser.eval("import('/js/taskbar.js').then((m) => m._testHooks.pollNowPlaying())",
                 await_promise=True)
    _until(browser, "!document.querySelector('.moving-cover')", 3,
           "a game started and the cover kept moving")
    _mouse(browser, *_centre(browser, ".mini-poster[data-gid]", 2))
    time.sleep(1.2)
    assert _layers(browser) == [], "a cover moved while a game was running"


def test_with_motion_reduced_nothing_moves(browser, app_url):
    _switch(True, reduce_motion="on")
    try:
        _open(browser, app_url, "/library", WALL)
        _mouse(browser, *_centre(browser, "#grid .poster[data-gid]", 2))
        time.sleep(1.2)
        assert _layers(browser) == []
    finally:
        _switch(True, reduce_motion="off")


def test_a_home_cover_card_moves_too(browser, app_url):
    _open(browser, app_url, "/", HOME)
    _mouse(browser, *_centre(browser, ".mini-poster[data-gid]", 1))
    _until(browser, "document.querySelector('.mini-poster .moving-cover.on')", 8,
           "a Home cover card the pointer rested on never moved")
    time.sleep(0.4)
    _assert_over_its_still(_layers(browser)[0])


def _key(browser, key, code):
    browser.eval("document.querySelector('.fs2')?.focus(); 1")
    for kind in ("keyDown", "keyUp"):
        browser.ws.call("Input.dispatchKeyEvent", {
            "type": kind, "key": key, "code": key, "windowsVirtualKeyCode": code})


def test_couch_the_focused_cover_moves_and_hands_over(browser, app_url):
    browser.resize(1920, 1080)
    try:
        _open(browser, app_url, "/fullscreen", "document.querySelector('.fs-card.focus')")
        # the first row this seed gets is a row of WIDE cards — banners, which
        # stay still
        time.sleep(1.0)
        assert browser.eval("document.querySelector('.fs-card.focus').classList.contains('wide')")
        assert _layers(browser) == [], "a wide couch card (a banner) moved"
        _key(browser, "ArrowDown", 40)
        _until(browser, "document.querySelector('.fs-card.focus[data-id]:not(.wide) > img')", 5)
        _until(browser, "document.querySelector('.fs-card.focus .moving-cover.on')", 8,
               "the couch-focused cover never moved")
        time.sleep(0.4)
        first = _layers(browser)
        assert len(first) == 1
        _assert_over_its_still(first[0])
        _key(browser, "ArrowRight", 39)
        _until(browser, "document.querySelectorAll('.moving-cover').length === 1"
               f" && document.querySelector('.fs-card.focus .moving-cover.on')"
               f" && document.querySelector('.fs-card.focus').dataset.id !== '{first[0]['gid']}'",
               8, "the next focused cover did not take over")
        assert not browser.eval("window.__errs.length"), browser.eval("window.__errs")
    finally:
        browser.resize(1600, 900)
