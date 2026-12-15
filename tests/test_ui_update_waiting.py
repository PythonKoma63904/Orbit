"""'Update waiting' beside Play, painted in a real page.

Headless Edge over CDP on a throwaway data dir and a made-up Steam folder
whose content log says one installed game has 9.1 GB queued. Checked with
every neighbour Play can have (the heart, "Set as wallpaper", two play
actions and the refund line under them) at widths 1920/1280/1024 and heights
1080/720: the chip paints, on Play's row and right of it, with nothing
clipped, covered or overlapping; hovering lights it without moving it; a
click reaches `steam://open/downloads` (the opener only records). No chip for
a Steam game with nothing waiting, a game from another store, or a game that
is not installed. Couch shows the same words as a pill on its overlay and its
game page.

Red-checked by file copy against the pre-feature game.js / fullscreen.js.
"""
import json
import os
import threading
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the 'Update waiting' net DID NOT RUN. Check by "
    "hand: with a Steam update queued (Steam > Downloads shows it under "
    "'Scheduled'), that game's page shows 'Update waiting · <size>' right of "
    "Play, and clicking it opens Steam's downloads."))

OPENED = []
SIZES = [(1920, 1080), (1920, 720), (1280, 1080), (1280, 720), (1024, 1080), (1024, 720)]
LOG = (
    "[2026-12-02 19:05:26] AppID 2100001 state changed : Update Required,Fully Installed,Prefetching Info, (Update delayed for 1155015 secs)\n"
    "[2026-12-02 19:05:27] AppID 2100001 state changed : Update Required,Fully Installed, (Update delayed for 1155014 secs)\n"
    "[2026-12-02 19:05:27] AppID 2100001 update prefetch finished : 9147224864 bytes to download, 0 bytes to stage\n"
    "[2026-12-02 19:05:27] AppID 2100004 state changed : Update Required,Fully Installed, (Update delayed for 1155014 secs)\n"
    "[2026-12-02 19:05:27] AppID 2100002 state changed : Fully Installed,\n"
)
LINE_AT = datetime.strptime("2026-12-02 19:05:27", "%Y-%m-%d %H:%M:%S").timestamp()


def _iso(delta):
    return (datetime.now(timezone.utc) - delta).isoformat(timespec="seconds")


def _picture(path, size, color):
    from PIL import Image
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, color).save(path)


def _steam(root):
    (root / "logs").mkdir(parents=True)
    (root / "logs" / "content_log.txt").write_text(LOG, encoding="utf-8")
    apps = root / "steamapps"
    apps.mkdir()
    (apps / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n "0"\n {\n  "path" "%s"\n }\n}\n'
        % str(root).replace("\\", "\\\\"), encoding="utf-8")
    for appid in ("2100001", "2100002", "2100004"):
        m = apps / f"appmanifest_{appid}.acf"
        m.write_text('"AppState"\n{\n "appid" "%s"\n "StateFlags" "4"\n}\n' % appid)
        os.utime(m, (LINE_AT, LINE_AT))
    return root


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.providers.steam_updates import SteamUpdates
    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("updw")
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    from tests.test_ui_couch import pin_guide
    pin_guide(data_dir)
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["STORE_EXTRAS_FETCHER"] = lambda *a, **k: {}
    app.config["DLC_RESOLVER"] = lambda *a, **k: []
    app.config["URI_OPENER"] = OPENED.append
    root = _steam(tmp_path_factory.mktemp("steam") / "Steam")
    app.config["STEAM_UPDATES"] = SteamUpdates(lambda: root)
    conn = db.connect(data_dir / "library.db")
    actions = json.dumps([{"name": "Map Editor", "path": "C:\\Games\\edit.exe"},
                          {"name": "Safe Mode", "path": "C:\\Games\\safe.exe"}])
    rows = [  # id, title, provider, pid, installed, actions, first_seen
        (1, "Aurora Waiting", "steam", "2100001", 1, actions, _iso(timedelta(days=2))),
        (2, "Basalt Current", "steam", "2100002", 1, "[]", None),
        (3, "Cobalt Exe", "manual", None, 1, "[]", None),
        (4, "Dune Unbought", "steam", "2100004", 0, "[]", None),
    ]
    for gid, title, prov, pid, inst, acts, seen in rows:
        _picture(data_dir / "media" / "backgrounds" / f"{gid}.png", (1600, 520),
                 (40 + 40 * gid, 60, 110))
        _picture(data_dir / "media" / "covers" / f"{gid}.png", (300, 450),
                 (60, 40 + 40 * gid, 110))
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " installed, owned, first_seen_at, account_playtime_secs, launch_uri,"
            " exe_path, play_actions, favorite, background_path, cover_path,"
            " added_at, updated_at) VALUES (?,?,?,?,?,?,1,?,600,?,?,?,1,?,?,?,?)",
            (gid, title, title.lower(), prov, pid, inst, seen,
             f"steam://rungameid/{pid}" if prov == "steam" else None,
             "C:\\Games\\mine.exe" if prov == "manual" else None, acts,
             f"backgrounds/{gid}.png", f"covers/{gid}.png",
             _iso(timedelta(days=30)), _iso(timedelta(days=1))))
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


def _goto(browser, url, ready):
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    return _wait(browser, ready, 25.0)


def _settle(browser):
    """The page's entrance is over: every finite animation done (the route's
    View Transition included — while it runs, elementFromPoint answers <html>),
    the chip scrolled into view, then two frames."""
    browser.eval(
        "Promise.race([Promise.all(document.getAnimations()"
        ".filter((a) => a.effect && a.effect.getComputedTiming().iterations !== Infinity)"
        ".map((a) => a.finished.catch(() => 0))), new Promise((r) => setTimeout(r, 4000))])"
        ".then(() => { document.getElementById('update-waiting')?.scrollIntoView({block: 'center'});"
        " return new Promise((r) => requestAnimationFrame(() => requestAnimationFrame(() => r(true)))); })",
        await_promise=True)


SHOWN = ("(() => { const c = document.getElementById('update-waiting');"
         " return c && getComputedStyle(c).display !== 'none' && c.textContent.trim(); })()")

MEASURE = """(() => {
  const chip = document.getElementById('update-waiting');
  const box = (e) => { const r = e.getBoundingClientRect();
    return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; };
  const shown = (e) => e && getComputedStyle(e).display !== 'none';
  const play = document.getElementById('play');
  const others = [...document.querySelectorAll('.game-cta > *, .refund-line, .game-sub')]
    .filter((e) => e !== chip && shown(e)).map((e) => ({id: e.id || e.className, ...box(e)}));
  const c = box(chip);
  const hit = document.elementFromPoint((c.l + c.r) / 2, (c.t + c.b) / 2);
  const label = chip.querySelector('span');
  const cta = [...document.querySelectorAll('.game-cta > *')].filter(shown)
    .map((e) => ({id: e.id || e.className, ...box(e)}));
  return {chip: c, play: box(play), others, cta, vw: innerWidth, vh: innerHeight, hitWhat: hit ? (hit.id || hit.className || hit.tagName) : null,
          covered: !(hit && chip.contains(hit)),
          truncated: chip.scrollWidth > chip.clientWidth + 1
                     || (label && label.scrollWidth > label.clientWidth + 1),
          next: chip.previousElementSibling === play,
          text: chip.textContent.replace(/\\s+/g, ' ').trim(),
          errs: window.__errs || []};
})()"""


def _overlap(a, b):
    return min(a["r"], b["r"]) - max(a["l"], b["l"]) > 0.5 and \
        min(a["b"], b["b"]) - max(a["t"], b["t"]) > 0.5


def test_the_chip_paints_beside_play_at_every_size(browser, app_url):
    shots = os.environ.get("UPDW_SHOTS")
    for w, h in SIZES:
        browser.resize(w, h)
        assert _goto(browser, f"{app_url}/#/game/1", "document.querySelector('.game-cta')")
        assert _wait(browser, SHOWN, 10), f"no chip at {w}x{h}"
        _settle(browser)
        m = browser.eval(MEASURE)
        where = f"at {w}x{h}: {m}"
        assert m["errs"] == [], where
        assert m["text"] == "Update waiting · 9.1 GB", where
        assert m["next"], "the chip is not the element right after Play " + where
        chip, play = m["chip"], m["play"]
        # on Play's row, right of it, centred on it
        assert chip["l"] >= play["r"], where
        assert abs((chip["t"] + chip["b"]) / 2 - (play["t"] + play["b"]) / 2) <= 2, where
        # nothing clipped, covered, cut or overlapping
        assert 0 <= chip["l"] and chip["r"] <= m["vw"], where
        assert 0 <= chip["t"] and chip["b"] <= m["vh"], where
        assert not m["covered"], where
        assert not m["truncated"], where
        for o in m["others"]:
            assert not _overlap(chip, o), f"overlaps {o['id']} " + where
        # Play's row: everything on it centred on Play, and a wrapped line
        # (1024 wide with two play actions) a real gap below, never touching
        row = [o for o in m["cta"] if o["t"] < play["b"]]
        below = [o for o in m["cta"] if o["t"] >= play["b"]]
        mid = (play["t"] + play["b"]) / 2
        for o in row:
            assert abs((o["t"] + o["b"]) / 2 - mid) <= 2, f"{o['id']} off Play's row " + where
        for o in below:
            assert o["t"] >= max(r["b"] for r in row) + 6, f"{o['id']} wraps touching " + where
        if shots:
            browser.screenshot(os.path.join(shots, f"desk-{w}x{h}.png"))


def test_hover_lights_the_chip_and_never_moves_it(browser, app_url):
    browser.resize(1280, 720)
    assert _goto(browser, f"{app_url}/#/game/1", "document.querySelector('.game-cta')")
    assert _wait(browser, SHOWN, 10)
    rest = browser.eval("(() => { const c = document.getElementById('update-waiting');"
                        " const r = c.getBoundingClientRect();"
                        " return [r.left, r.top, getComputedStyle(c).backgroundColor]; })()")
    browser.ws.call("DOM.enable")
    browser.ws.call("CSS.enable")
    doc = browser.ws.call("DOM.getDocument", {"depth": -1})["result"]["root"]["nodeId"]
    node = browser.ws.call("DOM.querySelector", {"nodeId": doc, "selector": "#update-waiting"})
    browser.ws.call("CSS.forcePseudoState", {"nodeId": node["result"]["nodeId"],
                                             "forcedPseudoClasses": ["hover"]})
    time.sleep(0.3)                                   # its .12s transition
    hov = browser.eval("(() => { const c = document.getElementById('update-waiting');"
                       " const r = c.getBoundingClientRect();"
                       " return [r.left, r.top, getComputedStyle(c).backgroundColor]; })()")
    browser.ws.call("CSS.forcePseudoState", {"nodeId": node["result"]["nodeId"],
                                             "forcedPseudoClasses": []})
    assert hov[:2] == rest[:2], f"hover moved the chip: {rest} -> {hov}"
    assert hov[2] != rest[2], f"hover did not light the chip: {rest} -> {hov}"


def test_a_click_hands_off_to_steams_downloads(browser, app_url):
    OPENED.clear()
    browser.resize(1440, 900)
    assert _goto(browser, f"{app_url}/#/game/1", "document.querySelector('.game-cta')")
    assert _wait(browser, SHOWN, 10)
    browser.eval("document.getElementById('update-waiting').click()")
    deadline = time.time() + 5
    while not OPENED and time.time() < deadline:
        time.sleep(0.1)
    assert OPENED == ["steam://open/downloads"]


@pytest.mark.parametrize("gid", [2, 3, 4])
def test_no_chip_unless_steam_says_so_for_an_installed_steam_game(browser, app_url, gid):
    # 2: Steam, nothing waiting · 3: another store · 4: waiting in the log but
    # not installed here (the slot is not even drawn)
    browser.resize(1440, 900)
    assert _goto(browser, f"{app_url}/#/game/{gid}", "document.querySelector('.game-cta')")
    # the answer is asked after the paint: give it every chance to arrive
    browser.eval("fetch('/api/games/%d/steam-update').then((r) => r.json())" % gid,
                 await_promise=True)
    time.sleep(0.6)
    assert browser.eval(SHOWN) in (None, False, ""), f"a chip on game {gid}"


# ---- couch ---------------------------------------------------------------------

def _couch_open(browser, app_url, key):
    """Library wall → `key` (Enter = overlay, x = game page) on each of the
    first cards in turn; returns [(title, pill text or None)]."""
    browser.resize(1920, 1080)
    browser.goto(f"{app_url}/?t={time.time():.6f}#/fullscreen")
    assert _wait(browser, "document.querySelector('.fs2 .fs-card')", 20)
    browser.eval("[...document.querySelectorAll('#fs-tabs button[data-i]')]"
                 ".find((b) => b.textContent.trim() === 'Library').click()")
    assert _wait(browser, "document.querySelector('.fs-wallview .fs-card')", 10)
    seen = []
    for _ in range(3):
        browser.eval("document.querySelector('.fs2').dispatchEvent(new KeyboardEvent("
                     "'keydown', {key: '%s', bubbles: true}))" % key)
        scope = "#fs-overlay:not([hidden])" if key == "Enter" else ".fs-dp-head"
        assert _wait(browser, f"document.querySelector('{scope}')", 5)
        time.sleep(0.8)                                  # the answer arrives
        if os.environ.get("UPDW_SHOTS") and browser.eval(
                f"!!document.querySelector('{scope} .fs-updpill')"):
            browser.screenshot(os.path.join(os.environ["UPDW_SHOTS"], f"couch-{key}.png"))
        seen.append(browser.eval(f"""(() => {{
          const s = document.querySelector('{scope}');
          const p = s.querySelector('.fs-updpill');
          const r = p && p.getBoundingClientRect();
          return {{title: s.querySelector('h1')?.textContent || s.querySelector('img')?.alt || '',
                   pill: p ? p.textContent.replace(/\\s+/g, ' ').trim() : null,
                   inside: !p || (r.left >= 0 && r.right <= innerWidth && r.top >= 0
                                  && r.bottom <= innerHeight && r.width > 40),
                   errs: window.__errs || []}}; }})()"""))
        browser.eval("document.querySelector('.fs2').dispatchEvent(new KeyboardEvent("
                     "'keydown', {key: 'Escape', bubbles: true}))")
        time.sleep(0.4)
        browser.eval("document.querySelector('.fs2').dispatchEvent(new KeyboardEvent("
                     "'keydown', {key: 'ArrowRight', bubbles: true}))")
        time.sleep(0.3)
    return seen


@pytest.mark.parametrize("key", ["Enter", "x"])
def test_couch_shows_the_same_words_as_a_pill(browser, app_url, key):
    seen = _couch_open(browser, app_url, key)
    assert all(s["errs"] == [] for s in seen), seen
    waiting = [s for s in seen if s["pill"]]
    assert [s["pill"] for s in waiting] == ["Update waiting · 9.1 GB"], seen
    assert all(s["inside"] for s in seen), seen
