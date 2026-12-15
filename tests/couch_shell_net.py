"""The couch shell net: `walk(browser, app_url, shell, size, touch)`.

One walk opens EVERY destination the drawn shell can reach — the test door
`window.__couch` (couch/engine.js) lists them: the shell's own destinations
(Guide: its tab ring) plus the screens every shell shares (achievements, the
genre grid, search, the ☰ menu, a game's overlay and its page). On each it
asserts what a sofa would notice first:

  · no JS error;
  · a stage with something painted on it;
  · nothing wider than the window: no sideways page scroll, .fs2 and the
    stage never scrolled sideways (.fs2 clips its own backdrop bleed on purpose);
  · the action bar whole — inside the window, its hints not cut off;
  · the focus ring inside the window and inside every box that clips it;
  · the clock visible: the topmost element at its centre IS the clock;

and then presses B — by touch, through whatever on screen says Back, when
`touch` is on — and asserts the stack went back to the kind UNDER it (a
destination's own root goes Home; Home asks to exit).

A walk is a helper, not a test: `tests/test_ui_couch_net.py` runs it on today's
Guide, and each later shell's suite runs it at the plan's five sizes.
"""
import json
import time

COUCH_SIZES = {          # (css width, css height, device pixel ratio)
    "1920x1080": (1920, 1080, 1),
    "1280x720": (1280, 720, 1),
    "1280x800": (1280, 800, 1.5),
    "1536x864": (1536, 864, 1.25),
    "1707x1067": (1707, 1067, 1.5),
}


def _frames(browser, n=6):
    browser.eval(
        "new Promise((res) => { let n = %d; const done = setTimeout(res, 3000);"
        " const f = () => { if (--n <= 0) { clearTimeout(done); res(); }"
        "   else requestAnimationFrame(f); }; requestAnimationFrame(f); })" % n,
        await_promise=True)


def _key(browser, key, wait=0.35):
    browser.eval("document.querySelector('.fs2').focus()")
    browser.eval("document.querySelector('.fs2').dispatchEvent(new KeyboardEvent("
                 "'keydown', {key: %s, bubbles: true, cancelable: true}))" % json.dumps(key))
    time.sleep(wait)


def _tap(browser, x, y, wait=0.45):
    browser.ws.call("Input.dispatchTouchEvent",
                    {"type": "touchStart", "touchPoints": [{"x": x, "y": y}]})
    browser.ws.call("Input.dispatchTouchEvent", {"type": "touchEnd", "touchPoints": []})
    time.sleep(wait)


def _kinds(browser):
    return json.loads(browser.eval("JSON.stringify(window.__couch.kinds())"))


def open_couch(browser, app_url, shell, size, touch):
    """Couch at `size`, drawn by `shell`, emulating a touchscreen when `touch`."""
    w, h, dpr = COUCH_SIZES[size] if isinstance(size, str) else size
    browser.ws.call("Emulation.setDeviceMetricsOverride", {
        "width": w, "height": h, "deviceScaleFactor": dpr, "mobile": False})
    browser.ws.call("Emulation.setTouchEmulationEnabled",
                    {"enabled": touch, "maxTouchPoints": 10 if touch else 1})
    browser.goto(f"{app_url}/?t={time.time():.6f}#/")
    deadline = time.time() + 10
    while not browser.eval("!!document.querySelector('#view')") and time.time() < deadline:
        time.sleep(0.1)
    browser.eval(
        "fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},"
        " body: JSON.stringify({display: {couch: {layout: %s}}})}).then(() => true)"
        % json.dumps(shell), await_promise=True)
    browser.goto(f"{app_url}/?t={time.time():.6f}#/fullscreen")
    deadline = time.time() + 10
    while time.time() < deadline:
        ok = browser.eval("!!(window.__couch && document.querySelector('.fs2 .fs-card'))")
        if ok:
            break
        time.sleep(0.1)
    browser.eval("Promise.race([Promise.all(document.getAnimations()"
                 ".filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity)"
                 ".map((a) => a.finished.catch(() => {}))), new Promise((r) => setTimeout(r, 2500))])"
                 ".then(() => true)", await_promise=True)
    if touch:
        browser.eval("document.querySelector('.fs2').classList.add('touch')")
    _frames(browser)


# Everything a sofa notices, measured in one pass in the page.
_PROBE = r"""JSON.stringify((() => {
  const out = { errs: (window.__errs || []).slice(), problems: [] };
  const bad = (s) => out.problems.push(s);
  const W = innerWidth, H = innerHeight;
  const root = document.querySelector('.fs2');
  const stage = document.querySelector('#fs-stage');
  if (!stage || !stage.children.length || !stage.getBoundingClientRect().height)
    bad('the stage is empty');
  const de = document.documentElement;
  if (de.scrollWidth > W + 1) bad(`the page scrolls sideways (${de.scrollWidth} > ${W})`);
  // .fs2 clips on purpose (the blurred backdrop bleeds past it), so "sideways"
  // there means SCROLLED: a scrollIntoView that shifts the whole couch over
  if (root && root.scrollLeft) bad(`.fs2 is scrolled sideways by ${root.scrollLeft}px`);
  if (stage && stage.scrollLeft) bad(`the stage is scrolled sideways by ${stage.scrollLeft}px`);
  const bar = document.querySelector('#fs-actbar');
  if (bar) {
    const b = bar.getBoundingClientRect();
    if (b.left < -1 || b.right > W + 1 || b.bottom > H + 1) bad('the action bar leaves the window');
    if (bar.scrollWidth > bar.clientWidth + 1) bad('the action bar is cut off');
    for (const a of bar.querySelectorAll('.fs-act')) {
      const r = a.getBoundingClientRect();
      if (r.width && (r.left < b.left - 1 || r.right > b.right + 1)) bad(`a hint is cut off: ${a.innerText.trim()}`);
    }
  }
  const sel = ['.fs-list-item.focus', '.fs-ov-play', '.fs-dp-foc', '.fs-key.focus',
    '.fs-card.focus', '.fs-genre-tile.focus', '.fs-orbit-tile.focus', '.fs-achg-item.focus'];
  const top = window.__couch.kinds().slice(-1)[0];
  const ring = top === 'overlay' ? document.querySelector('#fs-overlay .fs-ov-play')
    : top === 'exit' ? null
    : sel.map((s) => document.querySelector(s)).find((e) => e && e.getClientRects().length);
  if (ring) {
    const r = ring.getBoundingClientRect();
    out.ring = [Math.round(r.left), Math.round(r.top), Math.round(r.right), Math.round(r.bottom)];
    if (r.left < -1 || r.top < -1 || r.right > W + 1 || r.bottom > H + 1)
      bad(`the focus leaves the window: ${out.ring}`);
    for (let p = ring.parentElement; p && p !== document.body; p = p.parentElement) {
      const cs = getComputedStyle(p);
      if (cs.overflowX === 'visible' && cs.overflowY === 'visible') continue;
      const q = p.getBoundingClientRect();
      // a scroller may hold the focus beyond its edge only by scrolling to it
      if (r.top < q.top - 2 || r.bottom > q.bottom + 2 || r.left < q.left - 2 || r.right > q.right + 2)
        bad(`the focus is clipped by ${p.className || p.id}`);
      break;
    }
  }
  const clock = document.querySelector('#fs-clock');
  if (!clock) bad('no clock');
  else {
    // the clock takes no pointer (taps go through it), so it is hit-tested
    // with that switched on for the one question "is anything ON it?"
    const c = clock.getBoundingClientRect();
    const pe = clock.style.pointerEvents;
    clock.style.pointerEvents = 'auto';
    const hit = document.elementFromPoint(c.left + c.width / 2, c.top + c.height / 2);
    clock.style.pointerEvents = pe;
    if (!c.width || !hit || !(hit === clock || clock.contains(hit)))
      bad(`the clock is covered by ${hit && (hit.className || hit.tagName)}`);
  }
  out.kinds = window.__couch.kinds();
  return out;
})())"""


def probe(browser):
    return json.loads(browser.eval(_PROBE))


def press_back(browser, touch):
    """B — by touch through whatever on screen says Back, or the Escape key."""
    if not touch:
        _key(browser, "Escape")
        return "key"
    target = json.loads(browser.eval(r"""JSON.stringify((() => {
      const hits = (el) => { if (!el || !el.getClientRects().length) return null;
        const r = el.getBoundingClientRect(); const x = r.left + r.width / 2, y = r.top + r.height / 2;
        const h = document.elementFromPoint(x, y); return h && (h === el || el.contains(h)) ? [x, y] : null; };
      const ov = document.querySelector('#fs-overlay');
      if (ov && !ov.hidden) { const p = hits(ov.querySelector('.fs-ov-back')); if (p) return ['ov-back', p]; }
      const no = hits(document.querySelector('#fs-exit-no')); if (no) return ['exit-no', no];
      const list = document.querySelector('#fs-list');
      if (list && !list.hidden) {
        const h = document.elementFromPoint(4, innerHeight / 2);
        if (h === list) return ['list-dim', [4, innerHeight / 2]];
      }
      const b = hits(document.querySelector('#fs-actbar [data-act="back"]'));
      return b ? ['hint', b] : null; })())"""))
    assert target, "no touch Back on this screen: nothing on top says Back"
    _tap(browser, *target[1])
    return target[0]


def expected_after_back(kinds):
    if len(kinds) > 1:
        return kinds[:-1]
    return ["home", "exit"] if kinds == ["home"] else ["home"]


def walk(browser, app_url, shell, size, touch=False, places=False):
    """Open every destination; assert each one is whole; B goes back under it.
    Returns the list of destinations walked (so a caller can assert coverage).
    `places=True` walks the door's places() (Guide's whole drawer) instead of dests()."""
    open_couch(browser, app_url, shell, size, touch)
    assert browser.eval("window.__couch.shell()") == shell, (
        f"couch drew {browser.eval('window.__couch.shell()')} for layout {shell}")
    dests = json.loads(browser.eval("JSON.stringify(window.__couch.%s())" % ("places" if places else "dests")))
    walked = []
    for dest in dests:
        browser.eval("window.__couch.go('home')")
        _frames(browser)
        if dest in ("overlay", "game"):
            _key(browser, "ArrowRight", 0.2)          # a real game under the focus
        browser.eval("window.__couch.go(%s)" % json.dumps(dest))
        time.sleep(0.6)
        _frames(browser)
        got = probe(browser)
        where = f"{shell} {size}{' touch' if touch else ''} → {dest} {got['kinds']}"
        assert not got["errs"], f"{where}: JS errors {got['errs']}"
        assert not got["problems"], f"{where}: {got['problems']}"
        before = got["kinds"]
        how = press_back(browser, touch)
        _frames(browser)
        after = _kinds(browser)
        assert after == expected_after_back(before), (
            f"{where}: B ({how}) went to {after}, not {expected_after_back(before)}")
        if after[-1] == "exit":
            press_back(browser, touch)                # "stay in couch"
            assert _kinds(browser) == ["home"], f"{where}: the exit prompt would not go"
        errs = json.loads(browser.eval("JSON.stringify(window.__errs || [])"))
        assert not errs, f"{where}: JS errors after B {errs}"
        walked.append(dest)
    return walked
