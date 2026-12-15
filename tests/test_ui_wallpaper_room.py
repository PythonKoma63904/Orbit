"""The Wallpaper room (r25-wp-room), driven in a real engine.

The approved concept: "A page of its own: your two screens drawn to scale on
top, a wall of every banner you own underneath. Drag a picture onto a screen.
Drop it in the gap between them and it covers both screens as one scene."
Catch: "Dragging needs a mouse. Couch mode would get a simple 'set on screen
1 / 2' instead."

The desktop is tests/wallpaper_fake.FakeDesktop laid out like a real desk
(4K at 150% left + 1440p at 100% right) — the real one would change the
wallpaper of the PC running the suite. Every set asserts WHICH screen changed.
What is pinned:

* the page is a footer link in the sidebar, lit while it is on screen;
* the wall holds only games with a picture, and its filters are the counts;
* a real mouse DRAG onto the right screen sets that screen; onto the ring
  round the screens sets both; the click path (picture, then screen) and the keyboard path
  (Enter, Enter) set the screen that was chosen and nothing else;
* after a set, the screen says what is on it now;
* the desk fits, to scale, at every window width and height, with the wall
  still on screen below it;
* couch's Quick menu sets a screen for the game under the focus.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_ui_shell_infra import _go, _js, _key, _until
from tests.wallpaper_fake import SIDE, BIG, FakeDesktop

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the Wallpaper room net DID NOT RUN. Check by "
    "hand: open Wallpaper in the sidebar — two screens the same size on top, "
    "banners below; drag one onto the right screen (only that one changes), "
    "drag one into the space round both (both change); click a banner then a "
    "screen; in couch mode, Menu -> Set <game> as wallpaper -> On screen 2."))

TITLES = ["Terraria", "Factorio", "Pocket Comet", "Clockwork Captain", "Balatro", "Hades",
          "Celeste", "Dead Cells", "Hollow Knight", "Outer Wilds", "Stardew",
          "Tunic", "Inscryption", "Lantern Drift"]


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from PIL import Image
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app

    data = tmp_path_factory.mktemp("wallpaper-room")
    config.save_settings(data, {**config.DEFAULT_SETTINGS, "onboarded": True})
    from tests.test_ui_couch import pin_guide
    pin_guide(data)
    bg = data / "media" / "backgrounds"
    bg.mkdir(parents=True)
    for i in range(len(TITLES)):
        im = Image.new("RGB", (3840, 1240), (30 + i * 12, 40, 120 - i * 5))
        im.paste((240, 170, 60), (0, 700, 3840, 760))
        im.save(bg / f"{i}.png")
    app = create_app(data)
    conn = db.connect(data / "library.db")
    ids = {}
    for i, title in enumerate(TITLES + ["No Art Yet"]):
        art = f"backgrounds/{i}.png" if title != "No Art Yet" else None
        cur = conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, background_path, favorite, total_playtime_secs,"
            " last_played_at, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, 1, ?, ?, ?, ?, '2026-01-01', '2026-01-01')",
            (title, title.lower(), title, art, 1 if i in (2, 5) else 0,
             (20 - i) * 3600 if i < 10 else 0,
             f"2026-11-{10 + i:02d}T20:00:00" if i < 6 else None))
        ids[title] = cur.lastrowid
    conn.commit()
    conn.close()
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    desk = FakeDesktop()
    app.config["WALLPAPER_DESKTOP"] = desk
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    b = Browser(EDGE)
    yield {"url": f"http://127.0.0.1:{server.effective_port}", "b": b,
           "desk": desk, "ids": ids}
    b.close()
    server.close()


READY = ("document.querySelector('.wpr-screen')?.style.width"
         " && document.querySelectorAll('.wpr-tile').length")


# The router swaps pages under a View Transition, and while one runs its
# pseudo-elements cover the window and take every pointer event — a drag sent
# then reaches <html>, not the tile. Wait until the page under the pointer is
# the page.
HIT = ("(() => { const t = document.querySelector('.wpr-tile');"
       " if (!t) return false; const r = t.getBoundingClientRect();"
       " return document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2)"
       "?.closest('.wpr-tile') === t; })()")


def _room(env, w=1600, h=900):
    b = env["b"]
    b.resize(w, h)
    _go(b, f"{env['url']}/#/wallpaper", READY)
    _until(b, HIT)
    env["desk"].calls.clear()
    return b


def _box(b, sel, i=0):
    return _js(b, f"const r = document.querySelectorAll({json.dumps(sel)})[{i}]"
                  ".getBoundingClientRect(); return {l: r.left, t: r.top, r: r.right,"
                  " b: r.bottom, x: r.left + r.width / 2, y: r.top + r.height / 2};")


def _mouse(b, kind, x, y, held=False):
    b.ws.call("Input.dispatchMouseEvent", {
        "type": kind, "x": x, "y": y, "button": "left" if held or kind != "mouseMoved" else "none",
        "buttons": 1 if held else 0, "clickCount": 0 if kind == "mouseMoved" else 1})


def _drag(b, frm, to, steps=12):
    """A real mouse drag: press, travel in steps (the page decides what is
    under the pointer at every one), release."""
    _mouse(b, "mouseMoved", frm[0], frm[1])
    _mouse(b, "mousePressed", frm[0], frm[1])
    for k in range(1, steps + 1):
        _mouse(b, "mouseMoved", frm[0] + (to[0] - frm[0]) * k / steps,
               frm[1] + (to[1] - frm[1]) * k / steps, held=True)
    _mouse(b, "mouseReleased", to[0], to[1])


def _toast(b):
    _until(b, "document.querySelector('.app-toast')", 20)
    return b.eval("document.querySelector('.app-toast').innerText")


def _tile_title(b, i):
    return b.eval(f"document.querySelectorAll('.wpr-tile')[{i}].getAttribute('aria-label')")


def test_the_room_is_in_the_sidebar_and_lights_its_link(env):
    b = _room(env)
    b.eval("location.hash = '#/stats'")
    _until(b, "location.hash === '#/stats' && document.querySelector('#view')?.childElementCount")
    b.eval("document.querySelector('#sidebar-footer a[href=\"#/wallpaper\"]').click()")
    _until(b, READY)
    time.sleep(0.3)
    lit = b.eval("[...document.querySelectorAll('#sidebar-footer .nav-item.active')]"
                 ".map((a) => a.textContent.trim()).join('|')")
    assert lit == "Wallpaper"
    assert b.eval("window.__errs.length") == 0, b.eval("window.__errs.join('\\n')")


def test_the_wall_is_every_game_with_a_picture_and_the_chips_are_its_counts(env):
    b = _room(env)
    chips = _js(b, "return [...document.querySelectorAll('.wpr-filters button')]"
                   ".map((x) => [x.dataset.f, +x.querySelector('.wpr-count').textContent,"
                   " x.classList.contains('active')]);")
    counts = {k: n for k, n, _ in chips}
    assert counts == {"played": 10, "favorites": 2, "recent": 6, "all": len(TITLES)}
    assert [k for k, _, on in chips if on] == ["played"], "opens on most played"
    assert _tile_title(b, 0) == "Terraria", "most played first"
    for f, n in counts.items():
        b.eval(f"document.querySelector('.wpr-filters [data-f={f}]').click()")
        assert b.eval("document.querySelectorAll('.wpr-tile').length") == n, f
    assert "No Art Yet" not in b.eval(
        "[...document.querySelectorAll('.wpr-tile')].map((t) => t.getAttribute('aria-label')).join()")
    assert b.eval("document.querySelector('.wpr-tile img').loading") == "lazy"


def test_dragging_a_banner_onto_the_lg_sets_the_lg_only(env):
    b = _room(env)
    title = _tile_title(b, 1)
    tile, second = _box(b, ".wpr-tile", 1), _box(b, ".wpr-screen", 1)
    _drag(b, (tile["x"], tile["y"]), (second["x"], second["y"]))
    assert f"{title} is on your ACME 24G now" in _toast(b)
    assert [c[0] for c in env["desk"].calls] == [SIDE], env["desk"].calls
    _until(b, "document.querySelectorAll('.wpr-screen .wp-q')[1].textContent"
              f" === 'Now: {title}'")
    assert b.eval("document.querySelectorAll('.wpr-screen .wp-q')[0].textContent") \
        != f"Now: {title}"
    assert b.eval("!!document.getElementById('bulk-undo')"), "no way back offered"
    assert not b.eval("!!document.querySelector('.wpr-ghost')"), "the ghost stayed behind"


def test_dropping_into_the_ring_round_the_screens_covers_both(env):
    b = _room(env)
    tile = _box(b, ".wpr-tile", 2)
    first, second = _box(b, ".wpr-screen", 0), _box(b, ".wpr-screen", 1)
    gap = ((first["r"] + second["l"]) / 2, first["y"])          # the bezel gap
    assert second["l"] - first["r"] >= 12, "a gap too thin to aim at"
    _drag(b, (tile["x"], tile["y"]), gap)
    assert "across both of your screens" in _toast(b)
    assert {c[0] for c in env["desk"].calls} == {BIG, SIDE}


def test_a_drag_dropped_on_nothing_sets_nothing(env):
    b = _room(env)
    tile = _box(b, ".wpr-tile", 0)
    # out and back onto its own tile — the case where the press would end in a
    # click on the very tile it started on
    _mouse(b, "mouseMoved", tile["x"], tile["y"])
    _mouse(b, "mousePressed", tile["x"], tile["y"])
    for dx, dy in ((10, 30), (30, 90), (40, 120), (20, 60), (0, 0)):
        _mouse(b, "mouseMoved", tile["x"] + dx, tile["y"] + dy, held=True)
    _mouse(b, "mouseReleased", tile["x"], tile["y"])
    time.sleep(1)
    assert env["desk"].calls == []
    assert not b.eval("!!document.querySelector('.wpr-ghost')")
    assert not b.eval("!!document.querySelector('.wpr-tile.picked')"), (
        "the press that ended a drag must not also pick the tile up")


def test_esc_mid_drag_then_letting_go_on_the_same_tile_picks_nothing(env):
    """QA r31 P10: Esc cancelled the drag by forgetting the press, so the
    release that followed no longer knew it ended a drag — and the click it
    makes on the tile it started on picked that tile up."""
    b = _room(env)
    tile = _box(b, ".wpr-tile", 0)
    _mouse(b, "mouseMoved", tile["x"], tile["y"])
    _mouse(b, "mousePressed", tile["x"], tile["y"])
    for dx, dy in ((10, 30), (30, 90), (40, 120)):
        _mouse(b, "mouseMoved", tile["x"] + dx, tile["y"] + dy, held=True)
    _until(b, "document.querySelector('.wpr-ghost')")
    _key(b, "Escape", 27)
    _until(b, "!document.querySelector('.wpr-ghost')")
    for dx, dy in ((20, 60), (0, 0)):
        _mouse(b, "mouseMoved", tile["x"] + dx, tile["y"] + dy, held=True)
    _mouse(b, "mouseReleased", tile["x"], tile["y"])
    time.sleep(0.5)
    assert not b.eval("!!document.querySelector('.wpr-ghost')"), (
        "moving on after Esc started a second drag")
    assert not b.eval("!!document.querySelector('.wpr-tile.picked')"), (
        "letting go after Esc picked the tile the cancelled drag started on")
    assert env["desk"].calls == []
    # and the next plain click is a pick again — nothing stayed swallowed
    _mouse(b, "mousePressed", tile["x"], tile["y"])
    _mouse(b, "mouseReleased", tile["x"], tile["y"])
    _until(b, "document.querySelector('.wpr-tile.picked')")


def test_resizing_the_window_raises_no_resize_loop(env):
    """QA r31 P10: `layout()` set the map's height INSIDE the observer that
    watches the desk it sits in — one "ResizeObserver loop completed with
    undelivered notifications" per resize step."""
    b = _room(env, 1440, 900)
    b.eval("window.__errs.length = 0")
    for w, h in ((1300, 860), (1180, 800), (1100, 760), (900, 700), (1440, 900)):
        b.resize(w, h)
        time.sleep(0.25)
    loops = b.eval("window.__errs.filter((e) => e.includes('ResizeObserver')).length")
    assert loops == 0, f"{loops} ResizeObserver loop error(s) over five resizes"


def test_click_a_banner_then_a_screen(env):
    b = _room(env)
    title = _tile_title(b, 3)
    t = _box(b, ".wpr-tile", 3)
    _mouse(b, "mousePressed", t["x"], t["y"])
    _mouse(b, "mouseReleased", t["x"], t["y"])
    _until(b, "document.querySelector('.wpr-tile.picked')")
    assert title in b.eval("document.querySelector('.wpr-hint').textContent")
    # the screens now preview THIS picture, with an honest pill
    _until(b, "document.querySelectorAll('.wpr-screen .wp-q')[0].textContent.includes('upscale')")
    first = _box(b, ".wpr-screen", 0)
    _mouse(b, "mousePressed", first["x"], first["y"])
    _mouse(b, "mouseReleased", first["x"], first["y"])
    assert f"{title} is on your ACME 27Q OLED now" in _toast(b)
    assert [c[0] for c in env["desk"].calls] == [BIG]


MARKS = ("JSON.stringify([...document.querySelectorAll('.wpr-tile')].map((t) =>"
         " [t.getAttribute('aria-label'), t.querySelector('.wpr-tile-on')?.textContent.trim() || '']"
         ").filter(([, m]) => m))")


def test_the_picture_on_a_screen_wears_which_screen_it_is_on(env):
    """qa30-wp-marks: the wall marks the picture that is on Screen 1, Screen 2
    or Both — read from the screens' own "now", so a fresh visit shows it too,
    and a set moves the mark at once."""
    b = _room(env)
    title = _tile_title(b, 5)
    t = _box(b, ".wpr-tile", 5)
    _mouse(b, "mousePressed", t["x"], t["y"])
    _mouse(b, "mouseReleased", t["x"], t["y"])
    _until(b, "document.querySelector('.wpr-tile.picked')")
    b.eval("document.querySelectorAll('.wpr-screen')[1].click()")
    _toast(b)
    _until(b, f"{MARKS}.includes({json.dumps(title)})")
    marks = dict(json.loads(b.eval(MARKS)))
    assert marks[title] == "Screen 2", marks
    assert list(marks.values()).count("Screen 2") == 1, f"two pictures on one screen: {marks}"
    assert b.eval("document.querySelector('.wpr-tile-on').dataset.tip").startswith("On ")
    # both screens: the same picture is the one mark
    t = _box(b, ".wpr-tile", 5)
    _mouse(b, "mousePressed", t["x"], t["y"])
    _mouse(b, "mouseReleased", t["x"], t["y"])
    _until(b, "document.querySelector('.wpr-tile.picked')")
    b.eval("document.querySelector('.wpr-both').click()")
    _until(b, f"JSON.parse({MARKS}).some(([n, m]) => n === {json.dumps(title)} && m === 'Both')")
    assert len(json.loads(b.eval(MARKS))) == 1, b.eval(MARKS)
    # a fresh visit reads the same thing from the screens
    b = _room(env)
    assert dict(json.loads(b.eval(MARKS))) == {title: "Both"}


def test_a_screen_clicked_with_nothing_picked_sets_nothing_and_says_why(env):
    b = _room(env)
    b.eval("document.querySelectorAll('.wpr-screen')[1].click()")
    assert "Pick a picture" in b.eval("document.querySelector('.wpr-hint').textContent")
    assert env["desk"].calls == []


def test_the_keyboard_path_enter_then_enter_and_esc_puts_it_down(env):
    b = _room(env)
    b.eval("document.querySelectorAll('.wpr-tile')[4].focus()")
    _key(b, "Enter", 13, "\r")
    _until(b, "document.querySelector('.wpr-tile.picked')")
    assert b.eval("document.activeElement === document.querySelectorAll('.wpr-screen')[0]"), (
        "picking with the keyboard must take the focus to the screens")
    _key(b, "Escape", 27)
    _until(b, "!document.querySelector('.wpr-tile.picked')")
    assert b.eval("document.activeElement === document.querySelectorAll('.wpr-tile')[4]")
    title = _tile_title(b, 4)
    _key(b, "Enter", 13, "\r")
    _until(b, "document.querySelector('.wpr-tile.picked')")
    _key(b, "Tab", 9)                                   # BIG -> SIDE
    _key(b, "Enter", 13, "\r")
    assert f"{title} is on your ACME 24G now" in _toast(b)
    assert [c[0] for c in env["desk"].calls] == [SIDE]
    assert b.eval("window.__errs.length") == 0, b.eval("window.__errs.join('\\n')")


@pytest.mark.parametrize("w", [1920, 1600, 1440, 1280, 1024])
@pytest.mark.parametrize("h", [1080, 900, 800, 720])
def test_the_desk_is_to_scale_and_the_wall_is_still_there_at_every_size(env, w, h):
    b = env["b"]
    b.resize(w, h)
    _go(b, f"{env['url']}/#/wallpaper", READY)
    g = _js(b, """
      const R = (el) => { const r = el.getBoundingClientRect();
        return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; };
      const view = document.getElementById('view');
      const tiles = [...document.querySelectorAll('.wpr-screen')].map((s) => {
        const r = R(s);
        const chips = [...s.querySelectorAll('.wp-name, .wp-q')].map(R);
        const [n, q] = chips;
        return {...r, inside: chips.every((c) => c.l >= r.l - .5 && c.r <= r.r + .5
                                          && c.t >= r.t - .5 && c.b <= r.b + .5),
                apart: n.b <= q.t || n.r <= q.l}; });
      return {vw: innerWidth, vh: innerHeight, view: R(view), map: R(document.querySelector('.wpr-map')),
              bar: R(document.querySelector('.wpr-bar')), both: R(document.querySelector('.wpr-both')),
              hint: R(document.querySelector('.wpr-hint')),
              wall: R(document.querySelector('.wpr-wall')), tile: R(document.querySelector('.wpr-tile')),
              hscroll: view.scrollWidth > view.clientWidth
                    || document.documentElement.scrollWidth > innerWidth,
              vscroll: view.scrollHeight > view.clientHeight + 1, tiles};""")
    first, second = g["tiles"]
    assert abs(first["w"] - second["w"]) <= 1 and abs(first["h"] - second["h"]) <= 1, g
    assert abs(first["t"] - second["t"]) <= 1 and second["l"] >= first["r"] + 12, g
    assert abs((first["w"]) / (first["h"]) - 16 / 9) < 0.06, "a screen is 16:9 on the map"
    for s in (first, second):
        assert g["map"]["l"] <= s["l"] and s["r"] <= g["map"]["r"], "a screen left the map"
        assert g["map"]["t"] <= s["t"] and s["b"] <= g["map"]["b"], "a screen left the map"
        assert s["inside"] and s["apart"], f"a label hangs off or onto another: {s}"
    assert first["w"] >= 160, f"too small to judge a picture by: {first['w']}px"
    assert not g["hscroll"], "the page scrolls sideways"
    assert not g["vscroll"], "the desk pushed the page into scrolling — the wall scrolls, not the page"
    assert g["both"]["r"] <= g["vw"] and g["both"]["l"] >= g["hint"]["r"] - .5, g
    assert g["wall"]["b"] <= g["vh"] + .5
    assert g["tile"]["b"] <= g["wall"]["b"], (
        f"not one whole row of the wall is on screen at {w}x{h}: {g}")


@pytest.mark.parametrize("theme", ["midnight", "light", "oled"])
def test_the_labels_on_the_art_are_readable_on_every_theme(env, theme):
    """The chips on a screen and a banner are dark (they sit on art). Their
    text was `--text`, which the light theme makes dark: the screen names read
    dark-on-dark there."""
    b = _room(env)
    b.eval(f"document.documentElement.setAttribute('data-theme', '{theme}')")
    time.sleep(0.5)            # colours transition (.12s); read the settled ones
    worst = _js(b, r"""
      const rgb = (c) => (c.match(/[\d.]+/g) || []).slice(0, 3).map(Number);
      const lum = ([r, g, b]) => { const f = (v) => { v /= 255;
        return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; };
        return .2126 * f(r) + .7152 * f(g) + .0722 * f(b); };
      const ratio = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p);
        return (x + .05) / (y + .05); };
      const out = [];
      for (const sel of ['.wpr-screen .wp-name-txt', '.wpr-screen .wp-q', '.wpr-tile-hrs']) {
        const el = document.querySelector(sel), cs = getComputedStyle(el);
        out.push([sel, ratio(rgb(cs.color), rgb(cs.backgroundColor))]);
      }
      // the chosen filter: its wash is a gradient, so judge the text against
      // the page under it mixed with the accent — the lightest it can be
      const act = document.querySelector('.wpr-filters button.active');
      const page = rgb(getComputedStyle(document.body).backgroundColor);
      const probe = document.body.appendChild(document.createElement('i'));
      probe.style.color = 'var(--accent)';
      const acc = rgb(getComputedStyle(probe).color);
      probe.remove();
      const wash = page.map((v, i) => v * .84 + acc[i] * .16);
      out.push(['.wpr-filters .active', ratio(rgb(getComputedStyle(act).color), wash)]);
      return out;""")
    for sel, ratio in worst:
        assert ratio >= 4.5, f"{sel} on {theme}: contrast {ratio:.1f}:1"


def test_couch_menu_sets_a_screen_for_the_game_under_the_focus(env):
    from tests.test_ui_couch import _settle_couch

    b = env["b"]
    b.resize(1920, 1080)
    b.goto(f"{env['url']}/?t={time.time()}#/fullscreen")
    _settle_couch(b)
    env["desk"].calls.clear()
    b.eval("[...document.querySelectorAll('#fs-tabs button[data-i]')]"
           ".find((x) => x.textContent.trim() === 'Library').click()")
    _until(b, "document.querySelector('.fs-wallview .fs-card')")
    time.sleep(0.5)
    first = b.eval("document.querySelector('.fs-wallview .fs-card .fs-card-title, "
                   ".fs-wallview .fs-card')?.textContent.trim()")
    b.eval("document.querySelector('#fs-menu').click()")
    _until(b, "[...document.querySelectorAll('.fs-list-item')]"
              ".some((x) => x.textContent.includes('as wallpaper'))")
    label = b.eval("[...document.querySelectorAll('.fs-list-item')]"
                   ".find((x) => x.textContent.includes('as wallpaper')).textContent")
    game = label.removeprefix("Set ").removesuffix(" as wallpaper…")
    assert game in TITLES, label
    assert not first or game in first or first in game, (first, label)
    b.eval("[...document.querySelectorAll('.fs-list-item')]"
           ".find((x) => x.textContent.includes('as wallpaper')).click()")
    _until(b, "[...document.querySelectorAll('.fs-list-item')]"
              ".some((x) => x.textContent.startsWith('On screen 2'))")
    lines = b.eval("[...document.querySelectorAll('.fs-list-item')]"
                   ".map((x) => x.textContent).join('|')")
    assert "On screen 1 · ACME 27Q OLED (main)" in lines and "Across both screens" in lines, lines
    b.eval("[...document.querySelectorAll('.fs-list-item')]"
           ".find((x) => x.textContent.startsWith('On screen 2')).click()")
    assert f"{game} is on your ACME 24G now" in _toast(b)
    assert [c[0] for c in env["desk"].calls] == [SIDE]
    assert b.eval("window.__errs.length") == 0, b.eval("window.__errs.join('\\n')")
