"""The Shelf in the desktop Library.

The Shelf is a third value of the Library's existing Wall/List choice. Each
test drives the REAL app in headless Edge (a seeded copy of a data dir, never
the user's) and asserts what the screen does:

  * it is a third button beside Wall and List, in that order;
  * it draws the wall's own filtered, sorted list (never a second derivation);
  * a round trip Wall → Shelf → Wall → Shelf keeps the focused game;
  * the grid-only controls are gone from the popover, by COMPUTED display;
  * Settings → Shelf style changes the style that is drawn;
  * the hero and the covers animate transform and opacity only;
  * a stray Enter opens the details strip and never launches a game (A2).

The seed is 40 games, all owned, with varied play dates, so the Shelf's window
overflows. Skips loudly without Edge, like the other UI nets.
"""
import json
import threading
import time
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the DESKTOP SHELF NET DID NOT RUN. Check by hand: open "
    "the Library, pick View → Shelf, move with the arrow keys, and press Enter once: "
    "the details strip must open and no game may start."))

SEED_GAMES = 40


def _seed(data_dir):
    from PIL import Image

    from app import config, db

    conn = db.connect(data_dir / "library.db")
    media = Path(data_dir) / "media" / "test-art"
    media.mkdir(parents=True, exist_ok=True)
    for n in range(SEED_GAMES):
        title = f"Shelf Game {n:02d}"
        day = 1 + (n * 7) % 28
        played = f"2026-11-{day:02d}T20:00:00+00:00" if n % 3 else None
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id, installed,"
            " owned, genres, videos, added_at, updated_at, last_played_at,"
            " total_playtime_secs)"
            " VALUES (?, ?, 'manual', ?, ?, 1, '[\"Action\"]', '[\"dQw4w9WgXcQ\"]',"
            " ?, ?, ?, ?)",
            (title, title.lower(), f"shelf-{n}", n % 2,
             f"2026-01-{1 + n % 28:02d}T00:00:00+00:00",
             f"2026-01-{1 + n % 28:02d}T00:00:00+00:00", played, 3600 * (n % 5)))
    for gid, in conn.execute("SELECT id FROM games").fetchall():
        Image.new("RGB", (96, 128), (30 + (gid * 53) % 200, 70, 150)).save(media / f"{gid}.png")
        conn.execute("UPDATE games SET background_path = ?, cover_path = ? WHERE id = ?",
                     (f"test-art/{gid}.png", f"test-art/{gid}.png", gid))
    conn.commit()
    conn.close()
    # the copy never rotates the wallpaper (the wallpaper worker runs in the real window)
    settings = config.load_settings(data_dir)
    settings.setdefault("wallpaper", {})
    settings["wallpaper"]["rotate"] = False
    settings["wallpaper"]["follow_play"] = False
    config.save_settings(data_dir, settings)


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app
    from tests.wallpaper_fake import FakeDesktop

    data_dir = tmp_path_factory.mktemp("shelfdesk")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["WALLPAPER_DESKTOP"] = FakeDesktop()
    _seed(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    # Pin the OS motion preference: the headless Edge reports "reduce", and the
    # engine follows the OS, so the transitions would be removed for the wrong reason.
    b.ws.call("Emulation.setEmulatedMedia",
              {"features": [{"name": "prefers-reduced-motion", "value": "no-preference"}]})
    yield b
    b.close()


def _wait(browser, expr, seconds=12):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if browser.eval(f"!!({expr})"):
            return True
        time.sleep(0.25)
    return False


def _disp(el_expr):
    """The COMPUTED display of an element, or 'missing' — never the attribute."""
    return (f"(() => {{ const e = {el_expr}; "
            "return e ? getComputedStyle(e).display : 'missing'; })()")


def _library(browser, app_url, view):
    browser.goto(f"{app_url}/#/library")
    assert _wait(browser, "document.querySelector('#grid .poster, #shelf-host .shelf-stage')"), (
        "the Library never drew its wall")
    _pick(browser, view)


def _open_pop(browser):
    """Open View's popover, unless it is open already (a click would close it)."""
    if browser.eval(_disp("document.getElementById('view-pop')")) == "none":
        browser.eval("document.getElementById('view-btn').click()")
    assert _wait(browser, "getComputedStyle(document.getElementById('view-pop')).display !== 'none'")


def _pick(browser, mode):
    """Choose a View mode the way a person does: open View, click the button."""
    _open_pop(browser)
    assert _wait(browser, "document.getElementById('view-" + mode + "')"), mode
    browser.eval(f"document.getElementById('view-{mode}').click()")
    time.sleep(0.4)


def _shelf_info(browser):
    return browser.eval("document.querySelector('.shelf-info')?.textContent.trim() || ''")


def _key(browser, key):
    """A key pressed on the Shelf's stage (the engine listens there, not on window)."""
    browser.eval("document.querySelector('.shelf-stage').dispatchEvent(new KeyboardEvent("
                 "'keydown', {key: %s, bubbles: true, cancelable: true}))" % json.dumps(key))
    time.sleep(0.3)


def _focus_stage(browser):
    assert _wait(browser, "document.querySelector('.shelf-stage')"), "no Shelf stage"
    browser.eval("document.querySelector('.shelf-stage').focus()")


def test_shelf_is_a_third_library_view_beside_wall_and_list(browser, app_url):
    _library(browser, app_url, "grid")
    _open_pop(browser)
    ids = json.loads(browser.eval(
        "JSON.stringify([...document.querySelector('#view-pop .view-toggle').querySelectorAll('button')].map(b => b.id))"))
    assert ids == ["view-grid", "view-list", "view-shelf"]
    browser.eval("document.getElementById('view-shelf').click()")
    assert _wait(browser, "document.querySelector('#shelf-host .shelf-stage')"), (
        "View → Shelf did not draw the Shelf")
    assert browser.eval(_disp("document.getElementById('shelf-host')")) != "none"
    assert browser.eval(_disp("document.getElementById('grid')")) == "none"


def test_the_shelf_reads_the_walls_filtered_sorted_list(browser, app_url):
    _library(browser, app_url, "grid")
    browser.eval("(() => { const s = document.getElementById('search'); s.value = 'Game 1';"
                 " s.dispatchEvent(new Event('input')); })()")
    assert _wait(browser, "document.querySelectorAll('#grid .poster').length > 0")
    time.sleep(0.5)
    wall = json.loads(browser.eval(
        "JSON.stringify([...document.querySelectorAll('#grid .poster')]"
        ".map(p => p.dataset.gid))"))
    assert 1 < len(wall) < SEED_GAMES, "the search must narrow the wall to a real subset"
    first_title = browser.eval(
        f"document.querySelector('#grid .poster[data-gid=\"{wall[0]}\"]')"
        ".getAttribute('aria-label')")
    last_title = browser.eval(
        f"document.querySelector('#grid .poster[data-gid=\"{wall[-1]}\"]')"
        ".getAttribute('aria-label')")
    _pick(browser, "shelf")
    _focus_stage(browser)
    _key(browser, "Home")
    assert first_title in _shelf_info(browser), "Home must show the wall's first game"
    _key(browser, "End")
    assert last_title in _shelf_info(browser), "End must show the wall's last game"
    browser.eval("(() => { const s = document.getElementById('search'); s.value = '';"
                 " s.dispatchEvent(new Event('input')); })()")


def test_switching_view_round_trips_and_keeps_the_focused_game(browser, app_url):
    _library(browser, app_url, "shelf")
    _focus_stage(browser)
    _key(browser, "Home")
    for _ in range(5):
        _key(browser, "ArrowRight")
    before = _shelf_info(browser)
    assert before, "the Shelf shows no focused game"
    _pick(browser, "grid")
    assert _wait(browser, "document.querySelectorAll('#grid .poster').length > 0")
    assert browser.eval(_disp("document.getElementById('shelf-host')")) == "none"
    _pick(browser, "shelf")
    assert _wait(browser, "document.querySelector('#shelf-host .shelf-stage')")
    assert _shelf_info(browser) == before, "returning to the Shelf lost its focused game"
    saved = json.loads(browser.eval(
        "fetch('/api/settings').then(r => r.json()).then(s => JSON.stringify(s.display))",
        await_promise=True))
    assert saved["library_view"] == "shelf"


def test_shelf_hides_the_grid_only_controls(browser, app_url):
    _library(browser, app_url, "grid")
    _open_pop(browser)
    for sel in (".size-toggle", ".titles-row", ".group-wrap"):
        assert browser.eval(_disp(f"document.querySelector('{sel}')")) != "none", (
            f"{sel} must show on the Wall (the control under test)")
    _pick(browser, "shelf")
    _open_pop(browser)
    for sel in (".size-toggle", ".titles-row", ".logos-row", ".group-wrap", "#az-strip"):
        assert browser.eval(_disp(f"document.querySelector('{sel}')")) == "none", (
            f"{sel} is a grid-only control and must be hidden on the Shelf")


def test_settings_shelf_style_changes_the_drawn_style(browser, app_url):
    browser.goto(f"{app_url}/#/settings/display")
    assert _wait(browser, "document.getElementById('shelf-style')"), "no Shelf style pick"
    browser.eval("(() => { const s = document.getElementById('library-view');"
                 " s.value = 'shelf'; s.dispatchEvent(new Event('change')); })()")
    time.sleep(0.6)
    browser.eval("(() => { const s = document.getElementById('shelf-style');"
                 " s.value = 'orbit'; s.dispatchEvent(new Event('change')); })()")
    time.sleep(0.6)
    browser.goto(f"{app_url}/#/library")
    assert _wait(browser, "document.querySelector('#shelf-host .shelf-ring')"), (
        "Orbit was picked but its ring was not drawn")
    assert browser.eval(_disp("document.querySelector('#shelf-host .shelf-floor')")) == "missing"
    browser.goto(f"{app_url}/#/settings/display")
    assert _wait(browser, "document.getElementById('shelf-style')")
    browser.eval("(() => { const s = document.getElementById('shelf-style');"
                 " s.value = 'glide'; s.dispatchEvent(new Event('change')); })()")
    time.sleep(0.6)
    browser.goto(f"{app_url}/#/library")
    assert _wait(browser, "document.querySelector('#shelf-host .shelf-floor')"), (
        "Glide was picked but its floor was not drawn")
    assert browser.eval(_disp("document.querySelector('#shelf-host .shelf-ring')")) == "missing"


def test_hero_crossfade_is_opacity_only(browser, app_url):
    _library(browser, app_url, "shelf")
    _focus_stage(browser)
    _key(browser, "ArrowRight")
    time.sleep(0.8)
    props = json.loads(browser.eval(
        "JSON.stringify({hero: getComputedStyle(document.querySelector('.shelf-hero')).transitionProperty,"
        " cover: getComputedStyle(document.querySelector('.shelf-cover')).transitionProperty})"))
    assert set(p.strip() for p in props["hero"].split(",")) <= {"opacity"}, props
    assert set(p.strip() for p in props["cover"].split(",")) <= {"transform", "opacity"}, props


def test_a_stray_enter_never_launches(browser, app_url):
    _library(browser, app_url, "shelf")
    browser.eval(
        "window.__posts = []; const f = window.fetch;"
        " window.fetch = (u, o) => { if (o && o.method && o.method !== 'GET')"
        " window.__posts.push(String(u)); return f(u, o); };")
    _focus_stage(browser)
    _key(browser, "Enter")
    time.sleep(0.5)
    posts = json.loads(browser.eval("JSON.stringify(window.__posts)"))
    assert not [p for p in posts if "launch" in p or "install" in p], posts
    assert browser.eval("document.querySelector('.shelf-strip').classList.contains('is-open')"), (
        "Enter must open the details strip (A2)")
