"""Settings → Automation → "While gaming", in real Edge.

The two new controls sit where the user expects them: "Close the hidden
window while I play" directly under "Minimize to the tray when I launch a
game" (off until the user turns it on), and one tick per launcher orbit may close
again after a game (Epic, Ubisoft, Battle.net on; Steam off). Each saves only
its own key. At every window width and height the new rows read as a box
beside its words, inside the panel, with nothing over them.
"""
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()
pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the While-gaming net DID NOT RUN. Check by "
    "hand: Settings → Automation → While gaming shows 'Close the hidden "
    "window while I play' under 'Minimize to the tray', and four launcher "
    "ticks (Steam unticked)."))

_DATA = {}
READY = "document.querySelector('#tray-release')"


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("gaming")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _DATA.update(dir=data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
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


def _open(browser, app_url):
    browser.goto(f"{app_url}/?t={time.time():.6f}#/settings/automation")
    assert _wait(browser, READY), "the Automation panel never showed the switch"
    # a route change runs a View Transition, and while one runs every hit
    # test lands on <html> (its snapshot) — measure once it is over
    _wait(browser, "!document.documentElement.matches("
                   "':active-view-transition')", 5.0)


def _settings():
    from app import config
    config.forget_cached_settings()
    return config.load_settings(_DATA["dir"])


def test_the_switch_sits_under_minimize_and_starts_off(browser, app_url):
    _open(browser, app_url)
    got = browser.eval("""(() => {
      const rows = [...document.querySelectorAll('label.check-row')];
      const i = rows.findIndex((r) => r.querySelector('#tray-min'));
      return {next: rows[i + 1]?.querySelector('input')?.id,
              on: document.querySelector('#tray-release').checked};
    })()""")
    assert got == {"next": "tray-release", "on": False}, got


def test_the_switch_saves_its_own_key_only(browser, app_url):
    _open(browser, app_url)
    browser.eval("document.querySelector('#tray-release').click()")
    assert _wait(browser, "document.querySelector('#as-status').textContent"
                          ".includes('Saved')")
    tray = _settings()["tray"]
    assert tray == {"minimize_on_launch": True, "release_while_playing": True}


def test_the_launcher_ticks_show_user_defaults_and_save_one_each(browser, app_url):
    _open(browser, app_url)
    got = browser.eval("""Object.fromEntries([...document.querySelectorAll(
      '.close-launcher')].map((b) => [b.dataset.key, b.checked]))""")
    assert got == {"epic": True, "ubisoft": True, "battlenet": True,
                   "steam": False}, got
    browser.eval("document.querySelector('.close-launcher[data-key=steam]')"
                 ".click()")
    assert _wait(browser, "document.querySelector('#as-status').textContent"
                          ".includes('Saved')")
    deadline = time.time() + 5
    while time.time() < deadline and not _settings()["close_launchers"]["steam"]:
        time.sleep(0.1)
    assert _settings()["close_launchers"] == {
        "epic": True, "ubisoft": True, "battlenet": True, "steam": True}


# The rows this item added, measured at every size the user uses (every width AND height).
SIZES = [(w, h) for w in (1920, 1600, 1440, 1280, 1024)
         for h in (1080, 900, 800, 720)]
MEASURE = r"""(() => {
  const rows = [document.querySelector('#tray-release').closest('label'),
                ...[...document.querySelectorAll('.close-launcher')]
                   .map((b) => b.closest('label'))];
  const panel = rows[0].closest('section').getBoundingClientRect();
  const bad = [];
  for (const row of rows) {
    row.scrollIntoView({block: 'center', behavior: 'instant'});
    const box = row.querySelector('input').getBoundingClientRect();
    const r = row.getBoundingClientRect();
    // the first LINE of words: a text node's own line box, not the span
    // around them (a flex item is a block, as tall as all its lines)
    const walk = document.createTreeWalker(row, NodeFilter.SHOW_TEXT);
    let first = null;
    for (let n = walk.nextNode(); n && !first; n = walk.nextNode()) {
      if (!n.textContent.trim()) continue;
      const q = document.createRange();
      q.selectNodeContents(n);
      first = [...q.getClientRects()].find((c) => c.width > 0) || null;
    }
    const name = row.textContent.trim().replace(/\s+/g, ' ').slice(0, 30);
    if (getComputedStyle(row).display === 'none') bad.push(name + ': not shown');
    if (r.left < panel.left - 0.5 || r.right > panel.right + 0.5)
      bad.push(name + ': spills out of its panel');
    if (!first) bad.push(name + ': no words beside the box');
    else if (Math.abs((first.top + first.bottom) / 2
                      - (box.top + box.bottom) / 2) > 6)
      bad.push(name + ': box not on the first line');
    if (first && first.left - box.right > 14)
      bad.push(name + ': words far from the box');
    const hit = document.elementFromPoint((box.left + box.right) / 2,
                                          (box.top + box.bottom) / 2);
    if (hit !== row.querySelector('input') && !row.contains(hit))
      bad.push(name + ': something sits over its box (' + (hit ? (hit.id || hit.className || hit.tagName) : 'nothing') + ')');
  }
  return bad;
})()"""


def test_the_new_rows_hold_together_at_every_window_size(browser, app_url):
    bad = {}
    try:
        for w, h in SIZES:
            browser.resize(w, h)
            _open(browser, app_url)
            problems = browser.eval(MEASURE)
            if problems:
                bad[f"{w}x{h}"] = problems
    finally:
        browser.resize(1280, 800)
    assert not bad, bad
