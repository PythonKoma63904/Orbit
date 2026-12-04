"""Always-on UI interaction net: real headless Edge driving the real frontend.

Static screenshots and node unit tests cannot see two whole classes of bug
that shipped in the past:
  * a broken import / render crash in any view (blank page, tests all green),
  * a pop-up that visually closes but never answers the code awaiting it
    (the 2026-07-10 frozen-Esc bug: click a dialog's text, press Esc → the
    overlay was hidden without resolving its promise; the flow froze forever).

So this file drives the actual app over CDP on every pytest run: all routes
must render with zero JS errors, and every Esc path of the promise-based
pop-ups must RESOLVE, not just hide. The server runs on a throwaway data dir
(never the live one) with all outbound fetchers stubbed empty — views render
their honest empty states, no network.

If headless Edge is missing these tests SKIP LOUDLY — the skip reason tells
the developer exactly what to check by hand instead.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the UI interaction net DID NOT RUN. "
    "Check by hand before trusting this build: every page opens without "
    "errors, and any pop-up (confirm / art picker / folder review) closes "
    "with Esc AND the page keeps responding afterwards — including after "
    "clicking the pop-up's text first."))

ROUTES = ["#/", "#/library", "#/backlog", "#/wishlist", "#/store",
          "#/discover", "#/calendar", "#/storage", "#/settings",
          "#/settings/library", "#/stats", "#/achievements", "#/wallpaper"]


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    """The real Flask app served by waitress on a free port, empty data dir,
    every *_FETCHER stubbed so nothing leaves the machine."""
    from waitress.server import create_server

    from app.server import create_app

    from tests.wallpaper_fake import FakeDesktop

    app = create_app(tmp_path_factory.mktemp("uidata"))
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    # the Wallpaper room reads the screens: a fake desk, never this PC's
    app.config["WALLPAPER_DESKTOP"] = FakeDesktop()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


# The router fires `orbit:view-ready` when the view on screen has its data
# (router.js `settle()` — the same event the start-up screen waits for). Count
# it per document, so a test can wait for THE ROUTE IT ASKED FOR to be ready.
_READY_HOOK = (
    "window.__docId = Math.random(); window.__viewReady = 0;"
    "document.addEventListener('orbit:view-ready', () => window.__viewReady++);")


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": _READY_HOOK})
    # remember where each goto started from, so _settle can tell "the view the
    # PREVIOUS route left behind" from "the view of the route just asked for"
    raw_goto = b.goto

    def goto(url):
        try:
            b._nav = (url, b.eval(
                "[window.__docId, window.__viewReady, location.href]"))
        except Exception:
            b._nav = None
        raw_goto(url)

    b.goto = goto
    b._nav = None
    yield b
    b.close()


def _route_ready(browser):
    """True once the router has reported the route just asked for as rendered.

    The old wait was `#view` has any content — true on the FIRST poll after
    every route but the first (the previous route's view, or the loading pane,
    is already there), so the net watched each route for a fixed 0.4 s and a
    view that errors while it fetches was watched for none of it. `None` means
    the goto changed nothing (same URL: no navigation will happen), so the
    page as it stands is the answer."""
    nav = getattr(browser, "_nav", None)
    if not nav or not nav[1] or nav[0] == nav[1][2]:
        return True
    docid, count, _ = nav[1]
    return bool(browser.eval(
        f"window.__docId !== {json.dumps(docid)} ? window.__viewReady >= 1"
        f" : window.__viewReady > {int(count or 0)}"))


def _settle(browser, timeout=10.0):
    """Wait for the route to REPORT ready (or errors to appear), then give
    trailing renders a beat, and report errors + #view length."""
    probe = ("JSON.stringify({errs: window.__errs || ['no error hook'], "
             "len: (document.getElementById('view') || {innerHTML: ''})"
             ".innerHTML.length})")
    deadline = time.time() + timeout
    while True:
        state = json.loads(browser.eval(probe))
        if state["errs"] or time.time() > deadline or _route_ready(browser):
            time.sleep(0.4)                    # trailing renders AFTER ready
            return json.loads(browser.eval(probe))
        time.sleep(0.05)


@pytest.mark.parametrize("route", ROUTES)
def test_route_renders_without_js_errors(browser, app_url, route):
    browser.goto(f"{app_url}/{route}")
    state = _settle(browser)
    assert state["errs"] == [], f"{route}: JS errors {state['errs']}"
    assert state["len"] > 0, f"{route}: #view stayed empty"


def test_now_playing_halo_wins_on_every_card_shape(browser, app_url):
    """The running-game halo (design round 4) must be the animation that
    actually wins the cascade on every card shape that can carry it.

    It didn't: a leftover round-1 rule at the bottom of motion.css
    (`.poster.running { animation: np-pulse }`) loaded AFTER app.css and
    quietly replaced the approved halo with the old dim pulse — so a running
    game looked bright on Home and washed out in the library. Computed style
    in a real engine is the only honest check; CSS text greps can't see the
    cascade."""
    import json
    browser.goto(f"{app_url}/#/")
    _settle(browser)
    got = json.loads(browser.eval(
        "JSON.stringify(['poster', 'wide-card', 'mini-poster'].map((c) => {"
        "const e = document.createElement('div');"
        "e.className = c + ' running'; document.body.append(e);"
        "const n = getComputedStyle(e).animationName; e.remove();"
        "return c + ':' + n; }))"))
    # One running game, one look, on every shape (round 8): the shelf
    # reserves --shelf-bleed now, so the shrunk `run-breathe-sm` variant that
    # existed only to survive the old clipping is gone.
    assert got == ["poster:run-breathe", "wide-card:run-breathe",
                   "mini-poster:run-breathe"], got


def _esc_scenario(browser, app_url, open_js, focus_outside, gone_selector):
    """Open a promise-based pop-up, press Esc, return (resolved, node_gone)."""
    browser.goto(f"{app_url}/#/")
    _settle(browser)
    browser.eval(open_js)
    # the dialog is MOUNTED when its node exists (the old fixed 0.6 s pressed
    # Esc at nothing whenever the import() of dialogs.js/edit-art.js was slow,
    # and then "the promise did not resolve" read as the frozen-Esc bug); two
    # frames later it has taken focus
    deadline = time.time() + 10
    while time.time() < deadline and not browser.eval(
            f"!!document.querySelector('{gone_selector}')"):
        time.sleep(0.05)
    browser.eval("new Promise((r) => requestAnimationFrame("
                 "() => requestAnimationFrame(r)))", await_promise=True)
    blur = ("(document.activeElement && document.activeElement.blur()),"
            if focus_outside else "")
    return browser.eval(
        f"({blur}"
        "document.body.dispatchEvent(new KeyboardEvent('keydown',"
        "{key:'Escape',bubbles:true})),"
        "new Promise(res=>setTimeout(()=>res(JSON.stringify("
        f"{{r:window.__probe,gone:!document.querySelector('{gone_selector}')}}"
        ")),300)))", await_promise=True)


def test_esc_resolves_confirm_dialog_with_focus_outside(browser, app_url):
    """THE frozen-pop-up bug (2026-07-10): focus on body, Esc must still
    resolve the promise (cancel), not just hide the overlay."""
    import json
    out = json.loads(_esc_scenario(
        browser, app_url,
        "window.__probe='pending';import('/js/dialogs.js')"
        ".then(m=>m.appConfirm('probe?')"
        ".then(v=>window.__probe='resolved:'+v));",
        focus_outside=True, gone_selector="#app-dialog"))
    assert out == {"r": "resolved:false", "gone": True}, out


def test_esc_resolves_confirm_dialog_when_focused(browser, app_url):
    """Regression guard: the normal path (focus inside) keeps working."""
    import json
    out = json.loads(_esc_scenario(
        browser, app_url,
        "window.__probe='pending';import('/js/dialogs.js')"
        ".then(m=>m.appConfirm('probe?')"
        ".then(v=>window.__probe='resolved:'+v));",
        focus_outside=False, gone_selector="#app-dialog"))
    assert out == {"r": "resolved:false", "gone": True}, out


def test_esc_resolves_art_picker_with_focus_outside(browser, app_url):
    import json
    out = json.loads(_esc_scenario(
        browser, app_url,
        "window.__probe='pending';import('/js/edit-art.js')"
        ".then(m=>m.openArtPicker({title:'probe',choices:[]})"
        ".then(v=>window.__probe='resolved:'+v));",
        focus_outside=True, gone_selector="#art-picker"))
    assert out == {"r": "resolved:null", "gone": True}, out


@pytest.mark.parametrize("route", ROUTES)
def test_hidden_really_hides_on_every_route(browser, app_url, route):
    """`hidden` means hidden, made app-wide instead of per-component.

    `el.hidden = true` sets an attribute the UA stylesheet honours at the very
    bottom of the cascade, so ANY component rule that sets `display` beats it
    and the "hidden" element keeps painting. That has shipped six times: the
    command palette wouldn't close, the couch quick menu "sat in the face",
    `#sync-all` showed with nothing connected, and round 13 found three more at
    once — the library's filter POPOVER painting an empty 288px bordered box
    under the Filter button on the main screen, the active-filters bar, and the
    game page's journal ribbon.

    Five of the six fixes were a per-component `[hidden] { display: none }`
    written after the fact. `app.css` now states the rule once with
    `!important`, and this walks every route asserting the COMPUTED display —
    never the attribute, which is what let an emulated-pad test false-pass.
    """
    import json
    browser.goto(f"{app_url}/{route}")
    _settle(browser)
    showing = json.loads(browser.eval(
        """JSON.stringify([...document.querySelectorAll('[hidden]')]
             .filter((e) => getComputedStyle(e).display !== 'none')
             .map((e) => (e.tagName + '.' + (e.className || '')
                          + '#' + (e.id || '')).slice(0, 48)))"""))
    assert showing == [], (
        f"{route}: these carry `hidden` but still paint — "
        f"`hidden` must mean hidden: {showing}")


def test_the_filter_panel_never_hides_under_the_sidebar(browser, app_url):
    """The filter popover hangs from `right: 0` of the Filter button. When the
    toolbar wraps — an emergent flex point somewhere between 860 and 880px,
    not a breakpoint anyone wrote — that button drops to a second row far
    LEFT, and a 288px panel hung off it reached back behind the sidebar.
    Measured at 820px before the fix: the panel spanned x=177..465 against a
    rail ending at 230, so 53px of it and **73 option rows** sat behind the
    sidebar with their left edges sliced off ("ttle.net", "ic Games", "eam").

    `keepPanelOnScreen` measures at open time rather than guessing a
    breakpoint; a media query put it 210px off the RIGHT edge at exactly 880.
    So this checks both edges, on both sides of the wrap.
    """
    import json
    import time
    # `browser.resize()`, never a raw Emulation call: `resize` RECORDS the size
    # in `browser.size` so the flag and the reality cannot disagree, which is the
    # whole point. Driven raw, this loop left the module at
    # whatever `clearDeviceMetricsOverride` handed back — measured 1370x805 on
    # one machine, while `browser.size` still claimed 1400x900 — and the two
    # tests after it therefore ran at an unstated, machine-dependent viewport.
    for width in (1400, 900, 880, 860, 820):
        browser.resize(width, 900)
        browser.goto(f"{app_url}/#/library")
        _settle(browser)
        # The library rebuilds its toolbar when the games fetch lands, which
        # replaces #filter-panel with a fresh hidden one — a click that races
        # that rebuild opens a node that is then thrown away. Click until it
        # is really open rather than sleeping and hoping.
        for _ in range(6):
            browser.eval("document.querySelector('#filter-btn').click()")
            time.sleep(0.5)
            if browser.eval("!!document.querySelector('#filter-panel')"
                            ".offsetParent"):
                break
        else:
            raise AssertionError(f"{width}px: the filter panel never opened")
        got = json.loads(browser.eval("""JSON.stringify((() => {
          const p = document.querySelector('#filter-panel');
          const r = p.getBoundingClientRect();
          const s = document.querySelector('#sidebar').getBoundingClientRect();
          return {under: Math.max(0, s.right - r.left),
                  off: Math.max(0, r.right
                                - document.documentElement.clientWidth),
                  rowsCut: [...p.querySelectorAll('.filt-opt, label')]
                    .filter((e) => e.getBoundingClientRect().left < s.right)
                    .length};
        })())"""))
        assert got["under"] == 0, f"{width}px: panel is behind the sidebar {got}"
        assert got["off"] == 0, f"{width}px: panel hangs off the window {got}"
        assert got["rowsCut"] == 0, f"{width}px: options sliced {got}"
    # `clearDeviceMetricsOverride` is NOT "go back to the launch size" — it hands
    # the page whatever the browser really is. A size is restored by setting it.
    browser.resize(1400, 900)


def test_nothing_names_orbits_own_development_on_screen(browser, app_url):
    """"Arrange Home yourself **(wave 8)**" shipped to Settings → Home. Build
    plan numbers, round numbers and decision ids are how this project talks to
    itself; none of them means anything to the one person who reads the app."""
    import json
    import re
    hits = []
    for route in ("#/settings", "#/settings/library", "#/settings/display",
                  "#/settings/appearance", "#/settings/home",
                  "#/settings/data", "#/", "#/library", "#/backlog"):
        browser.goto(f"{app_url}/{route}")
        _settle(browser)
        text = json.loads(browser.eval(
            "JSON.stringify(document.getElementById('view').innerText)"))
        for line in text.splitlines():
            if re.search(r"\b(wave|round)\s*\d|\bD\d\d\b|\bF\d\d\b", line, re.I):
                hits.append(f"{route}: {line.strip()[:70]}")
    assert not hits, f"development jargon on a user-facing screen: {hits}"


@pytest.mark.parametrize("route", ["#/library", "#/wishlist", "#/settings",
                                   "#/settings/display", "#/settings/appearance"])
def test_no_native_dropdown_survives_on_screen(browser, app_url, route):
    """The last native OS surface, closed and guarded.

    A `<select>`'s closed box takes CSS; its open LIST does not — Windows draws
    that popup itself and ignores every rule you write, `option { background }`
    included. That is why round 15's attempt to colour the options changed
    nothing at all, and why it was reported THREE times: "Bad looking dropdown
    menu especially because windowsxp dropdown", "windowsxp dropdown", "looks
    extremely bad".

    `js/select.js` leaves the `<select>` in the DOM — it keeps the id, the
    value and the twelve `change` listeners already wired to it — and draws a
    button plus a body-level listbox over it. So the check is not "are there
    selects" but "is any of them still the thing the user sees".
    """
    import json
    browser.goto(f"{app_url}/{route}")
    _settle(browser)
    raw = json.loads(browser.eval("""JSON.stringify(
      [...document.querySelectorAll('select')]
        .filter((s) => s.dataset.orbitSelect !== '1'
                       || parseFloat(getComputedStyle(s).opacity) > 0.01)
        .map((s) => (s.id || s.name || s.className || 'select')))"""))
    assert raw == [], (
        f"{route}: these drop-downs would open a native Windows list: {raw}")


def test_leaving_a_view_leaves_no_listener_behind(browser, app_url):
    """A view may not add a permanent document/window listener per render.

    Views are `#view`-replaced per route, so anything a view binds to `document`
    or `window` OUTLIVES it. Bound inside the render function, the closure is a
    fresh object every visit — `addEventListener` cannot dedupe it — so the
    handlers stack forever AND each one pins that render's whole detached DOM,
    every poster included. The app is left open for days; this is the shape of
    "it got slow, I restarted it".

    The Library shipped exactly this (`document.addEventListener("click",
    closePops)`, 2026-08-16) two lines above the `visBound` flag written to
    prevent it — the flag guarded its two neighbours and not it. Measured then:
    +1 listener per visit, forever, zero removals.

    Steady state is the assertion, not zero: one-time binds on the FIRST visit
    are legitimate. Two warm-up round trips let those land, then three more must
    add nothing net.
    """
    import json
    browser.goto(f"{app_url}/#/")
    _settle(browser)
    browser.eval("""
      (() => {
        window.__gAdds = 0; window.__gRems = 0;
        const add = EventTarget.prototype.addEventListener;
        const rem = EventTarget.prototype.removeEventListener;
        EventTarget.prototype.addEventListener = function (t, f, o) {
          if (this === document || this === window) window.__gAdds++;
          return add.call(this, t, f, o);
        };
        EventTarget.prototype.removeEventListener = function (t, f, o) {
          if (this === document || this === window) window.__gRems++;
          return rem.call(this, t, f, o);
        };
      })()
    """)

    def round_trip():
        # EVERY route, not a chosen two. Walking only Library and Settings is
        # how Stats kept a `document` keydown handler per visit through this
        # guard's whole life (2026-08-26): its cleanup observer watched the
        # wrong node, and no round trip ever went there to notice. A guard that
        # asks about two screens can only ever find bugs on those two.
        for route in ROUTES:
            browser.eval(f"location.hash = '{route}'")
            _settle(browser)
        return json.loads(browser.eval(
            "JSON.stringify([window.__gAdds, window.__gRems])"))

    round_trip()
    adds, rems = round_trip()          # warm-up: one-time binds have landed
    settled = adds - rems
    for _ in range(3):
        adds, rems = round_trip()
    grew = (adds - rems) - settled
    assert grew == 0, (
        f"three passes over every route left {grew} extra document/window "
        f"listener(s) behind ({adds} added, {rems} removed). A view's global "
        f"listener must be bound ONCE (a module-level flag) or removed when "
        f"the view goes — and a cleanup MutationObserver must watch "
        f"`view.parentNode`, since the router replaces the node rather than "
        f"emptying it.")


# --------------------------------------------------------------------------
# Wall-only mode (idea-wall-only): a switch that hides its own way back is a
# trap, so the ways back are what this checks — not that the rail vanished.

def _wait(browser, expr, timeout=10.0):
    """Poll a JS boolean (promises awaited); return whether it came true. The
    assertion after it reports the real state, so a timeout reads as the
    behaviour failing, not as a timing guess."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"Promise.resolve({expr}).then((v) => !!v)",
                            await_promise=True):
                return True
        except Exception:
            pass
        time.sleep(0.1)
    return False


_SIDEBAR_SHOWN = "getComputedStyle(document.getElementById('sidebar')).display !== 'none'"


def test_wall_only_hides_the_rail_and_leaves_two_ways_back(browser, app_url):
    """Turn the sidebar off, then get it back WITHOUT it.

    Three things have to be true and only the first is obvious:
      * the rail is really gone — computed display, never the attribute,
      * `--sidebar-w` collapses to 0, because it is also the left offset of the
        fixed hero, the now-playing dock, the task strip and the Backlog
        backdrop; hiding only the rail leaves a stripe of empty window where
        the covers should be, and the drag handle writes that token INLINE, so
        a stylesheet rule without `!important` loses to it silently,
      * the escape hatch is on screen and works, and so does Ctrl+B.
    """
    import json
    browser.goto(f"{app_url}/#/library")
    _settle(browser)
    browser.eval(
        "(async () => { const s = await (await fetch('/api/settings')).json();"
        " await fetch('/api/settings', { method: 'PUT',"
        "  headers: {'Content-Type': 'application/json'},"
        "  body: JSON.stringify({ display: { ...s.display, sidebar_w: 260,"
        "    wall_only: true } }) }); return true; })()", await_promise=True)
    # Cache-buster BEFORE the fragment (after it, the route name becomes
    # `library?t=…` and nothing matches). Without one Edge replays its cached
    # GET /api/settings and boot reads the settings from before the PUT —
    # which is exactly how this case first "proved" the feature was broken.
    browser.goto(f"{app_url}/?t={time.time():.6f}#/library")
    _settle(browser)

    state = json.loads(browser.eval("""JSON.stringify((() => {
      const rail = document.getElementById('sidebar');
      const out = document.getElementById('wall-only-out');
      const r = out ? out.getBoundingClientRect() : null;
      return {
        rail: getComputedStyle(rail).display,
        token: getComputedStyle(document.documentElement)
                 .getPropertyValue('--sidebar-w').trim(),
        outDisplay: out ? getComputedStyle(out).display : 'missing',
        outW: r ? Math.round(r.width) : 0,
        outH: r ? Math.round(r.height) : 0,
        onScreen: !!r && r.left >= 0 && r.top >= 0
                  && r.bottom <= window.innerHeight,
      };
    })())"""))
    assert state["rail"] == "none", (
        f"wall-only left the sidebar painted ({state['rail']})")
    assert state["token"] == "0px", (
        "--sidebar-w is still "
        f"{state['token']!r} — every fixed layer that offsets by it keeps a "
        "band of dead window where the artwork should be")
    assert state["outDisplay"] != "none", (
        "there is no way back on screen: " + state["outDisplay"])
    assert state["onScreen"] and state["outW"] > 0 and state["outH"] > 0, (
        f"the way back is not reachable: {state}")

    # the button
    browser.eval("document.getElementById('wall-only-out').click()")
    _wait(browser, _SIDEBAR_SHOWN)
    assert browser.eval(
        "getComputedStyle(document.getElementById('sidebar')).display") != "none", (
        "clicking the escape hatch did not bring the sidebar back")
    assert browser.eval(
        "getComputedStyle(document.getElementById('wall-only-out')).display"
    ) == "none", "the escape hatch is still drawn with the sidebar back"

    # and the keyboard, both ways
    press = ("document.dispatchEvent(new KeyboardEvent('keydown', "
             "{key: 'b', ctrlKey: true, bubbles: true}))")
    browser.eval(press)
    _wait(browser, "!(" + _SIDEBAR_SHOWN + ")")
    assert browser.eval(
        "getComputedStyle(document.getElementById('sidebar')).display") == "none", (
        "Ctrl+B did not take the sidebar away")
    browser.eval(press)
    _wait(browser, _SIDEBAR_SHOWN)
    assert browser.eval(
        "getComputedStyle(document.getElementById('sidebar')).display") != "none", (
        "Ctrl+B did not bring the sidebar back")

    # and the choice survived a reload, from either surface. The PUT is async:
    # poll the server for the settled value instead of reading it back after a
    # fixed beat (F7)
    # Three writes went out (click: off, Ctrl+B: on, Ctrl+B: off), so "false"
    # alone could be the FIRST one still standing: require it to hold over
    # three reads in a row, 0.3 s apart, which a queued 'on' cannot hide behind.
    for _ in range(3):
        _wait(browser, "fetch('/api/settings').then(r => r.json())"
              ".then((s) => s.display.wall_only === false)")
        time.sleep(0.3)
    saved = browser.eval(
        "(async () => (await (await fetch('/api/settings')).json())"
        ".display.wall_only)()", await_promise=True)
    assert saved is False, f"the toggle did not persist ({saved!r})"


def test_the_welcome_wizard_wears_orbits_own_buttons_and_fields(browser, app_url):
    """The first screen a new user sees used to show the browser's own grey
    buttons (radius 0, 1px 6px padding) and bevelled input boxes: its primary
    buttons were not in the primary-button rule and its fields were styled only
    inside `.settings`. A wizard button and field must look exactly like the
    Settings ones — one implementation, so compare against them, not numbers."""
    look = ("(sel) => { const c = getComputedStyle(document.querySelector(sel));"
            " return [c.backgroundImage, c.backgroundColor, c.borderRadius,"
            " c.paddingTop, c.paddingLeft, c.color]; }")
    browser.goto(f"{app_url}/#/settings/general")
    _settle(browser)
    _wait(browser, "!!document.querySelector('#igdb-id')")
    want_btn = browser.eval(f"({look})('#save')")
    want_field = browser.eval(f"({look})('#igdb-id')")
    browser.goto(f"{app_url}/?wizard=1#/welcome")
    _settle(browser)
    _wait(browser, "!!document.querySelector('#ob-start')")
    assert browser.eval(f"({look})('#ob-start')") == want_btn, "Get started"
    browser.eval("document.querySelector('#ob-start').click()")
    _wait(browser, "!!document.querySelector('#ob-keys-next')")
    assert browser.eval(f"({look})('#ob-keys-next')") == want_btn, "Save & continue"
    for sel in ("#ob-igdb-id", "#ob-igdb-secret", "#ob-sgdb"):
        assert browser.eval(f"({look})('{sel}')") == want_field, sel
    browser.eval("document.querySelector('#ob-keys-skip').click()")
    _wait(browser, "!!document.querySelector('#ob-scan')")
    for sel in ("#ob-scan", "#ob-finish"):
        assert browser.eval(f"({look})('{sel}')") == want_btn, sel


# --------------------------------------------------------------------------
# The version window holds the keyboard (QA r31 P13). It is a static node in
# index.html that only ever had `hidden` flipped: focus stayed on the pill, and
# forty presses of Tab walked the Home page UNDER the scrim — Enter there would
# have acted on a page nobody could see. Real key events, because a synthetic
# KeyboardEvent never moves focus at all.

def _press(browser, key, code, vk, shift=False):
    p = {"key": key, "code": code, "windowsVirtualKeyCode": vk,
         "modifiers": 8 if shift else 0}
    browser.ws.call("Input.dispatchKeyEvent", {"type": "rawKeyDown", **p})
    browser.ws.call("Input.dispatchKeyEvent", {"type": "keyUp", **p})


def test_the_version_window_holds_the_keyboard_and_gives_it_back(
        browser, app_url):
    browser.goto(f"{app_url}/#/")
    _settle(browser)
    assert _wait(browser, "!document.getElementById('version-pill').hidden")
    browser.eval("(p => { p.focus(); p.click(); })"
                 "(document.getElementById('version-pill'))")
    shown = ("getComputedStyle(document.getElementById('changelog-modal'))"
             ".display !== 'none'")
    assert _wait(browser, shown), "the version window never opened"
    where = ("(() => { const a = document.activeElement;"
             " return JSON.stringify([!!a.closest('#changelog-modal'),"
             " a.id || a.className || a.tagName]); })()")
    assert json.loads(browser.eval(where))[0], (
        f"opening the version window left the keyboard on "
        f"{json.loads(browser.eval(where))[1]}")
    outside = []
    for i in range(24):
        _press(browser, "Tab", "Tab", 9, shift=i >= 16)   # both directions
        inside, name = json.loads(browser.eval(where))
        if not inside:
            outside.append(name)
    assert not outside, (
        f"Tab left the open version window for the page under it: {outside}")
    _press(browser, "Escape", "Escape", 27)
    assert _wait(browser, f"!({shown})"), "Esc did not close the version window"
    assert browser.eval("document.activeElement && "
                        "document.activeElement.id") == "version-pill", (
        "closing the version window dropped the keyboard on "
        f"{browser.eval('document.activeElement.tagName')}, not the pill "
        "that opened it")


def test_pinning_a_collection_on_its_page_changes_the_sidebar_at_once(
        browser, app_url):
    """QA r31 P11: "Pin to / Unpin from sidebar" saved the setting and flipped
    its own label, but the sidebar kept the old pinned rows until the user went to
    another page."""
    browser.goto(f"{app_url}/#/")
    _settle(browser)
    cid = browser.eval(
        "import('/js/api.js').then((a) => a.createUserCollection("
        "'Pin probe ' + Date.now())).then((c) => c.id)", await_promise=True)
    browser.goto(f"{app_url}/#/collection/user:{cid}")
    _settle(browser)
    btn = "document.querySelector('#coll-pin')"
    pinned = ("[...document.querySelectorAll('#nav .nav-pinned .nav-label')]"
              ".some((l) => l.textContent.startsWith('Pin probe'))")
    assert _wait(browser, f"{btn} && {btn}.textContent === 'Pin to sidebar'"
                          " && document.querySelector('#nav').childElementCount")
    assert not browser.eval(pinned)
    try:
        browser.eval(f"{btn}.click()")
        assert _wait(browser, pinned, timeout=5), (
            "pinned on its page, but the sidebar shows no row for it")
        browser.eval(f"{btn}.click()")
        assert _wait(browser, f"!({pinned})", timeout=5), (
            "unpinned on its page, but the sidebar still shows it")
    finally:
        browser.eval(
            "import('/js/api.js').then((a) => a.deleteUserCollection("
            f"{int(cid)}))", await_promise=True)
