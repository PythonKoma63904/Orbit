"""Restore from a backup, driven end to end in real headless Edge.

The requirement for a restore: it must bring the old settings back exactly as
they were before, or it is a problem. None of this shows
in a static screenshot: the box is a default you have to SEE ticked, the
dialog has to say what it will replace, and the restored theme only exists
after the reload the restore ends in. "A feature that can't be SEEN must be
DRIVEN" (UI audit).

Skips loudly without Edge, like the other UI nets.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the restore net DID NOT RUN. Check by hand "
    "before trusting this build: Settings → Backup & data → Restore from a "
    "backup must show 'Also restore my settings' ALREADY TICKED; restoring a "
    "backup made in another theme must say what came back in a dialog, and "
    "after it closes the app must be wearing the backup's theme."))


def _seed(data_dir, theme):
    from app import config, db
    config.ensure_data_layout(data_dir)
    conn = db.connect(data_dir / "library.db")
    db.migrate(conn)
    for i in range(24):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, added_at, updated_at) VALUES (?, ?, 'steam', ?,"
            " 1, 1, '2026-01-01T00:00:00+00:00', '2026-01-01T00:00:00+00:00')",
            (f"Game {i:02d}", f"game {i:02d}", str(i)))
    conn.commit()
    conn.close()
    s = config.load_settings(data_dir)
    s["onboarded"] = True
    s["display"]["theme"] = theme
    s["igdb_client_id"] = "USER-KEY"
    config.save_settings(data_dir, s)


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import backup, config
    from app.server import create_app

    # the backup: made while wearing Nebula, without API keys (the default)
    then = tmp_path_factory.mktemp("restore-then")
    _seed(then, "nebula")
    zip_path = backup.export_backup(then, tmp_path_factory.mktemp("zips"))

    data_dir = tmp_path_factory.mktemp("restore-now")
    _seed(data_dir, "light")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}", zip_path, data_dir
    server.close()
    config.forget_cached_settings()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    b.resize(1600, 1000)
    yield b
    b.close()


def _until(browser, expr, timeout=20.0, why=""):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({expr})"):
                return
        except RuntimeError:
            pass
        time.sleep(0.2)
    pytest.fail(why or f"{expr} never became true")


def _display(browser, sel):
    """Computed display, never the `hidden` attribute (docs/web-ui.md)."""
    return browser.eval(
        "(()=>{const e=document.querySelector(%s);if(!e)return null;"
        "return getComputedStyle(e).display;})()" % json.dumps(sel))


DIALOG_TEXT = ("(()=>{const d=document.querySelector('#app-dialog');"
               "return d && getComputedStyle(d).display!=='none'"
               " ? d.innerText : '';})()")


def test_a_restore_brings_the_users_settings_back_and_the_app_wears_them(
        browser, app_url):
    from app import config
    base, zip_path, data_dir = app_url
    browser.goto(f"{base}?t={time.time():.6f}#/settings/data")
    _until(browser, "document.querySelector('#bk-settings')")
    assert browser.eval("document.documentElement.dataset.theme") == "light"

    # the box is there, visible, and ALREADY ticked — a user must not need to
    # know a switch exists for their settings to come back
    assert _display(browser, "#bk-settings") not in (None, "none")
    assert browser.eval("document.querySelector('#bk-settings').checked") is True
    panel = browser.eval("document.querySelector('#bk-import')"
                         ".closest('.panel').innerText")
    assert "Account logins are never part of a backup" in panel, panel

    browser.eval("document.querySelector('#bk-path').value = %s"
                 % json.dumps(str(zip_path)))
    browser.eval("document.querySelector('#bk-import').click()")
    _until(browser, DIALOG_TEXT, why="no confirmation before replacing")
    asked = browser.eval(DIALOG_TEXT)
    assert "library and your settings" in asked, asked
    browser.eval("document.querySelector('#app-dialog [data-v=\"__ok\"]')"
                 ".click()")

    _until(browser, f"{DIALOG_TEXT}.includes('Restored 24 games')", 30,
           "the restore never said it had finished")
    said = browser.eval(DIALOG_TEXT)
    assert "your settings" in said, said
    browser.eval("document.querySelector('#app-dialog [data-v=\"__ok\"]')"
                 ".click()")

    # the reload puts the restored settings on screen
    _until(browser, "document.documentElement.dataset.theme === 'nebula'", 30,
           "the app did not come back wearing the backup's theme")
    config.forget_cached_settings()
    back = config.load_settings(data_dir)
    assert back["display"]["theme"] == "nebula"
    assert back["igdb_client_id"] == "USER-KEY", (
        "a backup made without API keys blanked the key the user has")
    assert browser.eval("JSON.stringify(window.__errs || [])") == "[]"
