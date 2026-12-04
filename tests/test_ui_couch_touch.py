"""Couch mode on a handheld (r35): MSI Claw, Lenovo Legion Go, ROG Ally.

A handheld is a 7-9" touchscreen at 1280x720-1280x800 CSS px (150%/200%
Windows scaling), with an Xbox-layout pad built in. Couch is its natural home,
and before r35 a finger could not get back out of a game's overlay at all —
the overlay covers the action bar, and nothing on it said "back".

Driven in real headless Edge with Chromium's own touch emulation: taps are
`Input.dispatchTouchEvent`, so the page sees `pointerType: "touch"` and a tap's
click is hit-tested where it LANDS — which is how the first version of this was
caught turning a tap on "B Back" into a tap on "LT Favorite".

What headless cannot prove (a real finger, a pinch, the Windows touch
keyboard, the extra buttons) has to be checked by hand on a real handheld.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_ui_couch import _frames, _seed, _seed_couch_extras, _settle_couch

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch TOUCH net DID NOT RUN. Check by hand "
    "on a touchscreen: in couch mode tap a cover, then tap Back (top-left) — "
    "you must land where you were; tap 'B Exit' in the bottom row — it must "
    "ask to exit, not heart a game."))

HANDHELD = (1280, 800, 1.5)          # a 1920x1200 handheld at 150%


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchtouch")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None      # this PC: not a handheld
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


def _screen(browser, w, h, dpr, touch=True):
    browser.ws.call("Emulation.setDeviceMetricsOverride", {
        "width": w, "height": h, "deviceScaleFactor": dpr, "mobile": False})
    browser.ws.call("Emulation.setTouchEmulationEnabled",
                    {"enabled": touch, "maxTouchPoints": 10 if touch else 1})


def _open(browser, app_url, size=HANDHELD, touch=True):
    _screen(browser, *size, touch=touch)
    browser.goto(f"{app_url}/?t={time.time():.6f}#/fullscreen")
    state = _settle_couch(browser)
    assert state["ok"] and not state["errs"], state
    # every PATCH/PUT this page sends from here on
    browser.eval("""(() => { window.__writes = []; const f = window.fetch;
      window.fetch = (u, o) => { const m = (o && o.method) || 'GET';
        if (m !== 'GET') __writes.push(m + ' ' + u + ' ' + ((o && o.body) || ''));
        return f(u, o); }; })()""")


def _tap(browser, x, y, settle=0.5):
    browser.ws.call("Input.dispatchTouchEvent",
                    {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    browser.ws.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    time.sleep(settle)


def _centre(browser, selector):
    r = browser.eval("JSON.stringify((() => { const e = document.querySelector(%s);"
                     " if (!e) return null; const r = e.getBoundingClientRect();"
                     " return [r.x + r.width / 2, r.y + r.height / 2]; })())"
                     % json.dumps(selector))
    got = json.loads(r)
    assert got, f"nothing on screen matches {selector}"
    return got


def _tap_on(browser, selector, settle=0.5):
    _tap(browser, *_centre(browser, selector), settle=settle)


def _kinds(browser):
    """What is up: the overlay, the menu, the exit prompt — by computed paint."""
    return json.loads(browser.eval("""JSON.stringify({
      overlay: !!document.querySelector('#fs-overlay')
        && getComputedStyle(document.querySelector('#fs-overlay')).display !== 'none',
      menu: !!document.querySelector('#fs-list')
        && getComputedStyle(document.querySelector('#fs-list')).display !== 'none',
      exit: !!document.querySelector('#fs-exit-confirm'),
      detail: !!document.querySelector('.fs-stage.fs-detailview'),
      touch: document.querySelector('.fs2').classList.contains('touch')})"""))


def _set_handheld(browser, value):
    browser.eval("fetch('/api/settings', {method: 'PUT', headers: {'Content-Type':"
                 " 'application/json'}, body: JSON.stringify({handheld: %s})})"
                 ".then(() => true)" % json.dumps(value), await_promise=True)


def test_the_first_tap_on_a_hint_does_what_that_hint_says(browser, app_url):
    """Every hint in the bottom row names a pad button, so a finger can press
    it. On a PC the detector doesn't know, the FIRST touch is what switches
    couch to touch — and that first tap must still land on the hint it was
    aimed at. The first draft drew the pills wider than the hints, so the tap
    that switched them on landed one pill to the left: "B Exit" hearted the
    game instead (Chromium hit-tests a tap where it lands, after pointerdown).

    Before the fix: the hints were spans, a tap did nothing."""
    _open(browser, app_url)
    assert not _kinds(browser)["touch"], "a desktop PC opened couch in touch mode"
    before = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-actbar [data-act]')]"
        ".map((b) => [b.dataset.act, b.getBoundingClientRect().x]))"))
    assert [a for a, _ in before][:1] == ["select"] and "back" in dict(before), before
    _tap_on(browser, "#fs-actbar [data-act=back]")
    k = _kinds(browser)
    assert k["touch"], "a touch on the screen did not switch couch to touch"
    assert k["exit"], f"tapping 'B Exit' did not ask to exit: {k}"
    assert not browser.eval("__writes.length"), (
        f"the first tap did something else as well: {browser.eval('JSON.stringify(__writes)')}")
    after = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-actbar [data-act]')]"
        ".map((b) => [b.dataset.act, b.getBoundingClientRect().x]))"))
    # the exit prompt has its own row; compare the home row by re-opening it
    _tap_on(browser, "#fs-actbar [data-act=back]")          # "B Stay in couch"
    assert not _kinds(browser)["exit"], "tapping 'B Stay in couch' left the prompt up"
    now = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#fs-actbar [data-act]')]"
        ".map((b) => [b.dataset.act, b.getBoundingClientRect().x]))"))
    assert [a for a, _ in now] == [a for a, _ in before], (before, now)
    for (act, x0), (_, x1) in zip(before, now):
        assert abs(x0 - x1) < 0.5, f"switching to touch moved the '{act}' hint {x1 - x0:+.1f}px"
    assert after, "the exit prompt's own hints are not tappable"


def test_a_finger_can_always_get_back(browser, app_url):
    """The overlay covers the action bar, so by touch it was a dead end: Play,
    Details, and no way back. Now a Back sits top-left (touch only); the ☰
    menu closes on a tap beside it; the game page's "B Back" is a button.

    Before the fix: no `.fs-ov-back`; a tap outside the menu did nothing."""
    _open(browser, app_url)
    _tap_on(browser, "#fs-shelves .fs-card.focus")
    assert _kinds(browser)["overlay"], "tapping a cover did not open it"
    back = json.loads(browser.eval("""JSON.stringify((() => {
      const b = document.querySelector('#fs-overlay .fs-ov-back');
      if (!b) return null; const r = b.getBoundingClientRect();
      return {display: getComputedStyle(b).display, h: r.height, top: r.top, left: r.left};
    })())"""))
    assert back and back["display"] != "none", f"the overlay has no Back for a finger: {back}"
    assert back["h"] >= 44, f"the overlay's Back is {back['h']}px tall — under a fingertip"
    _tap_on(browser, "#fs-overlay .fs-ov-back")
    assert not _kinds(browser)["overlay"], "tapping Back left the overlay up"
    # X by touch → the game page → its "B Back" hint
    _tap_on(browser, "#fs-actbar [data-act=x]", settle=0.8)
    assert _kinds(browser)["detail"], "tapping 'X Details' did not open the game page"
    _tap_on(browser, "#fs-actbar [data-act=back]")
    assert not _kinds(browser)["detail"], "tapping 'B Back' left the game page up"
    # ☰ by touch, then a tap on the dimmed area beside the card
    _tap_on(browser, "#fs-menu")
    assert _kinds(browser)["menu"], "tapping Menu did not open it"
    _tap(browser, 20, 400)
    assert not _kinds(browser)["menu"], "a tap beside the menu did not close it"


def test_the_tv_is_not_touched(browser, app_url):
    """Without a touch, couch is the TV that was signed off: no overlay Back, the hint
    row drawn as plain hints (no pill), and not one hint moved."""
    _open(browser, app_url, size=(1920, 1080, 1), touch=False)
    probe = """JSON.stringify((() => {
      const b = document.querySelector('#fs-actbar [data-act=select]');
      return {bg: getComputedStyle(b).backgroundColor, pad: getComputedStyle(b).paddingLeft,
              bar: document.querySelector('#fs-actbar').getBoundingClientRect().height,
              x: [...document.querySelectorAll('#fs-actbar .fs-act')].map((e) => e.getBoundingClientRect().x)};
    })())"""
    tv = json.loads(browser.eval(probe))
    assert tv["bg"] in ("rgba(0, 0, 0, 0)", "transparent") and tv["pad"] == "0px", tv
    assert tv["bar"] == 42, tv
    browser.eval("document.querySelector('#fs-shelves .fs-card.focus').click()")
    _frames(browser, 4)
    assert browser.eval("getComputedStyle(document.querySelector('#fs-overlay .fs-ov-back'))"
                        ".display") == "none", "the TV's overlay grew a touch Back"


def test_touch_hit_areas_are_finger_sized_and_move_nothing(browser, app_url):
    """A tab, a header button or a hint is 18-33px tall — under a fingertip
    (~44 CSS px). In touch mode each answers a tap 21px above and below its
    middle, and NOTHING on screen moves when touch mode switches on: a hint's
    pill only grows around the hint it was, every other box stays put."""
    _open(browser, app_url)
    layout = """JSON.stringify([...document.querySelectorAll(
      '#fs-tabs button, .fs-navbtn, #fs-actbar .fs-act, #fs-shelves .fs-card, #fs-hero, #fs-actbar')]
      .filter((e) => getComputedStyle(e).display !== 'none')
      .map((e) => { const r = e.getBoundingClientRect();
        return [e.matches('#fs-actbar .fs-act'), r.left, r.top, r.right, r.bottom]; }))"""
    rest = json.loads(browser.eval(layout))
    browser.eval("document.querySelector('.fs2').classList.add('touch')")
    _frames(browser, 2)
    now = json.loads(browser.eval(layout))
    assert len(now) == len(rest)
    for (hint, *old), (_, *new) in zip(rest, now):
        if hint:   # same left edge; the pill holds the hint's old box
            assert abs(new[0] - old[0]) < 0.5 and new[1] <= old[1] and new[2] >= old[2] \
                and new[3] >= old[3], f"a hint moved when touch came on: {old} → {new}"
        else:
            assert all(abs(a - b) < 0.5 for a, b in zip(old, new)), (
                f"switching to touch moved the layout: {old} → {new}")
    misses = json.loads(browser.eval("""JSON.stringify((() => {
      const out = [];
      for (const e of document.querySelectorAll('#fs-tabs button, .fs-navbtn, #fs-actbar [data-act]')) {
        if (getComputedStyle(e).display === 'none') continue;
        const r = e.getBoundingClientRect(), cx = r.x + r.width / 2, cy = r.y + r.height / 2;
        for (const dy of [-21, 21]) {
          const hit = document.elementFromPoint(cx, Math.min(innerHeight - 1, cy + dy));
          if (!hit || !(hit === e || e.contains(hit)))
            out.push([(e.innerText || '').trim().slice(0, 16), dy, hit && hit.className]);
        }
      }
      return out; })())"""))
    assert not misses, f"these miss a finger 21px off their middle: {misses}"


def test_a_handheld_opens_couch_ready_for_touch_and_the_users_word_wins(browser, app_url):
    """Detected (or set in Settings), a handheld's couch is drawn for touch from
    its first frame — no first tap spent switching it on. "Desktop" turns that
    off on a device the detector got wrong. And no pinch can zoom the shell:
    WebView2 leaves pinch-zoom on and a handheld has no Ctrl+0."""
    try:
        _set_handheld(browser, "handheld")
        _open(browser, app_url)
        assert _kinds(browser)["touch"], "a handheld opened couch without touch mode"
        assert browser.eval("getComputedStyle(document.querySelector('.fs2')).touchAction") \
            == "pan-x pan-y"
        _set_handheld(browser, "desktop")
        _open(browser, app_url)
        assert not _kinds(browser)["touch"], "'Desktop' still opened couch for touch"
    finally:
        _set_handheld(browser, "auto")


@pytest.mark.parametrize("size", [(1280, 800, 1.5), (1280, 720, 1.5), (1536, 864, 1.25)],
                         ids=["1200p@150", "1080p@150", "1080p@125"])
def test_the_wall_takes_the_column_it_was_a_few_pixels_short_of(browser, app_url, size):
    """At 1280 wide — most handhelds, and a 1080p TV at 150% — the Library wall
    beside its 380px panel fitted two Medium covers and left 242px of nothing
    between them and the panel: a column given up for 48px. The panel now
    narrows (never under 280) when that buys the column; at 1920 nothing moves.

    Before the fix: 2 columns at 1280, 3 at 1536."""
    _open(browser, app_url, size=size)
    browser.eval("document.querySelectorAll('#fs-tabs button')[1].click()")
    time.sleep(0.8)
    probe = """JSON.stringify((() => {
      const cards = [...document.querySelectorAll('#fs-wall .fs-card')];
      const top = cards[0].offsetTop;
      const cols = cards.filter((c) => c.offsetTop === top);
      const last = cols[cols.length - 1].getBoundingClientRect();
      const panel = document.querySelector('#fs-detail').getBoundingClientRect();
      return {cols: cols.length, card: cards[0].offsetWidth, panel: panel.width,
              gap: panel.left - last.right,
              logoOut: Math.max(0, ...[...document.querySelectorAll('#fs-detail > *')]
                .map((e) => e.getBoundingClientRect().right - panel.right))};
    })())"""
    m = json.loads(browser.eval(probe))
    want = {1280: 3, 1536: 4}[size[0]]
    assert m["cols"] == want, f"{m['cols']} columns of Medium covers at {size[0]} wide: {m}"
    assert 280 <= m["panel"] < 380, m
    assert m["gap"] < m["card"], f"a column's worth of nothing beside the wall: {m}"
    assert m["logoOut"] <= 0.5, f"the narrower panel's content spills out of it: {m}"
    # the approved 1920 wall: five columns beside the 380px panel, as ever
    _open(browser, app_url, size=(1920, 1080, 1), touch=False)
    browser.eval("document.querySelectorAll('#fs-tabs button')[1].click()")
    time.sleep(0.8)
    m = json.loads(browser.eval(probe))
    assert (m["cols"], m["panel"]) == (5, 380), m
