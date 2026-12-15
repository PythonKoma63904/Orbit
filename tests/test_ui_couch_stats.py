"""Couch's Stats: the year told in five chapters
— Your library · Most played · Genres · Greats · Finale — walked with LB/RB.

Art, not charts: every chapter LEADS with a picture of one of the user's
games, and the figures sit beside it as plain lines. The fixture gives the
seeded games real pictures (the seed has none), so the picture tests look at
what a sofa would see, not at a broken-image box.
"""
import threading
import time
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import _key, open_couch
from tests.test_ui_couch import _seed, _seed_couch_extras

EDGE = find_edge()

pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch Stats NET DID NOT RUN. Check by hand: open "
    "couch, go to Stats, LB/RB through the five chapters; each opens on a picture."))

CHAPTERS = ["Your library", "Most played", "Genres", "Greats", "Finale"]


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from PIL import Image
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchstats")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    # Real pictures for the seeded games: one small file per game under media/.
    from app import db
    media = Path(data_dir) / "media" / "test-art"
    media.mkdir(parents=True, exist_ok=True)
    conn = db.connect(data_dir / "library.db")
    for i, (gid,) in enumerate(conn.execute("SELECT id FROM games").fetchall()):
        Image.new("RGB", (96, 128), (40 + (i * 37) % 180, 70, 160)).save(media / f"{gid}.png")
        conn.execute("UPDATE games SET background_path = ? WHERE id = ?",
                     (f"test-art/{gid}.png", gid))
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


def _open_stats(browser, app_url):
    browser.goto(f"{app_url}/?t={time.time():.6f}#/")   # localStorage needs a real page
    time.sleep(0.5)
    open_couch(browser, app_url, "rail", "1920x1080", False)
    browser.eval("window.__couch.go('stats')")
    assert _wait(browser, "!!document.querySelector('.fs-ch')"), (
        "the Stats chapter never painted")


def _chapter(browser):
    return browser.eval("(document.querySelector('.fs-ch')||{}).dataset?.chapter || ''")


@pytest_edge
def test_every_chapter_leads_with_art(browser, app_url):
    """Each of the five chapters opens on a picture: the first thing in the
    chapter is its art, and that art is a real image, not a box of text."""
    _open_stats(browser, app_url)
    seen = []
    for _ in range(len(CHAPTERS)):
        assert _wait(browser, "!!document.querySelector('.fs-ch')")
        lead = browser.eval("""(() => {
          const ch = document.querySelector('.fs-ch');
          const first = ch.firstElementChild;
          const pic = first && first.firstElementChild;
          return { chapter: ch.dataset.chapter, figure: first && first.className,
                   pic: pic ? pic.tagName : null, src: pic && pic.getAttribute('src') };
        })()""")
        seen.append(lead["chapter"])
        assert lead["figure"] == "fs-ch-art", f"{lead['chapter']} does not lead with its art: {lead}"
        assert lead["pic"] == "IMG", f"{lead['chapter']} leads with no picture: {lead}"
        assert lead["src"], lead
        _key(browser, "Tab")                       # RB: the next chapter
        time.sleep(0.2)
    assert len(set(seen)) == len(CHAPTERS), seen


@pytest_edge
def test_no_chapter_is_a_chart(browser, app_url):
    """No svg, canvas or meter anywhere in a chapter (art over charts)."""
    _open_stats(browser, app_url)
    for _ in range(len(CHAPTERS)):
        _wait(browser, "!!document.querySelector('.fs-ch')")
        found = browser.eval("document.querySelectorAll('.fs-ch svg, .fs-ch canvas, "
                             ".fs-ch meter, .fs-ch progress').length")
        assert found == 0, f"a chapter draws a chart ({found} chart elements)"
        _key(browser, "Tab")
        time.sleep(0.2)


@pytest_edge
def test_lb_and_rb_walk_the_chapters_in_order(browser, app_url):
    _open_stats(browser, app_url)
    order, counters = [], []
    for _ in range(len(CHAPTERS)):
        _wait(browser, "!!document.querySelector('.fs-ch')")
        order.append(_chapter(browser))
        counters.append(browser.eval("(document.querySelector('.fs-ch-n')||{}).textContent || ''"))
        _key(browser, "Tab")
        time.sleep(0.2)
    assert order == ["intro", "most", "genres", "greats", "finale"], order
    assert counters == [f"{i} / 5" for i in range(1, 6)], counters
    _wait(browser, "document.querySelector('.fs-ch')?.dataset.chapter === 'intro'")
    assert _chapter(browser) == "intro", "RB past the last chapter wraps to the first"


@pytest_edge
def test_the_most_played_chapter_is_the_desktops_own_reading(browser, app_url):
    """The Most played chapter names the same top game and the same hours the
    desktop derives (stats-derive mostPlayed + effectiveSecs): one question, one
    derivation. The expected line is computed by the desktop's own modules."""
    _open_stats(browser, app_url)
    _key(browser, "Tab")                           # Most played
    assert _wait(browser, "document.querySelector('.fs-ch')?.dataset.chapter === 'most'")
    first = browser.eval("(document.querySelector('.fs-ch-lines li')||{}).textContent || ''")
    expected = browser.eval("""(async () => {
      const sd = await import('/js/stats-derive.js');
      const st = await import('/js/couch/pages/stats.js');
      const games = await (await fetch('/api/games')).json();
      const top = sd.mostPlayed(games, 1)[0];
      return top ? top.title + ' — ' + st.hoursText(sd.effSecs(top)) : '';
    })()""", await_promise=True)
    assert first == expected, f"couch says {first!r}, the desktop derives {expected!r}"
