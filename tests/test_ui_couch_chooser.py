"""The couch layout chooser: the live preview, the
layout swap under the stack, the ☰ Layout sheet, and questions asked inside
couch. Runs in headless Edge over a COPY of the seeded data dir (tests/
test_ui_couch.py's seed). Rail and Bands are not READY in this tree, so a pick
of either draws Guide — the swap is then Guide→Guide, and the requests the
engine receives (`__couch.requested()`) are what proves the swap was asked for.
"""
import json
import threading
import time
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_ui_couch import _seed, _seed_couch_extras

EDGE = find_edge()
pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the chooser suite DID NOT RUN. Check by hand: "
    "Settings → Couch mode → Choose and preview…, each layout's preview, then "
    "☰ → Layout, Down, B; and a Yes/No question from couch mode."))

# every request the server answered during the suite (method, path)
CALLS = []

# the desktop window sizes the chooser must fit
DESKTOP_SIZES = [(w, h) for w in (1920, 1600, 1440, 1280, 1024) for h in (1080, 900, 800, 720)]


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app
    from flask import request

    data_dir = tmp_path_factory.mktemp("couchchooser")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    app.before_request(lambda: CALLS.append((request.method, request.path)))
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield {"url": f"http://127.0.0.1:{server.effective_port}", "data": data_dir}
    server.close()


@pytest.fixture(scope="module")
def browser(env):
    b = Browser(EDGE)
    yield b
    b.close()


def _until(browser, expr, timeout=15.0):
    """Poll a JS expression until it is truthy (the app boots asynchronously)."""
    end = time.time() + timeout
    while time.time() < end:
        if browser.eval(f"!!({expr})"):
            return True
        time.sleep(0.2)
    raise AssertionError(f"never became true: {expr}")


def _key(browser, key, wait=0.4):
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent(new KeyboardEvent("
                 "'keydown', {key: %s, bubbles: true, cancelable: true}))" % json.dumps(key))
    time.sleep(wait)


def _couch(browser, url):
    browser.goto(f"{url}/#/fullscreen")
    _until(browser, "window.__couch && document.querySelector('.fs2 #fs-actbar')")


@pytest_edge
def test_the_preview_never_touches_the_window_or_settings(browser, env):
    """The preview page is a picture: it only GETs. Checked by the SERVER's log
    (every request it answered), not by the page — and the settings file's bytes
    must be the same after a tour of all three layouts."""
    settings = env["data"] / "settings.json"
    before = settings.read_bytes() if settings.exists() else b""
    CALLS.clear()                      # from the page load on: the library GETs count
    browser.goto(f"{env['url']}/couch-preview.html?shell=guide")
    _until(browser, "window.couchPreview")
    for shell in ["bands", "rail", "guide", "bands", "rail"]:
        browser.eval(f"window.couchPreview.setShell({json.dumps(shell)})")
        time.sleep(0.3)
    time.sleep(0.5)
    assert CALLS, "the preview asked the server for nothing — it did not draw"
    writes = [c for c in CALLS if c[0] != "GET"]
    assert not writes, f"the preview wrote to the server: {writes}"
    assert not [c for c in CALLS if c[1].startswith("/api/window/")], (
        "the preview touched the window (fullscreen or otherwise)")
    after = settings.read_bytes() if settings.exists() else b""
    assert before == after, "the preview changed settings.json"


@pytest_edge
def test_switching_layout_keeps_the_stack_and_the_focused_game(browser, env):
    _couch(browser, env["url"])
    browser.eval("window.__couch.go('game')")
    _until(browser, "window.__couch.kinds().includes('detail')")
    kinds = browser.eval("JSON.stringify(window.__couch.kinds())")
    focus = browser.eval("window.__couch.focusedId()")
    assert focus is not None, "the game page should have a focused game to keep"
    browser.eval("window.__couch.setShell('bands')")
    time.sleep(0.4)
    assert browser.eval("JSON.stringify(window.__couch.kinds())") == kinds
    assert browser.eval("window.__couch.focusedId()") == focus
    assert "bands" in json.loads(browser.eval("JSON.stringify(window.__couch.requested())"))


@pytest_edge
def test_b_in_the_chooser_puts_the_old_layout_back(browser, env):
    _couch(browser, env["url"])
    browser.eval("window.__couch.go('menu')")
    _until(browser, "document.querySelector('#fs-list:not([hidden])')")
    # ☰ → Layout (the in-place sheet), by its own line, as a tap would
    browser.eval("[...document.querySelectorAll('#fs-list .fs-list-item')]"
                 ".find((b) => b.textContent.startsWith('Layout'))?.click()")
    _until(browser, "[...document.querySelectorAll('#fs-list .fs-list-item')]"
                    ".some((b) => b.textContent.startsWith('Bands'))")
    before = browser.eval("window.__couch.shell()")
    _key(browser, "ArrowDown")           # Rail → Bands: the shell is asked to swap live
    _key(browser, "Escape")              # B: the layout the user came in with comes back
    time.sleep(0.4)
    asked = json.loads(browser.eval("JSON.stringify(window.__couch.requested())"))
    assert "bands" in asked, f"moving down did not ask for Bands: {asked}"
    assert asked[-1] == before, f"B did not put the old layout back: {asked} vs {before}"
    assert browser.eval("window.__couch.shell()") == before
    assert browser.eval("document.querySelector('#fs-list').hidden") is True


@pytest_edge
@pytest.mark.parametrize("size", DESKTOP_SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_the_preview_fits_every_desktop_window_size(browser, env, size):
    """The chooser's preview and dialog stay inside the window at every size the
    desktop is used at. Measured by rectangle, not by what
    the dialog's own CSS says it should be."""
    w, h = size
    browser.resize(w, h)
    browser.goto(f"{env['url']}/#/")
    _until(browser, "document.querySelector('#view') && document.querySelector('#view').children.length")
    browser.eval("import('/js/couch-layout-picker.js').then((m) => { m.openLayoutPicker(); })")
    _until(browser, "document.querySelector('#app-dialog #lp-stage iframe')")
    rects = json.loads(browser.eval("""JSON.stringify((() => {
      const r = (el) => { const b = el.getBoundingClientRect();
        return { l: b.left, t: b.top, r: b.right, b: b.bottom }; };
      return { modal: r(document.querySelector('#app-dialog .modal')),
               stage: r(document.querySelector('#lp-stage')),
               cards: r(document.querySelector('.lp-cards')),
               win: { w: innerWidth, h: innerHeight } }; })())"""))
    win = rects["win"]
    for name in ("modal", "stage", "cards"):
        b = rects[name]
        assert b["l"] >= 0 and b["t"] >= 0, f"{name} starts outside the window at {w}x{h}: {b}"
        assert b["r"] <= win["w"] and b["b"] <= win["h"], (
            f"{name} runs past the window at {w}x{h}: {b} in {win}")
    browser.eval("document.querySelector('#app-dialog [data-v=\"__cancel\"]').click()")


@pytest_edge
def test_swapping_shells_five_times_adds_no_listener(browser, env):
    """A swap replaces the frame, never the listeners on the window, the document
    or the couch root: they are bound once, at mount. Counted in the page."""
    browser.goto(f"{env['url']}/couch-preview.html?shell=guide")
    _until(browser, "window.couchPreview")
    browser.eval("""(() => {
      window.__adds = 0;
      const orig = EventTarget.prototype.addEventListener;
      EventTarget.prototype.addEventListener = function (t, f, o) {
        if (this === window || this === document
            || (this.classList && this.classList.contains('fs2'))) window.__adds += 1;
        return orig.call(this, t, f, o);
      };
    })()""")
    for shell in ["bands", "rail", "guide", "bands", "rail"]:
        browser.eval(f"window.couchPreview.setShell({json.dumps(shell)})")
    adds = browser.eval("window.__adds")
    browser.eval("(() => { /* restore */ })()")
    assert adds == 0, f"a layout swap bound {adds} listener(s) on window/document/the couch root"


@pytest_edge
def test_a_question_asked_in_couch_is_answered_in_couch(browser, env):
    _couch(browser, env["url"])
    browser.eval("(async () => { const d = await import('/js/dialogs.js');"
                 " window.__q = d.appConfirm('Really leave?'); })()")
    _until(browser, "document.querySelector('.fs2 #fs-ask:not([hidden]) .fs-ask-card')")
    # the question's OWN text must not be on the desktop (an unrelated dialog
    # may already be up at boot, so "no dialog at all" would be the wrong test)
    desktop = browser.eval("[...document.querySelectorAll('#app-dialog')]"
                           ".filter((el) => el.textContent.includes('Really leave?')"
                           " && getComputedStyle(el).display !== 'none').length")
    assert desktop == 0, "a question in couch drew the desktop overlay under it"
    _key(browser, "Escape")
    browser.eval("window.__q.then((v) => { window.__qv = v; })")
    _until(browser, "window.__qv === false")
