"""Nothing may be clipped at ANY window size orbit can be resized to.

The requirement: orbit is used at every width and height, so it must work at
every width and height. Nothing may be restricted on the assumption that a
resizable app is only ever used fullscreen.

The rule exists because a real clipping defect on a Stats chapter was once
found and measured precisely — and then left as a question of whether that
window size counted, instead of being fixed. It is a resizable window; people
snap and tile it. The one exception is couch mode, which is fullscreen by
construction and has its own suite.

WHY THIS NEEDS ITS OWN GUARD, when the suite already renders every route:

  A chapter that CLIPS reports `scrollWidth == clientWidth`. There is no
  scrollbar, no overflow, no error — the content is simply sliced off and every
  existing check calls the page clean. The only way to see it is to compare
  each element against the box that actually clips it, which is what this does.

The measurement deliberately ignores three things, and each exclusion is a
claim about intent rather than convenience:
  * `.vault` — the intro's drifting cover-wall is DESIGNED to bleed.
  * `.bg` / `.shade` / `.heroscrim` / `.vwash` — the full-bleed backdrop and its
    scrims, which sit at `scale(1.08)` on purpose.
  * `.pa`, the poster art layer, for the same reason as `.bg`: it fills a
    rounded parent edge-to-edge by design, and the rounding makes it report a
    few pixels of overflow at every size on every screen.

ALL FOUR SIDES, and a seed that builds the real chapters (2026-10-29). This
file passed for weeks while "Where your hours went" was cut off at 1920x1080 on
a real library — the header figure read "GENRES IN Y", the fifth genre card was
sliced and the footer ran off the slide. Two blind spots, both closed here:
  * it measured only right/bottom overflow — a row too wide for its slide,
    centred, spills off the LEFT too, and content pinned with `bottom:` spills
    off the TOP;
  * the shared couch seed has ONE played game, so "Most played" (needs a #2)
    was never built and "Where your hours went" had one genre card instead of
    five. A sweep of chapters that do not exist reports them all clear.
`_thicken` gives nine games real hours across a dozen genres and eight days of
sessions, and the Stats case asserts the card counts BEFORE it measures, so a
seed that stops building them fails loudly instead of passing quietly.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the window-size sweep DID NOT RUN. Check by "
    "hand before trusting this build: resize orbit small (roughly 1024x768) "
    "and walk Stats, Home, the library and the Backlog. Nothing may be cut "
    "off at the edges."))

# Widths AND heights, because they catch different classes. A height sweep
# finds content pinned with `bottom:` inside a fixed `height:`, which overflows
# UPWARD and no sideways-scroll check can see.
SIZES = [(1920, 1080), (1600, 900), (1440, 900), (1280, 800), (1024, 768)]
ROUTES = ["#/", "#/stats", "#/library", "#/backlog"]
SLACK = 2          # rounded corners on a cover round their own box


def _thicken(data):
    """Hours, genres, ratings and a week of sessions on the shared seed — the
    least that makes every Stats chapter exist at its real shape: a #2 to #7 for
    "Most played", six genres with hours for "Where your hours went" (the long
    ones too: "Hack and slash/Beat 'em up", "Role-playing (RPG)"), rated games
    for "The greats", and eight days in a row for the rhythm and year chapters."""
    from app import db
    from app.db import games_repo

    conn = db.connect(data / "library.db")
    ids = [r["id"] for r in conn.execute("SELECT id FROM games ORDER BY id")]
    genres = ['["Strategy", "Simulator", "Indie"]',
              '["Adventure", "Role-playing (RPG)"]',
              '["Hack and slash/Beat \'em up", "Action", "Indie"]',
              '["Tactical", "Strategy"]', '["Simulator", "Adventure"]',
              '["Platform", "Indie"]', '["Shooter", "Tactical"]',
              '["Puzzle", "Strategy"]', '["Racing", "Sport"]']
    for k, gid in enumerate(ids[:len(genres)]):
        conn.execute(
            "UPDATE games SET genres = ?, total_playtime_secs = ?, rating = ?,"
            " last_played_at = ? WHERE id = ?",
            (genres[k], (600 - k * 55) * 3600, 70 + k * 3,
             f"2026-0{1 + k % 8}-1{k}T20:00:00+00:00", gid))
    conn.commit()
    for d in range(8):
        day = f"2026-08-{10 + d:02d}"
        games_repo.record_session(conn, ids[d % 3], f"{day}T18:00:00+00:00",
                                  f"{day}T19:30:00+00:00", 5400)
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app
    from tests.test_ui_couch import _seed
    from tests.test_ui_image_resolution import _seed_artwork

    data = tmp_path_factory.mktemp("sizedata")
    app = create_app(data)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data)
    _seed_artwork(data)      # real art, or half these layouts never form
    _thicken(data)           # …and real history, or half the chapters never do
    # …and a finished onboarding: without it Home is the WELCOME CARD (eight
    # elements), and `#/` was swept at every window size for weeks while
    # measuring a card that is not Home at all
    from app import config
    config.save_settings(data, {**config.DEFAULT_SETTINGS, "onboarded": True})
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    # per-document id + count of the router's `orbit:view-ready` (router.js)
    b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source":
        "window.__docId = Math.random(); window.__viewReady = 0;"
        "document.addEventListener('orbit:view-ready', () => window.__viewReady++);"})
    yield b
    b.close()


PROBE = r"""JSON.stringify((() => {
  // A box that SCROLLS is not clipping — content below the fold of the app's
  // main scroller is the normal state of every page. Only `hidden` (and
  // `clip`) actually destroy content, so only those count, and each axis is
  // judged on its own: a horizontal shelf scrolls sideways and hides
  // vertically, and both facts matter.
  const hides = (v) => v === 'hidden' || v === 'clip';
  const scrolls = (v) => v === 'auto' || v === 'scroll';
  const clipperFor = (el, axis) => {
    for (let p = el.parentElement; p; p = p.parentElement) {
      const cs = getComputedStyle(p);
      const v = axis === 'x' ? cs.overflowX : cs.overflowY;
      // Stop at the first SCROLLABLE ancestor: it makes everything inside
      // reachable, so nothing below it is lost. Without this the app's own
      // page scroller reports every below-the-fold element as clipped,
      // because the walk carried on up to <body>, which does hide.
      if (scrolls(v)) return null;
      if (hides(v)) return p;
    }
    return null;
  };
  // `pa` is the poster ART LAYER: like `bg`, it fills a rounded parent
  // edge-to-edge on purpose, and a rounded corner rounds its own box, so
  // it reports 2-4px forever at every size. Excluded on the same ground
  // as the backdrop, not to make the test pass.
  // `artbg` / `stagebg` / `vig`: the finale's backdrop, glow and vignette sit
  // at negative insets on purpose, like `.bg`.
  const BLEEDS = ['bg', 'shade', 'heroscrim', 'vwash', 'pa', 'artbg', 'stagebg',
                  'vig', 'bl-art', 'bl-shade',    // + the Backlog hero's fill/scrim
                  // Home's hero: the backdrop is `inset: 0` at scale(1.02) and
                  // the ambient trailer is an iframe sized to COVER the hero and
                  // centred in it — both bleed past an overflow:hidden box by
                  // construction (found 2026-11 when the sweep first saw the
                  // real Home: it had been measuring the welcome card)
                  'home-hero-bg', 'hero-trailer', 'home-hero-shade'];
  const name = (n) => String((n && n.className && n.className.baseVal !== undefined
    ? n.className.baseVal : n && n.className) || (n && n.tagName) || '?').slice(0, 40);
  const out = [];
  let measured = 0;
  for (const el of document.querySelectorAll('#view *')) {
    const cs = getComputedStyle(el);
    if (cs.position === 'fixed' || cs.visibility === 'hidden'
        || cs.display === 'none') continue;
    // Invisible at rest = nothing to lose: `.mini-cap` waits at opacity 0, 5px
    // low, and slides in on hover — clipped by design, never seen clipped.
    if (parseFloat(cs.opacity) === 0) continue;
    if (el.closest('.vault')) continue;
    if (BLEEDS.some((c) => el.classList.contains(c))) continue;
    const r = el.getBoundingClientRect();
    if (r.width < 4 || r.height < 4) continue;
    measured++;
    const bx = clipperFor(el, 'x'), by = clipperFor(el, 'y');
    const X = bx && bx.getBoundingClientRect(), Y = by && by.getBoundingClientRect();
    const sides = {
      left: X ? Math.round(X.left - r.left) : 0,
      right: X ? Math.round(r.right - X.right) : 0,
      top: Y ? Math.round(Y.top - r.top) : 0,
      bottom: Y ? Math.round(r.bottom - Y.bottom) : 0,
    };
    const cut = Object.entries(sides).filter(([, v]) => v > 2);
    if (cut.length) out.push({
      cut: Object.fromEntries(cut), what: name(el),
      inside: name(cut[0][0] === 'left' || cut[0][0] === 'right' ? bx : by)});
  }
  return {measured, clipped: out.slice(0, 12)};
})())"""

# Stats only: what each chapter has to BUILD before its measurement means
# anything, and the three overlaps no clipping check can see, because nothing
# leaves the slide:
#   * the #1 slide's text running under its own box-art (at 1440 and 1280 the
#     logo, the "hours" caption and the chips sat under the poster);
#   * a body taller than its row riding into the header and onto the footer
#     (at 600 tall: "SESSIONS LOGGED" under the bars, 54px);
#   * two badges on one card ("BEST-RATED" printing over "★ 96" below ~1400).
STATS_FACTS = r"""JSON.stringify((() => {
  const c = (sel) => document.querySelectorAll(sel).length;
  let overlap = 0;
  const stack = document.querySelector('.sx2 .c1 .herostack');
  if (stack && getComputedStyle(stack).display !== 'none') {
    const S = stack.getBoundingClientRect();
    for (const el of document.querySelectorAll(
        '.sx2 .c1 .hwrap > *, .sx2 .c1 .hunit, .sx2 .c1 .hchip')) {
      const r = el.getBoundingClientRect();
      const ix = Math.min(r.right, S.right) - Math.max(r.left, S.left);
      const iy = Math.min(r.bottom, S.bottom) - Math.max(r.top, S.top);
      if (ix > 1 && iy > 1) overlap = Math.max(overlap, Math.round(ix));
    }
  }
  const spills = [];
  for (const ch of document.querySelectorAll('.sx2 .chapter')) {
    const body = ch.querySelector(':scope > .body');
    if (!body) continue;
    const head = ch.querySelector(':scope > header');
    const foot = ch.querySelector(':scope > footer');
    const H = head ? head.getBoundingClientRect().bottom : -1e9;
    const F = foot ? foot.getBoundingClientRect().top : 1e9;
    let worst = 0;
    for (const el of body.querySelectorAll('*')) {
      if (el.classList.contains('pa')) continue;
      const cs = getComputedStyle(el);
      if (cs.display === 'none' || cs.visibility === 'hidden') continue;
      const r = el.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) continue;
      worst = Math.max(worst, H - r.top, r.bottom - F);
    }
    if (worst > 2) spills.push(`${ch.dataset.cap} +${Math.round(worst)}px`);
  }
  let badges = 0;
  for (const card of document.querySelectorAll('.sx2 .bigcard')) {
    const a = card.querySelector('.besttag');
    const b = card.querySelector('.score, .achring');
    if (!a || !b) continue;
    const x = a.getBoundingClientRect(), y = b.getBoundingClientRect();
    badges = Math.max(badges, Math.min(x.right, y.right) - Math.max(x.left, y.left));
  }
  return { genreCards: c('.sx2 .c3 .gcard'), mostPlayed: c('.sx2 .c2 .pcard'),
           rhythm: c('.sx2 .c6'), year: c('.sx2 .c9'), finale: c('.sx2 .c7'),
           overlap, spills, badges };
})())"""


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
@pytest.mark.parametrize("route", ROUTES)
def test_nothing_is_clipped_at_any_window_size(browser, app_url, route, size):
    _sweep(browser, app_url, route, size)


# The deck is the page whose layout depends most on the window, so it also gets
# a 4K monitor, short wide windows and orbit's minimum (`min_size` 960x600).
@pytest.mark.parametrize("size", [(3840, 2160), (1280, 720), (960, 600), (1920, 600)],
                         ids=lambda s: f"{s[0]}x{s[1]}")
def test_no_stats_chapter_is_clipped_at_the_extremes(browser, app_url, size):
    _sweep(browser, app_url, "#/stats", size)


# How many painted elements the probe has to have MEASURED on each route. The
# probe reports only what is clipped, so a page that had not rendered — the
# loading pane, a view that threw before painting — measured nothing and
# reported "all clear" at all 24 sizes. These are floors, not expectations
# (observed counts are several times larger): a real page clears them at every
# size, an unrendered one cannot.
MIN_MEASURED = {"default": 30, "#/stats": 300, "#/": 100, "#/library": 100}


def _wait_ready(browser, base):
    """Wait for the router's `orbit:view-ready` for THIS navigation."""
    deadline = time.time() + 25
    while time.time() < deadline:
        if browser.eval(
                f"window.__docId !== {json.dumps(base)} && window.__viewReady >= 1"):
            return
        time.sleep(0.1)


def _sweep(browser, app_url, route, size):
    width, height = size
    browser.resize(width, height)
    # a fresh document each time (cache-buster BEFORE the hash, or the route
    # name becomes "stats?cb=…"); remember the old document's id so the ready
    # signal we wait for is the new page's, not the previous sweep's
    try:
        old_doc = browser.eval("window.__docId")
    except Exception:
        old_doc = None
    browser.goto(f"{app_url}/?cb={time.time()}{route}")
    _wait_ready(browser, old_doc)
    # Stats only builds a chapter's contents once it is shown; without this the
    # sweep would measure nine collapsed placeholders and report all clear.
    browser.eval("document.querySelectorAll('.chapter')"
                 ".forEach((c) => c.classList.add('show', 'active'))")
    if route == "#/stats":
        deadline = time.time() + 15
        while time.time() < deadline and not browser.eval(
                "document.querySelectorAll('.sx2 .c3 .gcard').length === 5"
                " && document.querySelectorAll('.sx2 .c2 .pcard').length === 6"):
            time.sleep(0.1)
    # …and let every reveal LAND: the finale's headline rises into a clipping
    # line box on purpose, so mid-flight it measures as "cut". Infinite loops
    # (the drift, the ken-burns) never finish and are not waited for.
    browser.eval("""Promise.race([
      Promise.all(document.getAnimations()
        .filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity)
        .map((a) => a.finished.catch(() => null))),
      new Promise((r) => setTimeout(r, 6000))]).then(() => true)""",
                 await_promise=True)

    if route == "#/stats":
        facts = json.loads(browser.eval(STATS_FACTS))
        # the preconditions: without them this measures chapters that were
        # never built, which is how it missed the 1920 genre slide for weeks
        assert facts["genreCards"] == 5 and facts["mostPlayed"] == 6, (
            f"the seed no longer builds the real Stats chapters (want five genre "
            f"cards and six most-played cards): {facts}")
        assert facts["rhythm"] and facts["year"] and facts["finale"], facts
        assert not facts["overlap"], (
            f"at {width}x{height} the #1 slide's text runs {facts['overlap']}px "
            f"under its own box-art — the logo or the hours sit beneath the poster")
        assert not facts["spills"], (
            f"at {width}x{height} a chapter's body rides into its own header or "
            f"footer: {facts['spills']}")
        assert facts["badges"] <= 0, (
            f"at {width}x{height} two badges overlap on one card by "
            f"{facts['badges']:.0f}px")

    probed = json.loads(browser.eval(PROBE))
    floor = MIN_MEASURED.get(route, MIN_MEASURED["default"])
    assert probed["measured"] >= floor, (
        f"{route} at {width}x{height}: the probe measured only "
        f"{probed['measured']} elements (floor {floor}) — the page had not "
        f"rendered, so 'nothing is clipped' proves nothing")
    clipped = probed["clipped"]
    assert not clipped, (
        f"{route} at {width}x{height} clips its own content — and clipping is "
        f"SILENT here, there is no scrollbar to notice:\n  "
        + "\n  ".join(", ".join(f"+{v}px {k}" for k, v in c["cut"].items())
                      + f": {c['what']} inside {c['inside']}" for c in clipped))


# Settings at a narrow window (QA r31 P12). Nothing CLIPS there, so the sweep
# above calls it clean — the controls simply stick out of their cards: at 800
# wide "Put the looks back how orbit ships" ran 29px past its card and pushed
# the page 20px sideways, the Discord ID field (a fixed 280px) and three couch
# drop-downs ran over the card's right border.
SETTINGS_TABS = ["general", "queue", "connections", "display", "appearance",
                 "home", "library", "folders", "automation", "data", "about"]

CARD_FIT = r"""JSON.stringify((() => {
  const out = [];
  const view = document.getElementById('view');
  for (const p of view.querySelectorAll('.panel')) {
    const P = p.getBoundingClientRect();
    if (P.width < 4) continue;
    for (const el of p.querySelectorAll('*')) {
      const cs = getComputedStyle(el);
      if (cs.position === 'fixed' || cs.display === 'none') continue;
      const r = el.getBoundingClientRect();
      if (r.width < 4 || r.height < 4) continue;
      const over = Math.max(r.right - P.right, P.left - r.left);
      if (over > 1) out.push(`${el.id || String(el.className.baseVal ?? el.className)
        || el.tagName} +${Math.round(over)}px`);
    }
  }
  const main = document.querySelector('main');
  return { sideways: main.scrollWidth - main.clientWidth,
           panels: view.querySelectorAll('.panel').length,
           out: [...new Set(out)].slice(0, 10) };
})())"""


@pytest.mark.parametrize("width", [800, 1024])
@pytest.mark.parametrize("tab", SETTINGS_TABS)
def test_no_settings_control_sticks_out_of_its_card(browser, app_url, tab, width):
    browser.resize(width, 720)
    try:
        old_doc = browser.eval("window.__docId")
    except Exception:
        old_doc = None
    browser.goto(f"{app_url}/?cb={time.time()}#/settings/{tab}")
    _wait_ready(browser, old_doc)
    deadline = time.time() + 10
    while time.time() < deadline and not browser.eval(
            "document.querySelectorAll('#view .panel').length"):
        time.sleep(0.1)
    time.sleep(0.4)
    got = json.loads(browser.eval(CARD_FIT))
    assert got["panels"], f"#/settings/{tab} drew no cards to measure"
    assert not got["out"], (
        f"#/settings/{tab} at {width}px: controls stick out of their card: "
        f"{got['out']}")
    assert got["sideways"] <= 0, (
        f"#/settings/{tab} at {width}px scrolls {got['sideways']}px sideways")
