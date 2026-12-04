"""What a cover SAYS about a game — measured in a real engine.

Three approved design cards land on the same square inch of screen, so they get
one net:

* **`idea-logo-titles`** — the caption under a cover draws the game's own logo
  art instead of its name. A logo is artwork with a fixed shape standing in a
  fixed lane (`#grid.titled.logos` reserves 44px of a 322/262/382px row), so
  the two things that can go wrong are *stretched* and *too tall for the lane*
  — and the second one does not look like overflow, because `.cell` is a flex
  column and the COVER shrinks instead. Both are invisible to pytest and to a
  grep; only a rendered engine has an intrinsic image size.
* **`idea-tag-rings`** — a tag's colour on the cover. It is a permanent mark on
  the user's artwork, which is the standing taste rule's hard case: it must obey
  `display.clean_covers`, and it must not cost a single pixel of the interior
  at the SMALLEST cover size, where all six overlay zones are already placed.
  The static half is in `tests/test_clean_covers.py`; this is the painted half.
* **`w3-whats-left`** — the `completion` facet used as a place. Driven, because
  "the section exists" is not the claim; "it holds exactly the games that were
  finished, and not the ones given up on" is.

The rule this file is shaped by (round 11): for a
mark that shares a card with neighbours, assert the CLEARANCE, at every size
the container comes in — an overlap threshold passes anything wrong by less
than 2px. The ring's answer is stronger than a clearance: it is measured to
occupy no interior room at all.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the cover-marks net DID NOT RUN. Check by hand "
    "before trusting this build: turn on View -> Titles under covers AND "
    "\"Use the game's logo\", and confirm at Small/Medium/Large that no logo "
    "is squashed or stretched and no caption pushes into the row below; give a "
    "game a tag and confirm its cover is ringed in that tag's colour and that "
    "Settings -> \"Nothing on the artwork\" takes the ring off; and open "
    "Backlog and confirm the tag buttons beside the mood chips filter the "
    "pile."))

# TWO logo shapes, and both are load-bearing.
#
# A WIDE 8:1 lockup (an IRONGLASS-style wordmark is 8.41:1) is the one that gets
# flattened when an <img> is given both a width and a height — round 17's bug,
# where Home painted it at 3.47:1. But a wide logo is clamped by `max-width`
# long before `max-height` matters, so a seed carrying only that shape cannot
# exercise the height cap at all: raising the cap from 26px to 60px changed
# nothing and the first version of this file passed its own red check.
# A SQUARER 2:1 lockup is the one the cap actually holds, and a real library
# has both. (round-20 rule: a green red check is a finding about the probe.)
WIDE_W, WIDE_H = 800, 100
TALL_W, TALL_H = 300, 150
TAG_COLOR = "#22c55e"
TAG_RGB = "rgb(34, 197, 94)"


def _write_png(path, width, height, rgb):
    from PIL import Image

    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (width, height), rgb).save(path)


def _seed(data_dir):
    from app import config, db

    config.save_settings(data_dir, {
        **config.DEFAULT_SETTINGS, "onboarded": True,
        "display": {**config.DEFAULT_SETTINGS["display"],
                    # the caption is the subject, so it is on from the start
                    "show_titles": True, "logo_titles": True},
    })
    # Real files: a logo <img> with no bytes behind it has NO intrinsic size, so
    # every measurement of "is it stretched" would be taken on a 0x0 box and
    # pass for the wrong reason.
    _write_png(data_dir / "media" / "logos" / "1.png", WIDE_W, WIDE_H, (240, 240, 240))
    _write_png(data_dir / "media" / "logos" / "2.png", TALL_W, TALL_H, (240, 240, 240))
    _write_png(data_dir / "media" / "covers" / "1.jpg", 600, 900, (40, 44, 60))
    conn = db.connect(data_dir / "library.db")
    # 24 games: enough to fill a wall and overflow a row at every cover size.
    # Hours stay under 20 so they stay in the pile (past that with no known
    # length is "adopted, not backlog" — isActiveMain).
    for i in range(24):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, igdb_id, cover_path, logo_path,"
            " total_playtime_secs, rating, completion_status,"
            " added_at, updated_at) VALUES (?, ?, 'steam', ?, 1, ?, ?,"
            " 'covers/1.jpg', ?, ?, ?, ?, '2026-01-01', '2026-01-01')",
            (f"Game {i:02d}", f"game {i:02d}", f"s{i}",
             1 if i % 2 else 0, 9000 + i,
             # a third carry NO logo — the switch has to stay usable across a
             # whole wall, and those cards must fall back to their name. The
             # rest alternate wide and square, because the two shapes fail in
             # different directions (see WIDE_/TALL_ above).
             {1: "logos/1.png", 2: "logos/2.png"}.get(i % 3),
             3600 * (i % 8), 70 + (i % 20),
             {0: "beaten", 1: "completed", 2: "abandoned"}.get(i % 8, "unset")))
    conn.execute("INSERT INTO tags (name, color) VALUES ('Co-op', ?)", (TAG_COLOR,))
    tag_id = conn.execute("SELECT id FROM tags").fetchone()[0]
    # every third game carries it, so a tagged and an untagged cover sit side
    # by side in the same row and can be measured against each other
    for row in conn.execute("SELECT id FROM games WHERE id % 3 = 1").fetchall():
        conn.execute("INSERT INTO game_tags (game_id, tag_id) VALUES (?, ?)",
                     (row["id"], tag_id))
    conn.commit()
    conn.close()
    return tag_id


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("covermarks")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    tag_id = _seed(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}", tag_id
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1920, 1080)
    yield b
    b.close()


def _go(browser, url, ready, timeout=25.0):
    """Fresh document per case — the cache-buster goes BEFORE the fragment, or
    it lands inside the route and silently renders Home."""
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval(f"!!({ready})"):
            return
        time.sleep(0.25)
    pytest.fail(f"{url}: {ready} never became true")


WALL_READY = "document.querySelectorAll('#grid .poster').length >= 12"


def _poll(browser, expr, timeout=10.0):
    """Wait for a JS boolean; return whether it came true (the assertion after
    it reports the real state). Replaces fixed sleeps after a click or a
    settings write: the wait ends when the page has DONE the thing, not after a
    guess at how long a busy machine needs."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval(f"!!({expr})"):
            return True
        time.sleep(0.1)
    return False


def _frames(browser, n=3):
    """n real animation frames in the page (a 3 s cap)."""
    browser.eval(
        "new Promise((res) => { let n = %d; const cap = setTimeout(res, 3000);"
        " const f = () => { if (--n <= 0) { clearTimeout(cap); res(); }"
        " else requestAnimationFrame(f); }; requestAnimationFrame(f); })" % n,
        await_promise=True)

# Per cover size: how far the caption REACHES down its row, the row height, and
# the logo's own shape.
#
# Not the cell's own height: a grid item stretches to its track by default, so
# `.cell` measures exactly `grid-auto-rows` whatever is inside it — a check
# written that way passes on any caption, including one twice too tall, and
# would have been a probe that cannot fail. What the row actually has to
# contain is the distance from the top of the cover to the bottom of the
# caption under it.
CAPTIONS = r"""JSON.stringify((() => {
  const grid = document.querySelector('#grid');
  grid.classList.remove('size-s', 'size-l');
  if (CLS) grid.classList.add(CLS);
  const row = parseFloat(getComputedStyle(grid).gridAutoRows);
  const posterH = parseFloat(getComputedStyle(grid).getPropertyValue('--poster-h'));
  const out = {row, posterH, cells: [], logos: [], captions: 0};
  for (const cell of grid.querySelectorAll('.cell')) {
    const cap = cell.querySelector('.poster-logo, .poster-title');
    if (!cap) continue;
    // An <img> that has not decoded yet has NO height, so a caption measured
    // then always fits and the check passes for the wrong reason. Each entry
    // says whether it is a real measurement; the test refuses to run on too
    // few of them. (The first cold run of this file built its thumbnails
    // during the wait and reported a 60px logo as fitting a 27px lane.)
    const logo = cap.classList.contains('poster-logo');
    const reach = cap.getBoundingClientRect().bottom
                - cell.getBoundingClientRect().top;
    // …and the cover's OWN height, because that is where an oversized caption
    // actually shows up. `.cell` is a flex column, so its children shrink by
    // default: a caption too tall for the row does not overflow it, it
    // SQUASHES the artwork above it until the sum fits. Measuring only the
    // reach reported a clean 304 while a 60px logo was taking 33px off every
    // cover on the wall.
    const p = cell.querySelector('.poster');
    out.cells.push({h: Math.round(reach * 100) / 100, logo,
                    art: p ? Math.round(p.getBoundingClientRect().height * 100) / 100 : 0,
                    ready: !logo || (cap.complete && cap.naturalWidth > 0)});
  }
  for (const img of grid.querySelectorAll('.poster-logo')) {
    const r = img.getBoundingClientRect();
    out.logos.push({w: Math.round(r.width * 100) / 100,
                    h: Math.round(r.height * 100) / 100,
                    nw: img.naturalWidth, nh: img.naturalHeight,
                    fit: getComputedStyle(img).objectFit,
                    complete: img.complete});
  }
  out.captions = grid.querySelectorAll('.poster-logo, .poster-title').length;
  out.cellCount = grid.querySelectorAll('.cell').length;
  out.texts = grid.querySelectorAll('.poster-title').length;
  return out;
})())"""


def _measure_captions(browser, url, cls, want=4, timeout=25.0):
    """Load the wall, switch to `cls`, and WAIT for logos to actually decode.

    A settle LOOP, not a sleep (round 19): the first run against a fresh data
    dir builds every thumbnail with Pillow on demand, so a flat wait measures
    a wall of zero-height images and reports that everything fits.
    """
    _go(browser, f"{url}/#/library", WALL_READY)
    probe = CAPTIONS.replace("CLS", json.dumps(cls))
    deadline = time.time() + timeout
    m = None
    while time.time() < deadline:
        m = json.loads(browser.eval(probe))
        if sum(1 for c in m["cells"] if c["ready"] and c["logo"]) >= want:
            return m
        time.sleep(0.5)
    return m


@pytest.mark.parametrize("cls,label", [("", "medium"), ("size-s", "small"),
                                       ("size-l", "large")])
def test_a_logo_caption_fits_its_row_at_every_cover_size(browser, app_url, cls, label):
    """The lane is 27px whatever the cover is (`#grid.titled` adds 34px to a
    row, `.cell` spends 7px of it on its gap), which is exactly why the logo
    caps at 26px and no new grid variant exists. If a future change lets the
    caption grow, the cell overflows into the row below — and because
    `grid-auto-rows` is a fixed px value nothing clips, it just
    silently overlaps the next row of covers.
    """
    url, _ = app_url
    m = _measure_captions(browser, url, cls)
    assert m["cellCount"] >= 12, f"only {m['cellCount']} cells — seed too thin"
    assert m["captions"] == m["cellCount"], (
        "every cover must carry exactly one caption — a logo OR a name, never "
        f"both and never neither ({m['captions']} captions for "
        f"{m['cellCount']} cells)")
    assert m["texts"] > 0, (
        "no cover fell back to its name, so the logo-less case is untested — "
        "roughly a third of a real library has no logo_path")
    ready = [c for c in m["cells"] if c["ready"]]
    drawn = [c for c in ready if c["logo"]]
    assert len(drawn) >= 4, (
        f"only {len(drawn)} logo captions had decoded — an undecoded <img> has "
        f"no height, so this would have passed on any cap at all")
    over = [c["h"] for c in ready if c["h"] > m["row"] + 0.5]
    assert not over, (
        f"at {label} the row is {m['row']}px and these captions reach {over}px "
        f"down it — the caption pushes into the row of covers below, which "
        f"nothing clips because the track is a fixed px value")
    # The one that actually bites, and the taste rule in one line: the screen
    # is for the ARTWORK, so the caption may never buy its room from the cover.
    assert m["posterH"] > 0, "--poster-h did not resolve on #grid"
    squashed = sorted({c["art"] for c in ready if c["art"] < m["posterH"] - 0.5})
    assert not squashed, (
        f"at {label} the covers should be {m['posterH']}px but these render at "
        f"{squashed}px — the caption is too tall for its lane and `.cell` is a "
        f"flex column, so the artwork shrank to make room for it")


@pytest.mark.parametrize("cls,label", [("", "medium"), ("size-s", "small"),
                                       ("size-l", "large")])
def test_a_logo_is_contained_never_stretched(browser, app_url, cls, label):
    """`object-fit` defaults to `fill`. This asserts the SHAPE is kept, not a
    size — a logo drawn at 41% of its own proportions is the round-17 bug, and
    it is invisible to every box measurement that only asks whether things fit.
    """
    url, _ = app_url
    m = _measure_captions(browser, url, cls)
    loaded = [g for g in m["logos"] if g["complete"] and g["nw"] and g["h"]]
    assert len(loaded) >= 4, (
        f"only {len(loaded)} logo images decoded at {label} — a stretch check "
        f"on an undecoded <img> measures nothing")
    shapes = {round(g["nw"] / g["nh"], 1) for g in loaded}
    assert len(shapes) > 1, (
        f"every decoded logo is the same shape ({shapes}) — a wide lockup is "
        f"clamped by max-width long before max-height matters, so one shape "
        f"cannot exercise both constraints")
    for g in loaded:
        assert g["fit"] == "contain", f"logo at {label} is object-fit: {g['fit']}"
        want = g["nw"] / g["nh"]
        got = g["w"] / g["h"]
        assert abs(got - want) / want < 0.06, (
            f"logo at {label} is drawn at {got:.2f}:1 but the file is "
            f"{want:.2f}:1 — it is being stretched, not fitted")
        assert g["h"] <= 44.5, f"logo at {label} is {g['h']}px tall, over the cap"


def test_no_logo_image_is_built_when_there_is_no_caption_to_put_it_in(
        browser, app_url):
    """`logo_titles` alone must not build 300 `<img>` nobody can see.

    With `show_titles` off there is no caption lane at all, so a logo `<img>`
    would render `display: none` — and a hidden image is still FETCHED and
    still DECODED in this engine. That is exactly the shape of the 114 MB Home
    was pulling per launch before v3.30.0, and the switch that produces it is
    one click away from the one that turns logos on.

    So the view builds the element on `logo_titles AND show_titles`, and this
    drives the pair rather than reading the setting: turning titles off has to
    take the images out of the DOM, not merely hide them.
    """
    url, _ = app_url
    _go(browser, f"{url}/#/library", WALL_READY)
    _poll(browser, "document.querySelectorAll('.poster-logo').length > 0")
    assert browser.eval("document.querySelectorAll('.poster-logo').length") > 0, (
        "no logo captions to begin with — the seed is not exercising this")
    browser.eval("document.querySelector('#titles-toggle').click()")
    _poll(browser, "document.querySelectorAll('.poster-logo').length === 0")
    left = browser.eval("document.querySelectorAll('.poster-logo').length")
    assert left == 0, (
        f"{left} logo images are still in the DOM with titles switched off. A "
        f"hidden <img> is downloaded and decoded like any other — the caption "
        f"has to not be BUILT, not merely not shown")
    # …and back on, so the module-scoped browser leaves the wall as it found it
    browser.eval("document.querySelector('#titles-toggle').click()")
    _poll(browser, "document.querySelectorAll('.poster-logo').length > 0")
    assert browser.eval("document.querySelectorAll('.poster-logo').length") > 0, (
        "turning titles back on did not rebuild the logo captions")


RING = r"""JSON.stringify((() => {
  const grid = document.querySelector('#grid');
  grid.classList.remove('size-s', 'size-l');
  if (CLS) grid.classList.add(CLS);
  const tagged = grid.querySelector('.poster.tagged');
  const plain = [...grid.querySelectorAll('.poster')]
    .find((p) => !p.classList.contains('tagged'));
  if (!tagged || !plain) return {tagged: !!tagged, plain: !!plain};
  const box = (e) => { const r = e.getBoundingClientRect();
    return {w: Math.round(r.width * 100) / 100, h: Math.round(r.height * 100) / 100}; };
  // An absolutely-positioned element that is `display: none` reports an
  // all-zero rect, so "its offset from the card" comes out as minus the card's
  // own screen x — a number that differs per card for reasons that have
  // nothing to do with the ring. `.poster-check` (the multi-select tick, which
  // only paints in select mode) failed this probe three times before the
  // filter existed. Measure what is PAINTED.
  const paints = (e) => {
    const st = getComputedStyle(e);
    if (st.position !== 'absolute' && st.position !== 'fixed') return false;
    if (st.display === 'none' || st.visibility === 'hidden') return false;
    const r = e.getBoundingClientRect();
    return !!(r.width && r.height);
  };
  return {
    tagged: true, plain: true,
    shadow: getComputedStyle(tagged).boxShadow,
    plainShadow: getComputedStyle(plain).boxShadow,
    taggedBox: box(tagged), plainBox: box(plain),
    // what actually sits ON the artwork, so the ring can be shown to move none
    // of it: same lanes, same coordinates, tagged vs untagged
    marks: [...tagged.children].filter(paints)
      .map((e) => { const r = e.getBoundingClientRect();
        const t = tagged.getBoundingClientRect();
        return {cls: e.className,
                dx: Math.round((r.left - t.left) * 100) / 100,
                dy: Math.round((r.top - t.top) * 100) / 100}; }),
    plainMarks: [...plain.children].filter(paints)
      .map((e) => { const r = e.getBoundingClientRect();
        const t = plain.getBoundingClientRect();
        return {cls: e.className,
                dx: Math.round((r.left - t.left) * 100) / 100,
                dy: Math.round((r.top - t.top) * 100) / 100}; }),
  };
})())"""


@pytest.mark.parametrize("cls,label", [("", "medium"), ("size-s", "small"),
                                       ("size-l", "large")])
def test_the_tag_ring_is_painted_and_costs_no_room_at_any_cover_size(
        browser, app_url, cls, label):
    """The question the four-lanes table forces on any new permanent mark:
    where does it go at 140px, where six zones are already placed?

    The answer here is that it goes nowhere — it recolours the hairline the
    card already wears. That is an argument until it is measured, so this
    asserts it directly: the tagged cover is the same size as its untagged
    neighbour and every badge on it sits at the same offset from the card's
    corner. A ring that cost a pixel of the interior would move all of them.
    """
    url, _ = app_url
    _go(browser, f"{url}/#/library", WALL_READY)
    _poll(browser, "document.querySelector('#grid .poster.tagged')")
    browser.eval(RING.replace("CLS", json.dumps(cls)))
    _frames(browser, 4)                  # the size class has laid out
    m = json.loads(browser.eval(RING.replace("CLS", json.dumps(cls))))
    assert m.get("tagged") and m.get("plain"), (
        f"the seed did not produce a tagged AND an untagged cover: {m}")
    assert TAG_RGB in m["shadow"], (
        f"at {label} a tagged cover is not ringed in its tag colour "
        f"({TAG_COLOR}); box-shadow reads {m['shadow']}")
    assert TAG_RGB not in m["plainShadow"], (
        "an UNTAGGED cover is wearing the tag colour — the ring is leaking "
        "onto artwork the user has said nothing about")
    assert m["taggedBox"] == m["plainBox"], (
        f"at {label} a tagged cover measures {m['taggedBox']} against "
        f"{m['plainBox']} for an untagged one — the ring is costing layout")
    lanes = {mk["cls"]: (mk["dx"], mk["dy"]) for mk in m["marks"]}
    plain_lanes = {mk["cls"]: (mk["dx"], mk["dy"]) for mk in m["plainMarks"]}
    shared = set(lanes) & set(plain_lanes)
    assert shared, "no overlay marks on either cover — nothing was compared"
    moved = {k: (lanes[k], plain_lanes[k]) for k in shared
             if lanes[k] != plain_lanes[k]}
    assert not moved, (
        f"at {label} the ring moved marks that sit on the artwork: {moved}")


def test_clean_covers_takes_the_ring_off_without_flattening_the_card(
        browser, app_url):
    """The static guard proves the rule is WRITTEN; this proves it WINS.

    `.poster.tagged` and `.poster` have the same specificity, `motion.css`
    loads after everything and wins ties, and the override has to
    beat a `:hover` variant too — three ways for a correctly-written rule not
    to be the rule that applies. So read the computed value in a real engine,
    which is the round-8 method.

    Note the sleep between the flip and the read, and do not remove it:
    `.poster` transitions `box-shadow` over .18s, and a transitioned property
    LIES to a synchronous read — the computed value has not started moving yet,
    so reading in the same eval reports the tag colour still on the card and
    fails a rule that is working perfectly. That trap produced ~40 false
    positives in round 8 and one here.
    """
    url, _ = app_url
    _go(browser, f"{url}/#/library", WALL_READY)
    _poll(browser, "document.querySelector('.poster.tagged')")
    _frames(browser, 4)                  # the ring has finished transitioning in
    before = browser.eval(
        "getComputedStyle(document.querySelector('.poster.tagged')).boxShadow")
    assert TAG_RGB in before, f"no ring to take off in the first place: {before}"
    browser.eval(
        "document.documentElement.setAttribute('data-clean-covers', 'on')")
    # past the .18s box-shadow transition: wait for the ring to LEAVE (a
    # settled value, not a guess at the transition's length)
    _poll(browser, "!getComputedStyle(document.querySelector('.poster.tagged'))"
          f".boxShadow.includes({json.dumps(TAG_RGB)})")
    after = browser.eval(
        "getComputedStyle(document.querySelector('.poster.tagged')).boxShadow")
    assert TAG_RGB not in after, (
        f"'Nothing on the artwork' leaves the tag colour on the cover: {after}")
    assert after not in ("none", ""), (
        "clean covers removed the card's whole box-shadow — the ring is meant "
        "to go back to the default hairline, not take the card's depth with it")
    browser.eval(
        "document.documentElement.setAttribute('data-clean-covers', 'off')")


def test_the_finished_section_holds_what_the_user_finished_and_not_what_the_user_quit(
        browser, app_url):
    """`w3-whats-left`, driven rather than asserted from the CSS.

    The seed carries `beaten`, `completed` AND `abandoned` games on purpose:
    all three leave the pile, and only two of them belong here. A section built
    from `isFinished` (the wider "done with it" question) would look completely
    correct and quietly file every game given up on as an accomplishment.

    It starts on HOME and clicks through, which is not fussiness: on a cold
    load of `#/library` two sidebars race to fill `#nav` — the view's own and
    `ensureSidebarNav()`'s fallback — and the fallback's `goLibrary` ends in
    `location.hash = "#/library"`, which fires nothing when that is already the
    hash. Landing straight on the wall made this probe click a live row and
    measure a page that had not moved.
    """
    url, _ = app_url
    _go(browser, f"{url}/#/", "document.querySelector('#nav .nav-item')")
    _poll(browser, "[...document.querySelectorAll('#sidebar a, #sidebar button')]"
          ".some((x) => /^\\s*Finished/i.test(x.textContent || ''))")
    clicked = browser.eval(
        "(() => {const r = [...document.querySelectorAll("
        "'#sidebar a, #sidebar button')].find("
        "(x) => /^\\s*Finished/i.test(x.textContent || ''));"
        "if (!r) return 'NO ROW'; r.click(); return 'clicked';})()")
    assert clicked == "clicked", "no Finished row in the sidebar"
    _poll(browser, "location.hash === '#/library' && /Finished/.test("
          "(document.querySelector('#lib-title') || {}).textContent || '')"
          " && document.querySelectorAll('#grid .poster').length > 0")
    assert browser.eval("location.hash") == "#/library", (
        "the Finished row did not reach the library wall")
    got = json.loads(browser.eval("""JSON.stringify({
      title: (document.querySelector('#lib-title') || {}).textContent,
      titles: [...document.querySelectorAll('#grid .poster')]
        .map((p) => p.getAttribute('aria-label')),
    })"""))
    assert "Finished" in (got["title"] or ""), (
        f"the wall is not titled Finished — it says {got['title']!r}")
    # the seed: i % 8 == 0 -> beaten, 1 -> completed, 2 -> abandoned, over 24
    beaten = {f"Game {i:02d}" for i in range(24) if i % 8 == 0}
    completed = {f"Game {i:02d}" for i in range(24) if i % 8 == 1}
    quit_on = {f"Game {i:02d}" for i in range(24) if i % 8 == 2}
    shown = set(got["titles"])
    assert shown == beaten | completed, (
        f"Finished shows {sorted(shown)}, expected "
        f"{sorted(beaten | completed)}")
    assert not (shown & quit_on), (
        f"abandoned games are on the Finished wall: {sorted(shown & quit_on)}")


PILE_READY = "document.querySelectorAll('#bl-wall .bl-tile').length >= 8"


def test_the_backlog_can_be_filtered_by_tag(browser, app_url):
    """The typed note on `idea-tag-rings`, which in this project is a change
    request and not approval: *"Make that also be a Filtering Option in the
    Backlog."*

    Driven, because none of what is claimed here is visible in a still frame:
    that the button narrows the wall, that pressing it again gives everything
    back, and — the trap this page has already been bitten by — that clicking
    in one group of `.bl-opt`s does not blank the active option in another.
    """
    url, tag_id = app_url
    _go(browser, f"{url}/#/backlog", PILE_READY)
    _frames(browser, 6)                  # the pile has finished laying out
    before = browser.eval("document.querySelectorAll('#bl-wall .bl-tile').length")
    assert browser.eval("document.querySelectorAll('#bl-tags .bl-opt').length") >= 1, (
        "the Backlog has no tag filter at all — the pile can still only be "
        "ordered, which is exactly what the note asked to change")
    assert browser.eval(
        "!document.querySelector('#bl-tagsep').hidden"), (
        "the tag group's separator is hidden while tags are showing")
    tagged = json.loads(browser.eval(f"""JSON.stringify((() => {{
      const b = document.querySelector('#bl-tags .bl-opt[data-tag="{tag_id}"]');
      if (!b) return null;
      b.click();
      return true;
    }})())"""))
    assert tagged, f"no button for tag {tag_id}"
    _poll(browser, "document.querySelectorAll('#bl-tags .bl-opt.on').length === 1"
          f" && document.querySelectorAll('#bl-wall .bl-tile').length < {before}")
    after = json.loads(browser.eval("""JSON.stringify({
      n: document.querySelectorAll('#bl-wall .bl-tile').length,
      ids: [...document.querySelectorAll('#bl-wall .bl-tile')]
        .map((t) => Number(t.dataset.id)),
      on: document.querySelectorAll('#bl-tags .bl-opt.on').length,
      sortOn: document.querySelectorAll('#bl-sorts .bl-opt.on').length,
    })"""))
    assert after["on"] == 1, "the tag button did not light up"
    assert after["sortOn"] == 1, (
        "picking a tag blanked the active SORT — every group in this bar is "
        "built from .bl-opt and the query that clears them must be scoped "
        "(the mood chips had this exact bug)")
    assert 0 < after["n"] < before, (
        f"the wall went {before} -> {after['n']} tiles; a tag filter that "
        f"changes nothing is not a filter")
    assert all(i % 3 == 1 for i in after["ids"]), (
        f"untagged games survived the tag filter: {after['ids']}")
    browser.eval(
        f"document.querySelector('#bl-tags .bl-opt[data-tag=\"{tag_id}\"]').click()")
    _poll(browser, f"document.querySelectorAll('#bl-wall .bl-tile').length === {before}")
    assert browser.eval(
        "document.querySelectorAll('#bl-wall .bl-tile').length") == before, (
        "pressing the tag again did not give the whole pile back")
