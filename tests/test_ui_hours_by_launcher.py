"""Pressing a game's hours opens "hours by launcher", driven in a real page.

Clicking it shows every launcher next to the hours recorded for it, if any.
Headless Edge over CDP
on a throwaway data dir: the rail's headline is the sum every page counts;
pressing it opens the one dialog with a row per launcher beside its hours,
Steam's own number and GOG Galaxy's reading of Steam on ONE row, and the rows'
total equal to the headline. Swept at 1920/1280/1024 x 1080/720 with a game on
nine launchers (the crowded case is the only one that overflows): the panel
stays in the window, the total and Close stay inside the panel, no row's text
leaves its row (css-rules: "exactly one child of a .modal may grow").
"""
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()
H = 3600

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the hours-by-launcher net DID NOT RUN. Check by "
    "hand: open Factorio, press the big hours number under 'Your time here', "
    "and see Steam's hours beside orbit's, adding up to that number."))

SIZES = [(w, h) for w in (1920, 1280, 1024) for h in (1080, 720)]


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.db import games_repo
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("hbl")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["STORE_EXTRAS_FETCHER"] = lambda *a, **k: {}
    app.config["DLC_RESOLVER"] = lambda *a, **k: []
    conn = db.connect(data_dir / "library.db")
    for gid, title, prov, orbit, account, typed in (
            (1, "Factorio", "steam", 2280, 1706400, None),
            (2, "Everywhere", "steam", 7200, 360000, 18000)):
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " installed, owned, total_playtime_secs, account_playtime_secs,"
            " manual_playtime_secs, added_at, updated_at)"
            " VALUES (?,?,?,?,?,0,1,?,?,?,'2026-01-01','2026-01-01')",
            (gid, title, title.lower(), prov, str(gid), orbit, account, typed))
    games_repo.replace_imported_hours(conn, "galaxy", [
        (1, "galaxy:steam", 1656000, None),
        (2, "galaxy:steam", 350000, None), (2, "galaxy:xbox", 90000, None),
        (2, "galaxy:epic", 80000, None), (2, "galaxy:gog", 70000, None),
        (2, "galaxy:psn", 60000, None), (2, "galaxy:ea", 50000, None),
        (2, "galaxy:battlenet", 40000, None), (2, "galaxy:ubisoft", 30000, None)])
    conn.commit()
    conn.close()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1440, 900)
    yield b
    b.close()


def _wait(browser, cond, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({cond})"):
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


def _open(browser, app_url, gid):
    browser.goto(f"{app_url}/?t={time.time():.6f}#/game/{gid}")
    assert _wait(browser, "document.querySelector('#hours-total')", 25.0)
    browser.eval("document.querySelector('#hours-total').click()")
    assert _wait(browser, "document.querySelector('#app-dialog .hours-view')", 5)


# The OPEN dialog, read by computed display (a node can merely exist).
READ = r"""(() => {
  const d = document.getElementById('app-dialog');
  if (!d || getComputedStyle(d).display === 'none') return null;
  const box = (el) => el.getBoundingClientRect();
  const m = box(d.querySelector('.modal')), row = box(d.querySelector('.dlg-row'));
  const total = box(d.querySelector('.hbl-total'));
  const out = [];
  for (const el of d.querySelectorAll('.hbl-row *, .hbl-total *')) {
    const b = box(el), p = box(el.closest('.hbl-row, .hbl-total'));
    if (b.width && (b.right > p.right + .5 || b.left < p.left - .5)) out.push(el.className);
  }
  return {
    headline: document.querySelector('#hours-total b').textContent.trim(),
    total: d.querySelector('.hbl-total b').textContent.trim(),
    rows: [...d.querySelectorAll('.hbl-row')].map((r) =>
      [r.querySelector('.hbl-name b').textContent.trim(),
       r.querySelector('.hbl-secs').textContent.trim()]),
    steamLine: d.querySelector('.hbl-row small')?.textContent || '',
    inWindow: m.top >= 0 && m.left >= 0 && m.bottom <= innerHeight && m.right <= innerWidth,
    buttonsInside: row.bottom <= m.bottom + .5,
    totalAboveButtons: total.bottom <= row.top + .5,
    escaped: out,
  };
})()"""


def test_pressing_the_hours_lists_every_launcher_and_adds_up_to_the_headline(
        browser, app_url):
    browser.resize(1440, 900)
    _open(browser, app_url, 1)
    v = browser.eval(READ)
    assert v["headline"] == v["total"] == "475 h", v      # 474 h + 38 min
    assert v["rows"] == [["Steam", "474 h"], ["Timed by orbit", "38 min"]], v
    # one launcher read twice: both readings shown, counted once
    assert "GOG Galaxy" in v["steamLine"] and "counted once" in v["steamLine"], v
    browser.eval("document.querySelector('#app-dialog [data-v=\"__cancel\"]').click()")
    assert _wait(browser, "!document.getElementById('app-dialog')", 5)


@pytest.mark.parametrize("size", SIZES, ids=lambda s: f"{s[0]}x{s[1]}")
def test_nine_launchers_stay_inside_the_panel_at_every_window_size(
        browser, app_url, size):
    browser.resize(*size)
    _open(browser, app_url, 2)
    v = browser.eval(READ)
    assert len(v["rows"]) == 10 and v["headline"] == v["total"], v   # 8 stores + orbit + typed
    assert v["inWindow"] and v["buttonsInside"] and v["totalAboveButtons"], (size, v)
    assert v["escaped"] == [], (size, v)
    browser.eval("document.querySelector('#app-dialog [data-v=\"__cancel\"]').click()")
    assert _wait(browser, "!document.getElementById('app-dialog')", 5)
