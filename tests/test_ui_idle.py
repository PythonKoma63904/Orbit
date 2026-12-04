"""Idle: orbit rests while nobody is looking, and lets go of what it no longer
shows.

Measured on a real library before this change: with the window on screen
and nobody touching it, the renderer used a quarter of a core on Home (70% on
All games) and the GPU process another eighth, and the renderer grew from
380 MB to 1.4 GB in ten minutes. Each guard here is one cause, asserted as a
SHAPE (per frame or not, held or running, kept or let go), never as a number of
milliseconds or megabytes:

  * the sidebar's orbit mark animated with SVG `animateMotion`, which runs on
    the page's main thread — a style recalc and a layout every frame, on every
    page, forever (and a re-layering of the whole page under it);
  * a lazy Home shelf's skeleton shimmered below the fold for the whole session;
  * nothing ever rested: a window in the background, behind a game, kept every
    loop, the banner, its trailers and the screen-only pollers going;
  * a Steam trailer that left the page was never let go — a looping HLS
    <video> is a "pending activity", so it kept itself, its buffers and every
    parent alive (each banner slide; the whole Home page after leaving it);
  * the Library's once-bound listeners were written inside the render
    function, so their closure kept the FIRST wall alive for the session.

"Away" is driven the way the real window gets there: a blur, then AWAY_MS with
no focus. The test shortens that one delay (and the banner's 12 s advance)
before the page boots, and uses CDP focus emulation for "the user is back".
Skips loudly without Edge, like the other nets.
"""
import json
import math
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the IDLE net DID NOT RUN. Check by hand before "
    "trusting this build: leave orbit on Home, click into another app for a "
    "minute with orbit still on screen — the banner, the sidebar planets and "
    "the trailer must hold still, and carry on the moment the mouse moves over "
    "orbit; Task Manager must show orbit's WebView near 0% CPU while it rests."))

# orbit's own delays, shortened for the test: a setTimeout of exactly AWAY_MS
# (idle.js) and the banner's 12 s auto-advance (home.js)
_FAST = """(() => {
  const st = window.setTimeout, si = window.setInterval;
  window.setTimeout = (f, ms, ...a) => st(f, ms === 60000 ? 300 : ms, ...a);
  window.setInterval = (f, ms, ...a) => si(f, ms === 12000 ? 400 : ms, ...a);
})();"""


def _seed(data_dir):
    from app import config, db
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data_dir / "library.db")
    # owned, with key art (so the banner has five slides), varied play
    for i in range(40):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, igdb_id, cover_path, background_path,"
            " total_playtime_secs, last_played_at, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, ?, ?, 'covers/1.jpg',"
            " 'backgrounds/1.jpg', ?, ?, '2026-01-01', '2026-01-01')",
            (f"Game {i:02d}", f"game {i:02d}", f"s{i}", i % 2, 9000 + i,
             0 if i % 3 else 3600 * i,
             None if i % 3 else f"2026-01-{(i % 27) + 1:02d}T10:00:00+00:00"))
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("idledata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": _FAST})
    b.ws.call("Performance.enable")
    yield b
    b.close()


def _until(browser, expr, timeout=8.0, why=""):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval(f"!!({expr})"):
            return True
        time.sleep(0.1)
    raise AssertionError(why or f"timed out waiting for {expr}")


def _open(browser, url, ready):
    """A FRESH page (focused, awake) on `url`, once `ready` is true."""
    browser.ws.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
    browser.goto("about:blank")
    time.sleep(0.2)
    browser.goto(url)
    _until(browser, ready, 12, f"{url} never rendered ({ready})")
    time.sleep(1.0)                      # let the first render's tail settle


def _leave(browser):
    """The user clicks into another app: the window blurs and keeps no focus."""
    browser.ws.call("Emulation.setFocusEmulationEnabled", {"enabled": False})
    browser.eval("window.dispatchEvent(new Event('blur')); 1")
    _until(browser, "document.documentElement.hasAttribute('data-asleep')", 5,
           "a window left in the background for AWAY_MS never went to sleep")


def _come_back(browser):
    browser.ws.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
    browser.eval("window.dispatchEvent(new Event('focus')); 1")
    _until(browser, "!document.documentElement.hasAttribute('data-asleep')", 5,
           "focus came back and orbit stayed asleep")


def _metric(browser, name):
    return next(m["value"] for m in browser.ws.call(
        "Performance.getMetrics")["result"]["metrics"] if m["name"] == name)


_RUNNING_LOOPS = ("document.getAnimations().filter(a => a.playState === 'running'"
                  " && a.effect && a.effect.getTiming().iterations === Infinity)")


# ---------------------------------------------------------------- per frame

@pytest.mark.parametrize("route, ready", [
    ("#/", "document.querySelector('.home-hero')"),
    ("#/library", "document.querySelector('#grid .poster')"),
    ("#/settings", "document.querySelector('#view .panel, #view .settings')"),
])
def test_an_idle_page_recalculates_nothing_per_frame(browser, app_url, route, ready):
    """Awake, on screen, untouched: no style recalc once a frame.

    The sidebar mark's SVG `animateMotion` cost a style recalc AND a layout on
    every frame of every page (60/s measured here and in the real window), and
    on a big library wall the repaint under it was 70% of a core.
    Its planets now ride compositor transforms. Home's below-the-fold skeleton
    shimmer was the other per-frame painter (it holds until it comes near)."""
    _open(browser, f"{app_url}/{route}", ready)
    # hold the banner (it pauses under the pointer): its slide changes are
    # real work, just not per-frame work — and this module runs it at 400 ms
    browser.eval("document.querySelector('.home-hero-wrap')"
                 "?.dispatchEvent(new MouseEvent('mouseenter')); 1")
    time.sleep(0.5)
    secs = 2.0
    before = _metric(browser, "RecalcStyleCount")
    time.sleep(secs)
    recalcs = _metric(browser, "RecalcStyleCount") - before
    frames = 60 * secs
    assert recalcs < frames / 4, (
        f"{route}: {recalcs:.0f} style recalcs in {secs:.0f}s of doing nothing "
        f"— something animates on the main thread every frame (an SVG "
        f"<animate…>, a background-position shimmer, a JS loop). Running: "
        f"{browser.eval('document.getAnimations().filter(a => a.playState === `running`).map(a => a.animationName).join()')}")


def test_the_sidebar_planets_ride_the_old_orbits_without_smil(browser, app_url):
    """Same drawing, same motion — on the compositor.

    The planets were SVG `animateMotion` along `M8,40 a32,11 …` (16 s) and
    `M21,40 a19,7 …` (9 s, begun 5 s in) inside `rotate(18 40 40)`. Seek the
    CSS animations to a dozen moments and each planet must sit where the SVG
    path put it then — on its ring, at its phase."""
    _open(browser, f"{app_url}/#/settings", "document.getElementById('brand-logo')")
    assert not browser.eval(
        "!!document.querySelector('#brand animate, #brand animateMotion, "
        "#brand animateTransform')"), (
        "the sidebar mark animates with SMIL again — main-thread work every frame")

    def smil(t, period, begin, rx, ry):
        th = 2 * math.pi * (t - begin) / period
        x, y = -rx * math.cos(th), ry * math.sin(th)
        a = math.radians(18)
        return (40 + x * math.cos(a) - y * math.sin(a),
                40 + x * math.sin(a) + y * math.cos(a))

    probe = r"""(t) => {
      const mark = document.getElementById('brand-logo');
      const anims = mark.getAnimations({ subtree: true });
      anims.forEach(a => { a.pause(); a.currentTime = t * 1000; });
      const m = mark.getBoundingClientRect();
      const out = [...mark.querySelectorAll('.ol-dot')].map(el => {
        const r = el.getBoundingClientRect();
        return [(r.left + r.width / 2 - m.left) / m.width * 80,
                (r.top + r.height / 2 - m.top) / m.height * 80]; });
      anims.forEach(a => a.play());
      return JSON.stringify({ out, size: m.width, n: anims.length });
    }"""
    worst = 0.0
    for t in [0, 1, 2.25, 3.3, 4, 5.5, 7, 8, 9.9, 12, 13.7, 15.2]:
        got = json.loads(browser.eval(f"({probe})({t})"))
        assert got["n"] == 4 and len(got["out"]) == 2, got
        want = [smil(t, 16, 0, 32, 11), smil(t, 9, -5, 19, 7)]
        for (gx, gy), (wx, wy) in zip(got["out"], want):
            worst = max(worst, math.hypot(gx - wx, gy - wy) * got["size"] / 80)
    assert worst < 0.75, (
        f"a planet strays {worst:.2f}px from where the old orbit had it")


# ------------------------------------------------------------------ asleep

def test_asleep_every_loop_holds_and_waking_carries_on(browser, app_url):
    """Asleep: no infinite animation runs, SMIL marks pause — and a FINITE one
    (a toast sliding in) still plays, or a window on screen would show a toast
    frozen at its first frame. Awake: the loops carry on from the frame they
    held, not from the start and not jumped ahead by the time asleep."""
    _open(browser, f"{app_url}/#/", "document.querySelector('.home-hero')")
    assert browser.eval(f"{_RUNNING_LOOPS}.length") > 0, "precondition: no loops on Home"
    _leave(browser)
    assert browser.eval(f"{_RUNNING_LOOPS}.length") == 0, (
        "asleep, and still looping: "
        + browser.eval(f"{_RUNNING_LOOPS}.map(a => a.animationName).join()"))
    assert browser.eval("[...document.querySelectorAll('.boot-mark, .orbit-load')]"
                        ".every(s => s.animationsPaused())"), "a SMIL mark kept turning"
    aura = ("document.getAnimations().find(a => a.animationName === 'ambient-breathe')")
    time.sleep(0.3)                       # the hold lands at the next style pass
    held = browser.eval(f"{aura}.currentTime")
    # a toast-like finite animation, started while asleep, must still finish
    assert browser.eval("""new Promise(res => {
      const el = document.createElement('div');
      el.style.cssText = 'position:fixed;left:0;top:0;width:10px;height:10px;'
        + 'animation: toast-in .3s ease';
      document.body.append(el);
      const a = el.getAnimations()[0];
      a.finished.then(() => { el.remove(); res(true); });
      setTimeout(() => res(a.playState), 2000);
    })""", await_promise=True) is True, "a finite animation froze while asleep"
    time.sleep(1.5)
    assert browser.eval(f"{aura}.currentTime") == held, "the aura moved while asleep"
    _come_back(browser)
    time.sleep(0.3)
    assert browser.eval(f"{_RUNNING_LOOPS}.length") > 0, "woke up and nothing moves"
    jump = browser.eval(f"{aura}.currentTime") - held
    assert 0 <= jump < 1200, (
        f"the aura did not carry on from where it held (moved {jump:.0f}ms)")


def test_asleep_the_banner_and_the_screen_pollers_go_quiet(browser, app_url):
    """The banner holds its slide and nothing that only feeds the screen is
    fetched (the 2 s metadata poll); both pick up again on waking."""
    _open(browser, f"{app_url}/#/", "document.querySelector('.home-hero[data-game-id]')")
    browser.eval("performance.setResourceTimingBufferSize(10000); 1")
    polls = ("performance.getEntriesByType('resource')"
             ".filter(e => e.name.includes('/api/metadata/status')).length")
    slide = "document.querySelector('.home-hero').dataset.gameId"
    _until(browser, f"{slide} !== {json.dumps(browser.eval(slide))}", 4,
           "precondition: the banner never advanced while awake")
    _leave(browser)
    time.sleep(0.3)
    at, n = browser.eval(slide), browser.eval(polls)
    time.sleep(4.5)
    assert browser.eval(slide) == at, "the banner kept advancing while asleep"
    assert browser.eval(polls) == n, (
        f"asleep, and the metadata poll still ran {browser.eval(polls) - n}x")
    _come_back(browser)
    _until(browser, f"{polls} > {n}", 4, "waking did not resume the poll")
    _until(browser, f"{slide} !== {json.dumps(at)}", 4, "waking did not resume the banner")


# ------------------------------------------------------------ letting go

# A real, playable clip without a network: record a canvas for a moment.
_CLIP = """(async () => {
  const c = document.createElement('canvas'); c.width = 64; c.height = 36;
  const g = c.getContext('2d'); let f = 0;
  const paint = setInterval(() => { g.fillStyle = `hsl(${f++ * 37 % 360},80%,50%)`;
                                    g.fillRect(0, 0, 64, 36); }, 30);
  const rec = new MediaRecorder(c.captureStream(30), { mimeType: 'video/webm' });
  const parts = []; rec.ondataavailable = (e) => parts.push(e.data);
  rec.start(); await new Promise(r => setTimeout(r, 900)); rec.stop();
  await new Promise(r => { rec.onstop = r; }); clearInterval(paint);
  const url = URL.createObjectURL(new Blob(parts, { type: 'video/webm' }));
  const real = window.fetch;
  window.fetch = (u, ...rest) => String(u).includes('/api/games/424242/trailer')
    ? Promise.resolve(new Response(JSON.stringify({ hls: url }),
        { headers: { 'content-type': 'application/json' } }))
    : real(u, ...rest);
  const { playTrailer } = await import('/js/trailer.js');
  const box = document.createElement('div'); box.id = 'idle-box';
  document.body.append(box);
  window.__clip = await playTrailer(box, { owner: 'games/424242', className: 'idle-trailer' });
  return !!window.__clip;
})()"""


def test_a_trailer_that_leaves_the_page_is_let_go(browser, app_url):
    """Gone from the page — whichever surface took it out — a trailer's source
    is emptied, so the engine lets the player go.

    Before this fix it never did. A looping HLS <video> that has left the
    page is still loading, which the engine counts as a pending activity — a
    GC root — so every banner slide's trailer lived on (56 of them after ten
    minutes on Home, the renderer at 1.4 GB) and held the whole detached page
    under it: leaving Home kept all of Home."""
    _open(browser, f"{app_url}/#/settings", "document.querySelector('#view .panel, #view .settings')")
    assert browser.eval(_CLIP, await_promise=True), "precondition: the clip never played"
    v = "window.__clip"
    _until(browser, f"!{v}.paused && {v}.currentTime > 0", 5, "precondition: not playing")
    browser.eval("document.getElementById('idle-box').remove(); 1")
    _until(browser, f"!{v}.hasAttribute('src')", 3,
           "a trailer that left the page kept its source — it is never let go")
    assert browser.eval(f"{v}.networkState") == 0     # NETWORK_EMPTY


def test_an_ambient_trailer_rests_while_asleep(browser, app_url):
    """Asleep: a muted (ambient) trailer pauses on its frame, and plays on
    when the user is back — none of it decoding for an empty room."""
    _open(browser, f"{app_url}/#/settings", "document.querySelector('#view .panel, #view .settings')")
    assert browser.eval(_CLIP, await_promise=True), "precondition: the clip never played"
    v = "window.__clip"
    _until(browser, f"!{v}.paused && {v}.currentTime > 0", 5, "precondition: not playing")
    _leave(browser)
    assert browser.eval(f"{v}.paused"), "an ambient trailer kept playing while asleep"
    _come_back(browser)
    _until(browser, f"!{v}.paused", 4, "the trailer did not play on after waking")


def test_leaving_the_library_keeps_no_more_than_its_last_wall(browser, app_url):
    """After visiting the Library twice and leaving, at most ONE detached wall
    may survive a GC (library.js's own `container`, the last visit).

    The Library's two once-bound document listeners were written inside
    renderLibrary(): an arrow function keeps its whole enclosing scope, so
    they held that FIRST visit's `view` — every poster of it — for the whole
    session (heap snapshot: <main id="view"> ← closure context `view` ←
    the document's click listener)."""
    _open(browser, f"{app_url}/#/library", "document.querySelector('#grid .poster')")
    for route, ready in [("#/settings", "#view .panel, #view .settings"),
                         ("#/library", "#grid .poster"),
                         ("#/settings", "#view .panel, #view .settings")]:
        browser.eval(f"location.hash = '{route}'; 1")
        _until(browser, f"document.querySelector('{ready}')", 8)
        time.sleep(0.6)
    time.sleep(1.2)                       # the router's 1 s scroll re-pin lets go
    browser.ws.call("HeapProfiler.enable")
    for _ in range(2):
        browser.ws.call("HeapProfiler.collectGarbage")
    browser.ws.call("DOM.enable")
    trees = browser.ws.call("DOM.getDetachedDomNodes")["result"]["detachedNodes"]

    def has_grid(node):
        attrs = node.get("attributes", [])
        if dict(zip(attrs[::2], attrs[1::2])).get("id") == "grid":
            return True
        return any(has_grid(c) for c in node.get("children", []))

    walls = sum(1 for t in trees if has_grid(t["treeNode"]))
    assert walls <= 1, (
        f"{walls} detached library walls survived a GC after two visits — a "
        f"closure is holding a wall it no longer shows")
