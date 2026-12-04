"""Rendering net (round 8): the invariants that live in PIXELS, not in boxes.

Round 7's net measures geometry — rects, computed styles, scrollWidth. None of
that can see the thing orbit is actually made of: light. An effect can be
declared, win the cascade, sit on an element of exactly the right size, and
still be painted wrong — clipped by a scroller, blended to nothing, or left at
full intensity for ever once an animation is switched off.

So these cases read the screen. They capture the same crop twice (as shipped,
and with the effect suppressed), subtract the two, and walk a ray outward from
the element's edge to see how far the light actually reaches and how it ends.

Each one pins a defect found by measuring a real library in round 8:

1. The card hover halo (`0 18px 50px -12px var(--accent-glow)`) reaches ~54px
   under a library poster and died at 9px under a Home shelf card — cut flat,
   with no falloff at all, because a shelf is a horizontal scroller (so
   overflow-y computes to auto and CLIPS) that reserved 12px on top and 10px
   below. The same clip sliced the running-game bloom off a `.wide-card`.
2. With motion reduced, the sidebar's ambient aura doesn't freeze mid-breath.
   The global switch cuts its animation to .001ms and `ambient-breathe` sets no
   fill-mode, so the aura reverted to the un-animated style — opacity 1,
   BRIGHTER than the breath's own peak of .8, and stuck there for as long as
   the app is open.
3. A collection's shelf armed the scroll-reveal on the CARDS inside the
   scroller instead of on the row, the way every other shelf does. Armed cards
   are translated 18px down, so they hung 8px past the scroll port: sliced,
   with a phantom 8px of vertical scroll, for the length of the reveal.

Skips loudly without Edge, like the other UI nets.
"""
import base64
import io
import json
import threading
import time

import pytest
from PIL import Image, ImageChops

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the RENDERING net DID NOT RUN. Check by hand "
    "before trusting this build: (a) hover a card on a Home shelf — the purple "
    "halo under it must fade out, not stop at a straight line a few pixels "
    "below the cover; (b) turn Appearance → Motion to reduced and look at the "
    "top-left of the sidebar — the purple aura must be the same quiet glow it "
    "is with motion on, not brighter; (c) open a collection with ten or more "
    "games — its shelf of covers must not be cut off along the bottom while "
    "it fades in."))


# --------------------------------------------------------------- fixtures

def _seed(data_dir):
    from app import config, db
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data_dir / "library.db")
    # `owned` matters: the library's default tab and most Home shelves filter
    # on it, and without it a 40-game seed renders two posters and a one-card
    # shelf — not enough to measure a wall or an overflowing row against.
    for i in range(40):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, igdb_id, cover_path, total_playtime_secs,"
            " last_played_at, added_at, updated_at) VALUES (?, ?, 'steam', ?,"
            " 1, ?, ?, 'covers/1.jpg', ?, ?,"
            " '2026-01-01', '2026-01-01')",
            (f"Game {i:02d}", f"game {i:02d}", f"s{i}",
             1 if i % 2 else 0, 9000 + i, 3600 * (i + 1),
             f"2026-01-{(i % 27) + 1:02d}T10:00:00+00:00"))
    # a hand-made collection big enough for the "many" layout (>= 10 games),
    # which is the one that builds a card shelf
    conn.execute("INSERT INTO user_collections (name, created_at) "
                 "VALUES ('Weekend pile', '2026-01-01')")
    cid = conn.execute("SELECT id FROM user_collections").fetchone()[0]
    for gid in range(1, 15):
        conn.execute("INSERT INTO user_collection_games (collection_id, game_id)"
                     " VALUES (?, ?)", (cid, gid))
    # Three games in a real library had no artwork at all (RallyH6,
    # steamapps, Clockwork Captain). A seed where every game has a cover
    # cannot see what happens to the ones that don't — and what happened was
    # raw blue underlined link text, because the Backlog wall dropped the
    # placeholder's INNER spans in without the element that carries its class.
    # Game 05, not Game 39: the seed gives game i (i+1) hours, and anything
    # past 20 h with no known length is "adopted, not pile-of-shame"
    # (isActiveMain) — so only Games 00-18 reach the Backlog at all.
    conn.execute(
        "UPDATE games SET cover_path = NULL WHERE title = 'Game 05'")
    # Timed sittings, so the Stats deck's rhythm and year chapters have a
    # history to draw. Spread over the last ~15 weeks with every session band
    # represented — a seed where every sitting is the same length renders a
    # distribution that is five identical bars and proves nothing.
    from datetime import datetime, timedelta, timezone
    lengths = [600, 1500, 2400, 3300, 5400, 9000, 5 * 3600]
    now = datetime.now(timezone.utc)
    for d in range(104, -1, -1):
        if d % 4 == 1:                     # quiet days: the gaps are the point
            continue
        end = (now - timedelta(days=d)).replace(hour=20, minute=0, second=0,
                                                microsecond=0)
        secs = lengths[d % len(lengths)]
        conn.execute(
            "INSERT INTO play_sessions (game_id, started_at, ended_at,"
            " duration_secs) VALUES (?, ?, ?, ?)",
            (d % 20 + 1,
             (end - timedelta(seconds=secs)).isoformat(timespec="seconds"),
             end.isoformat(timespec="seconds"), secs))
    conn.commit()
    conn.close()
    return cid


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("renderdata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    cid = _seed(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}", cid
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


# ----------------------------------------------------------------- helpers

def _go(browser, url, ready, timeout=25.0):
    """Fresh document per case (cache-buster BEFORE the fragment — after the #
    it lands inside the route and silently renders Home)."""
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({ready})"):
                time.sleep(0.5)
                return
        except RuntimeError:
            pass
        time.sleep(0.25)
    pytest.fail(f"{url}: {ready} never became true")


def _width(browser, px, height=900):
    browser.ws.call("Emulation.setDeviceMetricsOverride", {
        "width": px, "height": height, "deviceScaleFactor": 1, "mobile": False})


def _rect(browser, sel, index=0):
    return browser.eval(
        "(()=>{const e=document.querySelectorAll(%s)[%d];if(!e)return null;"
        "const r=e.getBoundingClientRect();"
        "return{x:r.x,y:r.y,w:r.width,h:r.height};})()"
        % (json.dumps(sel), index))


def _shot(browser, box, scale=2):
    """One magnified crop of the live page, as a Pillow image."""
    x, y, w, h = box
    data = browser.ws.call("Page.captureScreenshot", {
        "format": "png", "captureBeyondViewport": False,
        "clip": {"x": max(0, x), "y": max(0, y), "width": w, "height": h,
                 "scale": scale}})["result"]["data"]
    return Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")


def _override(browser, css):
    browser.eval(
        "(()=>{let s=document.getElementById('r8probe');"
        "if(!s){s=document.createElement('style');s.id='r8probe';"
        "document.head.appendChild(s);}s.textContent=%s;})()" % json.dumps(css))
    time.sleep(0.45)


def _at_rest(browser, sel, index=0, frames=6, cap_ms=6000):
    """Resolve once the element has STOPPED: its box unchanged and no finite
    animation or transition running on it (or inside it) for `frames` frames
    in a row. True when it came to rest, False when the cap ran out.

    This replaced `time.sleep(0.45)` after forcing :hover and `sleep(0.5)`
    after a scroll. Those are long enough on an idle machine; in a full run a
    hover lift was still in flight when the first of two screenshots was taken,
    so the pair disagreed about where the card's edge was and the glow profile
    came back shifted 6px with a spike in it (round 25)."""
    return browser.eval(
        """new Promise((res) => {
          const el = document.querySelectorAll(%s)[%d];
          if (!el) return res(false);
          const cap = setTimeout(() => res(false), %d);
          let last = '', same = 0;
          const moving = () => el.getAnimations({subtree: true}).some((a) =>
            a.playState === 'running' &&
            a.effect.getComputedTiming().endTime !== Infinity);
          const f = () => {
            const r = el.getBoundingClientRect();
            const k = [r.x, r.y, r.width, r.height].join();
            same = (k === last && !moving()) ? same + 1 : 0;
            last = k;
            if (same >= %d) { clearTimeout(cap); res(true); }
            else requestAnimationFrame(f);
          };
          requestAnimationFrame(f);
        })""" % (json.dumps(sel), index, cap_ms, frames), await_promise=True)


def _force_hover(browser, sel, index=0):
    browser.ws.call("DOM.enable")
    browser.ws.call("CSS.enable")
    doc = browser.ws.call("DOM.getDocument",
                          {"depth": -1})["result"]["root"]["nodeId"]
    ids = browser.ws.call("DOM.querySelectorAll",
                          {"nodeId": doc, "selector": sel})["result"]["nodeIds"]
    assert ids, f"nothing matches {sel}"
    browser.ws.call("CSS.forcePseudoState",
                    {"nodeId": ids[index], "forcedPseudoClasses": ["hover"]})
    _at_rest(browser, sel, index)
    return ids[index]


def _glow_profile(browser, sel, index, kill, pad=60, scale=2):
    """How far the element's own outer light reaches straight down, and how it
    ends. Returns [(distance_px, colour_delta), ...] — the difference the
    effect makes at each step, isolated by suppressing it and re-shooting."""
    browser.eval("(()=>{const e=document.querySelectorAll(%s)[%d];"
                 "if(e)e.scrollIntoView({block:'center',inline:'center'});})()"
                 % (json.dumps(sel), index))
    # The two shots are only comparable if the element sat in ONE place for
    # both. Wait for it to stop before each, and measure its box again after:
    # a box that moved in between means the pair is void, so take it again.
    for _ in range(3):
        _at_rest(browser, sel, index)
        r = _rect(browser, sel, index)
        assert r, f"no element for {sel}[{index}]"
        box = (r["x"] - pad, r["y"] - pad, r["w"] + 2 * pad, r["h"] + 2 * pad)
        assert box[0] >= 0 and box[1] >= 0, (
            f"{sel} sits too close to the edge: {r}")
        on = _shot(browser, box, scale)
        _override(browser, kill)
        _at_rest(browser, sel, index)
        off = _shot(browser, box, scale)
        _override(browser, "")
        _at_rest(browser, sel, index)
        if _rect(browser, sel, index) == r:
            break
    else:
        raise AssertionError(
            f"{sel}[{index}] never held still long enough to photograph twice")
    assert on.size == off.size
    pon, poff = on.load(), off.load()
    cx = int((pad + r["w"] / 2) * scale)
    y0 = int((pad + r["h"]) * scale)
    out = []
    for d in range(pad):
        y = y0 + d * scale
        if y >= on.size[1] or cx >= on.size[0]:
            break
        a, c = pon[cx, y], poff[cx, y]
        out.append((d, max(abs(a[i] - c[i]) for i in range(3))))
    return out


# ------------------------------------------- 1. the shelf must not slice light

def test_a_shelf_does_not_slice_the_card_hover_glow(browser, app_url):
    """The halo under a hovered shelf card must FADE OUT, not stop at a line.

    A shelf is a horizontal scroller, so it clips vertically. It reserved 10px
    below the cards while the halo needs 43 (an 18px offset plus half of a 50px
    blur), so the glow ended in a hard step: 13 units of light at 9px and zero
    at 10px."""
    url, _ = app_url
    # State its own width. Inheriting whatever the previous test left made the
    # fitted card's bottom edge land on a different fraction of a pixel run to
    # run, which moves where the light starts — see the note below.
    _width(browser, 1680)
    _go(browser, f"{url}/#/", "document.querySelector('.home-strip > *')")
    nid = _force_hover(browser, ".home-strip > *", 0)
    try:
        prof = _glow_profile(browser, ".home-strip > *", 0,
                             ".home-strip > * { box-shadow: none !important }")
    finally:
        browser.ws.call("CSS.forcePseudoState",
                        {"nodeId": nid, "forcedPseudoClasses": []})
    # Cards are fitted to the shelf now, so their box can land on a fraction of
    # a pixel: the rows exactly at the border box may read as unchanged while
    # the halo starts a few pixels further out. Find where the light actually
    # starts rather than demanding it at zero. The window was 3px and a
    # viewport change pushed the start to exactly 3 — a tolerance one pixel
    # wider than the case that set it is not a tolerance. What this test is
    # about is the SHAPE of the falloff below, not where it begins.
    start = next((i for i, (_, d) in enumerate(prof[:6]) if d > 1), None)
    assert start is not None, (
        f"the hovered card throws no light at all below it: {prof[:12]}")
    prof = prof[start:]
    # Measure the CONTIGUOUS run of light leaving the card's edge. Taking the
    # furthest pixel that differs at all picks up whatever else moved between
    # the two shots (a lazy image two rows down, a shelf mid-scroll) and calls
    # it halo — that produced a 58px "reach" with a 43px hole in the middle.
    end = next((d for d, delta in prof if delta <= 1), len(prof))
    # The bar is the SHAPE, not the size. Round 9 deliberately shrank this halo
    # to the strength that was picked, so a ">= 30px" floor would be measuring
    # one person's taste. What must never come back is the hard edge: light at 9px and
    # nothing at 10px, with no falloff in between.
    assert end >= 16, (
        f"the hover halo dies {end}px below a shelf card — shorter than the "
        f"halo itself, so the shelf is clipping it: {prof[:20]}")
    edge = prof[end - 1][1] if end else 0
    assert edge <= 8, (
        f"the halo is CUT, not faded: {edge} units of light at {end - 1}px and "
        f"nothing at {end}px. A glow must not end in a straight line. "
        f"profile={prof[:24]}")


def test_a_shelf_keeps_its_cards_where_they_were(browser, app_url):
    """The room a shelf reserves is paid for with an equal negative margin, so
    reserving MORE of it must not move a single card. Round 7 fought to get the
    first card level with its own heading; this keeps it there."""
    url, _ = app_url
    _go(browser, f"{url}/#/", "document.querySelector('.home-strip > *')")
    rows = browser.eval("""(() => {
      const out = [];
      for (const sec of document.querySelectorAll('.home-row')) {
        const h = sec.querySelector('h2');
        const card = sec.querySelector('.home-strip > *');
        if (!h || !card) continue;
        out.push([h.textContent.trim().slice(0, 24),
                  Math.round(card.getBoundingClientRect().left
                             - h.getBoundingClientRect().left)]);
      }
      return JSON.stringify(out);})()""")
    rows = json.loads(rows)
    assert rows, "no Home shelf rendered"
    for title, offset in rows:
        assert offset == 0, (
            f"shelf {title!r}: its first card starts {offset}px from its own "
            f"heading — the shelf's side reserve is not being paid back")


def test_a_shelf_reserve_does_not_swallow_the_next_headings_clicks(browser,
                                                                   app_url):
    """The reserve makes each shelf's BOX reach further down than its cards do.
    A scroller is not transparent to the pointer, so if that box reached over
    the next shelf's heading it would eat the clicks on it — the row title and
    its 'See all'. Every heading must still be the topmost thing at its own
    position."""
    url, _ = app_url
    _go(browser, f"{url}/#/", "document.querySelector('.home-strip > *')")
    n = browser.eval("document.querySelectorAll('.home-row').length")
    assert n, "no Home shelf rendered"
    stolen = []
    for i in range(n):
        # Home re-renders as its deferred shelves land, so the list can be
        # shorter than it was a moment ago — re-query, don't hold an index.
        if not browser.eval("document.querySelectorAll('.home-row')[%d]" % i):
            break
        browser.eval(f"document.querySelectorAll('.home-row')[{i}]"
                     "?.scrollIntoView({block:'center'})")
        time.sleep(0.25)
        hits = json.loads(browser.eval("""(() => {
          const sec = document.querySelectorAll('.home-row')[%d];
          if (!sec) return JSON.stringify([]);
          const out = [];
          for (const el of [sec.querySelector('h2'), sec.querySelector('.see-all')]) {
            if (!el) continue;
            const r = el.getBoundingClientRect();
            if (r.width < 2 || r.height < 2) continue;
            const hit = document.elementFromPoint(r.left + Math.min(8, r.width/2),
                                                  r.top + r.height / 2);
            out.push([el.tagName.toLowerCase(),
                      hit ? hit.className || hit.tagName : null]);
          }
          return JSON.stringify(out);})()""" % i))
        for tag, hit in hits:
            if hit and "home-strip" in str(hit):
                stolen.append((i, tag, hit))
    assert not stolen, (
        f"a shelf's reserved room is covering the next row: {stolen}. Pull the "
        f"reserve back with an equal negative margin, or shrink it.")


# ------------------------------------ 1b. a shadow has to be able to LAND

def test_the_card_shadow_paints_something_on_the_oled_theme(browser, app_url):
    """`--shadow-1/2/3` are pure black. On a pure-black page that is not a
    faint shadow, it is no shadow: round 8 measured the resting card depth
    changing the screen by 0 of 255 in all four directions on the OLED theme —
    every card, menu and modal in the app sat perfectly flat, separated only
    by an 8%-white hairline. The theme now casts a cool pool instead."""
    url, _ = app_url
    _go(browser, f"{url}/#/library", "document.querySelector('.poster')")
    browser.eval("document.documentElement.dataset.theme='oled'")
    time.sleep(0.6)
    # keep the hairline ring, drop only what --shadow-1 contributes
    prof = _glow_profile(
        browser, ".poster", 0,
        ".poster { box-shadow: 0 0 0 1px var(--line) !important }")
    lit = [(d, delta) for d, delta in prof if delta > 1]
    assert lit, (
        "on the OLED theme the resting card shadow changes nothing at all — a "
        "black shadow on a black page. Give the theme a shadow that can land. "
        f"profile={prof[:14]}")
    assert max(d for d, _ in lit) >= 6, (
        f"the shadow dies {max(d for d, _ in lit)}px from the card — too close "
        f"to read as depth: {prof[:14]}")


# ------------------------------------------ 2. reduce-motion must look finished

def test_reduce_motion_leaves_the_sidebar_aura_finished(browser, app_url):
    """An effect carried by an animation must still look finished when motion
    is switched off — not frozen at frame zero, and not stuck at full strength.

    `ambient-breathe` sets no fill-mode and the global reduce-motion switch
    cuts it to .001ms, so the aura falls back to whatever `#sidebar::before`
    itself declares. That used to be nothing, i.e. opacity 1 — brighter than
    the breath's own peak of .8, for as long as the app is open."""
    url, _ = app_url
    _go(browser, f"{url}/#/", "document.querySelector('#sidebar')")
    peak = 0.8   # the brightest frame of @keyframes ambient-breathe
    read = ("(()=>getComputedStyle(document.querySelector('#sidebar'),"
            "'::before').opacity)()")
    browser.eval("document.documentElement.dataset.reduceMotion='on'")
    time.sleep(0.6)
    off = float(browser.eval(read))
    browser.eval("document.documentElement.dataset.reduceMotion='off'")
    assert off <= peak + 0.001, (
        f"with motion reduced the sidebar aura sits at opacity {off} — the "
        f"animation itself never goes above {peak}. It is not freezing, it is "
        f"falling back to an unstyled resting state, and it stays there.")
    assert off >= 0.2, (
        f"with motion reduced the aura is all but gone (opacity {off}); it "
        f"should land on a finished-looking glow, not frame zero")


# ---------------------------------- 3. a shelf's reveal must arm the row

def test_a_collection_shelf_arms_the_row_not_its_cards(browser, app_url):
    """Scroll-reveal translates what it arms 18px down. Armed inside a shelf —
    which clips — that hangs the cards past the scroll port: sliced covers and
    a phantom vertical scroll for the length of the reveal. Every other shelf
    in the app arms the ROW."""
    url, cid = app_url
    _go(browser, f"{url}/#/collection/user:{cid}",
        "document.querySelector('.home-strip > *')")
    res = json.loads(browser.eval("""(() => {
      const strips = [...document.querySelectorAll('.home-strip')];
      return JSON.stringify(strips.map(s => ({
        armed: s.querySelectorAll(':scope > .reveal-armed').length,
        kids: s.children.length,
        overhang: s.scrollHeight - s.clientHeight,
      })));})()"""))
    assert res, "the collection built no shelf"
    for s in res:
        assert s["armed"] == 0, (
            f"{s['armed']} of {s['kids']} cards in a collection shelf are "
            f"reveal-armed — arm the row instead; inside the scroller the "
            f"armed offset slices them")
        assert s["overhang"] <= 0, (
            f"a collection shelf overflows its own scroll port by "
            f"{s['overhang']}px — its cards are being cut off along the bottom")


# ------------------------------------------------ round 9: the visual audit

def test_a_hovered_card_does_not_wash_over_its_own_title(browser, app_url):
    """The hover halo must stay under the cover, not spill onto the title.

    Round 8 stacked two lit effects on one element: on the pure-black theme
    `--shadow-3` became a cool POOL, and the hover rule already added the
    purple glow on top of it. A screenshot showed the result — a game's
    title sitting in a lavender field, its colour visibly shifted. A strength
    was then picked; this pins the spill at or below it.

    **The number in this test used to describe one sixth of the wall.** It
    sampled poster 4, `.poster.missing` (owned, not installed) — and until
    round 13 that class carried `opacity: .6` on the whole card, which
    composites the box-shadow along with everything else. So the halo it
    measured was 60% of the shipped one, and 11 was the damped figure.
    Measured across a real library on 2026-08-13, with the card opacity
    gone: **not-installed 11.5–12.4, installed 11.6–11.8.** The installed
    cards had ALWAYS been over this threshold; nothing looked at them.

    So the assertion is now the invariant rather than the artifact — iron
    rule 4's actual claim, that one effect has ONE strength on every card —
    plus a ceiling the shipped app meets on both kinds. A regression to
    round 8's stacked pair is far above either.
    """
    url, _ = app_url
    _go(browser, f"{url}/#/library", "document.querySelector('.poster')")
    browser.eval("document.documentElement.dataset.theme='oled'")
    deadline = time.time() + 15
    while browser.eval("document.querySelectorAll('.poster').length") < 6:
        assert time.time() < deadline, "the wall never filled"
        time.sleep(0.3)
    browser.eval("document.querySelector('#grid').classList.add('titled')")
    time.sleep(0.6)

    def spill(index):
        browser.eval(f"document.querySelectorAll('.poster')[{index}]"
                     ".scrollIntoView({block:'center'})")
        time.sleep(0.6)
        box = json.loads(browser.eval(f"""(() => {{
          const t = document.querySelectorAll('.cell')[{index}]
            .querySelector('.poster-title');
          const r = t.getBoundingClientRect();
          return JSON.stringify([Math.round(r.x) - 6, Math.round(r.y) - 2,
                                 Math.round(r.width) + 12,
                                 Math.round(r.height) + 4]);
        }})()"""))
        rest = _shot(browser, box, scale=2)
        nid = _force_hover(browser, ".poster", index)
        hover = _shot(browser, box, scale=2)
        browser.ws.call("CSS.forcePseudoState",
                        {"nodeId": nid, "forcedPseudoClasses": []})
        assert rest.size == hover.size
        pr, ph = rest.load(), hover.load()
        W, H = rest.size
        n = W * H
        return max(abs(sum(ph[x, y][i] for x in range(W) for y in range(H)) / n
                       - sum(pr[x, y][i] for x in range(W) for y in range(H)) / n)
                   for i in range(3))

    kinds = json.loads(browser.eval("""JSON.stringify(
      [...document.querySelectorAll('.poster')].slice(0, 12)
        .map((p) => p.classList.contains('missing')))"""))
    plain = next((i for i, m in enumerate(kinds) if not m), None)
    dimmed = next((i for i, m in enumerate(kinds) if m), None)
    measured = {k: spill(i) for k, i in
                (("installed", plain), ("not installed", dimmed))
                if i is not None}
    assert measured, "the wall rendered no posters to measure"

    for kind, worst in measured.items():
        assert worst <= 13, (
            f"hovering a {kind} cover shifts the colour behind its own title "
            f"by {worst:.1f} of 255. The halo is reaching the title again — "
            f"keep it under the artwork.")
    if len(measured) == 2:
        gap = abs(measured["installed"] - measured["not installed"])
        assert gap <= 2, (
            "one hover halo, one strength, every card — but it "
            f"spills {measured['installed']:.1f} on an installed cover and "
            f"{measured['not installed']:.1f} on a not-installed one. A "
            "card-level opacity that damps the shadow along with the art is "
            "how this drifted before.")


def test_shelf_arrows_are_centred_on_the_covers(browser, app_url):
    """The paging arrows are positioned against the shelf's WRAPPER, and the
    reserve a shelf keeps for its light makes that wrapper taller than the
    covers inside it — so round 8 quietly dropped both arrows 11px below the
    middle of the artwork they page through. Same 11px at every row height,
    because it is the reserve doing it, not the row."""
    url, _ = app_url
    _width(browser, 900)                 # so the seeded shelves overflow
    _go(browser, f"{url}/#/", "document.querySelector('.strip-wrap')")
    js = r"""(() => {
      const out = [];
      document.querySelectorAll('.strip-wrap').forEach((w, i) => {
        const s = w.querySelector('.home-strip');
        if (!s || s.scrollWidth <= s.clientWidth + 2) return;
        s.scrollLeft = 200;
        const p = w.querySelector(':scope > .strip-nav.prev');
        const n = w.querySelector(':scope > .strip-nav.next');
        if (!p || !n || p.hidden || n.hidden) return;
        const a = p.getBoundingClientRect(), b = n.getBoundingClientRect();
        const c = s.children[0].getBoundingClientRect();
        out.push([i, +(a.top - b.top).toFixed(1),
                  +((a.top + a.height / 2) - (c.top + c.height / 2)).toFixed(1)]);
      });
      return JSON.stringify(out);})()"""
    browser.eval(js)
    time.sleep(0.4)
    rows = json.loads(browser.eval(js))
    assert rows, "no overflowing shelf with both arrows showing"
    for i, dy, off in rows:
        assert abs(dy) <= 0.5, f"shelf {i}: the two arrows are {dy}px apart"
        assert abs(off) <= 2, (
            f"shelf {i}: the arrows sit {off}px off the middle of the covers "
            f"they page through")
    _width(browser, 1400)


def test_the_sidebar_never_shows_a_scrollbar(browser, app_url):
    """A bar in the rail doesn't just look wrong — it takes 10px off every row,
    so labels that fit a moment earlier get cut ("BATTLE.NE"). The rail must be
    one width in every state, however much is in it."""
    url, _ = app_url
    _go(browser, f"{url}/#/", "document.querySelector('#nav .nav-item')")
    _width(browser, 1400, 380)           # force the rail to overflow
    time.sleep(0.6)
    browser.eval("""(() => {
      for (const c of document.querySelectorAll('.nav-folder-cap'))
        if (c.getAttribute('aria-expanded') !== 'true') c.click();
    })()""")
    time.sleep(0.8)
    res = json.loads(browser.eval("""(() => {
      const n = document.querySelector('#nav');
      const clipped = [];
      for (const l of document.querySelectorAll('#sidebar .nav-label'))
        if (l.clientWidth && l.scrollWidth > l.clientWidth + 4)
          clipped.push([l.textContent.trim().slice(0, 16),
                        l.scrollWidth - l.clientWidth]);
      return JSON.stringify({bar: n.offsetWidth - n.clientWidth,
                             overflows: n.scrollHeight > n.clientHeight + 1,
                             clipped});})()"""))
    _width(browser, 1400, 900)
    assert res["overflows"], "the rail didn't overflow — the case isn't covered"
    assert res["bar"] == 0, (
        f"the sidebar is showing a {res['bar']}px scrollbar, which narrows "
        f"every row in it")
    assert res["clipped"] == [], (
        f"sidebar labels are being cut off: {res['clipped']}")


def test_a_chosen_accent_survives_leaving_the_page(browser, app_url):
    """Pick an accent, walk to a game page and back — it must still be there.

    Settings painted the accent straight onto the document but never told
    theme.js about it, and theme.js is what every artwork-tinted page restores
    on the way out. So the remembered colour stayed whatever BOOT had loaded:
    choose a colour, open any game, come back, and the old one is in place.
    It read as "the setting doesn't save" — it did save, which is why a restart
    appeared to fix it — and it made the artwork-tint checkbox look dead, since
    switching that off also restored the stale value."""
    url, _ = app_url
    pick = "#22c55e"
    _go(browser, f"{url}/#/settings/appearance",
        "document.querySelector('.accent-dot')")
    ok = browser.eval(
        "(()=>{const b=document.querySelector('.accent-dot[data-accent=\"%s\"]');"
        "if(!b)return false;b.click();return true;})()" % pick)
    assert ok, "no preset swatch for the test colour"
    time.sleep(0.6)
    read = ("getComputedStyle(document.documentElement)"
            ".getPropertyValue('--accent').trim()")
    chosen = browser.eval(read)
    assert chosen, "picking a swatch set no accent at all"

    # Navigate INSIDE the app, never with a reload: a reload re-boots and
    # re-reads the saved colour, which hides the bug entirely. router.js calls
    # clearArtAccent() on every route change, and that is what restored the
    # stale value.
    browser.eval("location.hash = '#/game/1'")
    time.sleep(1.5)
    browser.eval("location.hash = '#/settings/appearance'")
    deadline = time.time() + 12
    while not browser.eval("!!document.querySelector('.accent-dot')"):
        assert time.time() < deadline, "settings never came back"
        time.sleep(0.3)
    time.sleep(0.6)
    after = browser.eval(read)
    assert after == chosen, (
        f"the accent was {chosen!r} and came back {after!r} after opening a "
        f"game page — the chosen colour is not being remembered")
    still_on = browser.eval(
        "!!document.querySelector('.accent-dot[data-accent=\"%s\"].active')" % pick)
    assert still_on, "the swatch no longer shows as the active one"


def test_the_colour_picker_is_orbits_own_and_applies_what_you_picked(browser,
                                                                     app_url):
    """`<input type="color">` opens the NATIVE Windows colour dialog inside
    WebView2 — the last OS dialog in the app, against the standing rule that
    every user-facing surface is orbit's own, and a user hit a state where
    the app stopped taking clicks after using it.

    The replacement also has to actually apply the colour: `open()` resolves
    `__ok` as the value of whatever `.dlg-input` it finds, so a picker that
    checked for the literal "__ok" silently kept the colour you started with."""
    url, _ = app_url
    _go(browser, f"{url}/#/settings/appearance",
        "document.querySelector('#accent-custom')")
    assert browser.eval(
        "document.querySelectorAll('input[type=color]').length") == 0, (
        "a native OS colour dialog is still reachable from Settings")
    browser.eval("document.querySelector('#accent-custom').click()")
    time.sleep(0.8)
    assert browser.eval("!!document.querySelector('.dlg-color')"), (
        "orbit's own colour picker didn't open")
    want = "#ff8800"
    browser.eval("(() => {const x = document.querySelector('#dc-hex');"
                 "x.value = %s;"
                 "x.dispatchEvent(new Event('input', {bubbles: true}));})()"
                 % json.dumps(want))
    time.sleep(0.4)
    browser.eval("""(() => {
      for (const b of document.querySelectorAll('.dlg-row button'))
        if (/use this/i.test(b.textContent)) { b.click(); return; }})()""")
    time.sleep(1.0)
    got = browser.eval("getComputedStyle(document.documentElement)"
                       ".getPropertyValue('--accent').trim()")
    assert got.lower() == want, (
        f"picked {want} and the app applied {got!r}")


CTX_JS = """(async () => {
  const m = await import('/js/context-menu.js');
  const games = await (await fetch('/api/games')).json();
  const g = games.find((x) => x.installed) || games[0];
  m.showContextMenu(360, 150, g, () => {});
  await new Promise((r) => setTimeout(r, 300));
  const menu = document.querySelector('.ctx-menu');
  const out = {
    height: Math.round(menu.getBoundingClientRect().height),
    labels: [...menu.children].map((c) => c.textContent.trim()),
    flyouts: menu.querySelectorAll('.ctx-flyout').length,
    statusInline: [...menu.children]
      .filter((c) => /^Playing$|^Beaten$|^Abandoned$/.test(c.textContent.trim()))
      .length,
    installed: !!g.installed,
  };
  menu.remove();
  return JSON.stringify(out);   // stringify INSIDE the async fn
})()"""


def test_the_right_click_menu_is_short_and_offers_uninstall(browser, app_url):
    """Six completion states were listed inline, which made the menu tall
    enough to fill half the window; they belong in a flyout. And there was no
    way to uninstall a game anywhere in the app — not here, not on the card."""
    url, _ = app_url
    _go(browser, f"{url}/#/library", "document.querySelector('.poster')")
    res = json.loads(browser.eval(CTX_JS, await_promise=True))
    assert res["statusInline"] == 0, (
        f"the completion states are still listed inline: {res['labels']}")
    assert res["flyouts"] == 1, "Set status should open a flyout"
    assert res["height"] <= 380, (
        f"the menu is {res['height']}px tall — that is the thing complained "
        f"about: {res['labels']}")
    if res["installed"]:
        assert any(l.startswith("Uninstall") for l in res["labels"]), (
            f"an installed game has no Uninstall option: {res['labels']}")


def test_there_is_exactly_one_hide_row_on_every_route(browser, app_url):
    """One hide, three meanings (idea-one-hide).

    Supersedes `test_keep_off_home_is_only_offered_on_home`. There used to be
    two hide rows in this menu — the game's `hidden` flag and
    `display.home_excluded` — with nothing on screen saying they were different
    things, and the second only appeared while you stood on Home, because next
    to a game in All games "keep off Home" read as nonsense on its own.

    Both mechanisms still do exactly what they did. The route no longer decides
    what you may say, because the question now says where: one row, opening one
    choice, offering the same three answers everywhere.
    """
    url, _ = app_url
    for route in (f"{url}/#/library", f"{url}/#/"):
        _go(browser, route, "document.querySelector('#view')")
        time.sleep(1.0)
        res = json.loads(browser.eval(CTX_JS, await_promise=True))
        hides = [l for l in res["labels"]
                 if l.startswith("Hide") or l.startswith("Hidden")]
        assert len(hides) == 1, (
            f"{route}: expected one hide row, got {hides} — "
            f"whole menu: {res['labels']}")
        assert not any("keep off Home" in l for l in res["labels"]), (
            f"{route}: the separate Home row is back: {res['labels']}")


def test_the_hide_menu_offers_all_three_meanings(browser, app_url):
    """And they are all three offered from ANY page, because the dialog is the
    thing that says where — that is what makes "Home" a sensible answer while
    you are standing in All games."""
    url, _ = app_url
    _go(browser, f"{url}/#/library", "document.querySelector('.poster')")
    labels = json.loads(browser.eval(r"""(async () => {
      const m = await import('/js/context-menu.js');
      const games = await (await fetch('/api/games')).json();
      m.showContextMenu(360, 150, games[0], () => {});
      await new Promise((r) => setTimeout(r, 300));
      [...document.querySelectorAll('.ctx-menu button')]
        .find((b) => /^Hide|^Hidden/.test(b.textContent.trim())).click();
      await new Promise((r) => setTimeout(r, 500));
      const dlg = document.getElementById('app-dialog');
      const out = dlg
        ? [...dlg.querySelectorAll('.dlg-row button')]
            .map((b) => b.textContent.trim())
        : ['NO DIALOG'];
      // resolve the promise the way Cancel does, never by blind-hiding it
      dlg?.querySelector('[data-v="__cancel"]')?.click();
      return JSON.stringify(out);
    })()""", await_promise=True))
    assert any("Home" in l for l in labels), labels
    assert any("library" in l for l in labels), labels
    assert any("everywhere" in l for l in labels), labels


FIT_JS = r"""(() => {
  const out = [];
  document.querySelectorAll('.home-strip, .bl-row').forEach((s) => {
    if (!s.children.length) return;
    const cs = getComputedStyle(s);
    const gap = parseFloat(cs.columnGap) || 0;
    const avail = s.clientWidth - (parseFloat(cs.paddingLeft) || 0)
                                - (parseFloat(cs.paddingRight) || 0);
    const w = s.children[0].getBoundingClientRect().width;
    const n = (avail + gap) / (w + gap);
    out.push([s.className.replace('overflowing', '').trim().slice(0, 24),
              +n.toFixed(2)]);
  });
  return JSON.stringify(out);})()"""


@pytest.mark.parametrize("width", [1400, 1100, 1680, 900])
def test_a_shelf_gap_never_becomes_a_hole(browser, app_url, width):
    """A shelf's spare width goes into its gaps — but only up to a point.

    This guard used to assert the opposite ("no shelf ever shows a partial
    card"), because round 23 gave the gap the ENTIRE remainder so a whole
    number of cards always filled the width exactly. That is fine across four
    columns and grotesque across two: the spare width is divided by
    `cols - 1`, so a row fitting two cards puts every spare pixel into the one
    gap between them.

    **It was overruled on 2026-08-24, with a screenshot** of a Home row
    holding two cards at opposite ends and a complaint about the spacing
    between the cards. Round 23 had recorded this as the decision and named
    the alternative: cap the gap, and let a partial card at the right edge be
    the honest "there is more, scroll me" hint. So a sliced card is now ALLOWED and an
    unbounded gap is not.
    """
    url, _ = app_url
    _width(browser, width)
    _go(browser, f"{url}/#/", "document.querySelector('.home-strip > *')")
    time.sleep(1.2)
    gaps = json.loads(browser.eval(r"""(() => {
      const out = [];
      document.querySelectorAll('.home-strip').forEach((s) => {
        const kids = [...s.children];
        if (kids.length < 2) return;
        const cs = getComputedStyle(s);
        const design = parseFloat(cs.getPropertyValue('--strip-gap')) || 14;
        const a = kids[0].getBoundingClientRect();
        const b = kids[1].getBoundingClientRect();
        out.push([s.className.replace('overflowing','').trim().slice(0, 24),
                  +(b.left - a.right).toFixed(1), design]);
      });
      return JSON.stringify(out); })()"""))
    _width(browser, 1400)
    assert gaps, "no shelf with two or more cards rendered"
    # twice the designed gap is the cap the fitter applies; allow a pixel of
    # rounding and a little headroom for a shelf whose design gap differs.
    holes = [(c, g, d) for c, g, d in gaps if g > max(2 * d, 30) + 2]
    assert not holes, (
        f"at {width}px these shelves have a hole between their cards instead "
        f"of a gap (name, measured, design): {holes}")


def test_the_wall_leaves_the_same_space_at_both_ends(browser, app_url):
    """Fixed tracks with the remainder dumped at one end left 37px on the left
    and 100px on the right. The slack goes into the gaps now — which keeps the
    cover size the user chose in S/M/L, and keeps the left edge on --page-pad where
    round 7 pinned it."""
    url, _ = app_url
    for width in (1400, 1100, 1680):
        _width(browser, width)
        _go(browser, f"{url}/#/library", "document.querySelector('.poster')")
        time.sleep(1.2)
        d = json.loads(browser.eval(r"""(() => {
          const g = document.querySelector('#grid');
          const cells = [...g.children].map((c) => c.getBoundingClientRect());
          const top = cells[0].top;
          const row = cells.filter((r) => Math.abs(r.top - top) < 2);
          const main = g.closest('main') || document.body;
          const mb = main.getBoundingClientRect();
          return JSON.stringify({
            left: +(row[0].left - mb.left).toFixed(1),
            right: +((mb.left + main.clientWidth)
                     - row[row.length - 1].right).toFixed(1),
            cols: row.length});})()"""))
        assert abs(d["left"] - d["right"]) <= 2, (
            f"at {width}px the wall leaves {d['left']}px on the left and "
            f"{d['right']}px on the right ({d['cols']} columns)")
    _width(browser, 1400)


def test_the_version_log_is_readable(browser, app_url):
    """"the Versioning Log ... is a bit not good seeable" (round 9).

    It was an 860x640 window inside a 1400x900 one, showing about one and a
    half bullets of a four-bullet release with 42 versions of history behind
    it, and the notes — the actual content — were painted in the DIMMEST text
    colour the app has. Two scrollbars in one dialog on top of that."""
    url, _ = app_url
    _width(browser, 1400, 900)
    _go(browser, f"{url}/#/", "document.querySelector('#version-pill')")
    browser.eval("document.querySelector('#version-pill').click()")
    time.sleep(1.0)
    d = json.loads(browser.eval(r"""(() => {
      const m = document.querySelector('.changelog-modal');
      const rail = document.querySelector('#cl-rail');
      const li = document.querySelector('#cl-notes li');
      const root = getComputedStyle(document.documentElement);
      const probe = document.createElement('span');
      probe.style.color = root.getPropertyValue('--text-dim');
      document.body.append(probe);
      const dim = getComputedStyle(probe).color; probe.remove();
      return JSON.stringify({
        w: Math.round(m.getBoundingClientRect().width),
        h: Math.round(m.getBoundingClientRect().height),
        font: parseFloat(getComputedStyle(li).fontSize),
        colour: getComputedStyle(li).color,
        dim,
        railBar: rail.offsetWidth - rail.clientWidth,
        // the first LETTER of the PAINTED text: a note may open with a
        // **bold** label, which textContent has already stripped (the raw
        // note's own first character is guarded in test_changelog.py)
        firstChar: (li.textContent.match(/\p{L}/u) || ['?'])[0],
      });})()"""))
    assert d["w"] >= 1000, f"the version log is only {d['w']}px wide"
    assert d["h"] >= 700, f"the version log is only {d['h']}px tall"
    assert d["font"] >= 15, f"the notes are set at {d['font']}px"
    assert d["colour"] != d["dim"], (
        "the release notes — the content of this window — are painted in the "
        "app's dimmest text colour")
    assert d["railBar"] <= 1, (
        f"the version rail shows a {d['railBar']}px scrollbar; that is a "
        f"second bar inside one dialog")
    assert d["firstChar"].isupper(), (
        f"a note starts with {d['firstChar']!r} — stripping the 'Changed:' "
        f"prefix leaves a sentence fragment, not a patch note")


def test_the_version_window_paints_its_intro_and_its_bold(browser, app_url):
    """r37, the announcement style: every version is a headline, ONE line
    saying what it brings, then the notes — and a button the user has to
    find is written **bold**.

    Both are easy to ship as data the window never shows: an `intro` key the
    renderer ignores, or `**Set as wallpaper**` painted with its asterisks.
    So this reads what is PAINTED — the intro's box, its computed style and
    its place under the headline; the bold's computed weight and the absence
    of a literal `**` — on the version that actually carries the markup."""
    url, _ = app_url
    _width(browser, 1400, 900)
    _go(browser, f"{url}/#/", "document.querySelector('#version-pill')")
    browser.eval("document.querySelector('#version-pill').click()")
    time.sleep(1.0)
    d = json.loads(browser.eval(r"""(async () => {
      const log = await (await fetch('/changelog.json')).json();
      const modal = document.getElementById('changelog-modal');
      const pane = document.getElementById('cl-notes');
      const intro = pane.querySelector('.cl-intro');
      const h3 = pane.querySelector('h3');
      const cs = intro && getComputedStyle(intro);
      const r = intro && intro.getBoundingClientRect();
      const p = pane.getBoundingClientRect();
      const out = {
        open: getComputedStyle(modal).display !== 'none',
        want: log[0].intro,
        text: intro ? intro.textContent : null,
        display: cs && cs.display, vis: cs && cs.visibility,
        opacity: cs && +cs.opacity, italic: cs && cs.fontStyle,
        h: r && Math.round(r.height),
        inside: !!r && r.top >= p.top && r.bottom <= p.bottom
                && r.left >= p.left && r.right <= p.right,
        under: !!r && r.top >= h3.getBoundingClientRect().bottom - 1,
      };
      // the newest version that writes a label in bold
      const i = log.findIndex((v) =>
        [v.title, v.intro, ...v.notes].some((s) => /\*\*.+?\*\*/.test(s || '')));
      out.boldVersion = i >= 0 ? log[i].version : null;
      if (i >= 0) {
        document.querySelectorAll('#cl-rail .cl-railbtn')[i].click();
        const b = pane.querySelector('b');
        out.boldWeight = b ? +getComputedStyle(b).fontWeight : null;
        out.boldText = b ? b.textContent : null;
        out.stars = pane.textContent.includes('**');
      }
      return JSON.stringify(out);})()""", await_promise=True))
    assert d["open"], "the version window never opened"
    assert d["text"] is not None, (
        "the newest version has an intro in changelog.json, but the window "
        "paints no intro under its headline")
    assert d["text"].strip() == d["want"].strip(), (
        f"the intro painted {d['text']!r}, not the changelog's {d['want']!r}")
    assert d["display"] != "none" and d["vis"] == "visible" and d["opacity"] > 0, (
        f"the intro is in the page but not painted: display {d['display']}, "
        f"visibility {d['vis']}, opacity {d['opacity']}")
    assert d["h"] and d["h"] > 0 and d["inside"], (
        f"the intro has no box inside the notes pane ({d['h']}px tall, "
        f"inside: {d['inside']})")
    assert d["under"], "the intro is not under the version's headline"
    assert d["italic"] == "italic", (
        f"the intro is set {d['italic']}, so it reads as one more note rather "
        f"than the update's one-line lede")
    assert d["boldVersion"], "no version in the changelog uses **bold**"
    assert d["boldWeight"] and d["boldWeight"] >= 600, (
        f"v{d['boldVersion']} writes a label in **bold**, but the window "
        f"paints it at weight {d['boldWeight']}")
    assert d["boldText"] and "*" not in d["boldText"], d["boldText"]
    assert not d["stars"], (
        f"v{d['boldVersion']} shows literal ** in the window instead of bold")


def test_the_backlog_stage_clips_its_drifting_art(browser, app_url):
    """The hero art animates to `scale(1.12)` forever. Unclipped it pushed 35px
    of horizontal overflow into `#view` — a scrollbar that breathed on a 30s
    loop, sat in four approval screenshots, and poisoned the wall's own layout
    maths (`tileSize` reads `wall.clientWidth`).

    This replaces the old `.bl-hero` scrim guard: that hero was a bordered card
    and the padding-box scrim rule was about artwork painting under its 1px border. The stage
    has no border now, so the rule cannot bite here — this is what does.

    Note WHICH element is asserted. The probe that missed this for a whole round
    read `document.documentElement.scrollWidth`; `#view` is the scroller."""
    url, _ = app_url
    _width(browser, 1680)
    _go(browser, f"{url}/#/backlog", "document.querySelector('.bl-art')")
    time.sleep(1.2)
    d = json.loads(browser.eval(r"""(() => {
      const v = document.getElementById('view');
      const art = document.querySelector('.bl-art');
      return JSON.stringify({
        overflow: Math.round(v.scrollWidth - v.clientWidth),
        stageOverflow: getComputedStyle(document.querySelector('.bl-stage')).overflow,
        artRight: Math.round(art.getBoundingClientRect().right),
        viewRight: Math.round(v.getBoundingClientRect().right)});})()"""))
    assert d["overflow"] <= 1, (
        f"#view scrolls {d['overflow']}px sideways — the drifting hero art is "
        f"not clipped (art ends at {d['artRight']}, the view at {d['viewRight']})")


def test_the_backlog_hero_survives_a_short_window(browser, app_url):
    """The hero's words were pinned with `bottom: 132px` inside a stage of a
    fixed `clamp(420px, 50vh, 600px)` — a bet that the hero's own content is
    always shorter than that. It lost on an ordinary 1280x900 window, where the
    game's name and the "TONIGHT" kicker sat 24px ABOVE the top of the view and
    were cut in half; at 820x720 it was 86px.

    Nothing about this is visible at 1920x1080, which is the size every
    approval screenshot was taken at. Measure the SHORT window, not the
    comfortable one.

    The fix is the shape of the rule, not a number: the stage has a min-height
    and lays its body out in flow, so a window too short for the hero makes the
    stage taller instead of eating the headline."""
    url, _ = app_url
    for w, h in ((1280, 900), (1000, 800), (820, 720)):
        _width(browser, w, h)
        _go(browser, f"{url}/#/backlog", "document.querySelector('.bl-kicker')")
        time.sleep(1.0)
        d = json.loads(browser.eval(r"""(() => {
          const v = document.getElementById('view');
          const box = (s) => { const e = document.querySelector(s);
            if (!e) return null; const r = e.getBoundingClientRect();
            return {top: Math.round(r.top), bottom: Math.round(r.bottom)}; };
          const st = document.querySelector('.bl-stage');
          return JSON.stringify({vTop: Math.round(v.getBoundingClientRect().top),
            kicker: box('.bl-kicker'), body: box('.bl-body'),
            acts: box('.bl-acts'), off: box('.bl-off'),
            stageBottom: Math.round(st.getBoundingClientRect().bottom),
            overflowX: Math.round(v.scrollWidth - v.clientWidth)});})()"""))
        assert d["kicker"]["top"] >= d["vTop"] - 1, (
            f"at {w}x{h} the hero's kicker starts {d['vTop'] - d['kicker']['top']}"
            f"px above the top of the page — the whole top of the hero is cut "
            f"off (body {d['body']})")
        assert d["body"]["top"] >= d["vTop"] - 1, (
            f"at {w}x{h} the hero's text overflows the top of the page "
            f"({d['body']})")
        # and it must not have solved that by pushing itself out sideways
        assert d["overflowX"] <= 1, (
            f"at {w}x{h} the page scrolls {d['overflowX']}px sideways")
        # the last line of the hero has to stay inside the artwork it sits on
        assert d["off"]["bottom"] <= d["stageBottom"] + 1, (
            f"at {w}x{h} the hero's last line ({d['off']}) hangs below the "
            f"artwork (ends {d['stageBottom']})")


def test_the_backlog_uses_the_window_it_is_given(browser, app_url):
    """It capped itself at 1200px. On a large screen that left well over 1000px
    of empty black to the right and squeezed the rows to 7 covers where 14 fit."""
    url, _ = app_url
    _width(browser, 1680)
    _go(browser, f"{url}/#/backlog", "document.querySelector('.backlog')")
    time.sleep(1.0)
    d = json.loads(browser.eval(r"""(() => {
      const bl = document.querySelector('.backlog');
      const main = bl.closest('main') || document.body;
      return JSON.stringify({
        content: Math.round(bl.getBoundingClientRect().width),
        window: Math.round(main.clientWidth),
        logo: Math.round(document.querySelector('.brand-mark')
          .getBoundingClientRect().width)});})()"""))
    _width(browser, 1400)
    unused = d["window"] - d["content"]
    assert unused <= 40, (
        f"the Backlog uses {d['content']}px of a {d['window']}px window, "
        f"leaving {unused}px unused")
    assert d["logo"] >= 34, (
        f"the orbit mark is {d['logo']}px — too small to read next to the "
        f"wordmark")


def test_the_pile_is_never_dimmed_and_every_cover_is_a_link(browser, app_url):
    """Two properties the Backlog redesign is FOR, and both were wrong once.

    The wall carried `filter: brightness(.42) saturate(.55)` on every tile so
    the hero could be the bright thing — which painted the whole collection mud
    on the page that exists to show it off. And the prototype's tiles were
    `<div>`s: zero focusable elements in the entire wall, which would have
    deleted the only route from the Backlog to a game page.

    (This replaces the ribbon's arithmetic guard. The ribbon — a headline over a
    legend summing to a different number — no longer exists; the fix for it
    shipped in v3.26.2 and the whole panel went with the redesign.)"""
    url, _ = app_url
    _width(browser, 1680)
    _go(browser, f"{url}/#/backlog", "document.querySelector('.bl-tile')")
    time.sleep(1.0)
    d = json.loads(browser.eval(r"""(() => {
      const tiles = [...document.querySelectorAll('.bl-tile')];
      const cs = getComputedStyle(tiles[0]);
      const img = tiles.map((t) => t.querySelector('img')).find(Boolean);
      // the seeded game with no artwork: it must be a drawn cover, not text
      const bare = tiles.find((t) => !t.querySelector('img'));
      let ph = null;
      if (bare) {
        const el = bare.querySelector('.cover-fallback');
        const t = bare.querySelector('.cf-title');
        const b = bare.getBoundingClientRect();
        ph = {wrapped: !!el,
              title: t ? getComputedStyle(t).color : null,
              deco: t ? getComputedStyle(t).textDecorationLine : null,
              size: t ? parseFloat(getComputedStyle(t).fontSize) : null,
              painted: el ? getComputedStyle(el).backgroundImage.slice(0, 9) : null,
              spill: Math.round(Math.max(0, ...[...bare.querySelectorAll('*')]
                .map((e) => e.getBoundingClientRect().bottom - b.bottom))),
              tileH: Math.round(b.height)};
      }
      return JSON.stringify({
        n: tiles.length,
        filter: cs.filter,
        opacity: cs.opacity,
        allLinks: tiles.every((t) => t.tagName === 'A' && t.getAttribute('href')),
        href: tiles[0].getAttribute('href'),
        labelled: tiles.every((t) => t.getAttribute('aria-label')),
        deco: cs.textDecorationLine,
        ph,
        thumbed: img ? img.getAttribute('src') : null});})()"""))
    assert d["n"] >= 3, f"only {d['n']} covers — the seed is too thin to judge"
    assert d["filter"] in ("none", ""), (
        f"the covers are painted through `filter: {d['filter']}` — the library "
        f"is dimmed on the page whose job is showing it off")
    assert float(d["opacity"]) >= 0.99, f"the covers sit at opacity {d['opacity']}"
    assert d["allLinks"], "a cover is not a link — no route from here to a game"
    assert d["href"].startswith("#/game/"), f"cover links to {d['href']!r}"
    assert d["labelled"], "the covers carry no accessible name"
    assert d["thumbed"] and "/media/thumb/" in d["thumbed"], (
        f"covers are loaded full-size ({d['thumbed']}) — hundreds of them at "
        f"~596 KB is well over 100 MB to paint thumbnails")
    # A tile is an <a>, so anything the placeholder leaves unstyled comes out
    # periwinkle and underlined. It did: `coverFallbackHTML` returns the inner
    # spans only, and without the wrapper element NO `.cover-fallback` rule
    # matches — three games in a real library rendered as raw link text.
    assert d["deco"] == "none", (
        f"the tile is underlined ({d['deco']}) — the link default is leaking "
        f"into the artwork")
    ph = d["ph"]
    assert ph and ph["wrapped"], (
        "the game with no artwork has no `.cover-fallback` element — its title "
        "is being dropped into the tile as bare text")
    assert ph["painted"] == "linear-gr", (
        f"the drawn cover has no gradient ({ph['painted']}) — it is a hole in "
        f"the wall, not a cover")
    assert ph["deco"] == "none", f"the drawn cover's title is underlined"
    assert ph["title"] not in (None, "rgb(158, 158, 255)"), (
        f"the drawn cover's title is the link colour ({ph['title']})")
    assert ph["spill"] <= 1, (
        f"the drawn cover's text runs {ph['spill']}px past the bottom of a "
        f"{ph['tileH']}px tile — it is sized for a full cover, not a wall tile")


def test_the_backlog_wall_reserves_the_lift_its_tiles_take(browser, app_url):
    """Round 16's rule on the newest wall: a card that rises must have somewhere
    to rise INTO.

    Nothing clips here — the sticky filter block paints at z-index 5 over tiles
    at 3, and its `::before` is an opaque floor, so a tile that rises into it is
    covered rather than sliced. Measured before the reserve (2026-08-16, at
    1920/1280/1366 alike): the featured `.lit` tile sat **4px** under the floor
    at rest with its accent ring cut off, and hovering a top-row cover buried
    **9.1px** of it behind a hard horizontal line — the lift read as a crop, and
    the hover halo stopped dead instead of fading.

    The text guard (test_card_hover_clearance.py) checks the declaration; only a
    painted one can see the geometry, which is what was actually wrong."""
    url, _ = app_url
    for width in (1920, 1366):
        _width(browser, width)
        _go(browser, f"{url}/#/backlog", "document.querySelector('.bl-tile')")
        time.sleep(1.2)
        rest = json.loads(browser.eval(r"""JSON.stringify((() => {
          const bar = document.querySelector('.bl-sticky');
          const bot = bar.getBoundingClientRect().bottom;
          const first = [...document.querySelectorAll('.bl-tile')].slice(0, 24);
          // the topmost PAINTED edge in the top row, `.lit`'s standing lift and all
          const top = Math.min(...first.map((t) => t.getBoundingClientRect().top));
          return {gap: Math.round((top - bot) * 10) / 10,
                  barZ: getComputedStyle(bar).zIndex,
                  tileZ: getComputedStyle(first[0]).zIndex};
        })())"""))
        assert rest["gap"] >= 0, (
            f"at {width}px the top row is already {-rest['gap']}px under the "
            f"sticky floor at REST — the featured tile's ring is cut before "
            f"anything is even hovered: {rest}")

        _force_hover(browser, ".bl-tile", 3)
        hov = json.loads(browser.eval(r"""JSON.stringify((() => {
          const t = document.querySelectorAll('.bl-tile')[3];
          const r = t.getBoundingClientRect();
          const bot = document.querySelector('.bl-sticky').getBoundingClientRect().bottom;
          return {hidden: Math.round(Math.max(0, bot - r.top) * 10) / 10,
                  transform: getComputedStyle(t).transform};
        })())"""))
        assert hov["hidden"] == 0, (
            f"at {width}px a hovered top-row cover puts {hov['hidden']}px of "
            f"itself behind the opaque filter bar ({hov['transform']}) — the "
            f"wall is not reserving the lift its own tiles take")


def test_a_short_shelf_fits_the_cards_it_has(browser, app_url):
    """"Quick wins · under ~6h showed 5 cards in a 13-wide row" — five covers
    stranded beside 1200px of nothing, because rule 7 only ever asked how many
    cards FIT, never how many there were.

    The second half is what that fix uncovers: the triage row is positioned
    `top: 165px`, a number measured off a 225px portrait cover. Stretch the
    cover to 435px to fill a short shelf and the buttons float at 38% of the
    artwork instead of sitting near its bottom edge. It lives only in the hover
    frame, so no resting screenshot can show it."""
    url, _ = app_url
    _width(browser, 1680)
    _go(browser, f"{url}/#/", "document.querySelector('.home-strip')")
    time.sleep(0.8)
    d = json.loads(browser.eval(r"""(async () => {
      const { attachStripNav } = await import('/js/strip-nav.js');
      const card = () => `
        <div class="mini-poster"><img src="/media/covers/1.jpg" alt=""></div>`;
      const build = (n) => {
        const sec = document.createElement('section');
        sec.className = 'home-sec probe';
        sec.innerHTML = `<div class="strip-wrap"><div class="home-strip">${
          card().repeat(n)}</div></div>`;
        document.querySelector('#view').append(sec);
        const row = sec.querySelector('.home-strip');
        attachStripNav(row, { fitShort: true });
        return row;
      };
      // 1 and 2 are the cases the 2x CAP exists for — 5 and 6 barely reach it,
      // which is why a suite that only built those never tested the cap at all.
      const rows = {};
      for (const n of [1, 2, 3, 5, 6, 40]) rows[n] = build(n);
      await new Promise((r) => setTimeout(r, 700));
      const box = (e) => { const b = e.getBoundingClientRect();
        return {l: b.left, r: b.right, t: b.top, b: b.bottom, w: b.width, h: b.height}; };
      const measure = (row) => {
        const cards = [...row.children];
        const last = box(cards[cards.length - 1]);
        return {n: cards.length, card: box(cards[0]).w, used: last.r - box(cards[0]).l,
                h: box(cards[0]).h, avail: row.clientWidth};
      };
      const out = {};
      for (const n of Object.keys(rows)) out[n] = measure(rows[n]);
      return JSON.stringify(out);
    })()""", await_promise=True))
    browser.eval("document.querySelectorAll('.home-sec.probe')"
                 ".forEach((e) => e.remove())")

    CAP = 140 * 2 + 1          # natural card width, doubled — strip-nav.js:83
    for key, m in d.items():
        assert m["card"] <= CAP, (
            f"a {m['n']}-card shelf blew its covers up to {m['card']:.0f}px — a "
            f"leftover card became a billboard. The 2x cap is what stops one "
            f"co-op game filling the window; it had no test that could fail "
            f"until this one built 1 and 2 cards.")
        assert m["h"] <= 210 * 2 + 1, (
            f"a {m['n']}-card shelf grew its covers to {m['h']:.0f}px tall — "
            f"the height rides the width and must be capped with it")
    # the row still FILLS itself wherever the cap allows it to
    for key in ("3", "5", "6"):
        m = d[key]
        if m["n"] * CAP >= m["avail"] * 0.75:
            assert m["used"] >= m["avail"] * 0.75, (
                f"{m['n']} cards use {m['used']:.0f}px of a {m['avail']:.0f}px "
                f"shelf — that is the 13-wide row with a hole in it")
    assert d["40"]["card"] <= CAP, "a full shelf must not have moved"



def test_couch_rows_fade_at_their_ends(browser, app_url):
    """A 10-foot row guillotined its cards at the viewport edge — a raw clip,
    no fade, no chevron. Desktop shelves have faded since round 7; the couch
    rows never got it, and they scroll in from the left too (the focused card
    is centred), so both ends need it."""
    url, _ = app_url
    _width(browser, 1600)
    _go(browser, f"{url}/#/fullscreen", "document.querySelector('.fs-row')")
    time.sleep(1.8)
    res = json.loads(browser.eval(r"""(() => {
      const rows = [...document.querySelectorAll('.fs-row')].slice(0, 3);
      return JSON.stringify(rows.map((r) => {
        const rb = r.getBoundingClientRect();
        const partial = [...r.children].filter((k) => {
          const b = k.getBoundingClientRect();
          return b.left < rb.right && b.right > rb.right + 1;
        }).length;
        return {mask: getComputedStyle(r).webkitMaskImage.slice(0, 16),
                scrolls: r.scrollWidth > r.clientWidth + 2, partial};
      }));})()"""))
    _width(browser, 1400)
    assert res, "couch built no rows"
    for r in res:
        if not r["scrolls"]:
            continue
        assert r["mask"].startswith("linear-gradient"), (
            "a couch row that scrolls has no edge fade, so it cuts its cards "
            "off square at the screen edge")


def test_a_not_installed_cover_comes_back_to_colour_on_hover(browser, app_url):
    """The decision (r9l-greyed): keep the grey so the wall still tells you what you
    own, but give the artwork back the moment you point at one. Plus r9l-hours:
    the "~Nh" chip is hover-only AND parked in the hover lane, so it fades in
    instead of jumping upward to clear the Play button."""
    url, _ = app_url
    _go(browser, f"{url}/#/library", "document.querySelector('.poster')")
    browser.eval("document.documentElement.dataset.theme='oled'")
    idx = browser.eval("""(() => {
      const all = [...document.querySelectorAll('.poster')];
      const m = all.filter((p) => p.classList.contains('missing'));
      if (!m.length) return -1;
      m[0].scrollIntoView({block: 'center'});
      return all.indexOf(m[0]);})()""")
    # NOT a skip (round 10): `_seed` installs every other one of its 40 owned
    # games, so a missing `.poster.missing` means the wall didn't render, not
    # that the fixture is thin. A skip here would hide exactly the break this
    # guard exists to catch.
    assert idx >= 0, (
        "no .poster.missing on the wall — the seed installs every other game, "
        "so either the library failed to render or the seed changed")
    time.sleep(0.7)
    read = ("""(() => {const p = document.querySelectorAll('.poster')[%d];
      const a = p.querySelector('.poster-art');
      const c = p.querySelector('.hltb-chip');
      return JSON.stringify({filter: getComputedStyle(a).filter,
        chip: c ? getComputedStyle(c).opacity : null,
        bottom: c ? getComputedStyle(c).bottom : null});})()""" % idx)
    rest = json.loads(browser.eval(read))
    nid = _force_hover(browser, ".poster", idx)
    time.sleep(0.5)
    hover = json.loads(browser.eval(read))
    browser.ws.call("CSS.forcePseudoState",
                    {"nodeId": nid, "forcedPseudoClasses": []})
    assert "grayscale" in rest["filter"], (
        f"a not-installed cover should rest greyed, got {rest['filter']!r}")
    assert hover["filter"] == "none", (
        f"hovering must give the artwork back, got {hover['filter']!r}")
    if rest["chip"] is not None:
        assert float(rest["chip"]) == 0, "the hours chip should be hover-only"
        assert float(hover["chip"]) > 0.5, "the hours chip never appears"
        assert rest["bottom"] == hover["bottom"], (
            f"the hours chip jumps on hover ({rest['bottom']} -> "
            f"{hover['bottom']}) — park it where hover puts it")


def test_the_install_button_is_not_a_field_of_purple_dots(browser, app_url):
    """Every not-installed cover carried the same big accent-purple circle, so
    a wall of them read as purple dots rather than artwork (the report: "40+
    repeated purple dots"). Glass at rest, accent on hover."""
    url, _ = app_url
    _go(browser, f"{url}/#/library", "document.querySelector('.poster')")
    time.sleep(1.0)
    res = json.loads(browser.eval(r"""(() => {
      const b = document.querySelector('.poster-install');
      if (!b) return JSON.stringify(null);
      const root = getComputedStyle(document.documentElement);
      const probe = document.createElement('span');
      probe.style.background = root.getPropertyValue('--accent');
      document.body.append(probe);
      const accent = getComputedStyle(probe).backgroundColor; probe.remove();
      return JSON.stringify({bg: getComputedStyle(b).backgroundColor, accent});
    })()"""))
    # NOT a skip — see the sibling guard above. `_seed` guarantees 20
    # not-installed games, so no `.poster-install` means the wall is broken.
    assert res is not None, (
        "no .poster-install on the wall — the seed leaves 20 of its 40 games "
        "not installed, so the library failed to render")
    assert res["bg"] != res["accent"], (
        "the install button on every cover is still painted the accent colour")


def test_the_toolbar_uses_orbits_tooltip_not_the_windows_one(browser, app_url):
    """`title="…"` is the WINDOWS tooltip: about a second before it shows, gone
    after five, and skipped entirely if the pointer moved quickly. That is what
    "hovering takes too long and unreliable" was, and the same attribute on the
    now-playing dock is what "the pop-up on hover looks bad and janky" was —
    two reports, one cause. orbit has had its own tooltip all along."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#topbar')")
    time.sleep(1.0)
    res = json.loads(browser.eval(r"""(() => {
      const bar = document.querySelector('#topbar');
      const native = [...bar.querySelectorAll('[title]')]
        .filter((e) => (e.getAttribute('title') || '').trim());
      return JSON.stringify({
        native: native.map((e) => e.tagName + ':' + e.getAttribute('title')),
        tips: bar.querySelectorAll('[data-tip]').length});})()"""))
    assert res["native"] == [], (
        f"the toolbar still asks Windows to draw its tooltips: {res['native']}")
    assert res["tips"] >= 5, (
        f"only {res['tips']} toolbar controls carry orbit's own tooltip")

    # it must actually appear, and stay inside the window at the right edge
    n = browser.eval("document.querySelectorAll('#topbar .icon-btn').length")
    nid = _force_hover(browser, "#topbar .icon-btn", n - 1)
    time.sleep(0.8)
    tip = json.loads(browser.eval("""(() => {
      const e = document.querySelectorAll('#topbar .icon-btn')[%d];
      const cs = getComputedStyle(e, '::after');
      const r = e.getBoundingClientRect();
      return JSON.stringify({opacity: +cs.opacity,
        width: parseFloat(cs.width), right: r.right, vw: innerWidth});})()"""
      % (n - 1)))
    browser.ws.call("CSS.forcePseudoState",
                    {"nodeId": nid, "forcedPseudoClasses": []})
    assert tip["opacity"] > 0.9, "the tooltip never appears on hover"
    assert tip["right"] <= tip["vw"], "the last control is off-screen"


def test_the_library_toolbar_is_grouped_and_labelled(browser, app_url):
    """It was ELEVEN controls, each an identical unlabelled 40px square, over
    two rows of chrome before a single game — and "Scan launchers", which is
    housekeeping, was a full accent-purple primary, the loudest thing on a
    screen about games.

    Nothing may be removed by the regrouping: grid/list, cover size and titles
    moved into View, and Select multiple / Surprise me / Scan launchers into
    the overflow. This checks they are all still reachable, that the search
    field keeps a real width (a flex child with no floor collapses to a
    circle), and that the bar itself got shorter."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#topbar')")
    time.sleep(1.0)
    d = json.loads(browser.eval(r"""(() => {
      const bar = document.querySelector('#topbar');
      const has = (s) => !!document.querySelector(s);
      return JSON.stringify({
        height: Math.round(bar.getBoundingClientRect().height),
        searchW: Math.round(
          document.querySelector('#search').getBoundingClientRect().width),
        squares: [...bar.querySelectorAll(':scope > .icon-btn')].length,
        missing: [['#filter-btn'], ['#view-btn'], ['#whattoplay'], ['#more-btn'],
                  ['#view-grid'], ['#view-list'], ['#titles-toggle'],
                  ['#select-toggle'], ['#surprise'], ['#scan']]
          .filter(([s]) => !has(s)).map(([s]) => s),
        sizes: document.querySelectorAll('.size-btn').length,
        tabs: document.querySelectorAll('#sections button').length,
      });})()"""))
    assert d["missing"] == [], (
        f"the regrouped toolbar lost these controls: {d['missing']}")
    assert d["sizes"] == 3 and d["tabs"] == 3, d
    assert d["searchW"] >= 180, (
        f"the search field is {d['searchW']}px wide — a flex child with no "
        f"min-width collapses once the row gets busy")
    assert d["height"] <= 140, (
        f"the toolbar is {d['height']}px tall; it was ~165 with two rows of "
        f"unlabelled squares")
    assert d["squares"] <= 2, (
        f"{d['squares']} bare icon squares left directly in the bar — the "
        f"point of the regroup was to stop it being a row of identical boxes")


def test_the_view_popover_holds_the_display_controls(browser, app_url):
    """grid/list, S/M/L and titles are one question, so they live in one
    popover. It must open, and a click inside must not close it — you change
    the size, then the titles, then leave."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#view-btn')")
    time.sleep(0.8)
    assert browser.eval("document.querySelector('#view-pop').hidden"), (
        "the View popover starts open")
    browser.eval("document.querySelector('#view-btn').click()")
    time.sleep(0.4)
    assert not browser.eval("document.querySelector('#view-pop').hidden"), (
        "the View popover did not open")
    browser.eval("document.querySelector('#view-pop').click()")
    time.sleep(0.3)
    assert not browser.eval("document.querySelector('#view-pop').hidden"), (
        "clicking inside the popover closed it")
    browser.eval("document.body.click()")
    time.sleep(0.3)
    assert browser.eval("document.querySelector('#view-pop').hidden"), (
        "clicking outside did not close the popover")


def test_every_filter_option_says_how_many_games_it_has(browser, app_url):
    """Round 9 (F113). The panel used to be bare tick boxes: you picked
    something, the wall got shorter, and nothing told you what you were about
    to get. Every option now carries its count.

    The count that matters is the one measured against the OTHER facets but
    never against its own — tick Installed and the Source counts must follow
    it, while the Installed options keep describing the whole scope, because
    ticking a second option inside one facet ADDS to the wall."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#filter-btn')")
    browser.eval("document.querySelector('#filter-btn').click()")
    time.sleep(0.5)
    read = ("JSON.stringify([...document.querySelectorAll("
            "'#filter-panel .filt-opt')].map((o) => ["
            "o.querySelector('.filt-name').textContent.trim(),"
            "o.querySelector('.filt-cnt') && o.querySelector('.filt-cnt')"
            ".textContent.trim()]))")
    opts = dict(json.loads(browser.eval(read)))
    assert all(v is not None and v.isdigit() for v in opts.values()), (
        f"an option shipped without a count: {opts}")
    # the seed: 40 owned Steam games, every other one installed
    assert opts["Steam"] == "40", opts
    assert opts["Installed"] == "20", opts
    assert opts["Not installed"] == "20", opts

    browser.eval("document.querySelector("
                 "'#filter-panel input[name=installed][value=yes]').click()")
    time.sleep(0.5)
    after = dict(json.loads(browser.eval(read)))
    assert after["Steam"] == "20", (
        f"Source must count against the Installed facet, got {after['Steam']}")
    assert after["Not installed"] == "20", (
        "the Installed facet counted against ITSELF — that is the bug that "
        f"collapses a panel to zeroes, got {after['Not installed']}")
    browser.eval("document.querySelector("
                 "'#filter-panel input[name=installed][value=any]').click()")
    time.sleep(0.3)


def test_the_filter_panel_can_search_its_own_options(browser, app_url):
    """A real library can hold well over a dozen collections and dozens of
    tags; scrolling a panel to find one is the reason filtering 'isnt very good
    designed'. The box narrows the options live, and it must not take the caret
    with it — so this types, then types again, and checks the second keystroke
    still landed."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#filter-btn')")
    browser.eval("document.querySelector('#filter-btn').click()")
    time.sleep(0.5)
    shown = ("[...document.querySelectorAll('#filter-panel .filt-opt')]"
             ".filter((o) => o.offsetParent !== null)")
    before = browser.eval(f"{shown}.length")
    assert before > 6, f"the panel only offered {before} options"
    type_js = ("(() => { const b = document.querySelector('#filt-search');"
               "b.focus(); b.value = 'not inst';"
               "b.dispatchEvent(new Event('input', {bubbles: true}));"
               "return document.activeElement.id; })()")
    assert browser.eval(type_js) == "filt-search", "the box lost focus as you typed"
    time.sleep(0.3)
    left = json.loads(browser.eval(
        f"JSON.stringify({shown}.map((o) => o.querySelector('.filt-name')"
        ".textContent.trim()))"))
    assert left == ["Not installed"], f"searching left {left}"
    assert browser.eval("document.querySelector('#filter-panel .filt-none').hidden"), (
        "'Nothing matches that' showed while an option was still on screen")
    # and an empty group must not leave its heading behind
    heads = browser.eval("[...document.querySelectorAll('#filter-panel "
                         ".filt-group')].filter((g) => g.offsetParent !== null).length")
    assert heads == 1, f"{heads} group headings survived a one-option search"
    browser.eval("(() => { const b = document.querySelector('#filt-search');"
                 "b.value = ''; b.dispatchEvent(new Event('input', "
                 "{bubbles: true})); })()")
    time.sleep(0.3)
    assert browser.eval(f"{shown}.length") == before, "clearing the box lost options"


def test_the_filter_pill_says_how_many_filters_are_on(browser, app_url):
    """The badge on the Filter pill was drawn in round 9's toolbar and never
    wired — it sat hidden at 0 whatever you picked. Without it the only sign
    the wall is filtered is the wall being short, which is exactly the
    complaint."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#filter-btn')")
    time.sleep(0.5)
    assert browser.eval("document.querySelector('#filter-count').hidden"), (
        "the badge shows with nothing filtered")
    browser.eval("document.querySelector('#filter-btn').click()")
    time.sleep(0.4)
    browser.eval("document.querySelector("
                 "'#filter-panel input[name=installed][value=yes]').click()")
    time.sleep(0.5)
    state = json.loads(browser.eval(
        "JSON.stringify({n: document.querySelector('#filter-count').textContent,"
        " hidden: document.querySelector('#filter-count').hidden,"
        " lit: document.querySelector('#filter-btn').classList.contains('on'),"
        " painted: getComputedStyle(document.querySelector('#filter-count'))"
        ".display})"))
    # `painted` is the rule from round 9: an element whose CSS sets a
    # display value is NOT hidden by the attribute alone, so read the
    # computed value, never `el.hidden`. (Blockified here — it is a flex item.)
    assert state["n"] == "1" and state["hidden"] is False and state["lit"], state
    assert state["painted"] != "none", f"the badge is hidden by CSS: {state}"
    # the chip above the wall is the other half of the answer
    chips = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#filter-bar "
        ".filter-chip')].map((c) => c.textContent.trim()))"))
    assert any("Installed" in c for c in chips), chips
    browser.eval("document.querySelector("
                 "'#filter-panel input[name=installed][value=any]').click()")
    time.sleep(0.3)


def test_the_filter_chips_are_painted_over_the_all_page_banner(browser, app_url):
    """The All page's banner (`.lib-hero`: absolute, z-index 0, 208px, washed
    to solid --bg at its foot) covers the strip where the filter bar sits. The
    bar was static, so the banner painted OVER it: with a filter on, the chip,
    "Showing 7 of 54" and "Clear all" were invisible and only each chip's ×
    (positioned by [data-tip]) showed through — a lone × over the wall, found
    recording the README clips (r33). The test above reads `textContent` and
    passed the whole time; this one compares the PIXELS of the chip's label
    with the label and without it."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#filter-btn')")
    time.sleep(0.5)
    browser.eval("document.querySelector('#filter-btn').click()")
    time.sleep(0.4)
    browser.eval("document.querySelector("
                 "'#filter-panel input[name=installed][value=yes]').click()")
    time.sleep(0.5)
    browser.eval("document.querySelector('#filter-btn').click()")   # panel shut
    time.sleep(0.3)
    # the banner shows whenever the last-played game has art; the seed's may
    # not resolve, so hand it a picture and show it (the stacking is the point)
    browser.eval(
        "(() => { document.getElementById('lib-hero-art').src = 'data:image/svg+xml,"
        "%3Csvg xmlns=%22http://www.w3.org/2000/svg%22 width=%2210%22 height=%2210%22%3E"
        "%3Crect width=%2210%22 height=%2210%22 fill=%22%23c04080%22/%3E%3C/svg%3E';"
        " document.getElementById('lib-hero').hidden = false; })()")
    time.sleep(0.4)
    try:
        geo = json.loads(browser.eval(
            "JSON.stringify((() => { const c = document.querySelector("
            "'#filter-bar .filter-chip'), x = c.querySelector('.chip-x'),"
            " h = document.getElementById('lib-hero'); const r = c.getBoundingClientRect();"
            " return {x: r.x, y: r.y, w: x.getBoundingClientRect().x - r.x - 2, h: r.height,"
            " banner: getComputedStyle(h).display,"
            " foot: h.getBoundingClientRect().bottom}; })())"))
        assert geo["banner"] != "none" and geo["foot"] > geo["y"] + geo["h"], (
            f"the probe did not reproduce the banner over the chips: {geo}")
        box = (geo["x"], geo["y"], geo["w"], geo["h"])
        shown = _shot(browser, box)
        _override(browser, "#filter-bar .filter-chip { color: transparent !important;"
                           " background: none !important; box-shadow: none !important }")
        gone = _shot(browser, box)
        assert ImageChops.difference(shown, gone).getbbox(), (
            "the filter chip's label paints nothing — the All page banner is "
            "drawn over the filter bar")
    finally:
        _override(browser, "")
        browser.eval("document.querySelector('#filter-btn').click()")
        time.sleep(0.3)
        browser.eval("document.querySelector("
                     "'#filter-panel input[name=installed][value=any]').click()")
        time.sleep(0.3)
        browser.eval("document.querySelector('#filter-btn').click()")


def test_a_tick_box_is_not_a_white_windows_square(browser, app_url):
    """Nothing in the app ever declared a `color-scheme`, so Windows painted
    every native control in LIGHT mode: on the black filter panel that is 33
    white squares down one column, brighter than any artwork on the page.

    Round 7 set `accent-color` on every tick box, which only ever fixed the
    CHECKED state — the unchecked box stayed white, which is why this survived
    two audits. Measured in pixels, because computed style says nothing about
    what the platform actually paints."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#filter-btn')")
    browser.eval("document.querySelector('#filter-btn').click()")
    time.sleep(0.5)
    box = _rect(browser, "#filter-panel .filt-opt input")
    assert box and box["w"] >= 8, f"no tick box to measure: {box}"
    def _lum(im):
        px, (w, h) = im.convert("L").load(), im.size
        return [px[x, y] for y in range(h) for x in range(w)]

    vals = _lum(_shot(browser, (box["x"], box["y"], box["w"], box["h"]), scale=4))
    mean = sum(vals) / len(vals)
    brightest = max(vals)
    ppx = _lum(_shot(browser, (box["x"] - 40, box["y"], 20, box["h"]), scale=4))
    panel_mean = sum(ppx) / len(ppx)
    # It must read as part of the panel, not as a hole punched in it. A white
    # Windows box measures ~250; the panel behind it is ~25.
    assert mean < 90, (
        f"the tick box paints at {mean:.0f}/255 on a panel of "
        f"{panel_mean:.0f}/255 — that is a light-mode Windows control")
    assert brightest < 200, f"a {brightest}/255 pixel in an unchecked tick box"


def _open_pick(browser, url):
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#whattoplay')")
    browser.eval("document.querySelector('#whattoplay').click()")
    time.sleep(1.0)


def test_the_pick_panel_shows_one_game_in_its_own_artwork(browser, app_url):
    """r9d-pick, approved: "it picks one game and shows it big, in its own
    artwork, says why it chose that one, and gives you three ways out".

    A list was the wrong shape for a panel whose job is to save you a
    decision. The three ways out have to be on ONE row — at the app's stock
    button sizes they wrapped, and a wrapped action row reads as two
    afterthoughts under the real button."""
    url, _ = app_url
    _open_pick(browser, url)
    shape = json.loads(browser.eval(
        "JSON.stringify((() => { const h = document.querySelector('.wtp-hero');"
        " if (!h) return {none: true};"
        " const art = h.querySelector('.wtp-hero-art');"
        " const cta = h.querySelector('.wtp-cta');"
        " const rows = new Set([...cta.children].map((b) =>"
        "   Math.round(b.getBoundingClientRect().top)));"
        " const body = h.querySelector('.wtp-hero-body').getBoundingClientRect();"
        " const cov = h.querySelector('.wtp-hero-cover');"
        " return {art: art ? getComputedStyle(art).backgroundImage.slice(0, 60) : null,"
        "  labels: [...cta.children].map((b) => b.textContent.trim()),"
        "  rows: rows.size,"
        "  ctaBottomGap: Math.round(h.getBoundingClientRect().bottom -"
        "    cta.getBoundingClientRect().bottom),"
        "  coverGap: cov ? Math.round(cov.getBoundingClientRect().left - body.right)"
        "    : null,"
        "  why: !!h.querySelector('.wtp-why').textContent.trim(),"
        "  eyebrow: !!h.querySelector('.wtp-eyebrow').textContent.trim()}; })())"))
    assert not shape.get("none"), "the pick panel did not render a hero card"
    assert shape["labels"] == ["Play", "Show me another", "Not tonight"], shape
    assert shape["rows"] == 1, f"the action row wrapped onto {shape['rows']} lines"
    assert shape["ctaBottomGap"] > 0, "the buttons hang out of the card"
    assert shape["coverGap"] is None or shape["coverGap"] > 0, (
        f"the words run under the cover ({shape['coverGap']}px)")
    assert shape["why"] and shape["eyebrow"], f"no reason shown: {shape}"
    assert shape["art"] and shape["art"] != "none", (
        f"the card is not showing the game's artwork: {shape['art']}")


def test_not_tonight_stops_offering_that_game(browser, app_url):
    """"Not tonight" has to mean it. Turning a game down and getting it back
    on the next open would be worse than not having the button — so this
    closes the panel and reopens it, which is the case a same-render check
    would miss."""
    url, _ = app_url
    browser.eval("localStorage.removeItem('wtp.notTonight')")
    _open_pick(browser, url)
    first = browser.eval("document.querySelector('.wtp-hero-body h3').textContent")
    browser.eval("document.querySelector('#wtp-skip').click()")
    time.sleep(0.6)
    second = browser.eval("document.querySelector('.wtp-hero-body h3').textContent")
    assert second != first, f"'Not tonight' left {first!r} on screen"
    stored = browser.eval("localStorage.getItem('wtp.notTonight')")
    assert stored and stored != "{}", f"nothing was remembered: {stored}"
    browser.eval("document.querySelector('.wtp-close').click()")
    time.sleep(0.3)
    browser.eval("document.querySelector('#whattoplay').click()")
    time.sleep(1.0)
    again = browser.eval("document.querySelector('.wtp-hero-body h3').textContent")
    assert again != first, f"{first!r} came back on the next open"
    browser.eval("localStorage.removeItem('wtp.notTonight')")


def test_a_badge_with_a_tooltip_stays_on_its_card(browser, app_url):
    """`[data-tip] { position: relative }` and `.ctrl-badge { position:
    absolute }` have the SAME specificity, and the tooltip rule is 1500 lines
    further down — so it won. v3.14.1 converted those badges from `title=` to
    `data-tip` and dropped the store badge and the controller badge out of
    every cover in the app: 28px and 37px BELOW the card, jammed left.

    Nothing caught it because both tests and greps look at the rule you wrote,
    not at the one that wins. This measures where the badge actually IS."""
    url, _ = app_url
    _width(browser, 1400)
    _go(browser, f"{url}/#/library", "document.querySelector('#grid .poster')")
    time.sleep(0.8)
    got = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#grid .poster')]"
        ".slice(0, 3).map((c) => {"
        " const cr = c.getBoundingClientRect(); const out = {};"
        " for (const sel of ['.src-badge', '.ctrl-badge']) {"
        "   const el = c.querySelector(sel); if (!el) continue;"
        "   const br = el.getBoundingClientRect();"
        "   out[sel] = {pos: getComputedStyle(el).position,"
        "     below: Math.round(br.bottom - cr.bottom),"
        "     right: Math.round(br.right - cr.right),"
        "     tip: el.hasAttribute('data-tip')}; }"
        " return out; }))"))
    assert got, "no posters to measure"
    for card in got:
        for sel, m in card.items():
            assert m["pos"] == "absolute", (
                f"{sel} computes {m['pos']} — a later `[data-tip]` rule beat "
                f"its own `position: absolute`")
            assert m["below"] <= 1, f"{sel} hangs {m['below']}px below its card"
            assert m["right"] <= 1, f"{sel} hangs {m['right']}px past its card"


def test_a_couch_card_title_is_not_covered_by_its_badge(browser, app_url):
    """A couch title was reported "hard-clipped mid-word" — "Starfall Legion:
    Iron Vangu", no ellipsis. It was read twice as a text-overflow bug
    and twice "not reproduced", because the caption DOES ellipsis correctly:
    the ellipsis was underneath the controller badge, which sits bottom-right
    on the same card and had no room reserved for it.

    So this measures the two elements against each other, not the caption's
    CSS. Ten feet from a TV, a title running into a badge is the whole
    complaint."""
    url, _ = app_url
    _width(browser, 1920, 1080)
    _go(browser, f"{url}/#/fullscreen", "document.querySelector('.fs-card')")
    time.sleep(1.5)
    browser.eval("document.querySelector('.fs-card').classList.add('focus')")
    time.sleep(0.4)
    got = json.loads(browser.eval(
        "JSON.stringify((() => {"
        " const card = document.querySelector('.fs-card.focus');"
        " const cap = card.querySelector('.fs-card-cap, .fs-wide-cap');"
        " const badge = card.querySelector('.ctrl-badge, .fs-kbd-core');"
        " if (!cap || !badge) return {missing: !cap ? 'caption' : 'badge'};"
        " const span = cap.querySelector('span') || cap;"
        " const sr = span.getBoundingClientRect(), br = badge.getBoundingClientRect();"
        " const cr = card.getBoundingClientRect();"
        " return {overlap: Math.round(sr.right - br.left),"
        "  ellipsis: getComputedStyle(span).textOverflow,"
        "  badgeInsideCard: Math.round(cr.bottom - br.bottom),"
        "  capInsideCard: Math.round(cr.right - sr.right)}; })())"))
    assert "missing" not in got, got
    assert got["overlap"] <= 0, (
        f"the title runs {got['overlap']}px under the controller badge — its "
        "ellipsis is hidden, so the name reads as cut mid-word")
    assert got["ellipsis"] == "ellipsis", got
    assert got["badgeInsideCard"] >= 0, (
        f"the badge hangs {-got['badgeInsideCard']}px below the card")


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 800), (1280, 720)])
def test_the_year_grid_is_pixel_squares_inside_its_own_slide(browser, app_url,
                                                             size):
    """The Stats deck's year chapter is 371 day squares — i.e. a GRID, the one
    shape WebView2 is known to mispaint (a track that
    sizes itself is mispainted by WebView2, and a 53-column one that sized
    itself would also walk straight off the side of the slide).

    So this asserts the two halves a screenshot cannot: every square resolves
    to a real pixel size at every window, and the panel stays inside the
    chapter's box — at three window HEIGHTS as well as widths, because a deck
    slide is a fixed 100vh and its content overflows UPWARD when the window is
    short (the Backlog hero shipped cut in half exactly that way).
    """
    url, _ = app_url
    w, h = size
    _width(browser, w, h)
    _go(browser, f"{url}/#/stats", "document.querySelector('.sx2 .c9 .ygrid i')")
    time.sleep(1.2)
    got = json.loads(browser.eval(
        "JSON.stringify((() => {"
        " const ch = document.querySelector('.sx2 .c9');"
        " const grid = ch.querySelector('.ygrid');"
        " const cells = [...grid.children];"
        " const cr = ch.getBoundingClientRect(), gr = grid.getBoundingClientRect();"
        " const sizes = cells.slice(0, 40).map((c) => {"
        "   const r = c.getBoundingClientRect();"
        "   return [+r.width.toFixed(2), +r.height.toFixed(2)]; });"
        " const st = getComputedStyle(grid);"
        " const panel = ch.querySelector('.ypanel').getBoundingClientRect();"
        " const view = document.querySelector('#view');"
        " return {cells: cells.length, sizes,"
        "  rows: st.gridTemplateRows, autoCols: st.gridAutoColumns,"
        "  outLeft: +(cr.left - panel.left).toFixed(1),"
        "  outRight: +(panel.right - cr.right).toFixed(1),"
        "  outTop: +(cr.top - panel.top).toFixed(1),"
        "  outBottom: +(panel.bottom - cr.bottom).toFixed(1),"
        "  gridW: +gr.width.toFixed(1),"
        "  scrollX: view.scrollWidth - view.clientWidth,"
        "  months: ch.querySelectorAll('.ymonths i').length}; })())"))
    assert got["cells"] == 371, got                     # 53 weeks x 7 days
    assert got["months"] == 53, got                     # one label slot per week
    for wpx, hpx in got["sizes"]:
        assert wpx > 4 and hpx > 4, f"a day square collapsed at {w}x{h}: {got}"
        assert abs(wpx - hpx) < 0.6, f"a day square is not square: {wpx}x{hpx}"
    # the tracks resolve to lengths, never to an intrinsic keyword
    assert "auto" not in got["rows"] and "min-content" not in got["rows"], got
    assert "auto" not in got["autoCols"], got
    # each figure is how far the panel reaches PAST that edge of the slide:
    # negative is room to spare, positive is content the slide has clipped
    for edge in ("outLeft", "outRight", "outTop", "outBottom"):
        assert got[edge] <= 1, (
            f"the year panel hangs {got[edge]}px past the slide's {edge} "
            f"at {w}x{h} — a deck slide clips, so that much is simply gone")
    assert got["scrollX"] == 0, (
        f"the year chapter pushed {got['scrollX']}px of sideways scroll into "
        f"the page at {w}x{h}")


def test_the_fit_all_hero_does_not_cut_its_own_words_off(browser, app_url):
    """"Fit all" squeezed the hero into a FIXED 190px box around content that
    sits in flow — so the logo, title, sentence and facts were pushed up out of
    the view and only the Play row survived. Measured before the fix at 1920:
    the logo's top sat 221px ABOVE the top of the stage.

    The base `.bl-stage` rule records this exact lesson ("min-height, NOT
    height … `bottom: 132px` inside a fixed-height stage is a bet that lost")
    and the size-specific override had quietly undone it.

    The fix is not just a taller box: the hero's PARTS shrink in this mode, so
    the wall — whose entire promise is "every game on one screen" — keeps its
    room.
    """
    import json
    url, _ = app_url          # this fixture yields (url, data_dir), not a str
    _go(browser, f"{url}/#/backlog", "document.querySelector('.bl-stage')")
    browser.eval("document.querySelector('[data-zoom=\"all\"]')?.click()")
    import time
    time.sleep(1.5)
    d = json.loads(browser.eval(r"""JSON.stringify((() => {
      const st = document.querySelector('.bl-stage').getBoundingClientRect();
      const out = {};
      for (const sel of ['#bl-title', '#bl-line', '#bl-facts', '.bl-logo']) {
        const e = document.querySelector(sel);
        if (!e || e.hidden || !e.getClientRects().length) continue;
        const r = e.getBoundingClientRect();
        out[sel] = Math.round(st.top - r.top);   // >0 means ABOVE the stage
      }
      return out;
    })())"""))
    cut = {k: v for k, v in d.items() if v > 1}
    assert not cut, (
        f"the Fit-all hero is cut off above the stage: {cut} "
        "(pixels each part sits above the stage's top edge)")
def test_a_stats_slide_you_come_back_to_plays_again(browser, app_url):
    """A chapter of the Stats deck must re-run its reveals when you return.

    Every reveal on that page hangs off one class — `.show` on the chapter
    (`.sx2 .show .rv`, the ken-burns backdrop, the radar trace, the finale's
    fan). goTo() added `.show` and only ever removed `.active`, so a slide was
    a ONE-SHOT: the second time you looked at it, every count-up, card rise-in
    and trace was already sitting at its end state and nothing moved.

    That is what was reported on 2026-09-08 — "Page 2: no animation.
    Page 3: no animation. All animation broke now randomly, but are back when I
    completely let the Stats page reload". The deck plays ITSELF: auto-play
    arms 4.2s after you land and advances every 6.5s, so chapters 2 and 3 were
    routinely spent while the user was still reading the intro, and only a fresh
    render (leave the page, come back) put them back — the class lives in the
    DOM and the router builds a new one.

    Measured, not screenshotted: a screenshot taken 2s in cannot tell "it faded
    in" from "it was already there". So this samples the reveal's opacity two
    frames after the slide is opened (it must still be hidden — the animation
    is about to run) and again after it has had time to finish (it must be
    fully visible). Both halves matter: a disarm that forgot to re-arm would
    pass the first assertion by leaving the page blank.
    """
    url, _ = app_url
    _width(browser, 1600, 1000)
    _go(browser, f"{url}/#/stats", "document.querySelector('#sx2-rail button')")
    got = json.loads(browser.eval("""(async () => {
      const raf = () => new Promise((r) => requestAnimationFrame(r));
      const nap = (ms) => new Promise((r) => setTimeout(r, ms));
      const rail = [...document.querySelectorAll('#sx2-rail button')];
      const chs = [...document.querySelectorAll('.sx2 .chapter')];
      // Park on the LAST slide first: a rail click cancels auto-play, and
      // being off the intro also defuses the one-shot timer that would arm it
      // 4.2s in and walk the deck out from under the measurement. It has to be
      // a slide this case does not then measure — parking on the one under
      // test reveals it, and the control assertion below (rightly) fails.
      rail[rail.length - 1].click();
      await nap(1500);
      const opacities = (i) => [...chs[i].querySelectorAll('.rv')]
        .map((e) => +getComputedStyle(e).opacity);
      // The reveal is sampled on a PAUSED timeline, not "two frames after the
      // click": two frames is ~33 ms on an idle machine and several hundred
      // under a full-suite run, by which time the animation has long passed
      // the 0.5 mark and a correct page reads as "already revealed". Flush
      // style so the slide's animations exist, freeze them at t=0 (what a
      // viewer sees on the first painted frame), read, then let them run to
      // their end and wait for `finished` instead of a fixed 2 s nap.
      const visit = async (i) => {
        rail[i].click();
        void getComputedStyle(chs[i]).opacity;
        const anims = document.getAnimations().filter((a) =>
          a.effect && a.effect.target && chs[i].contains(a.effect.target)
          && a.effect.getComputedTiming().iterations !== Infinity);
        anims.forEach((a) => { a.pause(); a.currentTime = 0; });
        const started = opacities(i);
        anims.forEach((a) => a.play());
        await Promise.race([
          Promise.all(anims.map((a) => a.finished.catch(() => null))),
          nap(6000)]);
        await raf(); await raf();
        return {atOpen: Math.max(...started), settled: Math.min(...opacities(i)),
                animations: anims.length};
      };
      // the first two chapters after the intro that carry reveals — never the
      // parking slide, which is deliberately shown already
      const idx = chs.map((c, i) => [i, c.querySelectorAll('.rv').length])
        .filter(([i, n]) => i > 0 && i < chs.length - 1 && n >= 3)
        .map(([i]) => i).slice(0, 2);
      if (idx.length < 2) return JSON.stringify({thin: chs.length});
      const first = await visit(idx[0]);
      await visit(idx[1]);
      await nap(900);               // the slide you left is re-armed at 700ms
      const again = await visit(idx[0]);
      return JSON.stringify({idx, first, again,
        auto: document.querySelector('#sx2-autotxt').textContent});
    })()""", await_promise=True))
    assert "thin" not in got, (
        f"the seed rendered too few Stats chapters to measure: {got}")
    # control: the FIRST time, the reveal starts hidden and ends visible
    assert got["first"]["atOpen"] < 0.5, (
        f"chapter {got['idx'][0]} was already revealed on its first showing — "
        f"the measurement itself is broken: {got}")
    assert got["first"]["settled"] > 0.99, got
    # the guard: coming back plays it again, and still ends visible
    assert got["again"]["atOpen"] < 0.5, (
        f"chapter {got['idx'][0]} of the Stats deck opened at opacity "
        f"{got['again']['atOpen']} the SECOND time — its reveals are already "
        f"finished, so scrolling back to a slide shows a dead page. `.show` "
        f"has to come off a chapter that leaves, not just `.active`: {got}")
    assert got["again"]["settled"] > 0.99, (
        f"chapter {got['idx'][0]} never finished revealing on the way back "
        f"({got['again']['settled']}) — re-arming a slide must never leave its "
        f"content invisible: {got}")
