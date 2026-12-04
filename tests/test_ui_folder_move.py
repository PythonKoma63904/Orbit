""""Is this the same game?" — asked in a real engine, answered three ways.

A user renamed three game folders on disk. Each old entry holds the playtime
and art; each new folder turns up as a new game. Clicking the bell's notice (how
an automatic scan asks) must put the question up with the old game's cover and
name, and each answer must do exactly what its button says:

* Yes   -> the old entry, SAME id, now points at the new folder
* No    -> the folder is offered in the review list and added as a new game
* later -> nothing at all changes, and the next scan asks again
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the renamed-folder question DID NOT RUN. Check "
    "by hand: link a folder, add a game from it, rename the game's folder in "
    "Explorer, press Rescan on that folder — orbit must ask 'Is this the same "
    "game?' with the game's cover, and Yes must keep its playtime."))

VIEW = (1600, 1000)
GAMES = ("Hades", "Celeste", "Hollow Knight")


def _seed(data_dir, root):
    from PIL import Image

    from app import config, db, notices, scanner

    fid = scanner.source_id_for_path(root)
    config.save_settings(data_dir, {
        **config.DEFAULT_SETTINGS, "onboarded": True,
        "scan_roots": [{"id": fid, "path": str(root), "name": "Games",
                        "enabled": True}]})
    (data_dir / "media" / "covers").mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (120, 180), (90, 40, 60)).save(
        data_dir / "media" / "covers" / "1.jpg")
    conn = db.connect(data_dir / "library.db")
    db.migrate(conn)
    ids = {}
    for i, title in enumerate(GAMES):
        exe = title.replace(" ", "") + ".exe"
        old = root / title
        new = root / f"{title} (renamed)"
        new.mkdir(parents=True)
        (new / exe).write_bytes(b"x" * 100)
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " install_dir, exe_path, installed, cover_path, total_playtime_secs,"
            " added_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, 0,"
            " 'covers/1.jpg', ?, '2026-01-01', '2026-01-01')",
            (100 + i, title, title.lower(), fid, scanner.normalize_path(old),
             str(old), str(old / exe), 3600 * (i + 2)))
        ids[title] = 100 + i
    conn.commit()
    notices.add(conn, "moved", "100>x", title="Did you rename the folder of Hades?",
                body="orbit found a new folder. Click to check whether it's the "
                     "same game.")
    conn.close()
    return ids


@pytest.fixture(scope="module")
def served(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    base = tmp_path_factory.mktemp("foldermove")
    data_dir, root = base / "data", base / "Games"
    root.mkdir()
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    ids = _seed(data_dir, root)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}", root, ids
    server.close()


@pytest.fixture(scope="module")
def browser(served):
    b = Browser(EDGE)
    b.resize(*VIEW)
    yield b
    b.close()


def _until(browser, expr, timeout=15.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({expr})"):
                return
        except RuntimeError:
            pass
        time.sleep(0.2)
    pytest.fail(f"never became true within {timeout:.0f}s: {expr}")


def _js(browser, body):
    out = browser.eval(
        "(async () => {" + body + "})().then((v) => JSON.stringify(v ?? null))",
        await_promise=True)
    return json.loads(out) if out else None


ASKED = ("(() => { const d = document.querySelector('#app-dialog');"
         " return d && getComputedStyle(d).display !== 'none'"
         " && d.querySelector('h2').textContent === 'Is this the same game?'; })()")


def _question(browser):
    """What the open question shows, read from the OPENED dialog itself."""
    _until(browser, ASKED)
    return _js(browser, """
      const d = document.querySelector('#app-dialog');
      const img = d.querySelector('.dlg-item-art');
      const r = d.querySelector('.modal').getBoundingClientRect();
      return {game: d.querySelector('.dlg-item-title').textContent,
              cover: img && img.tagName === 'IMG' ? img.naturalWidth : 0,
              msg: d.querySelector('.dlg-msg').textContent,
              buttons: [...d.querySelectorAll('.dlg-row button')]
                .map((b) => b.textContent.trim()),
              rows: new Set([...d.querySelectorAll('.dlg-row button')]
                .map((b) => Math.round(b.getBoundingClientRect().top))).size,
              inside: r.top >= 0 && r.bottom <= innerHeight
                && r.left >= 0 && r.right <= innerWidth};""")


def _answer(browser, label):
    _js(browser, f"""
      [...document.querySelectorAll('#app-dialog .dlg-row button')]
        .find((b) => b.textContent.trim() === {json.dumps(label)}).click();
      await new Promise((x) => setTimeout(x, 400));""")


def _games(url):
    import urllib.request
    with urllib.request.urlopen(f"{url}/api/games") as r:
        return {g["id"]: g for g in json.loads(r.read())}


def test_the_bell_asks_and_each_answer_does_what_it_says(browser, served):
    url, root, ids = served
    browser.goto(f"{url}/?t={time.time():.6f}#/")
    _until(browser, "document.querySelector('#bell')", 25.0)
    _js(browser, """
      window.__errs = [];
      addEventListener('error', (e) => window.__errs.push(String(e.message)));
      addEventListener('unhandledrejection',
        (e) => window.__errs.push(String(e.reason)));
      document.querySelector('#bell').click();
      for (let i = 0; i < 50 && !document.querySelector('.bell-item.tone-folder'); i++)
        await new Promise((x) => setTimeout(x, 100));
      document.querySelector('.bell-item.tone-folder').click();""")

    seen = {}
    for _ in GAMES:
        q = _question(browser)
        seen[q["game"]] = q
        assert q["cover"] > 0, q                     # the game's art, not a blank box
        assert q["inside"], q
        assert q["buttons"] == ["Yes, same game", "No, new game",
                                "Not now"], q
        assert str(root / f"{q['game']} (renamed)") in q["msg"], q
        _answer(browser, {"Hades": "Yes, same game",
                          "Celeste": "No, new game",
                          "Hollow Knight": "Not now"}[q["game"]])
    assert set(seen) == set(GAMES)
    assert "2 h 0 min of play" in seen["Hades"]["msg"]

    # "No" lands in the ordinary review list — Celeste, and only Celeste
    _until(browser, "document.querySelector('.folder-review')")
    listed = _js(browser, """
      return [...document.querySelectorAll('.review-title')].map((x) => x.value);""")
    assert listed == ["Celeste (renamed)"], listed
    _js(browser, """
      document.querySelector('.review-add').click();
      for (let i = 0; i < 50 && document.querySelector('.folder-review'); i++)
        await new Promise((x) => setTimeout(x, 100));""")

    games = _games(url)
    hades = games[ids["Hades"]]
    assert hades["install_dir"] == str(root / "Hades (renamed)"), hades
    assert hades["installed"] == 1 and hades["total_playtime_secs"] == 7200
    assert not [g for g in games.values()
                if g["id"] != ids["Hades"] and "Hades" in g["title"]]
    # No: the old Celeste is untouched, and the folder is a game of its own
    assert games[ids["Celeste"]]["installed"] == 0
    assert [g["install_dir"] for g in games.values()
            if g["id"] not in ids.values()] == [str(root / "Celeste (renamed)")]
    # later: nothing moved, nothing added
    assert games[ids["Hollow Knight"]]["installed"] == 0
    assert len(games) == 4
    assert _js(browser, "return window.__errs;") == []

    # ...and the next scan asks about Hollow Knight, and only that
    _js(browser, """
      const m = await import('/js/folder-review.js');
      window.__again = m.askAboutRenamedFolders();""")
    assert _question(browser)["game"] == "Hollow Knight"
    _answer(browser, "Not now")


@pytest.mark.parametrize("w,h", [(1920, 1080), (1280, 720), (1024, 720)])
def test_the_question_fits_the_window(browser, served, w, h):
    url, root, ids = served
    browser.resize(w, h)
    try:
        browser.goto(f"{url}/?t={time.time():.6f}#/")
        _until(browser, "document.querySelector('#bell')", 25.0)
        _js(browser, """
          const m = await import('/js/folder-review.js');
          m.askAboutRenamedFolders();""")
        q = _question(browser)
        assert q["inside"], (w, h, q)
        assert q["rows"] == 1, (w, h, q)         # three answers, one row
        _answer(browser, "Not now")
    finally:
        browser.resize(*VIEW)
