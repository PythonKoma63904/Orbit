"""The Shelf engine, in headless Edge.

The engine (app/web/js/shelf/engine.js) is driven by a probe page
(tests/fixtures/shelf/probe.html) with a stub style, against the REAL app CSS
(app.css manifest + motion.css). Each guard is one shape, never a millisecond:

  * only the covers inside the window are in the DOM, however big the library;
  * a focus move re-uses the pooled elements (no new cover element per key);
  * listeners are bound once per mount and removed at unmount;
  * every transition in the stage animates transform or opacity only;
  * reduced motion (the OS setting, or the engine's data-reduce) removes them.

Skips loudly without Edge, like the other UI nets. Its server serves the repo's
app/web and the probe folder only; no app route is added.
"""
import http.server
import pathlib
import socketserver
import threading
import time
from urllib.parse import urlparse

import pytest

from tests.cdp_driver import Browser, find_edge

ROOT = pathlib.Path(__file__).resolve().parents[1]
EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the SHELF ENGINE net DID NOT RUN. Check by hand: "
    "open the Shelf (once it is wired) with the arrow keys and confirm the "
    "covers move without the window ever holding more than a handful of covers."))

_ALLOWED_PREFIXES = ("/app/web/", "/tests/fixtures/shelf/")


class _Handler(http.server.SimpleHTTPRequestHandler):
    extensions_map = {
        **http.server.SimpleHTTPRequestHandler.extensions_map,
        ".js": "text/javascript", ".mjs": "text/javascript",
        ".css": "text/css", ".html": "text/html",
    }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=str(ROOT), **kwargs)

    def do_GET(self):
        path = urlparse(self.path).path
        if not path.startswith(_ALLOWED_PREFIXES):
            self.send_error(404)
            return
        super().do_GET()

    def log_message(self, *args):
        pass


@pytest.fixture(scope="module")
def probe_url():
    server = socketserver.ThreadingTCPServer(("127.0.0.1", 0), _Handler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}/tests/fixtures/shelf/probe.html"
    server.shutdown()
    server.server_close()


@pytest.fixture(scope="module")
def browser(probe_url):
    b = Browser(EDGE)
    _motion(b, "no-preference")
    b.goto(probe_url)
    deadline = time.time() + 15
    while time.time() < deadline:
        if b.eval("!!(window.shelfProbe && window.shelfProbe.ready)"):
            break
        time.sleep(0.1)
    else:
        b.close()
        raise AssertionError("the shelf probe page never loaded its engine")
    yield b
    b.close()


def _motion(browser, pref):
    """Pin the OS reduced-motion preference for this page ("reduce" or
    "no-preference"). Never inherited: a machine with animations switched off
    would otherwise pass or fail these tests for the wrong reason."""
    browser.ws.call("Emulation.setEmulatedMedia",
                    {"features": [{"name": "prefers-reduced-motion", "value": pref}]})


def _errors(browser):
    return browser.eval("(window.__errs || []).join(' | ')")


# ---------------------------------------------------------------- the window

@pytest.mark.parametrize("focus", [0, 150, 299])
def test_only_visible_covers_are_in_the_dom(browser, focus):
    """300 games, the window is 4 each side of focus: 9 covers at most."""
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval(f"window.shelfProbe.mount(300, {focus}); 1")
    count = browser.eval("window.shelfProbe.covers().length")
    assert 1 <= count <= 9, f"{count} covers in the DOM for a 300-game library"
    assert not _errors(browser), _errors(browser)


def test_focus_move_creates_no_elements(browser):
    """A focus move moves elements to their slots and recycles the ones that
    leave the window. After the mount, every cover in the DOM is one of the
    mount's elements, however far the focus travels and back."""
    browser.eval("window.shelfProbe.mount(300, 150); 1")
    browser.eval("window.__mounted = new Set(window.shelfProbe.covers()); 1")
    browser.eval("window.shelfProbe.key('ArrowRight', 25); 1")
    browser.eval("window.shelfProbe.key('ArrowLeft', 40); 1")
    browser.eval("window.shelfProbe.key('PageDown', 2); 1")
    outside = browser.eval(
        "window.shelfProbe.covers().filter(e => !window.__mounted.has(e)).length")
    assert outside == 0, f"{outside} cover elements were created by focus moves"
    assert browser.eval("window.shelfProbe.covers().length") <= 9
    assert not _errors(browser), _errors(browser)


# ---------------------------------------------------------------- listeners

def test_listeners_bound_once_per_mount(browser):
    """Mount, unmount, mount: the live listener count returns to the baseline
    on unmount and the second mount adds exactly what the first did."""
    browser.eval("window.shelfProbe.unmount(); 1")
    base = browser.eval("window.shelfProbe.liveListeners()")
    browser.eval("window.shelfProbe.mount(40, 5); 1")
    first = browser.eval("window.shelfProbe.liveListeners()")
    assert first > base, "a mount binds no listener at all — the guard sees nothing"
    browser.eval("window.shelfProbe.unmount(); 1")
    assert browser.eval("window.shelfProbe.liveListeners()") == base, \
        "unmount left listeners behind"
    browser.eval("window.shelfProbe.mount(40, 5); 1")
    assert browser.eval("window.shelfProbe.liveListeners()") == first, \
        "the second mount bound listeners the first did not"
    browser.eval("window.shelfProbe.unmount(); 1")


# ---------------------------------------------------------- transform only

_TRANSITIONS = """(() => {
  const ok = new Set(['transform', 'opacity']);
  const stage = window.shelfProbe.stage();
  const bad = [];
  for (const e of [stage, ...stage.querySelectorAll('*')]) {
    const cs = getComputedStyle(e);
    const props = cs.transitionProperty.split(',').map(s => s.trim());
    const durs = cs.transitionDuration.split(',').map(s => parseFloat(s));
    props.forEach((p, i) => {
      if ((durs[i % durs.length] || 0) > 0 && !ok.has(p)) bad.push(e.className + ':' + p);
    });
  }
  return bad;
})()"""


def test_no_layout_property_is_transitioned(browser):
    """Every transition in the stage with a real duration is transform or
    opacity. The covers must have one (or the walk proves nothing)."""
    browser.eval("window.shelfProbe.mount(60, 30); 1")
    time.sleep(0.2)
    assert browser.eval("window.shelfProbe.covers().length") > 0
    dur = browser.eval("getComputedStyle(window.shelfProbe.covers()[0]).transitionDuration")
    assert dur and dur != "0s", "a cover has no transition, so the guard checks nothing"
    bad = browser.eval(_TRANSITIONS)
    assert bad == [], f"the Shelf transitions layout properties: {bad}"
    browser.eval("window.shelfProbe.unmount(); 1")


def test_reduced_motion_removes_transitions(browser):
    """Settings → Motion at "system" follows the OS reduce-motion preference: the
    engine marks the stage, and every cover's transition computes to zero."""
    _motion(browser, "reduce")
    try:
        browser.eval("window.shelfProbe.setMotion('system'); 1")
        browser.eval("window.shelfProbe.unmount(); 1")
        browser.eval("window.shelfProbe.mount(20, 5); 1")
        assert browser.eval("window.shelfProbe.stage().hasAttribute('data-reduce')")
        durs = browser.eval(
            "window.shelfProbe.covers().map(e => getComputedStyle(e).transitionDuration)")
        assert durs and all(d in ("0s", "0ms") for d in durs), durs
    finally:
        _motion(browser, "no-preference")
        browser.eval("window.shelfProbe.setMotion('off'); window.shelfProbe.unmount(); 1")
    browser.eval("window.shelfProbe.mount(20, 5); 1")
    assert not browser.eval("window.shelfProbe.stage().hasAttribute('data-reduce')")
    durs = browser.eval(
        "window.shelfProbe.covers().map(e => getComputedStyle(e).transitionDuration)")
    assert durs and all(d not in ("0s", "0ms") for d in durs), \
        "motion is off with no reduce preference: the covers should animate"
    browser.eval("window.shelfProbe.unmount(); 1")


# ---------------------------------------------------------------- the look

_LOOK_CHECK = """(() => {
  const bad = [];
  for (const c of window.shelfProbe.covers()) {
    const off = Number(c.dataset.gid) - 1 - %d;
    const shade = parseFloat(c.querySelector('.shelf-shade').style.opacity);
    const lit = parseFloat(c.querySelector('.shelf-lit').style.opacity);
    const wantShade = Math.min(0.8, Math.abs(off) * 0.1);
    if (Number.isNaN(shade) || Math.abs(shade - wantShade) > 0.01) bad.push(c.dataset.gid + ':shade');
    if (lit !== (off === 0 ? 1 : 0)) bad.push(c.dataset.gid + ':lit');
  }
  return bad.join(' ');
})()"""


def test_the_look_is_painted_from_the_layout_and_survives_a_recycle(browser):
    """The engine paints each cover's shade and lit ring from the style's layout,
    on every render — including a pooled element whose children were swapped
    (refill). A shelf that never paints shows every cover as a black box."""
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval("window.shelfProbe.mount(300, 150); 1")
    assert browser.eval(_LOOK_CHECK % 150) == "", "wrong look on the first render"
    browser.eval("window.shelfProbe.key('ArrowRight', 25); 1")   # recycles the window's ends
    assert browser.eval(_LOOK_CHECK % 175) == "", "a recycled cover kept a stale look"
    assert not _errors(browser), _errors(browser)
    browser.eval("window.shelfProbe.unmount(); 1")


# ---------------------------------------------------------------- the contract

_CENTRE_CHECK = """(() => {
  const host = document.getElementById('host').getBoundingClientRect();
  const c = document.querySelector('.shelf-cover[data-gid="%d"]%s');
  if (!c) return 'no focused cover';
  const r = c.getBoundingClientRect();
  return JSON.stringify({ dx: (r.left + r.width / 2) - (host.left + host.width / 2) });
})()"""


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720)])
@pytest.mark.parametrize("style", ["glide", "orbit", "spines"])
def test_the_focused_cover_is_centred_on_the_stage(browser, style, size):
    # the measured element: a spine box is preserve-3d, so its rect would include
    # the cover face pushed out of it; the face is what the eye reads as the cover.
    face = " .shelf-cover-face" if style == "spines" else ""
    """One convention, the design's: a layout's tx/ty is absolute and the engine
    adds no second offset. The focused cover's centre sits on the stage's
    horizontal centre at the sweep sizes (the vertical place is the style's)."""
    import json
    w, h = size
    browser.eval("window.shelfProbe.unmount(); 1")
    focus = 20
    browser.eval(f"window.shelfProbe.mountStyle('{style}', 40, {focus}, {w}, {h}); 1")
    dx = json.loads(browser.eval(_CENTRE_CHECK % (focus + 1, face)))["dx"]
    assert abs(dx) <= 1.5, f"{style} at {w}x{h}: focused cover is {dx:+.1f}px off centre"
    assert not _errors(browser), _errors(browser)
    browser.eval("window.shelfProbe.unmount(); 1")


def test_the_app_motion_setting_switches_the_shelf_motion_off(browser):
    """Settings → Motion (theme.js) is the one answer, and it wins with the OS
    preference pinned to no-preference: on = every transition gone; off = they run."""
    _motion(browser, "no-preference")
    durs = "window.shelfProbe.covers().map(e => getComputedStyle(e).transitionDuration)"
    browser.eval("window.shelfProbe.setMotion('off'); 1")
    browser.eval("window.shelfProbe.mountStyle('glide', 40, 20, 1200, 700); 1")
    assert all(d not in ("0s", "0ms") for d in browser.eval(durs)), "motion setting off: covers should animate"
    browser.eval("window.shelfProbe.setMotion('on'); 1")
    browser.eval("window.shelfProbe.mountStyle('glide', 40, 20, 1200, 700); 1")
    assert browser.eval("window.shelfProbe.stage().hasAttribute('data-reduce')") is True
    assert all(d in ("0s", "0ms") for d in browser.eval(durs)), "motion setting on: no transition may run"
    browser.eval("window.shelfProbe.setMotion('off'); window.shelfProbe.unmount(); 1")


def test_the_meta_line_dots_and_the_orbit_ring_paint(browser):
    """The meta dots have a size (an unstyled <i> is invisible), and Orbit's ring
    is an SVG that actually draws its paths."""
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval("window.shelfProbe.mountStyle('glide', 40, 20, 1200, 700); 1")
    w = browser.eval("(() => { const d = document.querySelector('.shelf-info .shelf-meta .shelf-dot'); return d ? d.getBoundingClientRect().width : -1; })()")
    assert w > 0, f"the meta dot paints {w}px wide"
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval("window.shelfProbe.mountStyle('orbit', 40, 20, 1200, 700); 1")
    ring = browser.eval("(() => { const p = document.querySelector('.shelf-ring path'); return p ? p.getBoundingClientRect().width : -1; })()")
    assert ring > 0, f"the orbit ring draws {ring}px wide"
    browser.eval("window.shelfProbe.unmount(); 1")


_INFO_INSIDE = """(() => {
  const st = document.querySelector('.shelf-stage').getBoundingClientRect();
  const info = document.querySelector('.shelf-info');
  if (!info) return 'no info block';
  const r = info.getBoundingClientRect();
  return JSON.stringify({ h: r.height, l: r.left - st.left, t: r.top - st.top,
                          rgt: st.right - r.right, b: st.bottom - r.bottom });
})()"""


@pytest.mark.parametrize("size", [(1280, 720), (1280, 800), (1024, 720)])
@pytest.mark.parametrize("style", ["glide", "orbit", "spines"])
def test_the_info_block_stays_inside_the_stage(browser, style, size):
    """The focused game's info block is on screen at the desktop stage sizes:
    every edge of its box is inside the stage's box, and it has a height."""
    import json
    w, h = size
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval(f"window.shelfProbe.mountStyle('{style}', 40, 20, {w}, {h}); 1")
    box = json.loads(browser.eval(_INFO_INSIDE))
    assert box["h"] > 0, f"{style} at {w}x{h}: the info block is empty"
    for edge in ("l", "t", "rgt", "b"):
        assert box[edge] >= -0.5, f"{style} at {w}x{h}: the info block falls off the {edge} edge ({box})"
    assert not _errors(browser), _errors(browser)
    browser.eval("window.shelfProbe.unmount(); 1")


_TICKS = """(() => {
  const st = document.querySelector('.shelf-stage');
  const ticks = [...st.querySelectorAll('.shelf-tick')];
  if (!ticks.length) return JSON.stringify({ n: 0 });
  const t = ticks[0], cs = getComputedStyle(t), b = t.getBoundingClientRect();
  const info = st.querySelector('.shelf-info');
  const i = info ? info.getBoundingClientRect() : null;
  const hidden = i && b.left < i.right && b.right > i.left && b.top < i.bottom && b.bottom > i.top;
  return JSON.stringify({ n: ticks.length, w: b.width, h: b.height, bg: cs.backgroundColor,
                          under_info: !!hidden });
})()"""


def test_the_scrubber_ticks_paint_and_sit_clear_of_the_info_block(browser):
    """The scrubber's ticks were drawn with no colour (a transparent background),
    so no shot ever showed them. A tick must have a size, a visible colour and must
    not sit under the info block."""
    import json
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval("window.shelfProbe.mountStyle('glide', 300, 150, 1280, 720); 1")
    t = json.loads(browser.eval(_TICKS))
    assert t["n"] > 1, "a 300-game library draws its scrubber ticks"
    assert t["w"] > 0 and t["h"] > 0, f"a scrubber tick paints {t['w']}x{t['h']}px"
    assert t["bg"] not in ("rgba(0, 0, 0, 0)", "transparent"), f"a scrubber tick has no colour: {t['bg']}"
    assert not t["under_info"], "a scrubber tick is drawn under the info block"
    browser.eval("window.shelfProbe.unmount(); 1")


@pytest.mark.parametrize("style", ["glide", "orbit", "spines"])
def test_a_live_resize_keeps_the_info_block_on_the_stage(browser, style):
    """The window is resized while the Shelf is on screen (no reload): the stage
    follows the host, and so must the info block. Mounted at 1920x1080 and then
    shrunk to 1280x720, the block's box has to sit inside the stage again."""
    import json
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval(f"window.shelfProbe.mountStyle('{style}', 40, 20, 1920, 1080); 1")
    browser.eval("window.shelfProbe.resizeHost(1280, 720); 1")
    time.sleep(0.4)
    box = json.loads(browser.eval(_INFO_INSIDE))
    for edge in ("t", "b"):
        assert box[edge] >= -0.5, f"{style}: after a live resize the info block is off the {edge} edge ({box})"
    assert not _errors(browser), _errors(browser)
    browser.eval("window.shelfProbe.unmount(); 1")


def test_orbit_summary_has_a_light_shadow_over_the_hero(browser):
    """Orbit's grey summary sat on the bright hero unreadable (sweep 1440x800):
    it must carry the title's shadow, so the text reads over any picture."""
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval("window.shelfProbe.mountStyle('orbit', 40, 20, 1200, 700); 1")
    shadow = browser.eval("(() => { const s = document.querySelector('.shelf-info .shelf-sum');"
                          " return s ? getComputedStyle(s).textShadow : 'no summary'; })()")
    assert shadow not in ("none", "no summary"), f"the Orbit summary has no shadow: {shadow}"
    browser.eval("window.shelfProbe.unmount(); 1")
