"""The Library wall must not move after it is first painted.

The keys banner ("add a free IGDB or SteamGridDB key") sits in the flow above
the grid. It used to be set by the 2 s poll, so on a copy with no key the wall
rendered, then the banner arrived 2-4 s later and pushed every cover down 41px.
The guard samples the wall for several seconds after it first appears and
asserts that nothing above it changed. Skips loudly without Edge.
"""
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()
needs_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the settle guard DID NOT RUN. Check by hand: "
    "open All games on a copy with no API key and watch the covers — they must "
    "not drop when the keys banner appears."))

WALL_READY = ("document.querySelectorAll('#grid .poster').length >= 12 && "
              "document.querySelector('#grid .hltb-chip')")
SAMPLE = ("JSON.stringify([document.querySelector('#grid').getBoundingClientRect().top,"
          " document.querySelector('#grid .src-badge')"
          "?.getBoundingClientRect().top])")


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("settle")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    conn = db.connect(data_dir / "library.db")
    for i in range(24):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, hltb_main_secs, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, ?, ?, '2026-01-01', '2026-01-01')",
            (f"Game {i:02d}", f"game {i:02d}", f"s{i}", i % 2, 3600 * (i + 2)))
    conn.commit()
    conn.close()
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@needs_edge
def test_the_wall_does_not_move_after_it_first_paints(app_url):
    b = Browser(EDGE)
    try:
        b.resize(1920, 1080)
        b.goto(f"{app_url}/?t={time.time():.6f}#/library")
        deadline = time.time() + 25
        while time.time() < deadline and not b.eval(f"!!({WALL_READY})"):
            time.sleep(0.1)
        seen = []
        end = time.time() + 5
        while time.time() < end:
            seen.append(b.eval(SAMPLE))
            time.sleep(0.15)
    finally:
        b.close()
    first = seen[0]
    moved = [s for s in seen if s != first]
    assert not moved, f"the wall moved after its first paint: {first} -> {moved[0]}"
