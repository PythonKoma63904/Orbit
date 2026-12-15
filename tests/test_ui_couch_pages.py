"""The couch pages that were left out of the first couch layouts:
Discover, Backlog, Calendar, Storage and Wallpaper — and the two walls that
were left out, a studio's games and Recently added.

For EVERY page, in EVERY shell (Rail, Bands, Guide):
  · it is reachable: the test door lists it as a destination and opening it
    puts its kind on top of the stack, painted by its own page;
  · it leads with real art: the first tab with games shows a picture that
    has actually loaded (naturalWidth > 0), not a box of text;
  · B returns to the kind UNDER it (the rule every page shares).

The fixture gives the seeded games real pictures (the seed has none), gives the
wishlist a dated release and a cover so Calendar has something to show, and
puts two games on the pile so Backlog has a pile.
"""
import json
import threading
import time
from datetime import date, timedelta
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import _key, open_couch
from tests.test_ui_couch import _seed, _seed_couch_extras

EDGE = find_edge()

pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch pages NET DID NOT RUN. Check by hand: open "
    "couch in each shell, go to Discover, Backlog, Calendar, Storage and Wallpaper, "
    "and press B on each; it must return to the place under it."))

SHELLS = ["rail", "bands", "guide"]
PAGES = ["discover", "backlog", "calendar", "storage", "wallpaper"]
# the two walls that were left out (wall sources, not pages)
WALLS = ["wall:studio", "wall:recent"]


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from PIL import Image
    from waitress.server import create_server

    from app import db
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchpages")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    media = Path(data_dir) / "media" / "test-art"
    media.mkdir(parents=True, exist_ok=True)
    conn = db.connect(data_dir / "library.db")
    for i, (gid,) in enumerate(conn.execute("SELECT id FROM games").fetchall()):
        Image.new("RGB", (96, 128), (40 + (i * 37) % 180, 70, 160)).save(media / f"{gid}.png")
        conn.execute("UPDATE games SET background_path = ?, cover_path = ? WHERE id = ?",
                     (f"test-art/{gid}.png", f"test-art/{gid}.png", gid))
    # Backlog needs a pile: two games planned or being played.
    conn.execute("UPDATE games SET completion_status = 'plan' WHERE title = 'Alpha Quest'")
    conn.execute("UPDATE games SET completion_status = 'playing' WHERE title = 'Beta Blade'")
    # A studio with two games in the library: the More sheet's "More by …" line.
    conn.execute("UPDATE games SET developer = 'Beta Studio' WHERE title IN ('Alpha Quest', 'Beta Blade')")
    # Calendar needs a dated, unowned wishlist release with a picture.
    Image.new("RGB", (96, 128), (200, 120, 30)).save(media / "wishlist-1.png")
    soon = (date.today() + timedelta(days=10)).isoformat()
    conn.execute("UPDATE wishlist SET release_date = ?, cover_path = ?"
                 " WHERE id = (SELECT id FROM wishlist ORDER BY id LIMIT 1)",
                 (soon, "test-art/wishlist-1.png"))
    conn.commit()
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


def _wait(browser, expr, seconds=12):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if browser.eval(f"!!({expr})"):
            return True
        time.sleep(0.25)
    return False


def _kinds(browser):
    return json.loads(browser.eval("JSON.stringify(window.__couch.kinds())"))


def _open(browser, app_url, shell):
    open_couch(browser, app_url, shell, "1920x1080", False)


def _next_tab(browser, shell):
    """The page's NEXT own tab, by the key this shell gives it: LB/RB (Tab) on
    Rail and Guide; on Bands the page row takes focus (Up from the top row) and
    Right moves along it, since LB/RB there are the five groups."""
    if shell == "bands":
        _key(browser, "ArrowUp")
        _key(browser, "ArrowRight")
    else:
        _key(browser, "Tab")
    time.sleep(0.3)


def _go_to(browser, shell, dest):
    """Take a place the way this shell takes it. Rail and Bands: the test door
    (their lists are the destinations). Guide has no list in the door — its
    drawer is the way around (View, then the row), so the pad's own path is used."""
    if shell == "guide":
        _key(browser, "v")                                  # View: Everything (the drawer)
        assert _wait(browser, "!!document.querySelector('.fs-nav-item[data-dest=\"%s\"]')" % dest), (
            f"guide's drawer has no row for {dest}")
        browser.eval("document.querySelector('.fs-nav-item[data-dest=\"%s\"]').click()" % dest)
    else:
        browser.eval(f"window.__couch.go('{dest}')")


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("page", PAGES)
def test_every_page_is_reachable_in_every_shell(browser, app_url, shell, page):
    """The shell lists the page as a place, and taking it puts its kind on top of
    the stack, painted by the page's own module."""
    _open(browser, app_url, shell)
    if shell != "guide":
        dests = browser.eval("JSON.stringify(window.__couch.dests())")
        assert page in json.loads(dests), f"{shell} has no place for {page}: {dests}"
    _go_to(browser, shell, page)
    assert _wait(browser, f"window.__couch.kinds().slice(-1)[0] === '{page}'"
                 f" && document.querySelector('#fs-stage')?.dataset.page === '{page}'"), (
        f"{shell}: {page} did not open its own page: {_kinds(browser)}")


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("page", PAGES)
def test_every_page_leads_with_real_art(browser, app_url, shell, page):
    """Its first tab with games paints pictures, and one of them has loaded
    (naturalWidth > 0). The tabs are walked with LB/RB until one has a picture,
    so a page whose first tab is empty for this library still shows art."""
    _open(browser, app_url, shell)
    _go_to(browser, shell, page)
    assert _wait(browser, f"document.querySelector('#fs-stage')?.dataset.page === '{page}'")
    loaded = False
    for _ in range(4):
        loaded = _wait(browser, "[...document.querySelectorAll('#fs-stage .fs-card img')]"
                                ".some((i) => i.complete && i.naturalWidth > 0)", seconds=6)
        if loaded:
            break
        _next_tab(browser, shell)
    if not loaded:
        diag = browser.eval("JSON.stringify({page: document.querySelector('#fs-stage')?.dataset.page,"
                            " cards: document.querySelectorAll('#fs-stage .fs-card').length,"
                            " text: (document.querySelector('#fs-stage')?.innerText || '').slice(0, 300), imgs: [...document.querySelectorAll('#fs-stage .fs-card img')].slice(0, 3)"
                            ".map((i) => [i.getAttribute('src'), i.complete, i.naturalWidth])})")
        raise AssertionError(f"{shell}: {page} shows no loaded picture on any of its tabs: {diag}")


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
@pytest.mark.parametrize("page", PAGES)
def test_b_returns_from_every_page(browser, app_url, shell, page):
    """B takes the page down and lands on the kind under it."""
    _open(browser, app_url, shell)
    _go_to(browser, shell, page)
    assert _wait(browser, f"window.__couch.kinds().slice(-1)[0] === '{page}'")
    before = _kinds(browser)
    _key(browser, "Escape")
    time.sleep(0.4)
    after = _kinds(browser)
    under = before[-2] if len(before) > 1 else "home"    # a destination's root goes Home
    assert after[-1] == under and after[-1] != page, (
        f"{shell}: B on {page} did not return to {under}: {before} → {after}")


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_recently_added_is_a_place_and_opens_its_games(browser, app_url, shell):
    """Recently added is a place in every shell's list, and it opens a wall of games."""
    _open(browser, app_url, shell)
    if shell != "guide":
        dests = json.loads(browser.eval("JSON.stringify(window.__couch.dests())"))
        assert "wall:recent" in dests, f"{shell}: Recently added is not a place: {dests}"
    _go_to(browser, shell, "wall:recent")
    assert _wait(browser, "window.__couch.kinds().slice(-1)[0] === 'wall'"), (
        f"{shell}: Recently added did not open a wall: {_kinds(browser)}")
    assert _wait(browser, "document.querySelectorAll('#fs-stage .fs-card').length > 0"), (
        f"{shell}: Recently added shows no games")


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_a_studios_games_open_from_the_game_pages_more_sheet(browser, app_url, shell):
    """The studio's games open as a wall from the game page's More sheet ("More
    by <developer>"), reached by the More button on the bar (in Bands, X jumps to
    Manage). B returns to the screen the game was opened from."""
    _open(browser, app_url, shell)
    browser.eval("window.__couch.go('wall:all')")
    assert _wait(browser, "document.querySelectorAll('#fs-stage .fs-card').length > 0")
    from_kinds = _kinds(browser)
    browser.eval("window.__couch.go('game')")
    assert _wait(browser, "window.__couch.kinds().slice(-1)[0] === 'detail'"), _kinds(browser)
    browser.eval("document.querySelector('.fs-act[data-act=\"more\"]').click()")
    assert _wait(browser, "[...document.querySelectorAll('.fs-list-item')]"
                          ".some((el) => /^More by Beta Studio/.test(el.textContent.trim()))"), (
        f"{shell}: the game's More sheet has no 'More by' line")
    browser.eval("[...document.querySelectorAll('.fs-list-item')]"
                 ".find((el) => /^More by Beta Studio/.test(el.textContent.trim())).click()")
    assert _wait(browser, "window.__couch.kinds().slice(-1)[0] === 'wall'"), _kinds(browser)
    assert _wait(browser, "[...document.querySelectorAll('#fs-stage .fs-card')]"
                          ".length > 0"), f"{shell}: the studio's wall is empty"
    _key(browser, "Escape")
    assert _wait(browser, f"JSON.stringify(window.__couch.kinds()) === {json.dumps(json.dumps(from_kinds))}"), (
        f"{shell}: B did not return to where the game was opened from: {from_kinds} → {_kinds(browser)}")


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_backlog_is_the_pile_and_its_moods_narrow_it(browser, app_url, shell):
    """Backlog is the pile itself (plan or playing), not a flat wall: its head
    line counts the same games the cards show, and LB moves to a mood that
    narrows the list. The old place was a wall with a filter and no moods."""
    _open(browser, app_url, shell)
    _go_to(browser, shell, "backlog")
    assert _wait(browser, "document.querySelector('#fs-stage')?.dataset.page === 'backlog'"
                          " && document.querySelectorAll('#fs-stage .fs-card').length > 0")
    head = browser.eval("(document.querySelector('.fs-shelfpage-head')||{}).textContent || ''")
    everything = browser.eval("document.querySelectorAll('#fs-stage .fs-card').length")
    assert head.startswith(f"{everything} game") and "in the pile" in head, (
        f"{shell}: the pile's head says {head!r} but shows {everything} cards")
    _next_tab(browser, shell)                              # LB/RB: the next mood
    assert _wait(browser, "document.querySelector('#fs-stage')?.dataset.page === 'backlog'")
    narrowed = browser.eval("document.querySelectorAll('#fs-stage .fs-card').length")
    assert narrowed <= everything, f"{shell}: a mood shows more than the pile: {narrowed} > {everything}"


# A game owned on two stores is ONE entry in the pile on every surface: the
# desktop Backlog and the couch Backlog read the same merged pool.
_PILE_TOTAL = """
(async () => {
  const games = await (await fetch('/api/games')).json();
  const s = await (await fetch('/api/settings')).json();
  const D = await import('/js/backlog-derive.js');
  return D.pileCounts(D.backlogPool(games, s.display ?? {})).total;
})()
"""

_COUCH_PILE = """
(() => {
  const cards = [...document.querySelectorAll('#fs-stage .fs-card')];
  return JSON.stringify({
    head: (document.querySelector('.fs-shelfpage-head') || {}).textContent || '',
    cards: cards.length,
    gamma: cards.filter((c) => c.textContent.includes('Gamma Gate')).length,
  });
})()
"""


@pytest.fixture(scope="module")
def merged_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app
    from tests.test_ui_couch import _add_second_store_copy

    data_dir = tmp_path_factory.mktemp("couchpilemerge")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    _seed(data_dir)
    # Alpha and Beta are not pile games (JUNK_RE reads "alpha" and "beta" as test
    # builds), so the copy is of Gamma Gate, which is in the pile
    _add_second_store_copy(data_dir, title="Gamma Gate")
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest_edge
@pytest.mark.parametrize("shell", SHELLS)
def test_couch_backlog_merges_store_copies_like_the_desktop(browser, merged_url, shell):
    """A game owned on two stores is ONE entry in the couch Backlog, and the head
    count is the desktop pile's count for the same library (pileCounts over
    backlogPool). Before the fix couch read the raw pile: Gamma Gate twice."""
    browser.goto(f"{merged_url}/?t={time.time():.6f}#/backlog")
    assert _wait(browser, "document.querySelectorAll('.bl-tile').length > 0")
    desktop = browser.eval("document.querySelectorAll('.bl-tile').length")
    expected = browser.eval(_PILE_TOTAL, await_promise=True)
    assert desktop == expected, f"desktop pile shows {desktop}, derivation says {expected}"

    _open(browser, merged_url, shell)
    _go_to(browser, shell, "backlog")
    assert _wait(browser, "document.querySelector('#fs-stage')?.dataset.page === 'backlog'"
                          " && document.querySelectorAll('#fs-stage .fs-card').length > 0")
    seen = json.loads(browser.eval(_COUCH_PILE))
    assert seen["gamma"] == 1, f"{shell}: Gamma Gate shows {seen['gamma']} times, not once: {seen}"
    assert seen["cards"] == expected, f"{shell}: {seen['cards']} cards, desktop pile {expected}"
    assert seen["head"].startswith(f"{expected} game") and "in the pile" in seen["head"], (
        f"{shell}: head says {seen['head']!r}, pile is {expected}")
