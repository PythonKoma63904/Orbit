"""What the Stats deck and the Backlog DO, measured in real Edge (2026-10-28).

The window-size sweep says where things are. These say how they behave, which
no screenshot of a finished slide can: whether a hover waits for a reveal that
ended seconds ago, whether a loop stops when its slide leaves, whether the ring
on a cover means what it meant a moment ago.

Each case was red against the code it guards before it went green.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the Stats and Backlog behaviour guards DID NOT "
    "RUN. Check by hand: on Stats, hover a card and see it brighten at once; "
    "leave the last slide and come back and see the hours count up again. On "
    "the Backlog, press Clear out and hover a cover: no ring until it is picked."))

TRAILER = "dQw4w9WgXcQ"       # every row the couch seed writes carries this one


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from PIL import Image
    from waitress.server import create_server

    from app import db
    from app.server import create_app
    from tests.test_ui_couch import _seed
    from tests.test_ui_image_resolution import _seed_artwork
    from tests.test_ui_window_sizes import _thicken

    data = tmp_path_factory.mktemp("statsbacklog")
    app = create_app(data)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data)
    _seed_artwork(data)
    _thicken(data)
    # the Large panel's screenshots: only `GET /api/games/<id>` lists these
    conn = db.connect(data / "library.db")
    # one game on two stores, which is one game on the sidebar and on the wall
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id, installed,"
        " added_at, updated_at)"
        " SELECT title, sort_title, 'epic', 'dup-1', 0, added_at, updated_at"
        " FROM games WHERE title = 'Gamma Gate'")
    conn.commit()
    for row in conn.execute("SELECT id FROM games").fetchall():
        shots = data / "media" / "screenshots" / str(row["id"])
        shots.mkdir(parents=True, exist_ok=True)
        Image.linear_gradient("L").resize((640, 360)).convert("RGB").save(
            shots / "1.jpg")
    conn.close()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


def _until(browser, expr, timeout=15.0, why=""):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({expr})"):
                return
        except RuntimeError:
            pass
        time.sleep(0.15)
    pytest.fail(why or f"{expr} never became true")


def _open(browser, url, route, ready, size=(1600, 1000)):
    browser.resize(*size)
    browser.goto(f"{url}/?cb={time.time()}#{route}")
    _until(browser, ready, 25.0, f"{route}: {ready} never became true")
    time.sleep(0.4)


def _slide(browser, cls):
    """Click the rail dot of a chapter, by its class — never by position: the
    deck's order is not its class numbers, and a thin library drops chapters."""
    at = browser.eval(
        "[...document.querySelectorAll('.sx2 .chapter')].findIndex("
        f"(c) => c.classList.contains('{cls}'))")
    assert at >= 0, f"the seed built no {cls} chapter"
    browser.eval(f"document.querySelectorAll('#sx2-rail button')[{at}].click()")
    return at


# ------------------------------------------------------------- the one number

def test_the_deck_and_the_sidebar_count_the_same_library(browser, app_url):
    """"How many games do you have?" has one answer on one screen. The deck said
    66 beside a sidebar of 64 (two hidden rows), and then 64 beside 58 once
    the sidebar began counting merged games: the same game on two stores is one
    game on the wall, the sidebar and now here."""
    _open(browser, app_url, "/stats", "document.querySelector('#sx2-rail button')")
    _until(browser, "[...document.querySelectorAll('.nav-item')].some("
                    "(e) => /all games/i.test(e.textContent) && e.querySelector('.nav-count'))")
    got = json.loads(browser.eval(r"""JSON.stringify({
      deck: +document.querySelector('.sx2 .c0 .sub b').dataset.count,
      sidebar: +[...document.querySelectorAll('.nav-item')]
        .find((e) => /all games/i.test(e.textContent))
        .querySelector('.nav-count').textContent,
      finale: document.querySelector('.sx2 .c7 .identity').textContent })"""))
    assert got["deck"] == got["sidebar"], got
    assert got["finale"].startswith(f"{got['deck']} games"), got


# ---------------------------------------------------------------- the #1 slide

STAT_CELLS = r"""JSON.stringify([...document.querySelectorAll('.sx2 .c1 .hgstats .s')]
  .map((s) => {
    const b = s.querySelector('b'), label = s.querySelector('span');
    // a zero-size inline-block sits ON the baseline, which is what the eye
    // lines up; the boxes of two different font sizes never agree
    let mark = b.querySelector('.__bl');
    if (!mark) {
      mark = document.createElement('i');
      mark.className = '__bl';
      mark.style.cssText = 'display:inline-block;width:0;height:0;vertical-align:baseline';
      b.appendChild(mark);
    }
    return { base: mark.getBoundingClientRect().top,
             top: label.getBoundingClientRect().top };
  }))"""


@pytest.mark.parametrize("size", [(1920, 1080), (3840, 2160)],
                         ids=lambda s: f"{s[0]}x{s[1]}")
def test_the_three_figures_under_the_box_art_sit_on_one_line(browser, app_url, size):
    """"N ago" prints smaller than its neighbours, and an inline's line box is
    as tall as its own font — so it sat 12-16px higher, with its label riding up
    beside the other two (seen in a real 3840x2160 screenshot)."""
    _open(browser, app_url, "/stats", "document.querySelector('#sx2-rail button')",
          size)
    _slide(browser, "c1")
    _until(browser, "document.querySelector('.sx2 .c1').classList.contains('show')")
    time.sleep(1.2)
    cells = json.loads(browser.eval(STAT_CELLS))
    assert len(cells) == 3, cells
    bases = [c["base"] for c in cells]
    tops = [c["top"] for c in cells]
    assert max(bases) - min(bases) <= 1, f"the values do not share a baseline: {cells}"
    assert max(tops) - min(tops) <= 1, f"the labels do not share a top: {cells}"


# ------------------------------------------------------- hover vs. the reveals

def test_a_cards_hover_does_not_wait_for_the_reveal(browser, app_url):
    """The reveal used to be `transition: .8s` plus a stagger on the same
    elements that carry the hover: no property list means `all`, and the rule
    out-ranked every card's own transition, so a hovered card sat still for up
    to .76s and then took .8s to brighten — seconds after the reveal ended."""
    _open(browser, app_url, "/stats", "document.querySelector('#sx2-rail button')")
    _slide(browser, "c3")
    _until(browser, "document.querySelector('.sx2 .c3').classList.contains('show')")
    time.sleep(1.8)                                # the whole stagger has played
    cards = json.loads(browser.eval(r"""JSON.stringify(
      [...document.querySelectorAll('.sx2 .c3 .gcard, .sx2 .c3 .fposter')].map((e) => {
        const c = getComputedStyle(e);
        return { what: e.className, props: c.transitionProperty,
                 delays: c.transitionDelay, reveal: +c.opacity };
      }))"""))
    assert len(cards) >= 5, cards
    for c in cards:
        assert c["reveal"] == 1, f"the slide has not finished revealing: {c}"
        assert "all" not in c["props"].split(", "), (
            f"this card's transition is the reveal's, not its own: {c}")
        assert all(d in ("0s", "0ms") for d in c["delays"].split(", ")), (
            f"a hover on this card waits for a stagger that is long over: {c}")


def test_a_fanned_card_brightens_at_once_though_it_was_dealt_late(browser, app_url):
    """The fan's deal-in waits ~2s on purpose; the hover brighten must not."""
    _open(browser, app_url, "/stats", "document.querySelector('#sx2-rail button')")
    _slide(browser, "c7")
    _until(browser, "document.querySelector('.sx2 .c7').classList.contains('show')")
    time.sleep(0.2)
    timing = json.loads(browser.eval(r"""JSON.stringify((() => {
      const c = getComputedStyle(document.querySelector('.sx2 .c7 .fw .fc'));
      const props = c.transitionProperty.split(', ');
      const delays = c.transitionDelay.split(', ');
      return Object.fromEntries(props.map((p, i) => [p, delays[i % delays.length]]));
    })())"""))
    assert timing.get("filter") in ("0s", "0ms"), timing
    assert float(timing["transform"].rstrip("s")) > 0, (
        f"the deal-in lost its stagger: {timing}")


# ------------------------------------------------------------------ the finale

def test_the_finale_stops_when_it_leaves_and_plays_again_when_it_returns(
        browser, app_url):
    """One start per render, no stop: 40 embers a frame on a canvas nobody could
    see for as long as you stayed on any other slide, and a second visit found
    the hours already counted — the one slide `disarm()` cannot re-arm, because
    its count and its embers are script, not CSS."""
    _open(browser, app_url, "/stats", "document.querySelector('#sx2-rail button')")
    browser.eval("""(() => {
      const raf = window.requestAnimationFrame.bind(window);
      window.__rafs = 0;
      window.requestAnimationFrame = (f) => { window.__rafs++; return raf(f); };
    })()""")
    rate = lambda: browser.eval("""(async () => {
      const from = window.__rafs;
      await new Promise((r) => setTimeout(r, 500));
      return window.__rafs - from;
    })()""", await_promise=True)

    _slide(browser, "c7")
    _until(browser, "document.querySelector('.sx2 .c7').classList.contains('show')")
    time.sleep(0.4)
    running = rate()
    assert running >= 5, f"the ember loop never ran ({running} frames in .5s)"
    want = browser.eval("document.querySelector('.sx2 .c7 .num').dataset.count")
    _until(browser, "document.querySelector('.sx2 .c7 .num').classList.contains('pop')",
           8.0, "the count never finished")

    _slide(browser, "c5")
    time.sleep(2.0)                     # that slide's own count-up has finished
    left = rate()
    assert left * 4 < running, (
        f"the finale is still drawing off-screen: {left} frames in .5s, "
        f"against {running} while it was on screen")

    _slide(browser, "c7")
    got = json.loads(browser.eval("""(async () => {
      const raf = () => new Promise((r) => requestAnimationFrame(r));
      await raf(); await raf();
      const n = document.querySelector('.sx2 .c7 .num');
      return JSON.stringify({ text: n.textContent, pop: n.classList.contains('pop') });
    })()""", await_promise=True))
    assert got == {"text": "0", "pop": False}, (
        f"coming back to the finale found it already counted: {got}")
    _until(browser, "document.querySelector('.sx2 .c7 .num').classList.contains('pop')",
           8.0, "the count never ran again")
    shown = browser.eval(
        "document.querySelector('.sx2 .c7 .num').textContent.replace(/\\D/g, '')")
    assert shown == want, (shown, want)
    assert rate() >= 5, "the embers did not come back with the slide"
    assert browser.eval("JSON.stringify(window.__errs || [])") == "[]"


def test_watch_again_plays_the_whole_story_from_the_start(browser, app_url):
    """QA r31 P08: "Watch again" on the finale replayed only
    the finale's own reveal and left you on the last slide. It plays the whole
    deck again from the intro, as Auto-play does once it reaches the end."""
    _open(browser, app_url, "/stats", "document.querySelector('#sx2-rail button')")
    _slide(browser, "c7")
    _until(browser, "document.querySelector('.sx2 .c7').classList.contains('active')")
    browser.eval("document.querySelector('.sx2 .c7 .replay7').click()")
    _until(browser, "document.querySelector('.sx2 .chapter.active')"
                    " === document.querySelector('.sx2 .chapter')", 5.0,
           "Watch again did not go back to the first slide")
    assert browser.eval("document.getElementById('sx2-autotxt').textContent") == "Pause",         "Watch again went back to the start but does not play the story"


@pytest.mark.parametrize("size", [(800, 600), (1024, 720)], ids=lambda s: f"{s[0]}x{s[1]}")
def test_a_footer_figure_never_breaks_onto_two_lines(browser, app_url, size):
    """QA r31 P08. At 800x600 "3 h 41 min" printed as "3 h 41 / min", a figure
    twice the height of its neighbours ("Strategy + Action" and "Lantern Drift · 88"
    did the same)."""
    _open(browser, app_url, "/stats", "document.querySelector('#sx2-rail button')", size)
    tall = json.loads(browser.eval("""JSON.stringify([...document.querySelectorAll('.sx2 .fstat b')]
      .filter((b) => b.getClientRects().length > 1
                  || b.getBoundingClientRect().height > parseFloat(getComputedStyle(b).fontSize) * 1.4)
      .map((b) => b.textContent))"""))
    assert tall == [], f"footer figures wrap at {size}: {tall}"


# ----------------------------------------------------------------- the Backlog

def _mouse(browser, x, y):
    browser.ws.call("Input.dispatchMouseEvent",
                    {"type": "mouseMoved", "x": x, "y": y})


RINGS = r"""JSON.stringify([...document.querySelectorAll('.bl-tile')].map((e) => {
  const c = getComputedStyle(e);
  return { id: +e.dataset.id, picked: e.classList.contains('picked'),
           outline: c.outlineStyle !== 'none',
           ring: / 0px 0px 0px 2px/.test(c.boxShadow) };
}).filter((t) => t.outline || t.ring))"""


def test_while_picking_the_ring_on_a_cover_means_picked(browser, app_url):
    """`.staged` is the very outline a PICKED cover wears, and hovering stages:
    in the middle of a bulk "Not for me" the cover under the pointer looked
    selected, and the hero's cover wore a second ring beside it."""
    _open(browser, app_url, "/backlog", "document.querySelectorAll('.bl-tile').length > 3")
    assert json.loads(browser.eval(RINGS)), "outside the mode the hero's cover is ringed"
    browser.eval("document.querySelector('#bl-amnesty').click()")
    box = json.loads(browser.eval(r"""JSON.stringify((() => {
      const r = document.querySelectorAll('.bl-tile')[2].getBoundingClientRect();
      return { x: r.left + r.width / 2, y: r.top + r.height / 2 };
    })())"""))
    _mouse(browser, box["x"], box["y"])
    time.sleep(0.5)                                # past the 180ms dwell
    assert json.loads(browser.eval(RINGS)) == [], (
        "a cover nobody has picked is wearing the picked ring")

    browser.eval("document.querySelectorAll('.bl-tile')[1].click()")
    rings = json.loads(browser.eval(RINGS))
    assert [r["picked"] for r in rings] == [True], rings
    browser.eval("document.querySelector('[data-amn=\"off\"]').click()")
    assert json.loads(browser.eval(RINGS)), "the hero's cover lost its ring for good"


FIT = """document.querySelector('[data-zoom="all"]').click()"""
LARGE = """document.querySelector('[data-zoom="read"]').click()"""
TILE_W = ("getComputedStyle(document.querySelector('.bl-wall'))"
          ".getPropertyValue('--bl-tile-w')")


def test_fit_all_fits_a_small_pile_too(browser, app_url):
    """24 games or fewer were answered with a fixed size before the mode was
    even asked about: a small pile on a small window ran off the bottom of a
    view whose one promise is "every game on one screen"."""
    _open(browser, app_url, "/backlog",
          "document.querySelectorAll('.bl-tile').length > 3", (1024, 768))
    n = browser.eval("document.querySelectorAll('.bl-tile').length")
    assert n <= 24, f"this case is about a small pile, the seed gave {n}"
    browser.eval(FIT)
    time.sleep(0.9)
    over = browser.eval(r"""(() => {
      const last = [...document.querySelectorAll('.bl-tile')].pop();
      return Math.round(last.getBoundingClientRect().bottom - innerHeight);
    })()""")
    assert over <= 0, f"the last row of Fit all ends {over}px below the window"


@pytest.fixture(scope="module")
def big_pile_url(tmp_path_factory):
    """A real-sized pile: tall enough in Large that the page really scrolls,
    which is the only state in which the bug below can exist. Eight tiles
    cannot show it — a guard on that seed stayed green with the fix removed."""
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app

    data = tmp_path_factory.mktemp("bigpile")
    app = create_app(data)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    config.save_settings(data, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data / "library.db")
    for i in range(260):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id, owned,"
            " installed, igdb_id, completion_status, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, 1, ?, 'unset',"
            " '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
            (f"Pile {i:03d}", f"pile {i:03d}", f"p{i}", 500 + i))
    conn.commit()
    conn.close()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


def test_fit_all_does_not_depend_on_the_scroll_position(browser, big_pile_url):
    """The room under the hero was measured from wherever the page happened to
    be scrolled to. Pressing Fit all from far down a Large wall put the wall's
    top above the window, the "room" came out as more than the window has, and
    the covers were sized for a screen that does not exist — one button, two
    sizes, and the one you got depended on where you had been reading."""
    _open(browser, big_pile_url, "/backlog",
          "document.querySelectorAll('.bl-tile').length > 200", (1280, 800))
    browser.eval(LARGE)
    time.sleep(0.5)
    browser.eval("document.getElementById('view').scrollTop = 99999")
    assert browser.eval("document.getElementById('view').scrollTop") > 300, (
        "the Large wall has to be tall here, or there is no scroll to depend on")
    browser.eval(FIT)
    time.sleep(1.0)
    from_below = browser.eval(TILE_W)

    browser.eval(LARGE)
    time.sleep(0.5)
    browser.eval("document.getElementById('view').scrollTop = 0")
    browser.eval(FIT)
    time.sleep(1.0)
    assert browser.eval(TILE_W) == from_below


def test_taking_a_game_off_leaves_the_amnesty_selection(browser, app_url):
    """It stayed counted — "1 selected" for a game already gone, and a bulk
    verdict would then have written over the one just recorded."""
    _open(browser, app_url, "/backlog", "document.querySelectorAll('.bl-tile').length > 3")
    browser.eval("document.querySelector('#bl-amnesty').click()")
    title = browser.eval("document.querySelector('.bl-tile.staged, .bl-tile')"
                         ".getAttribute('aria-label')")
    hero = browser.eval("document.querySelector('#bl-offbtn').parentElement.textContent")
    tile = browser.eval(r"""(() => {
      const t = [...document.querySelectorAll('.bl-tile')].find(
        (e) => document.querySelector('#bl-offbtn').parentElement.textContent
          .startsWith(e.getAttribute('aria-label')));
      t.click();
      return t.getAttribute('aria-label');
    })()""")
    assert tile, (title, hero)
    assert browser.eval("document.querySelector('#bulk-bar .bulk-count').textContent") \
        == "1 selected"
    browser.eval("document.querySelector('#bl-offbtn').click()")
    _until(browser, "document.querySelector('#app-dialog [data-v=\"abandoned\"]')")
    browser.eval("document.querySelector('#app-dialog [data-v=\"abandoned\"]').click()")
    _until(browser, "document.querySelector('#bulk-bar .bulk-count').textContent"
                    " === '0 selected'", 6.0,
           "the game left the pile and stayed in the selection")


def test_the_large_panel_has_its_trailer_and_its_screenshots(browser, app_url):
    """`videos` is a list of YouTube ids, so `.video_id` read off a string left
    every trailer link blank, and `/api/games` rows carry no screenshots at all:
    the strip this panel was built around could never once appear."""
    _open(browser, app_url, "/backlog", "document.querySelectorAll('.bl-tile').length > 3")
    browser.eval("document.querySelector('[data-zoom=\"read\"]').click()")
    _until(browser, "document.querySelector('#bl-readpanel .brp-trailer')")
    assert browser.eval("document.querySelector('.brp-trailer').dataset.vid") == TRAILER
    _until(browser, "document.querySelectorAll('.brp-shots img').length > 0", 8.0,
           "the Large panel never showed a screenshot")
    assert browser.eval("getComputedStyle(document.querySelector('.brp-shots')).display") \
        != "none"
    assert browser.eval("JSON.stringify(window.__errs || [])") == "[]"


HEADING = "document.querySelector('.bl-head h2').textContent.trim()"


def test_a_mood_puts_the_count_in_the_heading_and_clearing_it_takes_it_away(
        browser, app_url):
    """The approved idea (qa30-backlog-count): after picking a mood or a tag,
    the heading says how many games are left — "The pile · 12 games" — and
    the count is the wall's, not the sidebar's whole-pile total."""
    _open(browser, app_url, "/backlog", "document.querySelectorAll('.bl-tile').length > 3")
    assert browser.eval(HEADING) == "The pile", "no number until something narrows it"
    moods = browser.eval("[...document.querySelectorAll('#bl-moods [data-mood]')]"
                         ".map((b) => b.dataset.mood).join(' ')").split()
    seen = set()
    for m in moods:
        browser.eval(f"document.querySelector('#bl-moods [data-mood=\"{m}\"]').click()")
        time.sleep(0.2)
        n = browser.eval("document.querySelectorAll('#bl-wall .bl-tile').length")
        seen.add(n)
        want = f"The pile · {n} game" + ("" if n == 1 else "s")
        assert browser.eval(HEADING) == want, (m, n)
        browser.eval(f"document.querySelector('#bl-moods [data-mood=\"{m}\"]').click()")
        time.sleep(0.2)
        assert browser.eval(HEADING) == "The pile", f"{m} off left the number behind"
    assert any(n > 0 for n in seen), "the seed narrowed every mood to nothing"
