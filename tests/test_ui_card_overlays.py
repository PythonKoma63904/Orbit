"""Card overlay net: nothing sitting on top of anything, WITH :hover forced.

The "every overlay zone gets a worst-case shot" rule
(docs/testing.md) has been broken three times —
wishlist chips on the notify bell, the price under the ▶ Demo pill, the
match-needs-review chip hidden behind the favourite heart, the store chips
under the Play pill. Each time it was a card that only collides when it
carries ALL its chips at once, and two of them only collide on hover.

So this builds those worst-case cards for real and measures them in a real
engine, with :hover forced per card through CDP's CSS.forcePseudoState —
forcing opacity with a stylesheet (the obvious way) measures the RESTING
geometry and misses every hover-only rule.

Skips loudly without Edge, like the other nets.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the card overlay net DID NOT RUN. Check by "
    "hand before trusting this build: hover a library cover that has a "
    "time-to-beat chip AND two store chips (nothing may sit under the Play "
    "pill), a game whose match needs review (the amber ! must be visible "
    "next to the heart), a game with an achievement count (the 12/40 chip "
    "must not touch the store badge on its left or the heart on its right, "
    "at Small/Medium/Large cover size), and a wishlist card with a sale "
    "price AND a demo (the price must not run under the ▶ Demo pill)."))

# Every absolutely-positioned overlay a card can carry, forced on at once.
MEASURE = r"""JSON.stringify((() => {
  const card = document.querySelectorAll(SEL)[IDX];
  if (!card) return null;
  const cr = card.getBoundingClientRect();
  const shown = [...card.querySelectorAll('*')].filter((e) => {
    const st = getComputedStyle(e);
    if (st.position !== 'absolute' && st.position !== 'fixed') return false;
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    if (parseFloat(st.opacity) < 0.05) return false;
    const r = e.getBoundingClientRect();
    if (!r.width || !r.height) return false;
    // full-cover layers (art, scrims, gradients) are meant to be underneath
    if (r.width > cr.width * 0.92 && r.height > cr.height * 0.92) return false;
    // ...and so is a PARTIAL scrim. `.deal-shade` is a 140px-tall gradient
    // across the top of a sale card: empty, decorative, and painted below the
    // badge that sits on it (z-index 2). It failed the full-cover test on
    // height alone and was reported as chrome overlapping chrome. An element
    // with no text and no children of its own cannot collide with anything —
    // there is nothing in it to read.
    if (!e.textContent.trim() && !e.firstElementChild) return false;
    return true;
  });
  // a chip inside a chip row is represented by the row itself
  const kids = shown.filter((e) => !shown.includes(e.parentElement));
  const bad = [];
  for (let i = 0; i < kids.length; i++) {
    const a = kids[i].getBoundingClientRect();
    for (let j = i + 1; j < kids.length; j++) {
      const b = kids[j].getBoundingClientRect();
      const ox = Math.min(a.right, b.right) - Math.max(a.left, b.left);
      const oy = Math.min(a.bottom, b.bottom) - Math.max(a.top, b.top);
      if (ox > 2 && oy > 2) {
        bad.push(`${kids[i].className} OVER ${kids[j].className}`
          + ` (${Math.round(ox)}x${Math.round(oy)}px)`);
      }
    }
  }
  return bad;
})())"""


def _seed(data_dir):
    from app import config, db
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data_dir / "library.db")
    # the fullest possible poster: 4-digit time-to-beat, favourite, match
    # needs review, unknown controller support, owned on TWO stores
    for provider, pid in (("steam", "s1"), ("epic", "e1")):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " installed, igdb_id, cover_path, favorite, match_status,"
            " hltb_full_secs, controller_support, added_at, updated_at)"
            " VALUES ('Everything At Once', 'everything at once', ?, ?, 1,"
            " 8001, 'covers/1.jpg', 1, 'needs_review', 5349600, 'unknown',"
            " '2026-01-01', '2026-01-01')", (provider, pid))
    # …and the achievement count (round 11), at its widest: "100/100" is
    # the longest string the chip can ever hold. Both rows get it, because
    # merge_duplicates picks one of the two as the tile's id.
    full = json.dumps({
        "total": 100, "unlocked": 100,
        "items": [{"api_name": f"A{i}", "unlocked": True} for i in range(100)]})
    for row in conn.execute("SELECT id FROM games").fetchall():
        conn.execute("INSERT INTO achievements_cache (game_id, json, fetched_at)"
                     " VALUES (?, ?, '2026-01-01T00:00:00+00:00')",
                     (row["id"], full))
    # a wishlist card with a sale price, a tier chip AND a demo
    conn.execute(
        "INSERT INTO wishlist (title, url, added_at, source, source_id, tier,"
        " last_price_cents, last_regular_cents, last_price_cut,"
        " last_price_shop) VALUES ('Discounted Demo Game',"
        " 'https://store.steampowered.com/app/9/', '2026-01-01', 'steam',"
        " '9', 'someday', 12345, 49380, 75, 'GamesPlanet US')")
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("overlaydata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    # ...except the one that feeds Home's "On sale now" shelf. Stubbed to [],
    # NO `.deal-card` ever rendered, so the card carrying the most chrome of any
    # in the app — capsule art, a discount badge, a wishlist button, a name and
    # a struck-through price — had no overlap sweep at all: the guard that
    # claimed to cover it could not fail (2026-08-14 review, fixed 2026-08-16).
    # The worst case on purpose: a long name AND the widest price AND a badge.
    app.config["DEALS_FETCHER"] = lambda *a, **k: [{
        "appid": "424242",
        "name": "The Extremely Long Deal Name That Tests Wrapping: Director's Cut",
        "discount_percent": 75, "final_price": 12345, "original_price": 49999,
        "currency": "EUR", "image": "", "store_url": "https://example.invalid/app",
        "source": "steam",
    }]
    app.config["DEMO_APPID_GETTER"] = lambda appid: "999"   # -> the ▶ Demo pill
    _seed(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.ws.call("DOM.enable")
    b.ws.call("CSS.enable")
    yield b
    b.close()


def _hover_overlaps(browser, url, selector, ready, timeout=25.0, setup=None):
    """Load the route, force :hover on the first matching card, and return the
    list of overlapping overlay pairs (empty == good).

    `setup` is JS run once the page is ready and before anything is measured —
    that is how the cover-size variants are exercised without a settings
    round-trip (the grid's size is a class on #grid).
    """
    base, _, frag = url.partition("#")       # cache-buster BEFORE the fragment
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval(f"!!({ready})"):
            break
        time.sleep(0.25)
    else:
        pytest.fail(f"{url}: {ready} never became true")
    if setup:
        browser.eval(setup)
    time.sleep(0.5)
    doc = browser.ws.call("DOM.getDocument", {"depth": -1})["result"]["root"]["nodeId"]
    ids = browser.ws.call("DOM.querySelectorAll",
                          {"nodeId": doc, "selector": selector})["result"]["nodeIds"]
    assert ids, f"no {selector} rendered"
    browser.ws.call("CSS.forcePseudoState",
                    {"nodeId": ids[0], "forcedPseudoClasses": ["hover"]})
    time.sleep(0.4)
    out = json.loads(browser.eval(
        MEASURE.replace("SEL", json.dumps(selector)).replace("IDX", "0")))
    browser.ws.call("CSS.forcePseudoState",
                    {"nodeId": ids[0], "forcedPseudoClasses": []})
    return out


READY = "document.querySelector('.poster .hltb-chip')"


def test_library_poster_with_every_chip_has_no_overlaps(browser, app_url):
    bad = _hover_overlaps(browser, f"{app_url}/#/library", ".poster", READY)
    assert bad == [], bad


# RETIRED in round 16, not deleted quietly:
# `test_the_achievement_count_clears_its_neighbours_at_every_cover_size` proved
# the "12/40" chip cleared the store badge and the heart at all three cover
# sizes. Round 11 added that chip on request; round 16 took it off the cover
# on request ("remove the Achievements on the Cards"), so the guard has no
# subject left. The general rule it taught still stands — assert the LANE
# (`chip.right <= heart.left`), not the 2px overlap threshold. Restore it if
# the chip ever returns.


def test_wishlist_card_with_price_tier_and_demo_has_no_overlaps(browser, app_url):
    bad = _hover_overlaps(browser, f"{app_url}/#/wishlist", ".wl-card",
                          "document.querySelector('.wl-card .wl-demo')")
    assert bad == [], bad


def test_a_sale_card_with_badge_wish_and_struck_price_has_no_overlaps(
        browser, app_url):
    """The busiest card in the app, finally rendered.

    `.deal-card` stacks a discount badge, a wishlist button, a name and a
    price-with-strikethrough over capsule art. Every fetcher was stubbed to
    `[]` in this fixture, so none of them ever existed while the suite reported
    the overlay sweep as green."""
    bad = _hover_overlaps(browser, f"{app_url}/#/", ".deal-card",
                          "document.querySelector('.deal-card .deal-price b')")
    assert bad == [], bad
    cut = json.loads(browser.eval("""JSON.stringify(
      [...document.querySelectorAll('.deal-card .deal-price b, .deal-price s')]
        .filter((e) => e.scrollWidth > e.clientWidth + 1)
        .map((e) => ({text: (e.textContent||'').trim(),
                      needs: e.scrollWidth, has: e.clientWidth})))"""))
    assert cut == [], f"a sale price is being truncated: {cut}"


def test_a_price_is_never_the_thing_that_gets_ellipsised(browser, app_url):
    """Half a number is a WRONG number, and it looks like a right one.

    Round 7 fixed this from one side: 90px was reserved beside every price for
    a demo pill that most cards did not have, and five of twelve priced cards
    on a real wishlist read "−10% €47…". The reserve was then made conditional
    — and left as a hard-coded 90px, which is 3px less than "−50% €10.00"
    needs, so the one card that DOES carry a demo pill ellipsised its price
    again (round 13, measured on a live wishlist: scrollWidth 93 in a 90px
    box).

    The reserve is now measured off the pill itself (`--wl-side-reserve`), so
    this seeds the widest realistic price — "−75% €123.45" — beside a demo and
    asserts nothing is cut. It asserts the INVARIANT, not a pixel budget: a
    number may never be the thing that yields.
    """
    base, _, frag = f"{app_url}/#/wishlist".partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    deadline = time.time() + 25.0
    while time.time() < deadline:
        if browser.eval("!!document.querySelector('.wl-card .wl-price')"):
            break
        time.sleep(0.25)
    else:
        pytest.fail("no priced wishlist card rendered")
    time.sleep(0.6)
    cut = json.loads(browser.eval("""JSON.stringify(
      [...document.querySelectorAll('.wl-price')]
        .filter((e) => e.scrollWidth > e.clientWidth + 1)
        .map((e) => ({text: (e.textContent || '').trim(),
                      needs: e.scrollWidth, has: e.clientWidth})))"""))
    assert cut == [], f"a price is being truncated: {cut}"


def _wait(browser, seconds=1.0):
    """Let the view settle. This file has no #view-length poller of its
    own; the routes here are fast and already seeded."""
    time.sleep(seconds)


def test_a_sidebar_section_navigates_from_anywhere_not_just_the_library(
        browser, app_url):
    """The round-14 report: "click All Games, then a game card, then All Games
    again and it doesn't work."

    `library.js` kept its `#view` in a module variable and asked
    `container.querySelector("#grid")` whether the library was on screen. The
    router REPLACES `#view` per route, so after one visit that answered true
    forever against a DETACHED tree — and the sidebar's goLibrary then took the
    update-in-place branch on a game's page: it repainted a grid nobody could
    see and never touched the hash. Every sidebar section was dead from
    anywhere except the library itself.

    Two things make this test the shape it is:
      * it must move INSIDE the app (`.click()`), never `goto()` — a reload
        rebuilds `container` and hides the bug completely (round 9, trap 1),
      * it must reach the library by CLICKING through, not by landing on it.
        On a cold load `ensureSidebarNav()` wins the race and installs a
        goLibrary that always navigates, which masks it — the first probe of
        this bug passed for exactly that reason.
    """
    import time
    browser.goto(f"{app_url}/#/")
    _wait(browser)

    def click_section(name):
        return browser.eval(
            "(() => {const r = [...document.querySelectorAll("
            "'#sidebar a, #sidebar button')].find("
            f"(x) => /{name}/i.test(x.textContent || ''));"
            "if (!r) return 'NO ROW'; r.click(); return 'clicked';})()")

    assert click_section("all games") == "clicked"
    time.sleep(1.2)
    _wait(browser)
    assert browser.eval("location.hash") == "#/library"
    assert browser.eval("document.querySelectorAll('#grid .poster').length") >= 1

    browser.eval("document.querySelector('#grid .poster').click()")
    time.sleep(1.2)
    _wait(browser)
    assert browser.eval("location.hash").startswith("#/game/"), (
        "clicking a cover did not open the game page")

    assert click_section("all games") == "clicked"
    time.sleep(1.2)
    _wait(browser)
    assert browser.eval("location.hash") == "#/library", (
        "ALL GAMES did nothing from the game page — the sidebar is only "
        "wired to the library it came from")
    assert browser.eval("document.querySelectorAll('#grid .poster').length") >= 1
