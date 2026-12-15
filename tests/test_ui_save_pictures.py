""""Your saves" on a game's page, driven in a real page.

Headless Edge over CDP on a throwaway data dir. The saves are made up in tmp,
shaped like the real ones (Factorio zips with a preview.jpg, Cyberpunk folders
with a screenshot.png and metadata), and injected as the games' save folders —
no test reads the real disk. Checked at every window size the rule names: the row
is there, every tile paints its picture, nothing is clipped, the caption's two
lines don't collide, a hovered tile lifts into room of its own (not under the
heading, not past the scroller's edge), and a click opens the big picture.
"""
import io
import json
import os
import threading
import time
import zipfile

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the Your saves net DID NOT RUN. Check by hand: "
    "open Factorio's page; a 'Your saves' row of factory pictures, newest "
    "first; hover one (it lifts whole); click one (the big picture opens)."))

SIZES = [(1920, 1080), (1920, 720), (1280, 1080), (1280, 720), (1024, 1080), (1024, 720)]
T0 = time.time() - 86400
N_FACTORIO = 14


def _jpeg(i):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (640, 360), ((40 + 15 * i) % 256, 90, (200 - 11 * i) % 256)).save(
        buf, "JPEG", quality=85)
    return buf.getvalue()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    pytest.importorskip("PIL")
    from PIL import Image
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app

    root = tmp_path_factory.mktemp("saves-ui")
    factorio = root / "Factorio" / "saves"
    factorio.mkdir(parents=True)
    for i in range(N_FACTORIO):
        p = factorio / f"Made Up Base {i:02d}.zip"
        with zipfile.ZipFile(p, "w") as z:
            z.writestr(f"Made Up Base {i:02d}/preview.jpg", _jpeg(i))
        os.utime(p, (T0 + i * 60, T0 + i * 60))       # 13 is the newest
    cyberpunk = root / "Cyberpunk 2077"
    for i, (lvl, path, secs) in enumerate([(13, "StreetKid", 29880), (2, "Corporate", 3540)]):
        d = cyberpunk / f"ManualSave-{i}"
        d.mkdir(parents=True)
        buf = io.BytesIO()
        Image.new("RGB", (456, 256), (30, 180 - 60 * i, 200)).save(buf, "PNG")
        (d / "screenshot.png").write_bytes(buf.getvalue())
        (d / "sav.dat").write_bytes(b"\0")
        (d / "metadata.9.json").write_text(json.dumps({"Data": {"metadata": {
            "level": float(lvl), "lifePath": path, "playthroughTime": float(secs)}}}))
        for f in d.iterdir():
            os.utime(f, (T0 - i * 60, T0 - i * 60))

    data_dir = root / "data"
    data_dir.mkdir()
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    from tests.test_ui_couch import pin_guide
    pin_guide(data_dir)
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["STORE_EXTRAS_FETCHER"] = lambda *a, **k: {}
    app.config["DLC_RESOLVER"] = lambda *a, **k: []
    app.config["URI_OPENER"] = lambda *a, **k: None
    folders = {"Factorio": [factorio], "Cyberpunk 2077": [cyberpunk]}
    app.config["SAVE_PICTURE_FOLDERS"] = lambda game, reader: folders.get(reader.source, [])
    conn = db.connect(data_dir / "library.db")
    now = "2026-12-01T12:00:00+00:00"
    for gid, title, prov, pid in ((1, "Factorio", "steam", "427520"),
                                  (2, "Cyberpunk 2077", "gog", "1407385026"),
                                  (3, "Terraria", "steam", "381215")):
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " installed, owned, account_playtime_secs, launch_uri, added_at,"
            " updated_at, summary) VALUES (?,?,?,?,?,1,1,?,?,?,?,?)",
            (gid, title, title.lower(), prov, pid, 3600 * (10 + gid),
             f"steam://rungameid/{pid}" if prov == "steam" else None, now, now,
             "A game with a summary, so the page has its usual sections."))
    conn.commit()
    conn.close()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1440, 900)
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


def _goto(browser, url, ready):
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    return _wait(browser, ready, 25.0)


def _ev(browser, js):
    return json.loads(browser.eval(f"JSON.stringify((() => {{ {js} }})())"))


# The pictures load lazily, so the row is brought into view first — the
# check is "painted once the user scrolls to it", which is what the user sees.
_SHOWN = """(() => { const s = document.getElementById('saves-section');
  if (!s || getComputedStyle(s).display === 'none') return false;
  s.scrollIntoView({block: 'center'});
  const box = s.querySelector('#saves-strip').getBoundingClientRect();
  const seen = [...s.querySelectorAll('.save-card img')].filter(i => {
    const r = i.getBoundingClientRect(); return r.left < box.right && r.right > box.left; });
  return seen.length > 0 && seen.every(i => i.complete && i.naturalWidth > 0); })()"""

_MEASURE = """
const s = document.getElementById('saves-section');
s.scrollIntoView({block: 'center'});
const strip = s.querySelector('#saves-strip').getBoundingClientRect();
const head = s.querySelector('h2').getBoundingClientRect();
const view = document.getElementById('view');
const cards = [...s.querySelectorAll('.save-card')].map(c => {
  const r = c.getBoundingClientRect(), t = c.querySelector('.wide-title').getBoundingClientRect(),
        f = c.querySelector('.save-facts').getBoundingClientRect(), img = c.querySelector('img');
  return {top: r.top, bottom: r.bottom, left: r.left, right: r.right, h: r.height,
          tTop: t.top, tBottom: t.bottom, tLeft: t.left, tRight: t.right,
          fTop: f.top, fBottom: f.bottom, fRight: f.right,
          painted: img.complete && img.naturalWidth > 0,
          title: c.querySelector('.wide-title').textContent.trim()};
});
return {strip: {top: strip.top, bottom: strip.bottom, left: strip.left, right: strip.right},
        headBottom: head.bottom, cards, count: s.querySelector('#saves-count').textContent,
        sideways: view.scrollWidth - view.clientWidth,
        errs: window.__errs || []};
"""


class Hover:
    """CSS.forcePseudoState on one node — the REAL :hover rules."""

    def __init__(self, browser, selector):
        self.b = browser
        browser.ws.call("DOM.enable")
        browser.ws.call("CSS.enable")
        doc = browser.ws.call("DOM.getDocument", {"depth": -1})["result"]["root"]["nodeId"]
        self.node = browser.ws.call("DOM.querySelector", {
            "nodeId": doc, "selector": selector})["result"]["nodeId"]

    def __enter__(self):
        self.b.ws.call("CSS.forcePseudoState", {"nodeId": self.node,
                                                "forcedPseudoClasses": ["hover"]})
        time.sleep(0.45)                    # the .18s lift has landed
        return self

    def __exit__(self, *exc):
        self.b.ws.call("CSS.forcePseudoState", {"nodeId": self.node,
                                                "forcedPseudoClasses": []})


@pytest.mark.parametrize("w,h", SIZES)
def test_the_row_paints_whole_unclipped_and_lifts_into_room_at_every_size(
        browser, app_url, w, h):
    browser.resize(w, h)
    try:
        assert _goto(browser, f"{app_url}/#/game/1", _SHOWN), "no Your saves row painted"
        time.sleep(0.4)                                  # strip-nav's fit has run
        got = _ev(browser, _MEASURE)
        assert got["errs"] == [], got["errs"]
        assert got["count"].startswith(f"{N_FACTORIO} "), got["count"]
        cards = got["cards"]
        assert len(cards) == N_FACTORIO
        assert cards[0]["title"] == "Made Up Base 13", "not newest first"
        assert got["sideways"] <= 0, f"the page scrolls sideways by {got['sideways']}px"
        strip = got["strip"]
        on_screen = [c for c in cards if c["left"] < strip["right"] and c["right"] > strip["left"]]
        assert on_screen and all(c["painted"] for c in on_screen[:3])
        for c in on_screen:
            # nothing clipped top or bottom, and the caption sits inside its card
            assert c["top"] >= strip["top"] and c["bottom"] <= strip["bottom"], (c, strip)
            assert c["h"] >= 179
            assert c["tBottom"] <= c["fTop"] + 0.5, f"title runs into the facts: {c}"
            assert c["tTop"] >= c["top"] and c["fBottom"] <= c["bottom"], c
            assert c["fRight"] <= c["right"] and c["tRight"] <= c["right"], c
        with Hover(browser, "#saves-strip .save-card"):
            lifted = _ev(browser, """const c = document.querySelector('#saves-strip .save-card');
              const r = c.getBoundingClientRect(), s = document.getElementById('saves-strip')
                .getBoundingClientRect(), h = document.querySelector('#saves-section h2')
                .getBoundingClientRect();
              return {top: r.top, stripTop: s.top, headBottom: h.bottom,
                      moved: getComputedStyle(c).transform !== 'none'};""")
        assert lifted["moved"], "the hover rule never applied — nothing was measured"
        assert lifted["top"] >= lifted["stripTop"], f"the lift is clipped by the shelf: {lifted}"
        assert lifted["top"] >= lifted["headBottom"], f"the lift runs under the heading: {lifted}"
    finally:
        browser.resize(1440, 900)


def test_a_click_opens_the_big_picture_in_the_lightbox(browser, app_url):
    assert _goto(browser, f"{app_url}/#/game/1", _SHOWN)
    browser.eval("document.querySelector('#saves-strip .save-card').click()")
    assert _wait(browser, """(() => { const b = document.getElementById('lightbox');
      const i = b && b.querySelector('img');
      return getComputedStyle(b).display !== 'none' && i.complete && i.naturalWidth > 0
        && i.src.includes('w=1920'); })()""", 10), "the lightbox never showed the picture"
    browser.eval("document.getElementById('lightbox').click()")
    assert _wait(browser, "getComputedStyle(document.getElementById('lightbox')).display === 'none'", 5)


def test_cyberpunk_tiles_say_level_life_path_and_time_played(browser, app_url):
    assert _goto(browser, f"{app_url}/#/game/2", _SHOWN)
    got = _ev(browser, """return [...document.querySelectorAll('#saves-strip .save-card')].map(c =>
      [c.querySelector('.wide-title').textContent.trim(), c.querySelector('.save-facts').textContent]);""")
    assert [t for t, _ in got] == ["Level 13 · Street Kid", "Level 2 · Corpo"]
    assert got[0][1].startswith("8 h 18 min played · ")


def test_a_game_orbit_cannot_read_saves_for_has_no_row_at_all(browser, app_url):
    assert _goto(browser, f"{app_url}/#/game/3", "document.querySelector('.game-left')")
    time.sleep(1.0)                                     # the list has answered
    assert browser.eval(
        "getComputedStyle(document.getElementById('saves-section')).display") == "none"


def test_the_couch_game_page_has_the_row_and_a_opens_the_picture(browser, app_url):
    """Couch mode's detail page: a "Your saves" row of its own under the
    screenshots, reachable by the pad's focus rows, opening the couch lightbox."""
    browser.resize(1920, 1080)
    try:
        browser.goto(f"{app_url}/?t={time.time():.6f}#/fullscreen")
        assert _wait(browser, "document.querySelector('#fs-tabs button[data-i]')", 25)
        time.sleep(1.0)
        browser.eval("[...document.querySelectorAll('#fs-tabs button[data-i]')]"
                     ".find((b) => b.textContent.trim() === 'Library').click()")
        assert _wait(browser, "document.querySelector('.fs-wallview')", 10)
        browser.eval("document.querySelector('.fs2').dispatchEvent("
                     "new KeyboardEvent('keydown', {key: 'x', bubbles: true}))")
        assert _wait(browser, "document.querySelector('.fs-dp-hero')", 10), "X opened no detail page"
        if not _wait(browser, "document.querySelector('.fs-dp-save')", 10):
            pytest.fail("the couch detail page never showed a Your saves row")
        got = _ev(browser, """const imgs = [...document.querySelectorAll('.fs-dp-save')];
          return {n: imgs.length, head: imgs[0].closest('.fs-dp-sec').querySelector('h3').textContent,
                  shot: imgs[0].dataset.shot, w: imgs[0].getBoundingClientRect().width};""")
        gid = int(got["shot"].split("/api/games/")[1].split("/")[0])
        assert got["n"] == {1: 12, 2: 2}[gid]       # Factorio's 14 capped like the shots
        assert got["head"] == "Your saves"
        assert "w=1920" in got["shot"] and got["w"] > 300
        # by pad, not mouse: Down from the action buttons lands on the row
        # (this page has no screenshots), and A opens the picture
        key = ("document.querySelector('.fs2').dispatchEvent("
               "new KeyboardEvent('keydown', {key: '%s', bubbles: true}))")
        browser.eval(key % "ArrowDown")
        assert _wait(browser, "document.querySelector('.fs-dp-save.fs-dp-foc')", 5), (
            "Down never reached the Your saves row — it is not in the pad's focus rows")
        browser.eval(key % "Enter")
        assert _wait(browser, """(() => { const b = document.getElementById('fs-shotbox');
          return b && !b.hidden && b.querySelector('img').src.includes('w=1920'); })()""", 5)
    finally:
        browser.resize(1440, 900)
