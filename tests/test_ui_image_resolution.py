"""No picture may be painted LARGER than the resolution it was fetched at.

The v3.30.0 artwork pass made every image ask for the width it is drawn at —
Home went from 114 MB to 2.7 MB. It shipped with a guard for how the URLs are
BUILT (`test_media_urls_are_built_in_one_place`) and none at all for the
RESULT, so nothing in the suite could notice a width that was too small.

Two weeks later a screenshot of the Stats deck came in: the full-bleed art
behind the most-played game was a soft, blocky upscale. `views/stats.js`
had one helper handing every image on the page a poster's width (400px),
including backdrops painted at 1920 and then scaled 8% larger again. Every
test passed. It was found by looking at the screen, which is exactly the
work a guard is supposed to save.

The round that produced it asked for stronger verification workflows. This is
that: the suite now asks the question a person asks — **does this look sharp**
— of every route.

The rule is one-directional on purpose. Sending a picture BIGGER than it is
drawn is only waste, and the guard that already exists
(`test_no_image_is_wastefully_oversized`, below) has a generous budget for it.
Sending one SMALLER is visible damage, and has no budget at all.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the image-resolution net DID NOT RUN. Check by "
    "hand before trusting this build: open Stats, a game page and Home, and "
    "look at the big background artwork. If any of it is soft or blocky, a "
    "surface is asking for a width smaller than it paints."))

# Routes whose whole point is large artwork. A route with no big art has
# nothing to prove here.
ROUTES = ["#/", "#/stats", "#/backlog", "#/library"]

# How much softness counts as a defect. 1.0 would trip on a rounding pixel;
# 0.9 means "more than a tenth short of its own box", which is visible.
SHARP_ENOUGH = 0.9
# The other direction: waste. Generous, because a 2x panel legitimately wants
# more pixels than CSS px, and because a shared width serving several sizes is
# a reasonable trade. This only trips on the old failure — a whole cover sent
# to paint a thumbnail.
TOO_BIG = 6.0



def _seed_artwork(data):
    """Give the seeded games REAL image files, at the real shapes.

    Without this the guard is theatre. The suite's shared couch seed sets no
    `cover_path`/`background_path` at all, so every chapter falls back to its
    drawn placeholder and there is not one measurable pixel on the page — my
    first two red checks of this file passed against the very bug it was
    written for, purely because there was nothing to look at.

    The sizes are real ones, measured from a real library: backgrounds
    3840x1240, covers 600x900, logos wide and short.
    """
    from PIL import Image

    from app import db

    media = data / "media"
    shapes = {"backgrounds": (3840, 1240), "covers": (600, 900),
              "logos": (2000, 640)}
    for folder, (w, h) in shapes.items():
        (media / folder).mkdir(parents=True, exist_ok=True)
    conn = db.connect(data / "library.db")
    rows = conn.execute("SELECT id FROM games ORDER BY id").fetchall()
    for row in rows:
        gid = row["id"]
        for folder, (w, h) in shapes.items():
            # a gradient, not flat colour: a solid image survives any amount of
            # rescaling looking identical, which would hide the defect from a
            # human looking at the screenshot too
            img = Image.linear_gradient("L").resize((w, h)).convert("RGB")
            img.save(media / folder / f"{gid}.jpg", quality=88)
        conn.execute(
            "UPDATE games SET cover_path = ?, background_path = ?, logo_path = ?"
            " WHERE id = ?",
            (f"covers/{gid}.jpg", f"backgrounds/{gid}.jpg",
             f"logos/{gid}.jpg", gid))
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app
    from tests.test_ui_couch import _seed

    data = tmp_path_factory.mktemp("resdata")
    app = create_app(data)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data)
    _seed_artwork(data)          # the seed this guard is useless without
    # …and a finished onboarding: without it Home is the WELCOME CARD, which
    # has no images, so `#/` was "all sharp, none oversized" by measuring none
    from app import config
    config.save_settings(data, {**config.DEFAULT_SETTINGS, "onboarded": True})
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source":
        "window.__docId = Math.random(); window.__viewReady = 0;"
        "document.addEventListener('orbit:view-ready', () => window.__viewReady++);"})
    b.resize(1920, 1080)          # the size the reported screenshots come from
    yield b
    b.close()


# Async, and it walks CSS background-images as well as <img>. That second half
# is not optional: the Stats chapter backdrops — the exact thing photographed
# — are `<div style="background-image:url(...)">`, so a probe that only reads
# `document.images` reports a clean bill of health on the very defect it was
# written for. My own red check caught that, which is what red checks are for.
MEASURE = r"""(async () => {
  const seen = [];
  const push = (src, w, h, fit) => { if (src.includes('/media/')) seen.push(
    {src: src.replace(location.origin, ''), w, h, fit}); };

  for (const im of document.images) {
    const r = im.getBoundingClientRect();
    if (r.width >= 8 && r.height >= 8 && im.currentSrc)
      push(im.currentSrc, r.width, r.height, getComputedStyle(im).objectFit);
  }
  for (const el of document.querySelectorAll('*')) {
    const bg = getComputedStyle(el).backgroundImage;
    const m = bg && bg.match(/url\(["']?([^"')]+)/);
    if (!m || m[1].startsWith('data:')) continue;
    const r = el.getBoundingClientRect();
    if (r.width >= 8 && r.height >= 8) push(m[1], r.width, r.height, 'cover');
  }

  // the natural size of a background image has to be asked for separately
  const sized = await Promise.all(seen.map((x) => new Promise((res) => {
    const probe = new Image();
    probe.onload = () => res({...x, natural: probe.naturalWidth,
                              naturalH: probe.naturalHeight});
    probe.onerror = () => res(null);
    probe.src = x.src;
  })));

  return JSON.stringify(sized.filter(Boolean).map((x) => {
    // object-fit/background-size decide how much of the box the picture spans
    let painted = x.w;
    if (x.fit === 'contain' && x.natural && x.naturalH) {
      const scale = Math.min(x.w / x.natural, x.h / x.naturalH);
      painted = x.natural * scale;
    }
    return {src: x.src, natural: x.natural, painted: Math.round(painted)};
  }));
})()"""


# How many /media/ images the probe must have MEASURED per route. The old wait
# was "#view has any content" (true for the loading pane) plus a fixed 2.5 s, and
# nothing asserted that anything was measured, so a page that had not painted its
# art yet measured zero images and passed both guards. Floors, not expectations.
MIN_IMAGES = {"#/": 8, "#/stats": 3, "#/backlog": 3, "#/library": 8}


def _settle(browser, url, route):
    try:
        old_doc = browser.eval("window.__docId")
    except Exception:
        old_doc = None
    browser.goto(f"{url}/?cb={time.time()}#/{route.lstrip('#/')}")
    deadline = time.time() + 25
    while time.time() < deadline:
        if browser.eval(f"window.__docId !== {json.dumps(old_doc)}"
                        " && window.__viewReady >= 1"):
            break
        time.sleep(0.1)
    # late art: wait until the page has put its /media/ images on screen and
    # none is still loading (a settled count, not a guess at how long that takes)
    deadline = time.time() + 20
    last, same = -1, 0
    while time.time() < deadline:
        n = browser.eval(
            "[...document.images].filter((i) => i.src.includes('/media/')"
            " && i.complete).length"
            " + [...document.querySelectorAll('*')].filter((e) =>"
            " /\\/media\\//.test(getComputedStyle(e).backgroundImage)).length")
        pending = browser.eval(
            "[...document.images].filter((i) => i.src.includes('/media/')"
            " && !i.complete).length")
        same = same + 1 if (n == last and not pending) else 0
        last = n
        if same >= 5:                     # unchanged for ~0.5 s
            break
        time.sleep(0.1)
    got = json.loads(browser.eval(MEASURE, await_promise=True))
    floor = MIN_IMAGES.get(route, 3)
    assert len(got) >= floor, (
        f"{route}: only {len(got)} /media/ images were measured (floor "
        f"{floor}) — the page had not painted its art, so 'nothing is soft' "
        f"proves nothing")
    return got


@pytest.mark.parametrize("route", ROUTES)
def test_no_image_is_painted_bigger_than_it_was_fetched(browser, app_url, route):
    """The blurry-backdrop guard. Fetched width must cover painted width."""
    soft = [x for x in _settle(browser, app_url, route)
            if x["natural"] < x["painted"] * SHARP_ENOUGH]
    assert not soft, (
        f"{route}: these are painted larger than the resolution they were "
        f"fetched at, so they render soft:\n  "
        + "\n  ".join(f"{x['natural']}px fetched -> {x['painted']}px painted  "
                      f"{x['src'][:76]}" for x in soft)
        + "\n\nRaise the WIDTHS entry the surface asks for in "
          "app/web/js/game-art.js — a full-bleed backdrop is not a poster.")


@pytest.mark.parametrize("route", ROUTES)
def test_no_image_is_wastefully_oversized(browser, app_url, route):
    """The other direction, with a generous budget.

    This is the defect the v3.30.0 pass existed to remove — 124 of Home's 125
    images were arriving at 2x or more their painted width, and one logo was
    15113px wide for a 198px slot. The budget is deliberately loose so that a
    shared width serving several sizes stays legal; it only trips on the old
    kind of excess.
    """
    huge = [x for x in _settle(browser, app_url, route)
            if x["painted"] and x["natural"] > x["painted"] * TOO_BIG]
    assert not huge, (
        f"{route}: fetched far larger than painted (>{TOO_BIG:g}x):\n  "
        + "\n  ".join(f"{x['natural']}px -> {x['painted']}px  {x['src'][:76]}"
                      for x in huge))
