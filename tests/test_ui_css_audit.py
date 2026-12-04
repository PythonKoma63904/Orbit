"""Real-engine nets for the 2026-10-27 CSS audit (the fix-css round).

`tests/test_js_hygiene.py` and `tests/test_card_hover_clearance.py` read the CSS
as text. This file reads the SCREEN: every case opens the real app in headless
Edge on a seeded library and asks the engine, because each of these defects was
invisible to a text check — a token that resolves to nothing, a rule that loses
the cascade, a box that is the wrong size for the window it is in.

Each case was red-checked against the pre-fix stylesheet (the file copy, never
`git stash`) before the fix went in, and says which finding it pins:

  Z1/Z2/Z4  a dialog covers the bulk bar and the dock; tips outrank the dialog
  Z5        the dock, the bar and the toast stack instead of sharing the edge
  F1/F2     the couch achievements wall follows the card size; a focused card at
            every size keeps its solid outline
  H3        a not-installed cover still EASES its art zoom
  F5        the primary buttons animate their glow; #wl-add IS a primary button
  F3        the Store's borders are real borders
  F11       reduced motion does not wait out a delayed animation
  F6        the art picker's walls have pixel rows
  F7/V2-16  the game page uses its window and breaks on ITS width, not the window's
  S1        the nav rail hints that there is more below

Skips loudly without Edge, like the other UI nets.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the CSS-AUDIT net DID NOT RUN. Check by hand "
    "before trusting this build: (a) select a few games in the library, then "
    "open any delete confirm — the selection bar at the bottom must be dimmed "
    "under the dialog, not bright and clickable; (b) couch mode → ☰ → "
    "Achievements at the Large card size — no card may sit on top of another; "
    "(c) the Wishlist's Add button is the purple primary button; (d) drag the "
    "sidebar wide on a game page — the screenshots stay a proper landscape "
    "stage and the facts card drops underneath."))


# ---------------------------------------------------------------- the seed

def _ach_snapshot(n, unlocked):
    """A cached Steam achievement list — the shape `achievements.progress_by_game`
    reads (copied from test_ui_couch: a game with no list never reaches the wall)."""
    return json.dumps({"items": [
        {"api_name": f"ACH_{i}", "name": f"Achievement number {i}",
         "desc": f"Do the {i}th thing", "icon": "", "unlocked": i < unlocked,
         "unlocked_at": "2026-08-01T10:00:00+00:00" if i < unlocked else None}
        for i in range(n)], "total": n, "unlocked": unlocked})


def _seed(data_dir):
    from app import config, db
    conn = db.connect(data_dir / "library.db")
    # `owned = 1` and varied play history: the library's default tab, the couch
    # shelves and the achievements wall all filter on them, and a thin seed
    # renders two posters. Even games are NOT installed, so the
    # wall has `.poster.missing` covers — the case H3 is about.
    for i in range(40):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " owned, installed, igdb_id, cover_path, videos, summary,"
            " genres, total_playtime_secs, last_played_at, added_at, updated_at)"
            " VALUES (?, ?, 'steam', ?, 1, ?, ?, 'covers/1.jpg', '[\"dQw4w9WgXcQ\"]',"
            " ?, '[\"Action\"]', ?, ?, '2026-01-01', '2026-01-01')",
            (f"Game {i:02d}", f"game {i:02d}", f"{400 + i}",
             1 if i % 2 else 0, 9000 + i,
             "A thrilling adventure. " * 12,
             3600 * (i + 1), f"2026-01-{(i % 27) + 1:02d}T10:00:00+00:00"))
    # sixteen cached achievement lists: the couch wall is three rows deep at
    # the Large stop (5 columns at 1920) rather than a single row that cannot
    # overlap anything
    for gid in range(1, 17):
        conn.execute(
            "INSERT INTO achievements_cache (game_id, json, fetched_at)"
            " VALUES (?, ?, ?)",
            (gid, _ach_snapshot(10 + gid, 1 + gid % 7), "2026-08-12T10:00:00+00:00"))
    # A collection named "Singleplayer", pinned to the top of the rail with a
    # two-digit count: the one word that was 3px too long for its label (S2)
    conn.execute("INSERT INTO user_collections (name, created_at)"
                 " VALUES ('Singleplayer', '2026-01-01')")
    cid = conn.execute("SELECT id FROM user_collections").fetchone()[0]
    for gid in range(1, 16):
        conn.execute("INSERT INTO user_collection_games (collection_id, game_id)"
                     " VALUES (?, ?)", (cid, gid))
    conn.commit()
    conn.close()
    config.save_settings(data_dir, {
        **config.DEFAULT_SETTINGS, "onboarded": True,
        "display": {**config.DEFAULT_SETTINGS["display"],
                    "pinned_collections": [cid]}})


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("cssauditdata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data_dir)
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


# ---------------------------------------------------------------- helpers

def _until(browser, expr, timeout=15.0, step=0.2):
    """Poll an expression to truthy (a fixed sleep is a guess about the machine)."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({expr})"):
                return True
        except RuntimeError:
            pass
        time.sleep(step)
    return False


def _go(browser, url, ready, timeout=25.0):
    """Fresh document per case — the cache-buster goes BEFORE the fragment."""
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    assert _until(browser, ready, timeout), f"{url}: {ready} never became true"
    time.sleep(0.4)


def _json(browser, expr, await_promise=False):
    """Evaluate `expr` and parse it. The stringify goes INSIDE an async wrapper
    when the expression is a promise — wrapped around the call it serialises the
    Promise itself and hands back `{}` (test_ui_couch learnt this)."""
    if await_promise:
        return json.loads(browser.eval(
            f"(async () => JSON.stringify(await ({expr})))()", True))
    return json.loads(browser.eval(f"JSON.stringify({expr})"))


def _set_couch_pref(browser, name, value):
    browser.eval(
        "(async () => {"
        " const s = await (await fetch('/api/settings')).json();"
        " const couch = { ...(s.display?.couch || {}),"
        f" {name}: {json.dumps(value)} }};"
        " await fetch('/api/settings', { method: 'PUT',"
        "   headers: { 'Content-Type': 'application/json' },"
        "   body: JSON.stringify({ display: { ...s.display, couch } }) });"
        " return true; })()", await_promise=True)


# ===================================================== Z1 / Z2 / Z4: the ladder

# The floaters exactly as their modules build them: taskbar.js's dock, the
# library's bulk bar, toast.js's toast.
_DOCK = r"""<div id="np-dock"><img class="np-cover" src="/media/covers/1.jpg" alt="">
      <div class="np-t"><b><span class="np-dot"></span>Some Game</b>
      <span>playing · 12 min</span></div><button class="np-end">End session</button>
      <button class="np-x">x</button></div>"""
_BAR = r"""<div id="bulk-bar" class="bulk-bar"><span class="bulk-count">3 selected</span>
      <button>Favorite</button><button>Set status…</button><button>Tag…</button>
      <button class="danger">Delete</button><button>Done</button></div>"""


def _floaters_js(*parts):
    html = {"dock": _DOCK, "bar": _BAR}
    adds = "".join(f"mk({json.dumps(html[p])});" for p in parts)
    return ("(async () => {"
            "const mk = (html) => { const d = document.createElement('div');"
            " d.innerHTML = html; document.body.append(d.firstElementChild); };"
            + adds +
            "const t = await import('/js/toast.js');"
            "t.showToast({title: 'A price dropped', body: 'Something is 40% off',"
            " ttl: 600000}); return true; })()")


_WHO_IS_ON_TOP = r"""(() => {
  const out = {};
  for (const [name, sel] of [['dock', '#np-dock'], ['bar', '#bulk-bar'],
                             ['toast', '#toasts .app-toast']]) {
    const el = document.querySelector(sel);
    if (!el) { out[name] = ['missing']; continue; }
    const r = el.getBoundingClientRect();
    out[name] = [[.2, .5], [.5, .5], [.8, .5]].map(([fx, fy]) => {
      const t = document.elementFromPoint(r.left + r.width * fx, r.top + r.height * fy);
      return !t ? 'nothing' : t.closest('.overlay') ? 'overlay'
           : el.contains(t) ? 'itself' : t.tagName + '.' + t.className;
    });
  }
  return out;
})()"""


@pytest.mark.parametrize("floater", ["bar", "dock"])
def test_an_open_dialog_covers_the_bulk_bar_and_the_dock(browser, app_url, floater):
    """Z1/Z2/Z4 — the bar and the dock were bright and CLICKABLE over a confirm.

    `.bulk-bar` was z-index 120 and `#np-dock` 45 against a dialog scrim at 31
    (and the lightbox at 30), so with "Delete these games for ever?" open the
    selection bar stayed lit and pressable above the scrim — screenshot-confirmed
    on a copy of a real library. They sit on a ladder now (tokens-and-base.css),
    and this asks the engine what is actually on top at three points across each.
    One floater per case, so that each is measured alone: stacked, the old
    layout had the bar painted over the dock and the control would have failed
    for Z5's reason instead of Z1's.

    The TOAST stays above, deliberately (Z4): news the user wants to see even with a
    confirm open, it takes no focus, it times out. Its own comment said "below
    modal scrims" at z 800 — the comment and the number disagreed for the life
    of the file, and the decision is now written where the rule is.
    """
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library",
        "document.querySelectorAll('#grid .poster').length > 3")
    browser.eval(_floaters_js(floater), await_promise=True)
    time.sleep(0.5)
    before = _json(browser, _WHO_IS_ON_TOP)
    assert before[floater] == ["itself"] * 3, (
        f"the control case failed — with no dialog the {floater} must be what "
        f"you hit: {before}")
    browser.eval("""(async () => { const d = await import('/js/dialogs.js');
      window.__dlg = d.appConfirm('Delete these games for ever?',
                                  {title: 'Are you sure?'}); return true; })()""",
                 await_promise=True)
    assert _until(browser, "[...document.querySelectorAll('.overlay')]"
                           ".some(o => getComputedStyle(o).display !== 'none')")
    time.sleep(0.4)
    top = _json(browser, _WHO_IS_ON_TOP)
    assert top[floater] == ["overlay"] * 3, (
        f"the {floater} is above an open dialog's scrim: {top[floater]}")
    assert top["toast"] == ["itself"] * 3, (
        f"a toast must stay above a dialog (Z4's decision): {top['toast']}")


def test_the_ladder_resolves_in_the_engine_in_the_order_it_promises(browser, app_url):
    """The static guard proves every rule READS a `--z-*` token; only the engine
    proves the token resolves — a misspelt `var()` computes to `auto` and the
    layer silently falls to the bottom of the page. Read the resolved numbers."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library",
        "document.querySelectorAll('#grid .poster').length > 3")
    z = _json(browser, r"""(() => {
      const mk = (cls, id) => { const e = document.createElement('div');
        if (cls) e.className = cls; if (id) e.id = id; e.hidden = false;
        document.body.append(e); return e; };
      const read = (e) => parseInt(getComputedStyle(e).zIndex, 10);
      const probes = {taskbar: mk('', 'taskbar'), dock: mk('', 'np-dock'),
        bar: mk('bulk-bar'), lightbox: mk('', 'lightbox'), modal: mk('overlay'),
        palette: mk('cmdk-overlay'), popup: mk('sel-pop'), ctx: mk('ctx-menu'),
        tip: mk('hcard'), toast: mk('', 'toasts'), progress: mk('', 'nav-progress')};
      const out = {};
      for (const [k, e] of Object.entries(probes)) out[k] = read(e);
      for (const e of Object.values(probes)) e.remove();
      return out; })()""")
    order = ["taskbar", "dock", "bar", "lightbox", "modal", "palette", "popup",
             "tip", "toast", "progress"]
    assert all(isinstance(z[k], int) for k in order), (
        f"a layer's z-index did not resolve to a number — a broken var()? {z}")
    for lower, higher in zip(order, order[1:]):
        assert z[lower] < z[higher], f"{lower} ({z[lower]}) must sit under {higher} ({z[higher]})"
    assert z["ctx"] == z["popup"], "the context menu and the <select> list are one rung"
    assert z["tip"] > z["modal"], (
        "a tooltip lives INSIDE dialogs (data-tip hosts exist in modals) — it "
        "must outrank the scrim or every dialog's tips paint underneath it")


# ============================================================ Z5: the bottom edge

_EDGE = r"""(() => {
  const R = (el) => { if (!el) return null; const r = el.getBoundingClientRect();
    return {l: r.left, t: r.top, r: r.right, b: r.bottom, w: r.width, h: r.height}; };
  const cs = getComputedStyle(document.documentElement);
  const px = (n) => parseFloat(cs.getPropertyValue(n));
  const items = {dock: R(document.getElementById('np-dock')),
                 bar: R(document.getElementById('bulk-bar')),
                 toast: R(document.querySelector('#toasts .app-toast'))};
  const sb = document.getElementById('sidebar').getBoundingClientRect().right;
  const hits = [];
  const keys = Object.keys(items).filter((k) => items[k]);
  for (let i = 0; i < keys.length; i++) for (let j = i + 1; j < keys.length; j++) {
    const a = items[keys[i]], b = items[keys[j]];
    if (Math.min(a.r, b.r) - Math.max(a.l, b.l) > 0.5 && Math.min(a.b, b.b) - Math.max(a.t, b.t) > 0.5)
      hits.push(keys[i] + ' x ' + keys[j]);
  }
  const bar = document.getElementById('bulk-bar');
  return {items, hits, sidebarRight: sb, win: innerWidth,
          centre: (sb + innerWidth) / 2,
          dockCentre: items.dock && (items.dock.l + items.dock.r) / 2,
          barCentre: items.bar && (items.bar.l + items.bar.r) / 2,
          dockToken: px('--np-dock-h'), barToken: px('--bulk-bar-h'),
          countH: bar.querySelector('.bulk-count').getBoundingClientRect().height,
          tallestButton: Math.max(...[...bar.querySelectorAll('button')]
            .map((b) => b.getBoundingClientRect().height))};
})()"""


@pytest.mark.parametrize("w,h,sidebar", [
    (1920, 1080, None), (1440, 900, None), (1440, 900, 420), (1024, 720, None),
    (820, 720, None)])
def test_the_dock_the_bar_and_the_toast_stack_instead_of_sharing_the_edge(
        browser, app_url, w, h, sidebar):
    """Z5/O13 — three floaters, one bottom edge, two of them centred on the WINDOW.

    The dock sat at 18px and the bar at 22px, both `left: 50%`, so a bar painted
    over the dock completely and both centred 115px off the page they belong to.
    The `left: 50%` was worse than cosmetic: a box positioned at the centre can
    only be as wide as the half of the window beside it (shrink-to-fit), so the
    REAL library bar's eight buttons were squeezed into 720px at 1440 and
    "3 selected", "Favorite" and "Set status…" wrapped INSIDE their own
    buttons. Measured here with the real bar (select three covers), the dock
    with a cover (its tallest), and a toast, at five windows and a dragged rail.
    """
    browser.resize(w, h)
    _go(browser, f"{app_url}/#/library",
        "document.querySelectorAll('#grid .poster').length > 3")
    if sidebar:
        browser.eval(f"document.documentElement.style.setProperty("
                     f"'--sidebar-w', '{sidebar}px')")
        time.sleep(0.3)
    browser.eval("document.getElementById('select-toggle').click()")
    time.sleep(0.2)
    browser.eval("[...document.querySelectorAll('#grid .poster')]"
                 ".slice(0, 3).forEach((p) => p.click())")
    assert _until(browser, "document.getElementById('bulk-bar')"), "no bulk bar"
    browser.eval(r"""(async () => {
      const d = document.createElement('div'); d.id = 'np-dock';
      d.innerHTML = `<img class="np-cover" src="/media/covers/1.jpg" alt="">
        <div class="np-t"><b><span class="np-dot"></span>Some Game</b>
        <span>playing · 12 min</span></div><button class="np-end">End session</button>
        <button class="np-x">x</button>`;
      document.body.append(d);
      const t = await import('/js/toast.js');
      t.showToast({title: 'A price dropped', body: 'Lowest so far', ttl: 600000});
      return true; })()""", await_promise=True)
    time.sleep(0.8)
    m = _json(browser, _EDGE)
    where = f"{w}x{h}" + (f" with the rail at {sidebar}px" if sidebar else "")
    assert m["items"]["toast"], "the toast never showed"
    assert m["hits"] == [], f"floaters overlap at {where}: {m['hits']} {m['items']}"
    for name in ("dock", "bar"):
        it = m["items"][name]
        assert it["l"] >= m["sidebarRight"] - 1 and it["r"] <= m["win"] + 1, (
            f"the {name} leaves the content area at {where}: {it}, rail ends "
            f"{m['sidebarRight']}")
    assert abs(m["dockCentre"] - m["centre"]) <= 1.5, (
        f"the dock is not centred on the content area at {where}: "
        f"{m['dockCentre']} vs {m['centre']} (the old `left: 50%` was the WINDOW)")
    assert abs(m["barCentre"] - m["centre"]) <= 1.5, (
        f"the bar is not centred on the content area at {where}")
    # the tokens the stack is built from must be the real tallest heights
    assert m["items"]["dock"]["h"] <= m["dockToken"] + 0.5, (
        f"the dock is {m['items']['dock']['h']}px tall but --np-dock-h says "
        f"{m['dockToken']}px: the bar would sit on top of it")
    assert m["items"]["bar"]["h"] <= m["barToken"] + 0.5, (
        f"the bar is {m['items']['bar']['h']}px tall but --bulk-bar-h says "
        f"{m['barToken']}px at {where}: the toast would sit on top of it")
    # …and no label wrapped inside its own button (the shrink-to-fit squeeze)
    assert m["countH"] < 24, f"'3 selected' wrapped inside the bar at {where}"
    assert m["tallestButton"] < 40, (
        f"a button label wrapped inside the bar at {where} ({m['tallestButton']}px tall)")


def test_the_now_playing_dock_is_readable_on_every_theme(browser, app_url):
    """Found while shooting the shadow changes on `light` (2026-10-28): the dock is
    dark glass in EVERY theme (a fixed `#12141be8`), but its text read the theme's
    `--text` — near-black on `light` — so the game's name was dark-on-dark and had
    been since the dock shipped. Contrast of the title and of the sub-line against
    the dock's own background, on each theme."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library",
        "document.querySelectorAll('#grid .poster').length > 3")
    browser.eval(_floaters_js("dock"), await_promise=True)
    time.sleep(0.4)
    for theme in ("midnight", "oled", "light", "contrast"):
        browser.eval(f"document.documentElement.setAttribute('data-theme', {json.dumps(theme)})")
        time.sleep(0.3)
        ratios = _json(browser, r"""(() => {
          const lum = (rgb) => { const [r, g, b] = rgb.match(/[\d.]+/g).slice(0, 3).map(Number)
            .map((v) => { v /= 255; return v <= .03928 ? v / 12.92 : ((v + .055) / 1.055) ** 2.4; });
            return .2126 * r + .7152 * g + .0722 * b; };
          const dock = document.getElementById('np-dock');
          const bg = lum(getComputedStyle(dock).backgroundColor);
          const ratio = (el) => { const l = lum(getComputedStyle(el).color);
            return (Math.max(l, bg) + .05) / (Math.min(l, bg) + .05); };
          return {title: ratio(dock.querySelector('.np-t b')),
                  sub: ratio(dock.querySelector('.np-t span'))}; })()""")
        assert ratios["title"] >= 4.5, (
            f"on the {theme} theme the dock's game name has a {ratios['title']:.1f}:1 "
            f"contrast against its own dark glass")
        assert ratios["sub"] >= 3.0, (
            f"on the {theme} theme the dock's sub-line has {ratios['sub']:.1f}:1")
    browser.eval("document.documentElement.setAttribute('data-theme', 'midnight')")


def test_a_dock_hidden_under_couch_mode_does_not_lift_the_toasts(browser, app_url):
    """The stack is built from what is on the bottom edge, and couch mode (`.fs2`,
    z 500) covers the dock: it is in the DOM but nobody can see it, so a toast
    lifted over it would hang 88px above an empty corner."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library",
        "document.querySelectorAll('#grid .poster').length > 3")
    browser.eval(_floaters_js("dock"), await_promise=True)
    time.sleep(0.4)
    desktop = _json(browser, "getComputedStyle(document.getElementById('toasts')).bottom")
    browser.eval("document.body.classList.add('fs-active')")
    time.sleep(0.3)
    couch = _json(browser, "getComputedStyle(document.getElementById('toasts')).bottom")
    browser.eval("document.body.classList.remove('fs-active')")
    assert desktop == "106px", f"the control case failed: {desktop}"
    assert couch == "18px", (
        f"a toast is lifted {couch} over a dock that couch mode hides")


# ====================================================== F1 / F2: the couch wall

def _open_couch(browser, app_url, stop):
    _set_couch_pref(browser, "cardSize", stop)
    browser.goto(f"{app_url}/?t={time.time():.6f}#/fullscreen")
    assert _until(browser, "document.querySelector('.fs2 .fs-card')"), "couch never painted"
    time.sleep(1.0)


def _open_achievements(browser):
    browser.eval("document.querySelector('#fs-menu').click()")
    time.sleep(0.6)
    assert browser.eval(
        "(() => { const b = [...document.querySelectorAll('.fs-list-item')]"
        ".find((x) => x.textContent.trim() === 'Achievements');"
        " if (!b) return false; b.click(); return true; })()"), "no Achievements entry"
    assert _until(browser, "document.querySelector('#fs-ach-wall .fs-card')", 20), (
        "the couch achievements wall never painted")
    time.sleep(0.6)


def test_the_couch_achievements_wall_follows_the_card_size(browser, app_url):
    """F1 — the wall still said `repeat(auto-fill, 256px)` / `384px` after the
    card-size setting shipped (v3.46.0). At Large the cards are 310×465 and
    overflowed their own tracks: neighbours overlapped by 20px sideways and the
    next row sat **47px** up over the bottom of the one above (32 overlapping
    pairs on a 38-game wall). The track IS the card, at every stop."""
    browser.resize(1920, 1080)
    try:
        for stop, (cw, ch) in {"s": (208, 312), "m": (256, 384), "l": (310, 465)}.items():
            _open_couch(browser, app_url, stop)
            _open_achievements(browser)
            m = _json(browser, r"""(() => {
              const wall = document.querySelector('#fs-ach-wall');
              const cs = getComputedStyle(wall);
              const cards = [...wall.querySelectorAll('.fs-card')];
              const lay = cards.map((c) => ({l: c.offsetLeft, t: c.offsetTop,
                                             w: c.offsetWidth, h: c.offsetHeight}));
              let overlaps = 0;
              for (let i = 0; i < lay.length; i++) for (let j = i + 1; j < lay.length; j++) {
                const a = lay[i], b = lay[j];
                if (Math.min(a.l + a.w, b.l + b.w) - Math.max(a.l, b.l) > 1 &&
                    Math.min(a.t + a.h, b.t + b.h) - Math.max(a.t, b.t) > 1) overlaps++;
              }
              return {track: cs.gridTemplateColumns.split(' ')[0], rows: cs.gridAutoRows,
                      cols: cs.gridTemplateColumns.split(' ').length,
                      cardW: lay[0].w, cardH: lay[0].h, n: cards.length, overlaps};
            })()""")
            assert m["n"] > m["cols"] * 2 - 1, (
                f"the wall must be at least two rows deep to prove anything: {m}")
            assert (m["cardW"], m["cardH"]) == (cw, ch), (
                f"at size {stop} the card is {m['cardW']}x{m['cardH']}, expected {cw}x{ch}")
            assert m["track"] == f"{cw}px" and m["rows"] == f"{ch}px", (
                f"at size {stop} the wall's track/row is {m['track']}/{m['rows']} but "
                f"its cards are {cw}px x {ch}px — they overflow their own cells")
            assert m["overlaps"] == 0, (
                f"at size {stop} {m['overlaps']} pairs of achievement cards overlap")
    finally:
        _set_couch_pref(browser, "cardSize", "m")        # the default, for later cases


def test_a_focused_couch_card_keeps_its_outline_at_the_top_of_a_shelf(browser, app_url):
    """F2, measured — the Large stop's focus ring was a hairline at the top of a
    shelf. The first card on couch Home is focused the moment the screen opens,
    so its lift is the RESTING state of the page, and `--fs-card-lift` (26px,
    sized for the 384px Medium card) left a 465px Large card 1.07px for its
    scaled 3.3px outline: **0.71px** measured on a real library at 1920x1080,
    against 4.4px at Medium. The static twin is
    test_card_hover_clearance.test_a_focused_couch_card_clears_its_reserve_at_every_card_size;
    this one asks what the compositor was given."""
    browser.resize(1920, 1080)
    try:
        for stop in ("s", "m", "l"):
            _open_couch(browser, app_url, stop)
            m = _json(browser, r"""(() => {
              const f = document.querySelector('.fs2 .fs-row .fs-card.focus');
              if (!f) return {missing: true};
              const row = f.closest('.fs-row');
              const room = f.getBoundingClientRect().top - row.getBoundingClientRect().top;
              return {room, outline: parseFloat(getComputedStyle(f).outlineWidth) * 1.09};
            })()""")
            assert not m.get("missing"), (
                f"no focused card on a couch shelf at size {stop} (does Home focus one?)")
            assert m["room"] >= m["outline"] - 0.01, (
                f"at the {stop.upper()} card size the focused card has {m['room']:.2f}px "
                f"above it in its shelf for a {m['outline']:.2f}px outline — the ring "
                f"is cut at the top")
    finally:
        _set_couch_pref(browser, "cardSize", "m")


# ============================================================== H3: art zoom

def test_a_not_installed_cover_still_eases_its_art_zoom(browser, app_url):
    """H3 — most of a real wall zoomed instantly. `.poster.missing .poster-art` is
    (0,3,0) and carried its own `transition: filter .18s`, which REPLACED the
    art-zoom transition from motion.css for exactly the covers that are not
    installed (most of a real library). Read from the engine, not a timing
    probe: a sampled frame is a guess about the machine; the computed list is
    not."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library",
        "document.querySelectorAll('#grid .poster.missing').length > 2")
    m = _json(browser, r"""(() => {
      const t = (el) => { const cs = getComputedStyle(el);
        return {props: cs.transitionProperty.split(', '), dur: cs.transitionDuration.split(', ')}; };
      const miss = document.querySelector('#grid .poster.missing .poster-art');
      const inst = document.querySelector('#grid .poster:not(.missing) .poster-art');
      return {missing: t(miss), installed: t(inst),
              greys: getComputedStyle(miss).filter !== 'none'};
    })()""")
    assert m["greys"], "the control case failed — a not-installed cover must be greyed"
    for kind in ("missing", "installed"):
        props = m[kind]["props"]
        i = props.index("transform") if "transform" in props else -1
        assert i >= 0, (
            f"a {kind} cover's art does not transition `transform` ({props}) — "
            f"its hover zoom snaps")
        assert float(m[kind]["dur"][i].rstrip("s")) >= 0.1, (
            f"a {kind} cover's zoom lasts {m[kind]['dur'][i]}")
    assert "filter" in m["missing"]["props"], (
        "…and the grey-to-colour change must still ease too (that was the "
        "transition that clobbered the zoom)")


# ============================================================= F5: the primaries

def test_the_primary_buttons_animate_their_glow_and_wl_add_is_one(browser, app_url):
    """F5 — motion.css's `transition: transform, background` list loads last and
    REPLACED the primary buttons' own `filter, transform, box-shadow`, so
    `.play-big` and `#scan` eased their 1px lift while the hover glow and the
    brightening snapped in. And `#wl-add` was in both the primary list and
    icons.css's later "secondary" list, so it rendered as a neutral button
    wearing the primary's glow, with a background-only transition — neither
    treatment. wishlist.css has always said it inherits the primary one."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/game/1", "document.querySelector('.play-big')")
    play = _json(browser, "getComputedStyle(document.querySelector('.play-big'))"
                          ".transitionProperty.split(', ')")
    for prop in ("transform", "filter", "box-shadow"):
        assert prop in play, f"`.play-big` does not transition {prop}: {play}"
    _go(browser, f"{app_url}/#/wishlist", "document.getElementById('wl-add')")
    add = _json(browser, r"""(() => { const cs = getComputedStyle(document.getElementById('wl-add'));
      return {tr: cs.transitionProperty.split(', '), bg: cs.backgroundImage,
              border: cs.borderTopWidth}; })()""")
    assert "gradient" in add["bg"], (
        f"#wl-add is not the primary button (background {add['bg'][:40]!r}) — "
        f"icons.css's secondary list is overriding shell.css's primary one")
    for prop in ("transform", "filter", "box-shadow"):
        assert prop in add["tr"], f"`#wl-add` does not transition {prop}: {add['tr']}"


# ================================================================ F3: the Store

def test_the_stores_borders_are_real_borders(browser, app_url):
    """F3 — `border: 1px solid var(--hairline, rgba(…))` where `--hairline` is a
    top-lit `linear-gradient(...)`: a gradient is not a <color>, so the
    declaration is invalid at COMPUTED-VALUE time (the fallback only covers a
    MISSING token) and the border computes to `none / 0px`. Five of them never
    painted; `.free-wish` also lost to `.free-actions button { border: 0 }`."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library", "document.querySelector('#view')")
    rows = _json(browser, r"""(() => {
      const box = document.createElement('div'); box.id = 'f3';
      box.innerHTML = `<div class="store-tabs"><button class="store-tab">Free</button></div>
        <div class="free-card"><div class="free-body"><span class="store-tag">EPIC</span>
        <div class="free-actions"><button class="free-claim">Claim</button>
        <button class="free-wish ghost">+ Wishlist</button></div></div></div>
        <div class="next-card"><div class="next-body">next</div></div>`;
      document.body.append(box);
      const out = {};
      for (const sel of ['.store-tab', '.free-card', '.store-tag', '.free-wish', '.next-card']) {
        const cs = getComputedStyle(box.querySelector(sel));
        out[sel] = [cs.borderTopWidth, cs.borderTopStyle];
      }
      box.remove(); return out; })()""")
    for sel, (width, style) in rows.items():
        assert width == "1px" and style == "solid", (
            f"{sel} computes to a {width} {style} border — it never paints")


# ================================================================ F11: reduced motion

def test_reduced_motion_does_not_wait_out_a_delayed_animation(browser, app_url):
    """F11 — `animation-duration: .001ms` makes a DELAYED animation late, not
    instant. `.wlg2-art` is `animation: wlg-art-in 2.2s ease 3.2s forwards` over
    an `opacity: 0` base, so with only durations cut the wishlist page's backdrop
    sat invisible for 3.2s and then popped in."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library", "document.querySelector('#view')")
    browser.eval("document.documentElement.setAttribute('data-reduce-motion', 'on')")
    browser.eval("""(() => { const d = document.createElement('div');
      d.className = 'wlg2-art'; d.id = 'f11'; document.body.append(d); })()""")
    time.sleep(0.4)                          # far under the 3.2s the bug waited
    got = _json(browser, r"""(() => { const cs = getComputedStyle(document.getElementById('f11'));
      return {delay: cs.animationDelay, opacity: cs.opacity}; })()""")
    browser.eval("document.documentElement.removeAttribute('data-reduce-motion');"
                 "document.getElementById('f11').remove()")
    assert got["delay"] == "0s", f"the reduce-motion switch left a delay: {got}"
    assert float(got["opacity"]) > 0.4, (
        f"under reduced motion the backdrop is still waiting out its delay: {got}")


# ================================================================ F6: the art picker

def test_the_art_pickers_walls_have_pixel_rows(browser, app_url):
    """F6 — explicit px tracks: the picker's two grids are filled by JS and had implicit
    AUTO rows (`repeat(auto-fill, 116px)` columns and nothing for the rows)."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library",
        "document.querySelectorAll('#grid .poster').length > 3")
    for kind, want in (("cover", {"yours": "191px", "web": "174px"}),
                       ("hero", {"yours": "93px", "web": "76px"})):
        rows = _json(browser, r"""(async () => {
          const real = window.fetch.bind(window);
          window.fetch = (u, ...a) => String(u).startsWith('/api/artsearch')
            ? Promise.resolve(new Response(JSON.stringify([{thumb: '/media/covers/1.jpg', url: 'x'}]),
                {status: 200, headers: {'Content-Type': 'application/json'}}))
            : real(u, ...a);
          const m = await import('/js/edit-art.js');
          const choices = [1, 2, 3].map((i) => ({src: '/media/covers/1.jpg', label: 'Game ' + i, value: 'v' + i}));
          m.openArtPicker({title: 'Pick', choices, kind: %KIND%, searchTerm: 'a'});
          await new Promise((r) => setTimeout(r, 300));
          document.querySelector('.ap-go').click();
          await new Promise((r) => setTimeout(r, 900));
          const out = {};
          for (const role of ['yours', 'web'])
            out[role] = getComputedStyle(document.querySelector(`.ap-grid[data-role="${role}"]`)).gridAutoRows;
          document.getElementById('art-picker').remove();
          window.fetch = real;
          return out; })()""".replace("%KIND%", json.dumps(kind)), await_promise=True)
        assert rows == want, (
            f"the {kind} picker's rows are {rows}, expected explicit px {want} "
            f"(an `auto` row is the WebView2 bug)")


# ================================================================ F7 / V2-16: the game page

_GAME_PAGE = r"""(() => {
  const q = (s) => document.querySelector(s);
  const R = (el) => { if (!el) return null; const r = el.getBoundingClientRect();
    return {l: r.left, w: r.width, h: r.height}; };
  const gc = q('.game-content'), view = q('#view');
  const inner = gc.clientWidth - parseFloat(getComputedStyle(gc).paddingLeft)
                               - parseFloat(getComputedStyle(gc).paddingRight);
  return {maxWidth: getComputedStyle(gc).maxWidth, content: R(gc), box: inner,
          view: view.clientWidth, feature: R(q('.gallery-feature')),
          rail: R(q('.game-rail')), left: R(q('.game-left')),
          hOverflow: view.scrollWidth - view.clientWidth};
})()"""


def test_the_game_page_uses_the_window_it_is_given(browser, app_url):
    """F7 — never cap a content page. `.game-content` was
    `max-width: 1500px`, which on a 4K window left ~2,300px of dead margin. The
    page fills the window; the stage keeps its 2.58:1 proportion instead of
    becoming a 7.5:1 slit (it grows past the width it was designed at)."""
    for w, h in ((1920, 1080), (3840, 2160)):
        browser.resize(w, h)
        _go(browser, f"{app_url}/#/game/1",
            "document.querySelector('.game-main') && document.querySelector('.gallery-feature')")
        m = _json(browser, _GAME_PAGE)
        assert m["maxWidth"] == "none", f"the game page is capped again: {m['maxWidth']}"
        assert abs(m["content"]["w"] - m["view"]) <= 1, (
            f"at {w}px the content is {m['content']['w']}px inside a {m['view']}px view "
            f"— it is not using the window")
        assert m["hOverflow"] <= 0, f"horizontal overflow at {w}px: {m['hOverflow']}"
        ratio = m["feature"]["w"] / m["feature"]["h"]
        assert ratio <= 2.7, (
            f"at {w}px the media stage is {m['feature']['w']:.0f}x{m['feature']['h']:.0f} "
            f"({ratio:.2f}:1) — a slit; it must keep a sane proportion as the page grows")
    browser.resize(1440, 900)


@pytest.mark.parametrize("w,sidebar", [
    (1280, None), (1280, 420), (1100, None), (1100, 420), (1024, None), (1024, 420)])
def test_the_game_page_breaks_to_one_column_by_its_own_width(browser, app_url, w, sidebar):
    """V2-16 — the one-column breakpoint was `@media (max-width: 1000px)` on the
    WINDOW, but the rail takes 230–420px of it: at a 1024px window the gallery was
    408px wide under a 432px-tall stage, and 208px with the rail dragged out (a
    portrait sliver beside a 300px facts card). It is asked of the page's content
    box now: two columns only when the gallery would be at least ~560px."""
    browser.resize(w, 800)
    _go(browser, f"{app_url}/#/game/1",
        "document.querySelector('.game-main') && document.querySelector('.gallery-feature')")
    if sidebar:
        browser.eval(f"document.documentElement.style.setProperty("
                     f"'--sidebar-w', '{sidebar}px')")
        time.sleep(0.5)
    m = _json(browser, _GAME_PAGE)
    where = f"{w}px wide with the rail at {sidebar or 230}px"
    beside = m["rail"]["l"] >= m["left"]["l"] + m["left"]["w"] - 2
    assert beside == (m["box"] >= 880), (
        f"at {where} the content box is {m['box']:.0f}px: the facts card is "
        f"{'beside' if beside else 'under'} the gallery — it must be beside it "
        f"only from 880px up")
    assert m["feature"]["w"] >= (560 if beside else 440), (
        f"at {where} the media stage is only {m['feature']['w']:.0f}px wide")
    assert m["hOverflow"] <= 0, f"horizontal overflow at {where}"


def test_a_pinned_collection_name_fits_its_label_at_the_default_rail(browser, app_url):
    """S2 — a collection named "Singleplayer" was cut by 3px at the default 230px rail
    and read "SINGLEPLAY…" on a permanently visible row. The label box is what the
    row has left after the thumb, the two gaps and the count chip; the chip carried
    8px of side padding it did not need. Measured against a pinned two-digit
    collection of exactly that word."""
    browser.resize(1440, 900)
    _go(browser, f"{app_url}/#/library",
        "document.querySelector('#nav .nav-item.nav-pinned')")
    m = _json(browser, r"""(() => {
      const row = [...document.querySelectorAll('#nav .nav-item.nav-pinned')]
        .find((r) => r.textContent.includes('Singleplayer'));
      if (!row) return {missing: true};
      const l = row.querySelector('.nav-label');
      return {text: l.textContent.trim(), over: l.scrollWidth - l.clientWidth,
              box: l.clientWidth, rail: document.getElementById('sidebar').getBoundingClientRect().width};
    })()""")
    assert not m.get("missing"), "the pinned 'Singleplayer' row never rendered"
    assert round(m["rail"]) == 230, f"the control case needs the default rail: {m}"
    assert m["over"] <= 0.5, (
        f"the label {m['text']!r} is {m['over']}px longer than its {m['box']}px box "
        f"at the default rail — it ends in an ellipsis")


# ================================================================ S1: the nav rail

def test_the_nav_rail_says_there_is_more_below(browser, app_url):
    """S1 — `#nav { scrollbar-width: none }` (a deliberate call: a visible bar took 10px
    off every row) left the rest of the rail invisible: at a 600px-tall window
    five of thirteen rows show and nothing says the others exist. The last 32px
    now FADE while there is more to scroll to — driven by a scroll timeline, so
    no script — and not at all when the rail fits or is scrolled to its end."""
    try:
        browser.resize(1280, 480)
        _go(browser, f"{app_url}/#/library", "document.querySelectorAll('#nav .nav-item').length > 5")
        fade = r"""(frac) => { const n = document.getElementById('nav');
          n.scrollTop = Math.round((n.scrollHeight - n.clientHeight) * frac);
          return new Promise((res) => requestAnimationFrame(() => requestAnimationFrame(() => res({
            fade: parseFloat(getComputedStyle(n).getPropertyValue('--nav-fade')) || 0,
            scrollable: n.scrollHeight > n.clientHeight + 1,
            mask: getComputedStyle(n).webkitMaskImage})))); }"""
        top = _json(browser, f"({fade})(0)", await_promise=True)
        end = _json(browser, f"({fade})(1)", await_promise=True)
        assert top["scrollable"], "the rail must overflow at 480px tall for this case to mean anything"
        assert top["fade"] > 8 and "gradient" in top["mask"], (
            f"a rail with more below shows no fade at the top of its scroll: {top}")
        assert end["fade"] == 0, f"the fade must be gone at the end of the scroll: {end}"
        browser.resize(1280, 1080)
        _go(browser, f"{app_url}/#/library", "document.querySelectorAll('#nav .nav-item').length > 5")
        tall = _json(browser, f"({fade})(0)", await_promise=True)
        assert not tall["scrollable"] and tall["fade"] == 0, (
            f"a rail that fits must not fade: {tall}")
    finally:
        browser.resize(1440, 900)
