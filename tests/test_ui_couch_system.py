"""Couch mode's power lines and its screen + sound picks, in
real headless Edge.

The ☰ menu ends with Sleep / Restart / Shut down under a hairline. A line is
HELD — A on the pad, Enter, or a finger / mouse button — for a second while a
ring fills; let go early and nothing happens. With a game still running the
menu names it, the lines refuse, and nothing reaches the server. The server's
POWER is a fake that only records (conftest makes the real calls raise), so
nothing here can sleep or switch off the PC it runs on.

Settings → Automation → Couch mode lists the screens and sound outputs by
their names (a fake desk and fake outputs, never a real one)
and saves the pick with its name.

What headless cannot prove — a real controller's feel, real sleep / restart /
shut down, the real audio switch and the real move onto another screen — is
checked by hand on a real PC.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.test_couch_devices import FakeAudio, FakePlacer, OLED_SPEAKERS
from tests.test_ui_couch import pin_guide, _frames, _seed, _settle_couch
from tests.wallpaper_fake import SIDE, BIG, FakeDesktop

EDGE = find_edge()
pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch power + devices net DID NOT RUN. "
    "Check by hand: couch mode → ☰ → the last three lines are Sleep, Restart, "
    "Shut down; a quick A does nothing, holding A fills a ring; with a game "
    "running the menu names it. Settings → Automation → Couch mode lists your "
    "screens and speakers by name."))

_ENV = {}


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchsys")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    calls = []
    app.config.update(POWER=calls.append, COUCH_AUDIO=FakeAudio(),
                      COUCH_PLACER=FakePlacer(on=SIDE), WALLPAPER_DESKTOP=FakeDesktop(),
                      HANDHELD_DETECT=lambda: None)
    _seed(data_dir)
    pin_guide(data_dir)
    _ENV.update(app=app, calls=calls, dir=data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


@pytest.fixture(autouse=True)
def _clean():
    _ENV["calls"].clear()
    watcher = _ENV["app"].config["WATCHER"]
    watcher.__dict__.pop("open_game_ids", None)        # nothing running
    yield
    watcher.__dict__.pop("open_game_ids", None)


def _key(browser, kind, key, repeat=False):
    browser.eval("document.querySelector('.fs2').dispatchEvent(new KeyboardEvent("
                 f"'{kind}', {{key: '{key}', repeat: {str(repeat).lower()}, bubbles: true}}))")


def _wait(browser, cond, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if browser.eval(f"!!({cond})"):
            return True
        time.sleep(0.05)
    return False


MENU_OPEN = ("document.querySelector('#fs-list') && getComputedStyle("
             "document.querySelector('#fs-list')).display !== 'none'")


def _open_menu(browser, app_url, size=(1920, 1080)):
    browser.resize(*size)
    browser.goto(f"{app_url}/?t={time.time():.6f}#/fullscreen")
    state = _settle_couch(browser)
    assert state["ok"] and not state["errs"], state
    _key(browser, "keydown", "m")
    assert _wait(browser, MENU_OPEN), "the ☰ menu did not open"
    time.sleep(0.4)                       # the running-game answer lands
    _frames(browser, 3)


def _focus_line(browser, label):
    """Arrow down to a line the way the pad does, and confirm it has focus."""
    for _ in range(30):
        got = browser.eval("(document.querySelector('.fs-list-item.focus') || {})"
                           ".textContent?.trim()")
        if got == label:
            return
        _key(browser, "keydown", "ArrowDown")
        _frames(browser, 1)
    raise AssertionError(f"never reached the {label!r} line")


def _lines(browser):
    return json.loads(browser.eval("""JSON.stringify([...document.querySelectorAll(
      '#fs-list .fs-list-item')].map((b) => ({t: b.textContent.trim(),
        hold: b.classList.contains('fs-hold'), blocked: b.classList.contains('blocked')})))"""))


def _calls_after(seconds):
    deadline = time.time() + seconds
    while time.time() < deadline and not _ENV["calls"]:
        time.sleep(0.05)
    return list(_ENV["calls"])


def test_the_menu_ends_with_three_power_lines_under_a_hairline(browser, app_url):
    _open_menu(browser, app_url)
    lines = _lines(browser)
    assert [l["t"] for l in lines[-3:]] == ["Sleep", "Restart", "Shut down"]
    assert all(l["hold"] for l in lines[-3:]) and not any(l["hold"] for l in lines[:-3])
    assert lines[-4]["t"] == "Close menu"
    sep = browser.eval("""(() => { const s = document.querySelector('#fs-list .fs-list-sep');
      return !!s && getComputedStyle(s).display !== 'none'
        && s.nextElementSibling.textContent.trim() === 'Sleep'; })()""")
    assert sep, "no hairline above the power group"
    assert not browser.eval("!!document.querySelector('#fs-list .fs-list-note')")


def test_a_quick_press_does_nothing_and_a_held_one_shuts_down(browser, app_url):
    _open_menu(browser, app_url)
    _focus_line(browser, "Shut down")
    bar = browser.eval("document.querySelector('#fs-actbar').textContent")
    assert "Hold to shut down" in bar, bar
    _key(browser, "keydown", "Enter")
    time.sleep(0.3)
    _key(browser, "keyup", "Enter")
    _frames(browser, 3)
    assert _calls_after(0.6) == [], "a 0.3 s press reached the power call"
    assert browser.eval(MENU_OPEN), "a quick press closed the menu"
    ring = browser.eval("getComputedStyle(document.querySelector('.fs-list-item.focus'))"
                        ".getPropertyValue('--hold')")
    assert float(ring or 0) == 0, f"the ring stayed part-full after letting go: {ring}"

    _key(browser, "keydown", "Enter")
    for _ in range(6):                    # the OS repeats a held key; none re-arms
        time.sleep(0.2)
        _key(browser, "keydown", "Enter", repeat=True)
    assert _calls_after(2.0) == ["shutdown"]
    _key(browser, "keyup", "Enter")
    assert _wait(browser, f"!({MENU_OPEN})"), "the menu stayed open after firing"
    assert _wait(browser, "[...document.querySelectorAll('.app-toast')]"
                          ".some((t) => t.textContent.includes('Shutting down'))", 3)
    time.sleep(1.2)                       # held on past it: never a second call
    assert _ENV["calls"] == ["shutdown"]


def _pad(browser):
    browser.eval("""(() => {
      const pad = {id: 'Xbox 360 Controller (probe)', index: 0, connected: true,
        mapping: 'standard', axes: [0, 0, 0, 0],
        buttons: Array.from({length: 17}, () => ({pressed: false, value: 0}))};
      window.__pad = pad;
      navigator.getGamepads = () => [pad, null, null, null];
      window.dispatchEvent(new Event('gamepadconnected'));
    })()""")
    _frames(browser, 4)


def _a(browser, down):
    browser.eval(f"__pad.buttons[0] = {{pressed: {str(down).lower()}, value: {int(down)}}}")


def test_holding_a_on_the_pad_fills_the_ring_then_sleeps(browser, app_url):
    _open_menu(browser, app_url)
    _pad(browser)
    _focus_line(browser, "Sleep")
    _a(browser, True)
    time.sleep(0.5)
    _frames(browser, 2)
    mid = json.loads(browser.eval("""JSON.stringify((() => {
      const b = document.querySelector('.fs-list-item.focus');
      const ring = b.querySelector('.fs-hold-ring');
      const fill = b.querySelector('.fs-hold-ring .fill');
      return {hold: parseFloat(b.style.getPropertyValue('--hold')),
              holding: b.classList.contains('holding'),
              ring: getComputedStyle(ring).opacity,
              shown: getComputedStyle(ring).display,
              // Chromium computes it as `calc(60px)`: read the number inside
              offset: parseFloat(getComputedStyle(fill).strokeDashoffset
                .replace(/[^0-9.]/g, ''))}; })())"""))
    assert 0.2 < mid["hold"] < 0.95, mid
    assert mid["holding"] and mid["ring"] == "1" and mid["shown"] != "none", mid
    assert 5 < mid["offset"] < 80, f"the ring isn't part-drawn: {mid}"
    assert _ENV["calls"] == [], "fired before the second was up"
    assert _calls_after(1.5) == ["sleep"]
    _a(browser, False)
    _frames(browser, 3)


def test_letting_go_of_a_early_does_nothing(browser, app_url):
    _open_menu(browser, app_url)
    _pad(browser)
    _focus_line(browser, "Restart")
    _a(browser, True)
    time.sleep(0.4)
    _frames(browser, 2)
    _a(browser, False)
    _frames(browser, 4)
    assert _calls_after(1.0) == []
    assert browser.eval(MENU_OPEN)


def test_a_mouse_button_held_on_the_line_works_too(browser, app_url):
    _open_menu(browser, app_url)
    x, y = json.loads(browser.eval("""JSON.stringify((() => {
      const b = [...document.querySelectorAll('.fs-list-item')]
        .find((x) => x.textContent.trim() === 'Restart');
      b.scrollIntoView({block: 'nearest'});
      const r = b.getBoundingClientRect();
      return [r.x + r.width / 2, r.y + r.height / 2]; })())"""))
    mouse = {"x": x, "y": y, "button": "left", "clickCount": 1}
    browser.ws.call("Input.dispatchMouseEvent", {"type": "mouseMoved", "x": x, "y": y})
    browser.ws.call("Input.dispatchMouseEvent", {"type": "mousePressed", **mouse})
    time.sleep(0.3)
    browser.ws.call("Input.dispatchMouseEvent", {"type": "mouseReleased", **mouse})
    assert _calls_after(0.8) == [], "a click is a press, not a hold"
    browser.ws.call("Input.dispatchMouseEvent", {"type": "mousePressed", **mouse})
    assert _calls_after(2.0) == ["restart"]
    browser.ws.call("Input.dispatchMouseEvent", {"type": "mouseReleased", **mouse})


def test_a_running_game_is_named_and_the_lines_refuse(browser, app_url):
    from app import db
    conn = db.connect(_ENV["dir"] / "library.db")
    gid = conn.execute("SELECT id FROM games WHERE title = 'Alpha Quest'").fetchone()[0]
    conn.close()
    _ENV["app"].config["WATCHER"].open_game_ids = lambda: [gid]
    _open_menu(browser, app_url)
    assert _wait(browser, "document.querySelector('#fs-list .fs-list-note')"), \
        "the menu never said which game is running"
    note = browser.eval("document.querySelector('#fs-list .fs-list-note').textContent")
    assert note == "Alpha Quest is still running — quit it first.", note
    assert all(l["blocked"] for l in _lines(browser)[-3:])
    _focus_line(browser, "Shut down")
    bar = browser.eval("document.querySelector('#fs-actbar').textContent")
    assert "Hold to" not in bar, f"a refused line still says hold: {bar}"
    _key(browser, "keydown", "Enter")
    time.sleep(1.4)
    _key(browser, "keyup", "Enter")
    assert _ENV["calls"] == [] and browser.eval(MENU_OPEN)
    assert not browser.eval("!!document.querySelector('.fs-list-item.focus .fs-hold-ring')")


# ------------------------------------------------- Settings → Couch mode --

SETTINGS_READY = "document.querySelector('#couch-screen')"


def _settings_page(browser, app_url):
    browser.goto(f"{app_url}/?t={time.time():.6f}#/settings/automation")
    assert _wait(browser, SETTINGS_READY, 15), "the couch screen picker never showed"
    _wait(browser, "!document.documentElement.matches(':active-view-transition')", 5)


def _settings():
    from app import config
    config.forget_cached_settings()
    return config.load_settings(_ENV["dir"])


def test_settings_lists_screens_and_outputs_by_name_and_saves_the_pick(browser, app_url):
    _settings_page(browser, app_url)
    got = json.loads(browser.eval("""JSON.stringify({
      screens: [...document.querySelectorAll('#couch-screen option')].map((o) => o.text),
      sounds: [...document.querySelectorAll('#couch-sound option')].map((o) => o.text),
      upgraded: !!document.querySelector('#couch-screen').closest('.sel-wrap')
        && getComputedStyle(document.querySelector('#couch-screen').closest('.sel-wrap')
          .querySelector('.sel-btn')).display !== 'none',
      putBack: document.querySelector('#couch-put-back').checked})"""))
    assert got["screens"] == ["The screen orbit is on (default)",
                              "ACME 27Q OLED (main screen)", "ACME 24G"], got
    assert "Headphones (Studio H1)" in got["sounds"]
    assert got["sounds"][0] == "Whatever Windows is using (default)"
    assert got["upgraded"], "the native drop-down is what the user sees"
    assert got["putBack"] is True
    browser.eval(f"""(() => {{ const s = document.querySelector('#couch-screen');
      s.value = {json.dumps(BIG)}; s.dispatchEvent(new Event('change', {{bubbles: true}}));
      const a = document.querySelector('#couch-sound');
      a.value = {json.dumps(OLED_SPEAKERS)}; a.dispatchEvent(new Event('change', {{bubbles: true}}));
      document.querySelector('#couch-put-back').click(); }})()""")
    deadline = time.time() + 5
    while time.time() < deadline and _settings()["couch_devices"]["put_back"]:
        time.sleep(0.1)
    assert _settings()["couch_devices"] == {
        "screen": BIG, "screen_name": "ACME 27Q OLED", "sound": OLED_SPEAKERS,
        "sound_name": "ACME 27Q OLED (NVIDIA High Definition Audio)", "put_back": False}


def test_an_unplugged_pick_keeps_its_row_by_name(browser, app_url):
    from app import config
    config.update_settings(_ENV["dir"], lambda s: s["couch_devices"].update(
        screen=r"\\?\DISPLAY#SAM7136#tv", screen_name="Samsung TV"))
    _settings_page(browser, app_url)
    label = browser.eval("document.querySelector('#couch-screen').closest('.sel-wrap')"
                         ".querySelector('.sel-txt').textContent")
    assert label == "Samsung TV — not plugged in right now", label


SIZES = [(w, h) for w in (1920, 1600, 1440, 1280, 1024) for h in (1080, 900, 800, 720)]
ROWS = r"""(() => {
  const box = document.querySelector('#couch-devices');
  const panel = box.closest('section').getBoundingClientRect();
  const bad = [];
  const items = [...box.querySelectorAll('.sel-btn, #couch-put-back')];
  for (const el of items) {
    el.scrollIntoView({block: 'center', behavior: 'instant'});
    const r = el.getBoundingClientRect();
    const name = el.id || el.textContent.trim().slice(0, 24);
    if (getComputedStyle(el).display === 'none' || r.width < 4) bad.push(name + ': not shown');
    if (r.left < panel.left - 0.5 || r.right > panel.right + 0.5) bad.push(name + ': spills out');
    const hit = document.elementFromPoint(r.left + r.width / 2, r.top + r.height / 2);
    if (hit !== el && !el.contains(hit) && !(hit && hit.closest('label') === el.closest('label')))
      bad.push(name + ': covered by ' + (hit ? (hit.id || hit.className || hit.tagName) : 'nothing'));
  }
  const txt = [...box.querySelectorAll('.sel-txt')];
  for (const t of txt) if (t.scrollWidth > t.clientWidth + 1 && !getComputedStyle(t).textOverflow.includes('ellipsis'))
    bad.push('cut label: ' + t.textContent);
  return bad;
})()"""


def test_the_couch_rows_hold_together_at_every_window_size(browser, app_url):
    bad = {}
    try:
        for w, h in SIZES:
            browser.resize(w, h)
            _settings_page(browser, app_url)
            problems = browser.eval(ROWS)
            if problems:
                bad[f"{w}x{h}"] = problems
    finally:
        browser.resize(1280, 800)
    assert not bad, bad


def test_the_menu_fits_with_the_power_lines_at_every_window_size(browser, app_url):
    """Fifteen lines now. The card scrolls inside 78% of the screen; the last
    line — Shut down — must be reachable and never under the action bar."""
    bad = {}
    try:
        for w, h in SIZES:
            _open_menu(browser, app_url, size=(w, h))
            _focus_line(browser, "Shut down")
            _frames(browser, 2)
            got = json.loads(browser.eval("""JSON.stringify((() => {
              const card = document.querySelector('.fs-list-card').getBoundingClientRect();
              const b = document.querySelector('.fs-list-item.focus').getBoundingClientRect();
              const bar = document.querySelector('#fs-actbar').getBoundingClientRect();
              return {inCard: b.top >= card.top - 0.5 && b.bottom <= card.bottom + 0.5,
                      overBar: b.bottom > bar.top,
                      onScreen: b.bottom <= innerHeight && b.top >= 0}; })())"""))
            if not (got["inCard"] and got["onScreen"]) or got["overBar"]:
                bad[f"{w}x{h}"] = got
    finally:
        browser.resize(1280, 800)
    assert not bad, bad
