"""Settings → Automation → "Your wallpaper", driven in a real engine
(r25-wp-rotation, r25-wp-nowplaying; app/web/js/views/settings-wallpaper.js).

The desktop is tests/wallpaper_fake.FakeDesktop (a real two-screen layout) — the real
one would change the wallpaper of the PC running the suite. What is pinned:

* both switches render OFF on a fresh install (default off, as asked);
* ticking "Change my wallpaper by itself" saves `wallpaper.rotate`, and
  "Next pictures now" puts a different game on each screen and says
  which;
* the picker offers the user's own collections ("a list you make" is a collection);
* following play saves `wallpaper.follow_play`;
* the section sits inside the panel at every window size, nothing clipped,
  no sideways scroll.
"""
import threading

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_ui_shell_infra import _go, _js, _until
from tests.wallpaper_fake import SIDE, BIG, FakeDesktop

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the wallpaper settings net DID NOT RUN. Check "
    "by hand: Settings → Automation → Your wallpaper — both boxes off; tick "
    "'Change my wallpaper by itself', press 'Next pictures now': each screen "
    "gets a different game and the line under it names them."))


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from PIL import Image
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app

    data = tmp_path_factory.mktemp("wallpaper-auto-ui")
    config.save_settings(data, {**config.DEFAULT_SETTINGS, "onboarded": True})
    bg = data / "media" / "backgrounds"
    bg.mkdir(parents=True)
    app = create_app(data)
    conn = db.connect(data / "library.db")
    for n, title in enumerate(("Factorio", "Terraria", "Hades II", "Pocket Comet"), 1):
        Image.new("RGB", (3840, 1240), (n * 40, 30, 90)).save(bg / f"{n}.png")
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " owned, installed, total_playtime_secs, background_path, added_at,"
            " updated_at) VALUES (?, ?, ?, 'steam', ?, 1, 1, ?, ?, '2026-01-01',"
            " '2026-01-01')",
            (n, title, title.lower(), str(n), (10 - n) * 3600,
             f"backgrounds/{n}.png"))
    conn.execute("INSERT INTO user_collections (name, created_at)"
                 " VALUES ('Desk favourites', '2026-01-01')")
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
           "desk": desk, "data": data}
    b.close()
    server.close()


def _open(env, w=1600, h=1000):
    b = env["b"]
    b.resize(w, h)
    _go(b, f"{env['url']}/#/settings/automation", "document.getElementById('wp-auto')")
    return b


def _settings(env):
    from app import config
    config.forget_cached_settings()
    return config.load_settings(env["data"])["wallpaper"]


def test_both_switches_are_off_on_a_fresh_install(env):
    b = _open(env)
    got = _js(b, """return {rotate: document.getElementById('wp-rotate').checked,
                            follow: document.getElementById('wp-follow').checked,
                            nowShown: getComputedStyle(
                              document.getElementById('wp-now-row')).display};""")
    assert got == {"rotate": False, "follow": False, "nowShown": "none"}, got


def test_the_users_collections_are_offered_as_the_list(env):
    b = _open(env)
    _until(b, "[...document.querySelectorAll('#wp-source option')]"
              ".some((o) => o.textContent === 'Desk favourites')")


def test_rotation_saves_and_next_puts_a_game_on_each_screen(env):
    b = _open(env)
    b.eval("document.getElementById('wp-rotate').click()")
    _until(b, "getComputedStyle(document.getElementById('wp-now-row')).display !== 'none'")
    _until(b, "document.getElementById('wp-status').textContent.includes('Saved')")
    assert _settings(env)["rotate"] is True
    env["desk"].calls.clear()
    b.eval("document.getElementById('wp-now').click()")
    _until(b, "document.getElementById('wp-status').textContent.includes('On your desk')")
    calls = env["desk"].calls
    assert {c[0] for c in calls} == {BIG, SIDE}, calls
    assert calls[0][1] != calls[1][1], "a different picture on each screen"
    text = b.eval("document.getElementById('wp-status').textContent")
    assert " and " in text and "next change" in text, text
    b.eval("document.getElementById('wp-rotate').click()")      # off again
    _until(b, "document.getElementById('wp-status').textContent.includes('comes back')")
    assert _settings(env)["rotate"] is False


def test_following_play_saves_its_switch(env):
    b = _open(env)
    b.eval("document.getElementById('wp-follow').click()")
    _until(b, "document.getElementById('wp-status').textContent.includes('Saved')")
    assert _settings(env)["follow_play"] is True
    b.eval("document.getElementById('wp-follow').click()")
    _until(b, "document.getElementById('wp-status').textContent.includes('comes back')")
    assert _settings(env)["follow_play"] is False


def test_the_source_picker_saves_a_collection(env):
    b = _open(env)
    _until(b, "document.querySelector('#wp-source option[value^=\"c:\"]')")
    b.eval("""{ const s = document.getElementById('wp-source');
              s.value = s.querySelector('option[value^="c:"]').value;
              s.dispatchEvent(new Event('change')); }""")
    _until(b, "document.getElementById('wp-status').textContent.includes('Saved')")
    w = _settings(env)
    assert w["source"] == "collection" and w["collection_id"] >= 1
    b.eval("""{ const s = document.getElementById('wp-source');
              s.value = 'most_played'; s.dispatchEvent(new Event('change')); }""")
    _until(b, "document.getElementById('wp-status').textContent.includes('Saved')")


@pytest.mark.parametrize("w, h", [(1920, 1080), (1280, 720), (1024, 720),
                                  (1024, 1080)])
def test_the_section_fits_at_every_window_size(env, w, h):
    b = _open(env, w, h)
    b.eval("document.getElementById('wp-rotate').checked = true;"
           "document.getElementById('wp-now-row').hidden = false;"
           "document.getElementById('wp-auto').scrollIntoView()")
    g = _js(b, """
      const sec = document.getElementById('wp-auto').getBoundingClientRect();
      const out = [];
      for (const el of document.querySelectorAll(
          '#wp-auto label, #wp-auto select, #wp-auto button, #wp-auto p, #wp-auto h2')) {
        const r = el.getBoundingClientRect();
        if (r.width === 0) continue;
        if (r.left < sec.left - .5 || r.right > sec.right + .5)
          out.push(el.id || el.tagName + ':' + el.textContent.slice(0, 30));
      }
      const sel = [...document.querySelectorAll('#wp-auto select')].map((s) => {
        const r = s.getBoundingClientRect();
        return s.scrollWidth <= s.clientWidth + 1 && r.height >= 30; });
      return {out, sel, sideways: document.documentElement.scrollWidth > innerWidth,
              btn: document.getElementById('wp-now').getBoundingClientRect().height};""")
    assert g["out"] == [], f"outside the panel: {g['out']}"
    assert all(g["sel"]), g
    assert not g["sideways"], "the page scrolls sideways"
    assert g["btn"] >= 30, g
    b.eval("document.getElementById('wp-rotate').checked = false;"
           "document.getElementById('wp-now-row').hidden = true;")
