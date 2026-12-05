"""orbit's own updates, driven in a real page.

Headless Edge over CDP on a throwaway data dir. The updater behind the page is
the real `app.updater.Updater` with its outside doors replaced: GitHub's
answer is a dict, the "download" writes known bytes, and the "installer" only
records the command line it would have been started with — nothing here goes
online or starts a process.

What is proved: the welcome wizard offers the switch UNTICKED and saves a
tick; Settings → Automation → Updates walks check → "Update now" → an OK →
the installer started with /relaunch=1; and the "orbit X is ready" toast asks
the same question when clicked.
"""
import hashlib
import threading
import time
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the updates net DID NOT RUN. Check by hand: "
    "the welcome wizard's last step has 'Update orbit automatically' UNticked; "
    "Settings → Automation → Updates → Check now names the newest version."))

NEW = "99.0.0"
PAYLOAD = b"MZ fake installer " * 500
_DATA = {}


def _fake_updater(data_dir, folder):
    from app import config, updater
    launches = []
    rel = {
        "tag_name": f"v{NEW}", "draft": False, "prerelease": False,
        "html_url": f"https://github.com/{updater.REPO}/releases/tag/v{NEW}",
        "assets": [{
            "name": f"orbit-setup-{NEW}.exe", "size": len(PAYLOAD),
            "digest": "sha256:" + hashlib.sha256(PAYLOAD).hexdigest(),
            "browser_download_url":
                f"{updater.DOWNLOAD_PREFIX}v{NEW}/orbit-setup-{NEW}.exe"}],
    }

    def download(url, dest, progress):
        Path(dest).write_bytes(PAYLOAD)
        progress(len(PAYLOAD))

    u = updater.Updater(
        current=updater.current_version(),
        settings=lambda: config.load_settings(data_dir),
        fetch=lambda: rel, download=download,
        launch=lambda path, args: launches.append(list(args)),
        folder=folder, exe=Path(r"C:\orbit\orbit.exe"), mode_of=lambda exe: "user",
        game_running=lambda: False, log_dir=data_dir / "logs")
    return u, launches


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("updata")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _DATA.update(dir=data_dir, app=app, tmp=tmp_path_factory.mktemp("upd"))
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


def _goto(browser, url, ready, timeout=25.0):
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    return _wait(browser, ready, timeout)


def _wait(browser, cond, timeout=12.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({cond})"):
                return True
        except Exception:
            pass
        time.sleep(0.2)
    return False


def _setting(key):
    from app import config
    config.forget_cached_settings()
    return config.load_settings(_DATA["dir"])[key]


def _reset(**values):
    from app import config
    config.update_settings(_DATA["dir"], lambda s: s.update(values))


def _fresh_updater():
    u, launches = _fake_updater(_DATA["dir"], _DATA["tmp"] / f"f{time.time_ns()}")
    _DATA["app"].config["UPDATER"] = u
    return u, launches


def _click(browser, sel):
    browser.eval(f"document.querySelector({sel!r}).click()")


def test_the_welcome_wizard_offers_updates_unticked_and_saves_a_tick(browser, app_url):
    _reset(auto_update=False)
    _fresh_updater()
    assert _goto(browser, f"{app_url}/#/welcome", "document.querySelector('#ob-start')")
    _click(browser, "#ob-start")
    assert _wait(browser, "document.querySelector('#ob-keys-skip')")
    _click(browser, "#ob-keys-skip")
    assert _wait(browser, "document.querySelector('#ob-auto-update')"), (
        "the wizard's last step has no 'Update orbit automatically'")
    box = browser.eval("""(() => {
      const b = document.querySelector('#ob-auto-update').getBoundingClientRect();
      return { checked: document.querySelector('#ob-auto-update').checked,
               w: b.width, h: b.height };
    })()""")
    assert box["checked"] is False, "off unless the user turns it on"
    assert box["w"] <= 20 and box["h"] <= 20, (
        f"the wizard's key-field rule stretched the tick box: {box}")
    _click(browser, "#ob-auto-update")
    deadline = time.time() + 8
    while time.time() < deadline and _setting("auto_update") is not True:
        time.sleep(0.2)
    assert _setting("auto_update") is True, "ticking it in the wizard saved nothing"
    _click(browser, "#ob-auto-update")
    deadline = time.time() + 8
    while time.time() < deadline and _setting("auto_update") is not False:
        time.sleep(0.2)
    assert _setting("auto_update") is False


def test_settings_check_then_update_now_starts_the_installer_after_asking(browser, app_url):
    _reset(auto_update=False)
    _, launches = _fresh_updater()
    line = "document.querySelector('#upd-line')"
    assert _goto(browser, f"{app_url}/#/settings/automation",
                 f"{line} && {line}.textContent.includes('You have orbit')")
    assert browser.eval("document.querySelector('#upd-auto').checked") is False
    assert browser.eval("document.querySelector('#upd-act').textContent") == "Check now"
    _click(browser, "#upd-act")
    assert _wait(browser, f"{line}.textContent.includes('{NEW} is out')"), (
        browser.eval(f"{line}.textContent"))
    assert browser.eval("document.querySelector('#upd-act').textContent") == "Update now"
    assert launches == [], "a check alone started something"
    _click(browser, "#upd-act")
    assert _wait(browser, "document.querySelector('#app-dialog h2')"), "no question asked"
    assert browser.eval("document.querySelector('#app-dialog h2').textContent") \
        == f"Update to orbit {NEW}?"
    _click(browser, '#app-dialog button[data-v="__ok"]')
    deadline = time.time() + 10
    while time.time() < deadline and not launches:
        time.sleep(0.2)
    assert launches and "/relaunch=1" in launches[0], launches
    assert _wait(browser, f"{line}.textContent.startsWith('Installing')")


def test_switching_it_on_in_settings_saves_and_looks_at_once(browser, app_url):
    _reset(auto_update=False)
    u, launches = _fresh_updater()
    assert _goto(browser, f"{app_url}/#/settings/automation",
                 "document.querySelector('#upd-line')?.textContent")
    _click(browser, "#upd-auto")
    assert _wait(browser, "document.querySelector('#upd-line').textContent"
                          ".includes('installs when you close orbit')"), (
        browser.eval("document.querySelector('#upd-line').textContent"))
    assert _setting("auto_update") is True
    assert u.status()["state"] == "ready" and launches == [], (
        "switching it on downloads — it never installs over the open window")


def test_the_ready_notice_asks_to_restart_and_update(browser, app_url):
    from app import db, notices
    _reset(auto_update=True)
    u, launches = _fresh_updater()
    u.check()
    u.download()
    assert u.status()["state"] == "ready"
    conn = db.connect(_DATA["dir"] / "library.db")
    try:
        notices.add(conn, "update", NEW, title=f"orbit {NEW} is ready",
                    body="It installs when you close orbit. "
                         "Click to restart and update now.")
    finally:
        conn.close()
    assert _goto(browser, f"{app_url}/#/library", "document.querySelector('#view')")
    toast = "[...document.querySelectorAll('.app-toast')].find(t => " \
            f"t.textContent.includes('{NEW} is ready'))"
    assert _wait(browser, toast, timeout=20), "the ready notice never popped"
    browser.eval(f"{toast}.click()")
    assert _wait(browser, "document.querySelector('#app-dialog h2')")
    assert browser.eval("document.querySelector('#app-dialog h2').textContent") \
        == f"Update to orbit {NEW}?"
    _click(browser, '#app-dialog button[data-v="__cancel"]')
    time.sleep(0.5)
    assert launches == [], "'Not now' started the installer"
    _reset(auto_update=False)
