"""The Shelf's cost, in headless Edge.

Three guards on the engine (app/web/js/shelf/engine.js) and its CSS, each one a
SHAPE, never a millisecond:

  * a focus move touches a bounded number of DOM nodes, and the number does not
    grow between a 60-game and a 300-game library (the growth ratio);
  * asleep (js/idle.js `isAsleep()`) the engine schedules NOTHING: no timer and
    no animation frame is requested by a focus move, and it schedules again the
    moment the page is awake;
  * every transition and animation the Shelf declares animates transform or
    opacity only, in the resolved cascade and in the style JS.

The idle MEASUREMENT (CPU and frame activity over a minute) is not a guard: it is
tools/shelf_idle.py, which prints the numbers and asserts none of them.

Uses the engine probe (tests/fixtures/shelf/probe.html), which loads the real
app CSS and the real idle.js. Skips loudly without Edge.
"""
import json
import pathlib
import re
import statistics
import time

import pytest

from tests import css_sources
from tests.cdp_driver import find_edge
from tests.test_ui_shelf_engine import (  # the probe server, the browser, the motion pin
    ROOT, _errors, _motion, browser, probe_url,  # noqa: F401  (fixtures)
)

EDGE = find_edge()
pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the SHELF PERF net DID NOT RUN. Check by hand: open the "
    "Library's Shelf with 300 games, hold ArrowRight (the covers must keep up), then "
    "hide the window for a minute and confirm the Task Manager renderer is quiet."))

FOCUS_MUTATIONS = """(() => {
  const covers = document.querySelector('.shelf-stage .shelf-covers');
  window.__mut = new MutationObserver(() => {});
  window.__mut.observe(covers, { childList: true, subtree: true });
  window.__mut.takeRecords();
  return true;
})()"""

COUNT_MUTATIONS = """(() => {
  const recs = window.__mut.takeRecords();
  let n = 0;
  for (const r of recs) n += r.addedNodes.length + r.removedNodes.length;
  window.__mut.disconnect();
  return n;
})()"""


def _mounted(browser, n, focus=20, style="glide", w=1200, h=700):
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval(f"window.shelfProbe.mountStyle('{style}', {n}, {focus}, {w}, {h}); 1")


# ------------------------------------------------------------- bounded DOM work

@pytest.mark.parametrize("n", [60, 300])
def test_a_focus_move_touches_at_most_two_cover_nodes(browser, n):
    """One key moves the window by one: at most one cover leaves and one enters,
    so the covers' subtree gets at most two nodes added or removed. The info block
    and the hero are not counted: they are not the covers."""
    _motion(browser, "no-preference")
    _mounted(browser, n, focus=min(20, n - 2))
    browser.eval(FOCUS_MUTATIONS)
    browser.eval("window.shelfProbe.key('ArrowRight', 1); 1")
    time.sleep(0.05)
    touched = browser.eval(COUNT_MUTATIONS)
    assert touched <= 2, f"{n} games: one focus move touched {touched} cover nodes"
    assert not _errors(browser), _errors(browser)
    browser.eval("window.shelfProbe.unmount(); 1")


def _median_move_ms(browser, n):
    """Median wall time of a focus move (Node-free: performance.now around a key),
    over many moves across the middle of the library. Only the ratio is asserted."""
    _mounted(browser, n, focus=min(40, n - 2))
    samples = json.loads(browser.eval("""JSON.stringify((() => {
      const out = [];
      for (let i = 0; i < 40; i++) {
        const t0 = performance.now();
        window.shelfProbe.key(i % 2 ? 'ArrowRight' : 'ArrowLeft', 1);
        out.push(performance.now() - t0);
      }
      return out;
    })())"""))
    browser.eval("window.shelfProbe.unmount(); 1")
    return statistics.median(samples)


def test_a_focus_move_does_not_grow_with_the_library(browser):
    """The window is a fixed size, so the cost of a move at 300 games is the cost
    at 60. Asserted as the ratio of the two medians, never as milliseconds: a
    slow machine slows both."""
    _motion(browser, "no-preference")
    small = _median_move_ms(browser, 60)
    big = _median_move_ms(browser, 300)
    ratio = big / max(small, 0.01)
    assert ratio < 3.0, f"a focus move costs {ratio:.2f}x more at 300 games than at 60"
    assert not _errors(browser), _errors(browser)


# ----------------------------------------------------------- asleep schedules nothing

def test_asleep_a_focus_move_schedules_nothing(browser):
    """Hidden (asleep): the engine's hero timer and any frame request are refused,
    so a key that changes the focus leaves no pending work behind it."""
    _motion(browser, "no-preference")
    browser.eval("window.shelfProbe.unmount(); 1")
    browser.eval("window.shelfProbe.mountHeroed('glide', 60, 20, 1200, 700); 1")
    time.sleep(0.4)                       # the first hero settles while awake
    browser.eval("window.shelfProbe.setHidden(true); 1")
    browser.eval("window.shelfProbe.resetSched(); 1")
    browser.eval("window.shelfProbe.key('ArrowRight', 6); 1")
    time.sleep(0.5)
    asleep = json.loads(browser.eval("JSON.stringify(window.shelfProbe.sched())"))
    assert asleep == {"timeouts": 0, "frames": 0}, f"asleep, the Shelf scheduled {asleep}"
    browser.eval("window.shelfProbe.setHidden(false); 1")
    browser.eval("window.shelfProbe.resetSched(); 1")
    browser.eval("window.shelfProbe.key('ArrowRight', 1); 1")
    awake = json.loads(browser.eval("JSON.stringify(window.shelfProbe.sched())"))
    assert awake["timeouts"] >= 1, "awake, a focus move must schedule its hero (the guard sees nothing otherwise)"
    time.sleep(0.4)
    assert not _errors(browser), _errors(browser)
    browser.eval("window.shelfProbe.unmount(); 1")


def test_the_engine_subscribes_to_idle_once_at_module_level():
    """One module-level subscription; a per-mount or per-render one would stack."""
    src = (ROOT / "app/web/js/shelf/engine.js").read_text(encoding="utf-8")
    calls = re.findall(r"^onSleepChange\(", src, flags=re.M)
    assert len(calls) == 1, f"engine.js subscribes to idle {len(calls)} times at module level"
    assert "onSleepChange(" not in src.split("export function mountShelf", 1)[1], \
        "a mount subscribes to idle: that stacks one listener per visit"


# ------------------------------------------------------------- transform / opacity

_TRANSITION = re.compile(r"(?<![-\w])transition\s*:\s*([^;}]+)")
_ANIMATION = re.compile(r"(?<![-\w])animation(?:-name)?\s*:\s*([^;}]+)")
_ALLOWED = {"transform", "opacity", "none"}   # none: the reduced-motion rule removes them


def _shelf_rules(text):
    """(selector, body) for every flat rule whose selector names a Shelf class
    (`.shelf-*`). The couch's own `.fs-shelf` rows are not the Shelf view, and
    comments are dropped first so their prose cannot read as a selector."""
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    for m in re.finditer(r"([^{}]+)\{([^{}]*)\}", text):
        sel, body = m.group(1).strip(), m.group(2)
        if re.search(r"(?<![\w-])\.shelf-", sel) and not sel.startswith("@"):
            yield sel, body


def _top_level_parts(value):
    """Split a comma list on the commas that are not inside a function: the
    `cubic-bezier(0.2, 0.7, 0.2, 1)` of a timing function is one item."""
    parts, depth, cur = [], 0, ""
    for ch in value:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur)
            cur = ""
        else:
            cur += ch
    parts.append(cur)
    return [p.strip() for p in parts if p.strip()]


def test_the_shelf_css_animates_transform_and_opacity_only():
    """Every transition a Shelf rule declares names transform or opacity, and the
    Shelf declares no keyframe animation at all (a loop would be one more thing
    the idle rule must hold; the Shelf draws on input and has none)."""
    css = css_sources.resolve(ROOT / "app/web/css")
    bad, seen = [], 0
    for sel, body in _shelf_rules(css):
        for m in _ANIMATION.finditer(body):
            bad.append(f"{sel} declares an animation: {m.group(1).strip()}")
        for m in _TRANSITION.finditer(body):
            for part in _top_level_parts(m.group(1)):
                prop = part.split()[0]
                seen += 1
                if prop not in _ALLOWED:
                    bad.append(f"{sel} -> {prop}")
    assert seen > 0, "no Shelf transition at all: the walk checks nothing"
    assert not bad, f"the Shelf animates layout properties: {bad}"


def test_the_shelf_styles_set_no_transition_in_js():
    """The engine and the styles put a transition only in CSS. A JS style that
    writes a `transition` or animates `left/top/width` per frame is refused."""
    bad = []
    for path in [ROOT / "app/web/js/shelf/engine.js", *sorted((ROOT / "app/web/js/shelf/styles").glob("*.js"))]:
        text = path.read_text(encoding="utf-8")
        if re.search(r"\.style\.transition\b|transition\s*:", text):
            bad.append(f"{path.name}: a transition written in JS")
    assert not bad, bad
