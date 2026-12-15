"""Which part of a picture shows — driven in real headless Edge.

A point is dragged once in the art chooser, and every place that crops THAT
picture anchors its crop there (`game-art.js` `focusOf`). Asserted on the
computed `object-position` / `background-position` each surface actually
paints with, never on the attribute: a surface that keeps its own CSS default
over that point is exactly the bug this net exists for.

What headless cannot judge — whether the crops LOOK right on real art, and
the feel of dragging the dot — is a live check.
"""
import json
import threading
import time

import pytest
from PIL import Image

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the art FOCUS net DID NOT RUN. Check by hand: on "
    "a game page open More actions → Change background… → Choose the focus, "
    "drag the dot to one side, Save — the page's banner, Home's banner and "
    "couch mode must all keep that side in view."))

POINT = [20.0, 70.0]          # the point on game 1's banner
COVER_POINT = [50.0, 10.0]    # and on its cover


def _picture(path, size, left, right):
    """A picture whose two halves differ, so a crop's side is visible."""
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", size, left)
    im.paste(Image.new("RGB", (size[0] // 2, size[1]), right), (size[0] // 2, 0))
    im.save(path, "JPEG")


def _seed(data_dir):
    from app import config, db
    from app.db import games_repo
    # past the welcome wizard, or Home is the wizard
    config.update_settings(data_dir, lambda s: s.update(onboarded=True))
    from app.sync.base import OwnedGame
    conn = db.connect(data_dir / "library.db")
    titles = ["Neon City", "Quiet Field", "Rust Belt", "Salt Flats",
              "Tide Pool", "Umber Woods", "Violet Hour"]
    games_repo.upsert_owned(conn, "steam", [
        OwnedGame(str(100 + i), t, 3600 * (i + 1)) for i, t in enumerate(titles)])
    for gid in range(1, len(titles) + 1):
        _picture(data_dir / "media" / "covers" / f"{gid}.jpg", (300, 450),
                 (40, 160, 40), (160, 160, 40))
        games_repo.set_art_path(conn, gid, "cover_path", f"covers/{gid}.jpg")
        # five banners exactly: Home's carousel shows five, so every one of
        # them — game 1's included — is a slide
        if gid <= 5:
            _picture(data_dir / "media" / "backgrounds" / f"{gid}.jpg", (1200, 400),
                     (200, 40, 40), (40, 40, 200))
            games_repo.set_art_path(conn, gid, "background_path", f"backgrounds/{gid}.jpg")
    # Neon City is the last game played: the Library's banner, couch's first
    # "Continue playing" card and Home's "Jump back in" all show it
    conn.execute("UPDATE games SET last_played_at = '2026-12-01T20:00:00+00:00',"
                 " installed = 1 WHERE id = 1")
    conn.commit()
    games_repo.set_focus(conn, 1, "backgrounds/1.jpg", POINT)
    games_repo.set_focus(conn, 1, "covers/1.jpg", COVER_POINT)
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("artfocus")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["PROVIDERS"] = []
    app.config["HAS_KEYS"] = lambda: False
    _seed(data_dir)
    # Home asks for a dozen things at once; four threads queued them behind
    # each other under a loaded full-suite run
    server = create_server(app, host="127.0.0.1", port=0, threads=8)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


def _wait(browser, expr, timeout=12.0):
    # `!!` because a DOM node comes back over CDP as `{}`, which Python reads
    # as False — a wait on `querySelector(...)` would otherwise always time out
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({expr})"):
                return True
        except RuntimeError:
            pass
        time.sleep(0.1)
    return False


def _open(browser, app_url, route, ready, size=(1600, 900)):
    browser.resize(*size)
    browser.goto(f"{app_url}/?t={time.time():.6f}#{route}")
    assert _wait(browser, ready), f"{route} never painted {ready}"
    assert browser.eval("(window.__errs || []).length") == 0, browser.eval("window.__errs")


def _style(browser, selector, prop):
    return browser.eval(
        "(() => { const e = document.querySelector(%s); return e ? getComputedStyle(e)[%s] : null; })()"
        % (json.dumps(selector), json.dumps(prop)))


def _pos(p):
    return f"{p[0]:g}% {p[1]:g}%"


def test_every_crop_of_the_picture_anchors_on_the_point(browser, app_url):
    """Before the focus point existed, every one of these said its own default — `50% 0%` on the
    game page, `50% 28%` on Home, `50% 22%` in couch — whatever the user wanted."""
    # the game page's banner
    _open(browser, app_url, "/game/1", "document.querySelector('.game-page .hero')")
    assert _style(browser, ".game-page .hero", "backgroundPosition") == _pos(POINT)

    # the Library: the cover's own point on the wall, the banner's on the band
    _open(browser, app_url, "/library",
          "document.querySelector('.poster[data-gid=\"1\"] img.poster-art')")
    assert _style(browser, '.poster[data-gid="1"] img.poster-art',
                  "objectPosition") == _pos(COVER_POINT)
    assert _wait(browser, "getComputedStyle(document.querySelector('#lib-hero-art'))"
                          f".objectPosition === {json.dumps(_pos(POINT))}"), (
        _style(browser, "#lib-hero-art", "objectPosition"))

    # Home: the "Jump back in" card, and the banner once it reaches game 1
    _open(browser, app_url, "/", "document.querySelector('#home-hero .home-hero-bg')")
    # Home shows game 1's banner as a "Jump back in" card — unless game 1 is
    # the banner's FIRST slide, which Home then leaves out of every shelf
    # (`g.id !== heroId`); the slide itself is checked below either way
    # (the seeded carousel shuffles, so which one it is varies run to run)
    card = '.wide-card[data-gid="1"] .wide-art'
    if _wait(browser, f"!!document.querySelector({json.dumps(card)})", timeout=15):
        assert _style(browser, card, "objectPosition") == _pos(POINT)
    # the carousel turns by itself, so "which slide" and "what crop" are read
    # in ONE evaluation — step to game 1, then compare on the same frame
    want = json.dumps(_pos(POINT))
    assert _wait(browser, "(() => { const h = document.querySelector('#home-hero');"
                          " if (h.dataset.gameId !== '1') {"
                          " document.querySelector('.hero-nav.next')?.click(); return false; }"
                          " return getComputedStyle(h.querySelector('.home-hero-bg'))"
                          f".backgroundPosition === {want}; }})()"), (
        _style(browser, "#home-hero .home-hero-bg", "backgroundPosition"))

    # couch: its hero art and the backdrop wash, on the first card it focuses
    _open(browser, app_url, "/fullscreen", "document.querySelector('.fs2 .fs-card.focus')",
          size=(1920, 1080))
    assert browser.eval("document.querySelector('.fs-card.focus').dataset.id") == "1"
    assert _wait(browser, "getComputedStyle(document.querySelector('#fs-bg'))"
                          f".backgroundPosition === {json.dumps(_pos(POINT))}"), (
        _style(browser, "#fs-bg", "backgroundPosition"))
    assert _style(browser, "#fs-hero-art", "backgroundPosition") == _pos(POINT)
    assert _style(browser, '.fs-card[data-id="1"] img', "objectPosition") == _pos(COVER_POINT)


def test_a_picture_without_a_point_keeps_the_surfaces_own_crop(browser, app_url):
    _open(browser, app_url, "/game/2", "document.querySelector('.game-page .hero')")
    assert _style(browser, ".game-page .hero", "backgroundPosition") == "50% 0%"
    _open(browser, app_url, "/library",
          "document.querySelector('.poster[data-gid=\"2\"] img.poster-art')")
    assert _style(browser, '.poster[data-gid="2"] img.poster-art',
                  "objectPosition") == "50% 50%"


def _open_focus_step(browser, app_url, gid, size, kind="bg"):
    _open(browser, app_url, f"/game/{gid}", "document.querySelector('#edit-btn')", size)
    browser.eval("document.querySelector('#edit-btn').click()")
    browser.eval(f"document.querySelector('#change-{kind}').click()")
    assert _wait(browser, "getComputedStyle(document.querySelector('#art-focus-open'))"
                          ".display !== 'none'"), "no Choose the focus button"
    browser.eval("document.querySelector('#art-focus-open').click()")
    assert _wait(browser, "document.querySelector('#art-focus .af-pic')?.naturalWidth > 0")
    # every finite animation over (the route's view transition hit-tests the
    # whole page as <html> until it ends, so a drag would land on nothing)
    browser.eval(
        "Promise.race([Promise.all(document.getAnimations()"
        ".filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity)"
        ".map((a) => a.finished.catch(() => 0))),"
        " new Promise((r) => setTimeout(r, 2500))]).then(() => true)", await_promise=True)
    assert _wait(browser, "(() => { const r = document.querySelector('#art-focus .af-pic')"
                          ".getBoundingClientRect(); const e = document.elementFromPoint("
                          "r.left + r.width / 2, r.top + r.height / 2);"
                          " return !!e && !!e.closest('.af-stage'); })()"), (
        "the picture is not what a pointer on it hits")


def _rect(browser, selector):
    return json.loads(browser.eval(
        "JSON.stringify((() => { const r = document.querySelector(%s).getBoundingClientRect();"
        " return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; })())"
        % json.dumps(selector)))


def _mouse(browser, kind, x, y):
    browser.ws.call("Input.dispatchMouseEvent", {
        "type": kind, "x": x, "y": y, "button": "left",
        "buttons": 0 if kind == "mouseReleased" else 1, "clickCount": 1})


def test_choose_the_focus_saves_a_dragged_point_and_the_page_follows(browser, app_url):
    _open_focus_step(browser, app_url, 2, (1600, 900))
    pic = _rect(browser, "#art-focus .af-pic")
    # grab the picture near its middle and drag to three quarters across, a
    # quarter down — no API key needed: this game has no web art at all
    _mouse(browser, "mousePressed", pic["l"] + pic["w"] / 2, pic["t"] + pic["h"] / 2)
    _mouse(browser, "mouseMoved", pic["l"] + pic["w"] * 0.6, pic["t"] + pic["h"] * 0.4)
    _mouse(browser, "mouseMoved", pic["l"] + pic["w"] * 0.75, pic["t"] + pic["h"] * 0.25)
    _mouse(browser, "mouseReleased", pic["l"] + pic["w"] * 0.75, pic["t"] + pic["h"] * 0.25)
    x, y = (float(v.rstrip("%")) for v in
            _style(browser, "#art-focus .af-frame img", "objectPosition").split())
    assert abs(x - 75) <= 1 and abs(y - 25) <= 1, (x, y)
    # one arrow step, from the dot itself
    browser.eval("document.querySelector('.af-dot').dispatchEvent(new KeyboardEvent("
                 "'keydown', {key: 'ArrowRight', bubbles: true}))")
    x2 = float(_style(browser, "#art-focus .af-frame img", "objectPosition").split()[0].rstrip("%"))
    assert abs(x2 - (x + 1)) < 0.01
    browser.eval("document.querySelector('.af-save').click()")
    assert _wait(browser, "getComputedStyle(document.querySelector('#art-modal')).display === 'none'"
                          " && !!document.querySelector('.game-page .hero')")
    want = f"{x2:g}% {y:g}%"
    assert _wait(browser, "getComputedStyle(document.querySelector('.game-page .hero'))"
                          f".backgroundPosition === {json.dumps(want)}"), (
        _style(browser, ".game-page .hero", "backgroundPosition"), want)
    saved = json.loads(browser.eval(
        "fetch('/api/games/2').then((r) => r.json()).then((g) => g.art_focus)", await_promise=True))
    assert saved == {"backgrounds/2.jpg": [x2, y]}

    # and "Back to automatic" gives the page its own crop back
    _open_focus_step(browser, app_url, 2, (1600, 900))
    browser.eval("document.querySelector('.af-auto').click()")
    assert _wait(browser, "getComputedStyle(document.querySelector('.game-page .hero'))"
                          ".backgroundPosition === '50% 0%'")


@pytest.mark.parametrize("kind", ["bg", "cover"])
@pytest.mark.parametrize("size", [(1024, 720), (1280, 800), (1440, 900), (1920, 1080),
                                  (1920, 720)])
def test_the_focus_step_fits_inside_its_dialog_at_every_window_size(browser, app_url, size, kind):
    """`.modal` is max-height 80vh with no scroller of its own, so the step's
    picture has to give way to the dialog's budget — or the Save row paints
    below the panel on a short window (css-rules: "A dialog's max-height is a
    budget"). A 3:1 banner is short anyway; a 2:3 COVER drawn 616 px wide would
    be 924 px tall, which is the case the budget exists for. Containment is
    asserted, never a pixel size."""
    _open_focus_step(browser, app_url, 1, size, kind)
    modal = _rect(browser, ".modal.art-modal")
    w, h = size
    assert modal["t"] >= -0.5 and modal["b"] <= h + 0.5 and modal["l"] >= 0 and modal["r"] <= w
    for sel in (".af-pic", ".af-presets", ".af-previews", ".af-row"):
        r = _rect(browser, f"#art-focus {sel}")
        assert r["t"] >= modal["t"] - 0.5 and r["b"] <= modal["b"] + 0.5, (sel, r, modal)
        assert r["l"] >= modal["l"] - 0.5 and r["r"] <= modal["r"] + 0.5, (sel, r, modal)
    frames = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#art-focus .af-prev')].map((e) => {"
        " const r = e.getBoundingClientRect(); return [r.left, r.right, r.top, r.bottom]; }))"))
    for i, a in enumerate(frames):
        for b in frames[i + 1:]:
            assert not (a[0] < b[1] - 0.5 and b[0] < a[1] - 0.5
                        and a[2] < b[3] - 0.5 and b[2] < a[3] - 0.5), "two crops overlap"
    # the dot sits on the picture, where the saved point says
    pic, dot = _rect(browser, "#art-focus .af-pic"), _rect(browser, "#art-focus .af-dot")
    cx = (dot["l"] + dot["w"] / 2 - pic["l"]) / pic["w"] * 100
    cy = (dot["t"] + dot["h"] / 2 - pic["t"]) / pic["h"] * 100
    want = POINT if kind == "bg" else COVER_POINT
    assert abs(cx - want[0]) < 1 and abs(cy - want[1]) < 1, (cx, cy)


@pytest.mark.parametrize("preset", ["Top", "Left", "Bottom", "Right"])
def test_a_dot_on_the_pictures_edge_is_drawn_whole(browser, app_url, preset):
    """A point on an edge puts half the dot outside the picture. The first cut
    clipped the dot with the picture (`overflow: hidden` for the dimming), so a
    "Top" point read as a sliver of blue on the picture's rim."""
    _open_focus_step(browser, app_url, 1, (1280, 800), kind="cover")
    browser.eval("[...document.querySelectorAll('.af-preset')]"
                 f".find((b) => b.textContent === {json.dumps(preset)}).click()")
    dot = _rect(browser, "#art-focus .af-dot")
    # the dot's own outer pixels, on all four sides, hit the dot itself
    for x, y in ((dot["l"] + dot["w"] / 2, dot["t"] + 2), (dot["l"] + dot["w"] / 2, dot["b"] - 2),
                 (dot["l"] + 2, dot["t"] + dot["h"] / 2), (dot["r"] - 2, dot["t"] + dot["h"] / 2)):
        assert browser.eval(f"document.elementFromPoint({x}, {y})?.classList.contains('af-dot')"), (
            preset, x, y, browser.eval(f"document.elementFromPoint({x}, {y})?.className"))
