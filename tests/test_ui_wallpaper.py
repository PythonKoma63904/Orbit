""""Set as wallpaper" on the game page, driven in a real engine (r25-wp-button).

The desktop is tests/wallpaper_fake.FakeDesktop laid out like a real desk
(4K at 150% left + 1440p at 100% right) — the real one would change the
wallpaper of the PC running the suite. What is pinned:

* the button is beside Play only where there is a picture to set;
* the dialog draws the two screens to scale — the same size, side by side, at
  every window size, inside the dialog, labels on their own screens;
* pointing at a screen says honestly whether it will be sharp; pointing at
  "Across both screens" shows the span and the pills follow it;
* clicking a screen sets THAT screen only and says so; Esc sets nothing.
"""
import threading

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_ui_shell_infra import _go, _js, _until
from tests.wallpaper_fake import SIDE, BIG, FakeDesktop

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the wallpaper picker net DID NOT RUN. Check by "
    "hand: open a game with a banner, press Set as wallpaper beside Play — two "
    "screens the same size side by side; point at the right-hand one (says sharp or how "
    "much it is enlarged), click it — only that screen changes, a toast says "
    "so and Undo puts the old one back."))


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from PIL import Image
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app

    data = tmp_path_factory.mktemp("wallpaper-ui")
    config.save_settings(data, {**config.DEFAULT_SETTINGS, "onboarded": True})
    bg = data / "media" / "backgrounds"
    bg.mkdir(parents=True)
    # a banner the shape of real ones, with a horizon to look at
    im = Image.new("RGB", (3840, 1240), (40, 30, 90))
    im.paste((240, 170, 60), (0, 700, 3840, 760))
    im.save(bg / "1.png")
    app = create_app(data)                 # migrates library.db first
    conn = db.connect(data / "library.db")
    ids = []
    for title, art in (("Terraria", "backgrounds/1.png"), ("No Art Yet", None)):
        cur = conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, background_path, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, 1, ?, '2026-01-01', '2026-01-01')",
            (title, title.lower(), title, art))
        ids.append(cur.lastrowid)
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
           "desk": desk, "art": ids[0], "bare": ids[1]}
    b.close()
    server.close()


def _open(env, w=1600, h=1000):
    b = env["b"]
    b.resize(w, h)
    _go(b, f"{env['url']}/#/game/{env['art']}", "document.getElementById('wallpaper-btn')")
    b.eval("document.getElementById('wallpaper-btn').click()")
    _until(b, "document.querySelector('#app-dialog .wp-screen')?.style.width")


def _geometry(b):
    return _js(b, """
      const m = document.querySelector('#app-dialog .modal').getBoundingClientRect();
      const row = document.querySelector('#app-dialog .dlg-row').getBoundingClientRect();
      const tiles = [...document.querySelectorAll('.wp-screen')].map((t) => {
        const r = t.getBoundingClientRect();
        const labels = [...t.querySelectorAll('.wp-name, .wp-q')].every((k) => {
          const q = k.getBoundingClientRect();
          return q.left >= r.left - .5 && q.right <= r.right + .5
              && q.top >= r.top - .5 && q.bottom <= r.bottom + .5; });
        return {l: r.left, t: r.top, w: r.width, h: r.height, labels,
                pill: t.querySelector('.wp-q').textContent}; });
      return {m: [m.left, m.top, m.right, m.bottom], rowBottom: row.bottom,
              vw: innerWidth, vh: innerHeight, tiles,
              hint: document.querySelector('.wp-hint').textContent};""")


def _close(b):
    b.eval("document.querySelector('#app-dialog [data-v=\"__cancel\"]')?.click()")


def _hover(b, x, y):
    b.ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})


@pytest.mark.parametrize("w, h", [(1920, 1080), (1280, 900), (1024, 720)])
def test_the_users_two_screens_are_drawn_to_scale_inside_the_dialog(env, w, h):
    _open(env, w, h)
    g = _geometry(env["b"])
    _close(env["b"])
    first, second = g["tiles"]
    assert abs(first["w"] - second["w"]) <= 1 and abs(first["h"] - second["h"]) <= 1, (
        f"a 4K panel at 150% and a 1440p panel at 100% are the same size: {g}")
    assert abs(first["t"] - second["t"]) <= 1 and second["l"] > first["l"] + first["w"], g
    assert abs(first["w"] / first["h"] - 16 / 9) < 0.08, "a screen is 16:9 on the map"
    assert first["w"] >= 200, f"too small to judge a picture by: {first['w']}px"
    l, t, r, btm = g["m"]
    assert l >= 0 and t >= 0 and r <= g["vw"] and btm <= g["vh"], f"off screen: {g}"
    assert g["rowBottom"] <= btm + .5, "the buttons left the dialog"
    for tile in (first, second):
        assert l <= tile["l"] and tile["l"] + tile["w"] <= r, "a screen left the dialog"
        assert tile["labels"], "a label hangs off its screen"


def test_pointing_tells_the_truth_and_the_span_pills_follow(env):
    _open(env)
    b = env["b"]
    g = _geometry(b)
    assert [t["pill"] for t in g["tiles"]] == ["1.7× upscale", "sharp"]
    second = g["tiles"][1]
    _hover(b, second["l"] + second["w"] / 2, second["t"] + second["h"] / 2)
    _until(b, "document.querySelector('.wp-hint').textContent.includes('ACME 24G')")
    assert "the picture stays sharp" in _geometry(b)["hint"]
    sp = _js(b, "const r = document.querySelector('.dlg-row [data-v=span]')"
                ".getBoundingClientRect(); return [r.left + r.width / 2, r.top + r.height / 2];")
    _hover(b, *sp)
    _until(b, "document.querySelector('.wp-map').classList.contains('span')")
    g = _geometry(b)
    assert [t["pill"] for t in g["tiles"]] == ["2.0× upscale", "1.3× upscale"], (
        "in a span the 1440p screen is enlarged 1.33x — a pill still saying 'sharp' lies")
    assert "across both screens" in g["hint"]
    _close(b)


def test_clicking_a_screen_sets_that_screen_only(env):
    desk = env["desk"]
    desk.calls.clear()
    _open(env)
    b = env["b"]
    tile = "document.querySelectorAll('.wp-screen')[1]"
    assert b.eval(tile + ".dataset.v") == SIDE, "the right-hand screen is the 1440p one"
    b.eval(tile + ".click()")
    _until(b, "document.querySelector('.app-toast')", 20)
    toast = b.eval("document.querySelector('.app-toast').innerText")
    assert "Terraria is on your ACME 24G now" in toast
    assert [c[0] for c in desk.calls] == [SIDE]
    assert BIG not in {c[0] for c in desk.calls}
    assert b.eval("!!document.getElementById('bulk-undo')"), "no way back offered"
    assert b.eval("window.__errs.length") == 0


def test_esc_sets_nothing_and_resolves(env):
    desk = env["desk"]
    desk.calls.clear()
    _open(env)
    b = env["b"]
    b.eval("document.querySelector('#app-dialog').dispatchEvent("
           "new KeyboardEvent('keydown', {key: 'Escape', bubbles: true}))")
    _until(b, "!document.getElementById('app-dialog')")
    assert desk.calls == []
    assert not b.eval("document.getElementById('wallpaper-btn').disabled")


def test_no_picture_no_button(env):
    b = env["b"]
    _go(b, f"{env['url']}/#/game/{env['bare']}", "document.querySelector('.game-cta')")
    assert b.eval("document.getElementById('wallpaper-btn')") is None
