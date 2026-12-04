"""The achievement hover card, DRIVEN — a static screenshot cannot show it.

The request: "a pop up / hover up that shows name, what to do if you did it,
when, how many % of others also have it". All four of those only exist while
the pointer is on a 56px tile, so this drives a real pointer over CDP rather
than photographing the resting page: forcing the layer visible with an
injected `opacity: 1` would measure the RESTING geometry and miss every
hover-only rule (docs/testing.md).

What it pins, and why each line is here:
  * every achievement gets a tile — the grid was capped at 60, which silently
    threw away 77 of Terraria's 137 while the heading above kept counting
    all of them,
  * the card carries all four fields, with the date read as a unix SECOND,
  * a HIDDEN achievement says so instead of leaving a blank gap where the
    instruction should be (Steam withholds the description until you unlock
    it — hundreds of Lantern Drift's locked entries),
  * no rarity is a missing line, never "0%",
  * the card clears its tile, stays inside the window, never traps the
    pointer, and carries exactly ONE lit effect,
  * keyboard opens it and Escape closes it.

Skips loudly without Edge, like the other nets.
"""
import json
import socket
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the achievement card net DID NOT RUN. Check "
    "by hand before trusting this build: open a game with achievements, "
    "hover one of the small square icons, and confirm a card appears just "
    "above it showing the name, what you did to get it, the date, and a line "
    "like '54% of players have this' — and that a locked hidden one says "
    "Steam won't say what it is rather than showing an empty gap."))

TOTAL = 80          # more than the 60 the grid used to cap at
OFF_THIS_PC = []    # hosts the server tried to look up; must stay empty


def _snapshot():
    """One game's list, built to hold every case the card has to survive."""
    items = []
    for i in range(TOTAL):
        it = {"api_name": f"ACH{i}", "name": f"Achievement {i}",
              "desc": f"Do the thing numbered {i}.",
              "icon": "", "unlocked": i < 30,
              "unlocked_at": 1600000000 if i < 30 else None}
        if i != 7:                       # 7 is the "Steam told us nothing" one
            it["rarity"] = 74.1 if i else 0.04
        if i in (5, 40):                 # hidden: Steam withholds the text
            it["desc"] = ""
        items.append(it)
    return {"total": TOTAL, "unlocked": 30, "items": items}


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app

    data = tmp_path_factory.mktemp("achcard")
    config.save_settings(data, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    # The two the app never registers, so the loop above cannot see them; each
    # falls back to the real site when unset.
    app.config["NEWS_HISTORY_FETCHER"] = lambda *a, **k: []
    app.config["PCGW_GETTER"] = lambda url: {}
    conn = db.connect(app.config["DB_PATH"])
    conn.execute("INSERT INTO games (title, sort_title, provider,"
                 " provider_game_id, owned, installed, added_at, updated_at)"
                 " VALUES ('Hover Test', 'hover test', 'steam', '620', 1, 1,"
                 " '2026-01-01', '2026-01-01')")
    gid = conn.execute("SELECT id FROM games").fetchone()["id"]
    conn.execute("INSERT INTO achievements_cache (game_id, json, fetched_at)"
                 " VALUES (?, ?, ?)",
                 (gid, json.dumps(_snapshot()),
                  __import__("datetime").datetime.now(
                      __import__("datetime").timezone.utc).isoformat()))
    conn.commit()
    conn.close()

    # A live reply lands whenever the internet pleases, grows a section above
    # the grid and moves the tiles out from under the pointer (that was the
    # "no card appeared" flake). So: no lookup leaves this PC, and it is told.
    real_lookup = socket.getaddrinfo

    def local_only(host, *args, **kwargs):
        if host not in ("127.0.0.1", "localhost", None):
            OFF_THIS_PC.append(host)
            raise OSError(f"this net stays on this PC: {host}")
        return real_lookup(host, *args, **kwargs)

    socket.getaddrinfo = local_only
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}", gid
    server.close()
    socket.getaddrinfo = real_lookup


@pytest.fixture(scope="module")
def page(app_url):
    url, gid = app_url
    b = Browser(EDGE)
    b.goto(f"{url}/?t={int(time.time() * 1000)}#/game/{gid}")
    for _ in range(80):
        if b.eval("document.querySelectorAll('.ach-item').length"):
            break
        time.sleep(0.25)
    _tile_still(b, 0)                    # trailing renders have landed
    yield b
    b.close()


_SHOWN = """JSON.stringify((() => {
      const c = document.querySelector('.hcard');
      if (!c || getComputedStyle(c).display === 'none') return {shown: false};
      const r = c.getBoundingClientRect();
      const cs = getComputedStyle(c);
      return {shown: true, text: c.innerText,
              title: (c.querySelector('.hcard-title') || {}).textContent,
              rows: c.querySelectorAll('.hcard-row').length,
              rect: {l: r.left, t: r.top, r: r.right, b: r.bottom},
              clipped: c.scrollHeight > c.clientHeight
                       || c.scrollWidth > c.clientWidth,
              pointerEvents: cs.pointerEvents, shadow: cs.boxShadow};
    })())"""


def _poll(b, expr, timeout=10.0):
    """Wait for a JS boolean; on timeout just return, so the assertion that
    follows reports the real state with its own message."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        if b.eval(expr):
            return True
        time.sleep(0.1)
    return False


def _tile_still(b, index, frames=4):
    """Resolve once the tile's box has not moved for `frames` animation frames
    (smooth scrolling and late renders both move it; the old fixed 0.4 s was a
    guess at how long they take)."""
    b.eval(
        "new Promise((res) => { const el = document.querySelectorAll("
        f"'.ach-item')[{index}]; let last = '', same = 0;"
        " const cap = setTimeout(res, 4000);"
        " const f = () => { const r = el.getBoundingClientRect();"
        "   const k = [r.left, r.top, r.width, r.height].join();"
        f"   same = k === last ? same + 1 : 0; last = k;"
        f"   if (same >= {frames}) {{ clearTimeout(cap); res(); }}"
        "   else requestAnimationFrame(f); };"
        " requestAnimationFrame(f); })", await_promise=True)


def _hover(b, index, timeout=10.0):
    """Put the REAL pointer on that tile and wait for THIS tile's card.

    The old version slept 0.4 + 0.1 + 0.9 s and then read whatever `.hcard`
    held; it failed once under load because the 400 ms dwell had not elapsed
    (or the previous tile's card was still the one on screen). Now: the tile
    must stand still, and the card must be visible AND titled with this tile's
    own achievement, polled up to `timeout` s.

    The pointer ENTERS AGAIN every couple of seconds until the card is there.
    One move was not enough: any scroll hides an open card (hover-card.js) and
    a parked pointer sends no further event to bring it back, so one late
    scroll under a loaded machine left ten seconds of polling an empty page
    (round 25, with other Edge windows running beside the suite). A person
    nudges the mouse; so does this."""
    b.eval(f"document.querySelectorAll('.ach-item')[{index}]"
           ".scrollIntoView({block:'center'})")
    want = "Achievement " + b.eval(
        f"document.querySelectorAll('.ach-item')[{index}].dataset.name"
    ).removeprefix("ACH")
    deadline = time.time() + timeout
    got = {"shown": False}
    while time.time() < deadline:
        _tile_still(b, index)            # the scroll event closes an open card
        box = b.eval(f"""(() => {{
          const r = document.querySelectorAll('.ach-item')[{index}]
            .getBoundingClientRect();
          return {{x: r.left + r.width / 2, y: r.top + r.height / 2}};
        }})()""")
        # Park it off the grid first: a move to coordinates the pointer already
        # occupies is a no-op, and scrollIntoView lands every tile on the same y.
        b.ws.call("Input.dispatchMouseEvent",
                  {"type": "mouseMoved", "x": 5, "y": 5, "button": "none"})
        b.ws.call("Input.dispatchMouseEvent",
                  {"type": "mouseMoved", "x": box["x"], "y": box["y"],
                   "button": "none"})
        nudge = min(deadline, time.time() + 2.5)
        while time.time() < nudge:
            got = json.loads(b.eval(_SHOWN))
            if got["shown"] and (got.get("title") or "").strip() == want:
                return got
            time.sleep(0.1)
    # Say WHAT was under the pointer and where the tile was, so a failure is a
    # diagnosis and not just "no card".
    got["under"] = b.eval(f"""(() => {{
      const e = document.elementFromPoint({box['x']}, {box['y']});
      const t = document.querySelectorAll('.ach-item')[{index}].getBoundingClientRect();
      return (e ? e.tagName + '.' + e.className : 'nothing') + ' | tile ' + [t.left, t.top, t.width, t.height].map(Math.round)
        + ' | scrollY ' + Math.round((document.getElementById('view') || {{}}).scrollTop || 0)
        + ' | hcard ' + (document.querySelector('.hcard') ? getComputedStyle(document.querySelector('.hcard')).display : 'none');
    }})()""")
    return got                           # shown=False / wrong card: the test says so


def _tile_rect(b, index):
    return json.loads(b.eval(
        f"""JSON.stringify((() => {{
          const r = document.querySelectorAll('.ach-item')[{index}]
            .getBoundingClientRect();
          return {{l: r.left, t: r.top, r: r.right, b: r.bottom}};
        }})())"""))


def test_every_achievement_gets_a_tile(page):
    """The grid was `.slice(0, 60)`. Terraria has 137 and Lantern Drift
    several hundred, in schema order — so WHICH sixty survived was arbitrary, and
    the heading kept counting all of them. Losing achievements off the end of
    a list is a bug, not a display choice."""
    assert page.eval("document.querySelectorAll('.ach-item').length") == TOTAL
    assert "30 / 80" in page.eval("document.querySelector('#ach-count')"
                                  ".textContent")


def test_the_card_carries_all_four_things_the_user_asked_for(page):
    got = _hover(page, 2)
    assert got["shown"], f"no card appeared after the hover-hold: {got}"
    text = got["text"]
    assert "Achievement 2" in text, text                    # name
    assert "Do the thing numbered 2." in text, text         # what to do
    assert "Unlocked 13 Sep 2020" in text, text             # when, as a DATE
    assert "74% of players have this" in text, text         # how rare


def test_a_hidden_achievement_says_so_rather_than_leaving_a_gap(page):
    """Steam withholds a hidden achievement's description until it is
    unlocked, so "what to do" is genuinely unavailable for some of them. A
    card with a blank gap where the instruction should be is worse than one
    that says something honest."""
    got = _hover(page, 40)
    assert got["shown"]
    assert "Steam won't say what this one is" in got["text"], got["text"]


def test_no_rarity_is_a_missing_line_never_a_zero(page):
    """A game orbit has no Steam appid for gets no percentages at all, and
    `0%` reads as a real (very wrong) number rather than as 'unknown'."""
    got = _hover(page, 7)
    assert got["shown"]
    assert "of players have this" not in got["text"], got["text"]
    # …while a genuinely brutal one, which Steam reports as "0.0", says so in
    # words instead of printing 0%.
    first = _hover(page, 0)
    assert "Under 0.1% of players have this" in first["text"], first["text"]


def test_the_card_clears_its_tile_and_stays_in_the_window(page):
    """Overlaps? clipped? misaligned? — answered, not glanced at."""
    for index in (0, 2, 79):
        got = _hover(page, index)
        assert got["shown"], index
        tile = _tile_rect(page, index)
        r = got["rect"]
        clear = r["b"] <= tile["t"] or r["t"] >= tile["b"]
        assert clear, f"tile {index}: the card sits on the tile it describes"
        assert not got["clipped"], f"tile {index}: the card clips its own text"
        assert r["l"] >= 0 and r["t"] >= 0, f"tile {index}: card left the window"
        assert r["r"] <= page.eval("innerWidth"), f"tile {index}: card overhangs"


def test_the_card_never_traps_the_pointer_and_carries_one_lit_effect(page):
    """One token per effect, never two lit ones on one element. A
    card floating over a dark page is exactly where a second shadow gets
    stacked under a glow — that is what washed the game titles lavender in
    round 9. And on the black theme the shadow has to be made of
    LIGHT, so this asserts the SHAPE (one shadow, and not a black one), never
    a size, which would encode one person's taste."""
    got = _hover(page, 2)
    assert got["pointerEvents"] == "none", "the card would block the next tile"
    assert got["shadow"] and got["shadow"] != "none", "no depth at all"
    # The elevation TOKEN and nothing beside it. Compared against a probe
    # element carrying `var(--shadow-3)` rather than against a literal, so the
    # check survives the token being retuned but still trips the moment a
    # second effect is stacked on the card.
    assert got["shadow"] == page.eval("""(() => {
      const p = document.createElement('div');
      p.style.boxShadow = 'var(--shadow-3)';
      document.body.append(p);
      const v = getComputedStyle(p).boxShadow; p.remove(); return v;
    })()"""), f"something is stacked under --shadow-3: {got['shadow']}"
    # …and on the pure-black theme that shadow has to be made of LIGHT:
    # `#0006` on `#000` paints literally nothing.
    oled = page.eval("""(() => {
      const was = document.documentElement.dataset.theme;
      document.documentElement.dataset.theme = 'oled';
      const p = document.createElement('div');
      p.className = 'hcard'; document.body.append(p);
      const v = getComputedStyle(p).boxShadow; p.remove();
      if (was) document.documentElement.dataset.theme = was;
      else delete document.documentElement.dataset.theme;
      return v;
    })()""")
    assert "rgba(0, 0, 0" not in oled, (
        f"a black shadow on the black theme paints nothing: {oled}")


def test_the_keyboard_reaches_it_and_escape_closes_it(page):
    page.eval("document.querySelectorAll('.ach-item')[3]"
              ".scrollIntoView({block:'center'})")
    _tile_still(page, 3)
    page.eval("document.querySelectorAll('.ach-item')[3].focus()")
    _poll(page, "(() => { const c = document.querySelector('.hcard');"
          " return !!c && getComputedStyle(c).display !== 'none'; })()")
    # Computed style, never the attribute. Asserting `.hidden` made
    # this vacuous: a mutation setting `opacity: 0` on focusin — a card totally
    # invisible to a keyboard user — left all nine tests in this file green
    # (proved, round 23), while the file's own `_hover()` helper had it right.
    assert page.eval(
        "(() => { const c = document.querySelector('.hcard');"
        " const s = getComputedStyle(c);"
        " return s.display !== 'none' && s.visibility !== 'hidden'"
        "        && parseFloat(s.opacity) > 0.05"
        "        && c.getBoundingClientRect().height > 4; })()"), (
        "a keyboard user never sees the card — it is in the DOM but not painted")
    for kind in ("keyDown", "keyUp"):
        page.ws.call("Input.dispatchKeyEvent",
                     {"type": kind, "key": "Escape", "code": "Escape",
                      "windowsVirtualKeyCode": 27})
    _poll(page, "(() => { const c = document.querySelector('.hcard');"
          " if (!c) return true; const s = getComputedStyle(c);"
          " return s.display === 'none' || parseFloat(s.opacity) < 0.05; })()")
    assert page.eval(
        "(() => { const c = document.querySelector('.hcard');"
        " if (!c) return true;"
        " const s = getComputedStyle(c);"
        " return s.display === 'none' || parseFloat(s.opacity) < 0.05; })()"), (
        "Escape left the card on screen")


def test_the_page_asks_nothing_of_the_internet(page):
    assert OFF_THIS_PC == [], (
        f"unstubbed lookups, which make the hover tests a race: {OFF_THIS_PC}")


def test_the_page_still_has_no_js_errors(page):
    assert page.eval("window.__errs || []") == []


def test_no_tooltip_is_clipped_by_its_own_element(page):
    """No `[data-tip]` draws its own bubble any more — they all go through the
    one card that cannot be clipped.

    The history is the point. A `::after` is a child of its element, so any
    ancestor with a hidden overflow clips it — and almost every card in this
    app is `overflow: hidden` for its rounded corners. Round 13 wrote the rule
    and a guard that checked the element but not its ancestors. Round 16
    widened the guard, found the library, and fixed **only the library** —
    leaving Home, the wishlist, the store, collections and the game page still
    cutting their labels in half. The report came back: "Still gets cut off".

    So the invariant is no longer "is this one clipped", which has to be asked
    per surface and was answered wrong twice. It is: **nothing renders a
    `::after` bubble at all.** One code path, nothing to clip, nothing to
    forget on the next screen someone adds.
    """
    import json
    painting = json.loads(page.eval("""JSON.stringify(
      [...document.querySelectorAll('[data-tip]')]
        .filter((e) => {
          const c = getComputedStyle(e, '::after').content;
          return c && c !== 'none' && c !== 'normal';
        })
        .map((e) => (e.tagName + '.' + e.className).slice(0, 60)))"""))
    assert painting == [], (
        "these still draw a CSS tooltip bubble, which their card will clip — "
        f"every [data-tip] goes through attachTipCard now: {painting}")
