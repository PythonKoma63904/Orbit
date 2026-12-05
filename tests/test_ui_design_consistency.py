"""Design-consistency net (round 7): the invariants a screenshot review misses.

pytest can't see paint, and "the section exists" is not verification — so these
measure real geometry and real computed styles in a real Chromium (the same
family as the app's WebView2). Each one pins a defect found by measuring a
real library in round 7:

1. Every destructive confirm painted the friendly accent purple. `.dlg-row
   button.danger` (0-2-1) lost the cascade to `.modal .row button:first-child`
   (0-3-1) — the rule had never applied, in ten "delete/remove/replace" flows.
2. Wishlist price chips reserved 90px for a ▶ Demo pill that most cards don't
   have, so `−10% €47.69` rendered as `−10% €47…` — a WRONG NUMBER on 5 of
   12 priced cards.
3. Card shelves scrolled three different ways: Home/couch/"More like this"
   hid the bar, Backlog's four rows and the game page's filmstrip showed a fat
   one — two of them 600px apart on the same page.
4. The library wall is `justify-content: center` over fixed 180px tracks, so
   its left edge landed anywhere from 18px to 71px right of the toolbar title
   above it and jumped ~50px sideways every time a column was added or
   dropped; switching to the list view moved the content another 66px.
5. The scrollbar thumb was a hardcoded `#ffffff1d` — invisible on the light
   theme's #f4f5f7 and far too faint for the high-contrast theme.

Skips loudly without Edge, like the other UI nets.
"""
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the design-consistency net DID NOT RUN. Check "
    "by hand before trusting this build: (a) a delete confirm's Yes button "
    "must be RED, not purple; (b) a wishlist card priced over €10 must show "
    "the whole price, not '€47…'; (c) no card shelf anywhere may show a "
    "scrollbar (Home, Backlog, the game page filmstrip, 'More like this'); "
    "(d) the library's first poster column must start level with the 'All "
    "games' title above it, at every window width; (e) the scrollbar must be "
    "visible on the light and high-contrast themes."))

# Horizontal CARD shelves — the things `strip-nav.js` drives. `.bl-row` is kept
# for history; v3.27.0 ("the pile is the page") retired it, and the Backlog has
# no horizontal shelf at all now — `.bl-wall` is a wrapping grid and
# `attachStripNav` is never called on that view. That is why the /backlog case
# below is gone rather than re-pointed: `.bl-stage` and `.bl-sticky` scroll
# nothing horizontally (a hero block and a sticky filter bar), and listing them
# here would only have manufactured the appearance of coverage a second time.
# The callers assert the selector matched something before measuring it.
SHELVES = ".home-strip, .bl-row, .fs-row, #similar-strip, .gallery-film"


def _seed(data_dir):
    from app import config, db
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True})
    conn = db.connect(data_dir / "library.db")
    # enough games for a multi-column wall AND several Home/Backlog shelves
    for i in range(40):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id,"
            " installed, igdb_id, cover_path, total_playtime_secs,"
            " last_played_at, added_at, updated_at) VALUES (?, ?, 'steam', ?,"
            " 1, ?, 'covers/1.jpg', ?, '2026-01-02T10:00:00+00:00',"
            " '2026-01-01', '2026-01-01')",
            (f"Game {i:02d}", f"game {i:02d}", f"s{i}", 9000 + i, 3600 * (i + 1)))
    # shelf-mates so game 1 gets a "More like this" strip
    conn.execute("UPDATE games SET genres = '[\"Action\"]' WHERE id <= 12")
    # a priced wishlist card WITHOUT a demo — the case the 90px reserve broke
    conn.execute(
        "INSERT INTO wishlist (title, url, added_at, source, source_id, tier,"
        " last_price_cents, last_regular_cents, last_price_cut,"
        " last_price_shop) VALUES ('Expensive No Demo',"
        " 'https://store.steampowered.com/app/7/', '2026-01-01', 'steam',"
        " '7', 'someday', 4769, 5299, 10, 'Steam')")
    # a sidekick, so Launch options paints its "Close it again" tick row
    conn.execute("""UPDATE games SET sidekicks = '[{"name": "Overlay tool", "target": "C:/tools/overlay.exe", "close_on_exit": true}]' WHERE id = 1""")
    conn.commit()
    conn.close()
    # screenshots live on disk, not in the DB — game 1 needs enough of them
    # to overflow the filmstrip
    shots = data_dir / "media" / "screenshots" / "1"
    shots.mkdir(parents=True, exist_ok=True)
    for i in range(14):
        (shots / f"{i:02d}.jpg").write_bytes(b"\xff\xd8\xff\xd9")


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("designdata")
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
    yield b
    b.close()


def _go(browser, url, ready, timeout=25.0):
    """Load a route in a FRESH document (cache-buster BEFORE the fragment —
    after the # it lands inside the route and silently renders Home)."""
    base, _, frag = url.partition("#")
    browser.goto(f"{base}?t={time.time():.6f}#{frag}")
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if browser.eval(f"!!({ready})"):
                time.sleep(0.4)
                return
        except RuntimeError:
            pass
        time.sleep(0.25)
    pytest.fail(f"{url}: {ready} never became true")


def _width(browser, px, height=900):
    browser.ws.call("Emulation.setDeviceMetricsOverride", {
        "width": px, "height": height, "deviceScaleFactor": 1, "mobile": False})


# --------------------------------------------------------------- 1. dialogs

DANGER_JS = r"""(async () => {
  const m = await import('/js/dialogs.js');
  m.appConfirm('Delete it?', { yes: 'Delete', danger: true });
  await new Promise((r) => setTimeout(r, 250));
  const btns = [...document.querySelectorAll('#app-dialog .dlg-row button')];
  const yes = btns[0];
  const cancel = btns[btns.length - 1];
  const accent = getComputedStyle(document.documentElement)
    .getPropertyValue('--accent').trim();
  const probe = document.createElement('span');
  probe.style.color = accent;
  document.body.append(probe);
  const accentRGB = getComputedStyle(probe).color;
  probe.remove();
  const out = {
    label: yes.textContent.trim(),
    kind: yes.className,
    bg: getComputedStyle(yes).backgroundColor,
    accentRGB,
    heights: btns.map((b) => Math.round(b.getBoundingClientRect().height)),
    radii: btns.map((b) => getComputedStyle(b).borderRadius),
    cancelBg: getComputedStyle(cancel).backgroundColor,
  };
  document.getElementById('app-dialog').remove();
  // stringify INSIDE the async fn — JSON.stringify(promise) is "{}"
  return JSON.stringify(out);
})()"""


def test_a_destructive_confirm_is_not_painted_the_friendly_accent(browser, app_url):
    """`danger: true` must reach the button. It never did: the generic
    `.modal .row button:first-child` accent rule outranked `.dlg-row
    button.danger`, so 'Delete this game for ever' looked exactly like 'Save'."""
    _go(browser, f"{app_url}/#/", "document.querySelector('#sidebar')")
    res = json.loads(browser.eval(DANGER_JS, await_promise=True))
    assert "danger" in res["kind"], res
    assert res["bg"] != res["accentRGB"], (
        f"the destructive button is painted the accent colour {res['bg']} — "
        "the .danger rule is being outranked")
    # and the row still reads as one set of buttons
    assert len(set(res["heights"])) == 1, res["heights"]
    assert len(set(res["radii"])) == 1, res["radii"]


# ------------------------------------------------------ 2. wishlist price chip

def test_a_wishlist_price_is_never_truncated_when_nothing_shares_its_row(
        browser, app_url):
    """The 90px reserve exists for the ▶ Demo pill. On a card without one it
    just ate the price: €47.69 rendered '€47…'."""
    _go(browser, f"{app_url}/#/wishlist", "document.querySelector('.wl-price')")
    bad = json.loads(browser.eval(r"""JSON.stringify(
      [...document.querySelectorAll('.wl-price')]
        .map((p) => ({ txt: p.textContent.trim(),
                       over: p.scrollWidth - p.clientWidth,
                       demo: !!p.closest('.wl-card').querySelector('.wl-demo') }))
        .filter((r) => r.over > 1 && !r.demo))"""))
    assert bad == [], f"price chips clipped with nothing sharing the row: {bad}"


# ----------------------------------------------------------- 3. card shelves

SHELF_JS = r"""JSON.stringify(
  [...document.querySelectorAll(SEL)]
    .filter((el) => el.scrollWidth > el.clientWidth + 2)
    .map((el) => ({
      cls: (el.className || el.id).toString().slice(0, 40),
      sbw: getComputedStyle(el).scrollbarWidth,
      barPx: el.offsetHeight - el.clientHeight,
    })))"""


@pytest.mark.parametrize("route,ready", [
    ("/", "document.querySelector('.home-strip .mini-poster, .home-strip .wide-card')"),
    # ("/backlog", …) retired in round 23: the redesign left that page with no
    # horizontal card shelf, so this case had been measuring an empty NodeList
    # and asserting [] == [] for several rounds. Kept as a comment rather than
    # deleted so nobody re-adds it thinking it was an oversight.
    ("/fullscreen", "document.querySelector('.fs-row .fs-card')"),
])
def test_no_card_shelf_shows_a_scrollbar(browser, app_url, route, ready):
    """One shelf component, one scroll treatment. Backlog's rows showed a fat
    10px bar while every Home shelf hid its own."""
    _width(browser, 1400)
    _go(browser, f"{app_url}/#{route}", ready)
    bad = json.loads(browser.eval(SHELF_JS.replace("SEL", json.dumps(SHELVES))))
    # The precondition IS the test. With `.bl-row` retired this selector matched
    # nothing on /backlog and the assertion below compared [] to [] — green, and
    # blind to a scrollbar on every scroller the page actually has.
    found = browser.eval(
        f"document.querySelectorAll({json.dumps(SHELVES)}).length")
    assert found > 0, (
        f"{route}: SHELVES matched no elements, so this test measured nothing. "
        f"A shelf class was probably renamed — update SHELVES.")
    offenders = [b for b in bad if b["barPx"] > 0 or b["sbw"] != "none"]
    assert offenders == [], f"{route}: shelves with a visible scrollbar: {offenders}"


def test_the_game_page_filmstrip_and_similar_strip_agree(browser, app_url):
    """Both are card shelves on the SAME page, 600px apart — one hid its bar
    and one didn't."""
    _go(browser, f"{app_url}/#/game/1", "document.querySelector('#gallery-film')")
    res = json.loads(browser.eval(r"""JSON.stringify(
      ['#gallery-film', '#similar-strip'].map((s) => {
        const el = document.querySelector(s);
        return el ? { s, sbw: getComputedStyle(el).scrollbarWidth,
                      barPx: el.offsetHeight - el.clientHeight } : { s, sbw: null };
      }))"""))
    assert res[0]["sbw"] is not None, "the filmstrip never rendered — seed broken"
    shown = [r for r in res if r["sbw"] not in (None, "none")]
    assert shown == [], f"game-page shelves still showing a bar: {shown}"


# ------------------------------------------------------ 4. library wall edges

EDGES_JS = r"""JSON.stringify((() => {
  const h1 = document.querySelector('#topbar h1');
  const first = document.querySelector('#grid .poster');
  const bar = document.querySelector('#filter-bar');
  if (!h1 || !first) return null;
  return {
    h1: Math.round(h1.getBoundingClientRect().left),
    poster: Math.round(first.getBoundingClientRect().left),
    bar: bar ? Math.round(parseFloat(getComputedStyle(bar).paddingLeft)) : null,
    topbarPad: Math.round(parseFloat(getComputedStyle(
      document.querySelector('#topbar')).paddingLeft)),
  };
})())"""


@pytest.mark.parametrize("width", [1000, 1200, 1400, 1600, 1920])
def test_the_poster_wall_starts_level_with_the_toolbar_at_every_width(
        browser, app_url, width):
    """`justify-content: center` over fixed tracks put the wall's left edge
    anywhere from 18px to 71px right of the title, moving ~50px whenever a
    column appeared or vanished during a resize."""
    _width(browser, width)
    _go(browser, f"{app_url}/#/library", "document.querySelector('#grid .poster')")
    res = json.loads(browser.eval(EDGES_JS))
    assert res, "no poster rendered"
    assert abs(res["poster"] - res["h1"]) <= 2, (
        f"@{width}px the wall starts {res['poster'] - res['h1']}px right of the "
        f"toolbar title: {res}")
    assert res["bar"] == res["topbarPad"], (
        f"the filter bar and the toolbar use different insets: {res}")


def test_switching_grid_to_list_does_not_move_the_content_sideways(
        browser, app_url):
    _width(browser, 1400)
    _go(browser, f"{app_url}/#/library", "document.querySelector('#grid .poster')")
    grid_left = browser.eval(
        "Math.round(document.querySelector('#grid .poster').getBoundingClientRect().left)")
    browser.eval("document.getElementById('view-list').click()")
    time.sleep(1.2)
    list_left = browser.eval(
        "Math.round(document.querySelector('#list td, #list th')"
        ".getBoundingClientRect().left)")
    assert abs(grid_left - list_left) <= 2, (
        f"grid starts at {grid_left}, list at {list_left} — the page jumps "
        "sideways when you flip the view mode")


# --------------------------------------------------------- 5. themed scrollbar

CONTRAST_JS = r"""JSON.stringify((() => {
  function rgb(css) {
    const p = document.createElement('span');
    p.style.color = css;
    document.body.append(p);
    const m = getComputedStyle(p).color.match(/[\d.]+/g).map(Number);
    p.remove();
    return { r: m[0], g: m[1], b: m[2], a: m.length > 3 ? m[3] : 1 };
  }
  const out = [];
  for (const t of THEMES) {
    document.documentElement.setAttribute('data-theme', t);
    const cs = getComputedStyle(document.documentElement);
    const thumb = rgb(cs.getPropertyValue('--scroll-thumb').trim() || '#ffffff1d');
    const bg = rgb(cs.getPropertyValue('--bg').trim());
    // composite the (usually translucent) thumb over the page background
    const over = ['r', 'g', 'b'].map(
      (k) => thumb[k] * thumb.a + bg[k] * (1 - thumb.a));
    const lum = (c) => {
      const s = c.map((v) => {
        v /= 255;
        return v <= 0.04045 ? v / 12.92 : Math.pow((v + 0.055) / 1.055, 2.4);
      });
      return 0.2126 * s[0] + 0.7152 * s[1] + 0.0722 * s[2];
    };
    const l1 = lum(over), l2 = lum([bg.r, bg.g, bg.b]);
    const ratio = (Math.max(l1, l2) + 0.05) / (Math.min(l1, l2) + 0.05);
    out.push({ theme: t, ratio: Math.round(ratio * 100) / 100 });
  }
  document.documentElement.setAttribute('data-theme', 'midnight');
  return out;
})())"""


# ------------------------------------------------------------ 6. the sidebar

@pytest.mark.parametrize("route", [
    "/wishlist", "/storage", "/settings", "/calendar", "/game/1"])
def test_the_sidebar_is_never_blank_on_a_cold_open(browser, app_url, route):
    """Six routes never built a sidebar of their own, so opening one FIRST (a
    desktop shortcut, an orbit:// link, a reload) showed an empty rail."""
    _width(browser, 1400)
    _go(browser, f"{app_url}/#{route}", "document.querySelector('#sidebar')")
    deadline = time.time() + 15
    while time.time() < deadline:
        n = browser.eval("document.querySelectorAll('#nav .nav-item').length")
        if n:
            return
        time.sleep(0.3)
    pytest.fail(f"{route}: the sidebar nav is still empty")


# --------------------------------------------------------- 7. themed scrollbar

def test_the_scrollbar_is_visible_on_every_theme(browser, app_url):
    """A hardcoded `#ffffff1d` thumb vanishes on the light theme (#f4f5f7) and
    is far too faint for the high-contrast one."""
    _go(browser, f"{app_url}/#/", "document.querySelector('#sidebar')")
    themes = ["midnight", "oled", "nebula", "light", "contrast"]
    res = json.loads(browser.eval(
        CONTRAST_JS.replace("THEMES", json.dumps(themes))))
    faint = [r for r in res if r["ratio"] < 1.18]
    assert faint == [], (
        f"the scrollbar all but disappears on these themes: {faint} "
        f"(all: {res})")


# ------------------------------------------------ 8. the sidebar's own labels

def test_every_sidebar_label_starts_on_the_same_line(browser, app_url):
    """The rail's rows are `<button>`s, and a button centres its text. Each
    label is `flex: 1`, so it fills whatever the row's count chip leaves — and
    then centres inside it. Result: eight visible rows starting their text at
    eight different x positions, with the two rows that carry no count ("Home",
    "Store") sitting ~40px right of the rest. Round 7 measured the BOXES here
    and they were all fine; it is the text inside them that never lined up."""
    _width(browser, 1400)
    _go(browser, f"{app_url}/#/", "document.querySelector('#nav .nav-item')")
    rows = json.loads(browser.eval(r"""(() => {
      const out = [];
      for (const b of document.querySelectorAll('#sidebar .nav-item')) {
        const lab = b.querySelector('.nav-label');
        if (!lab || !lab.getBoundingClientRect().width) continue;
        const range = document.createRange();
        range.selectNodeContents(lab);
        out.push([lab.textContent.trim().slice(0, 18),
                  Math.round(range.getBoundingClientRect().left)]);
      }
      return JSON.stringify(out);})()"""))
    assert len(rows) >= 4, f"not enough sidebar rows to judge: {rows}"
    lefts = {x for _, x in rows}
    assert max(lefts) - min(lefts) <= 1, (
        f"the sidebar's labels start at {len(lefts)} different left edges "
        f"(spread {max(lefts) - min(lefts)}px): {rows}. A row is a button, so "
        f"its label centres unless the row says otherwise.")


# ------------------------------------- 9. a dialog that carries a tall picture

YEAR_DIALOG_JS = r"""(() => {
  const m = document.querySelector('#app-dialog .modal');
  const row = document.querySelector('#app-dialog .dlg-row');
  const img = document.querySelector('#app-dialog .dlg-preview');
  if (!m || !row || !img) return null;
  const r = m.getBoundingClientRect(), q = row.getBoundingClientRect();
  const p = img.getBoundingClientRect();
  return JSON.stringify({
    modal: [Math.round(r.top), Math.round(r.bottom)],
    row: [Math.round(q.top), Math.round(q.bottom)],
    img: [Math.round(p.width), Math.round(p.height)],
    natural: [img.naturalWidth, img.naturalHeight],
    display: getComputedStyle(m).display,
  });
})()"""


def test_a_dialog_carrying_a_tall_picture_keeps_its_buttons_inside_itself(
        browser, app_url):
    """The year image is a 1080x2600 poster shown in a dialog, and a `.modal`
    is `max-height: 80vh` with no scroller of its own — so the preview's
    height plus the title, the message and the button row all have to fit
    inside that budget. Sized from the viewport alone (`62vh` for the
    picture) they do not: at a 720px-tall window the buttons were painted
    47px BELOW the panel they belong to, floating on the page. No width sweep
    can see that, and the 1400x900 approval shot looked perfect — the project's
    rule is to sweep window HEIGHTS as well, and this is what it catches.

    Asserted as containment, never as a number: any preview height is fine so
    long as the dialog still closes around it."""
    try:
        for height in (1080, 900, 800, 720):
            _width(browser, 1400, height)
            _go(browser, f"{app_url}/#/stats",
                "document.querySelector('.save7')")
            browser.eval("document.querySelector('.save7').click()")
            deadline = time.time() + 60
            res = None
            while time.time() < deadline:
                raw = browser.eval(YEAR_DIALOG_JS)
                if raw:
                    res = json.loads(raw)
                    if res["natural"][1] > 0:      # the poster has decoded
                        break
                time.sleep(0.4)
            assert res and res["natural"][1] > 0, (
                "the year-image dialog never opened with its picture at "
                f"{height}px tall: {res}")
            assert res["natural"][1] > res["natural"][0], (
                f"the preview is not a TALL picture: {res['natural']}")
            assert res["row"][1] <= res["modal"][1] + 1, (
                f"at a {height}px window the dialog's buttons end at "
                f"{res['row'][1]} but its panel ends at {res['modal'][1]} — "
                f"they are painted outside the dialog: {res}")
            assert res["modal"][0] >= 0 and res["modal"][1] <= height, (
                f"at {height}px the dialog itself is off-screen: {res}")
            browser.eval("document.getElementById('app-dialog')?.remove()")
    finally:
        _width(browser, 1400, 900)


@pytest.mark.parametrize("width", [800, 1024, 1440, 1920])
def test_the_full_series_wall_starts_level_with_its_heading(
        browser, app_url, width):
    """QA r31 P11: the franchise page's "The full series" wall padded its sides
    with --page-pad INSIDE a `.home-row` that already pads them, so every
    cover sat 28px right of its heading and of the shelves above it.

    The collection view's own markup, painted by the real cascade — a franchise
    page needs IGDB series data this seed has no way to fake honestly."""
    _width(browser, width)
    _go(browser, f"{app_url}/#/", "document.querySelector('#view').childElementCount")
    res = json.loads(browser.eval(r"""(() => {
      const sec = document.createElement('section');
      sec.className = 'home-row';
      sec.innerHTML = '<h2>The full series</h2>'
        + '<div class="series-wall"><div class="sw-cell"></div></div>';
      document.getElementById('view').append(sec);
      const out = JSON.stringify({
        h2: sec.querySelector('h2').getBoundingClientRect().left,
        cell: sec.querySelector('.sw-cell').getBoundingClientRect().left});
      sec.remove();
      return out;
    })()"""))
    assert abs(res["cell"] - res["h2"]) <= 1, (
        f"@{width}px the series wall's first cover is "
        f"{res['cell'] - res['h2']:.0f}px right of its heading")


# ------------------------------------------------ 10. a tick box and its words

SETTINGS_TABS = ("general", "queue", "connections", "display", "appearance",
                 "home", "library", "folders", "automation", "data", "about")

TICK_ROWS_JS = r"""(() => {
  const bad = [];
  let rows = 0;
  for (const lab of document.querySelectorAll('label.check-row')) {
    if (!lab.getClientRects().length) continue;      // a closed panel/dialog
    const box = lab.querySelector('input');
    const b = box.getBoundingClientRect();
    const words = document.createRange();
    words.selectNodeContents(lab);
    words.setStartAfter(box);
    const lines = [...words.getClientRects()].filter((q) => q.width > 1);
    if (!lines.length) continue;
    rows++;
    const name = (box.id || box.className) + ' "'
      + words.toString().trim().replace(/\s+/g, ' ').slice(0, 44) + '"';
    const first = lines.reduce((a, q) => (q.top < a.top ? q : a));
    const mid = b.top + b.height / 2;
    if (b.width > 20) bad.push(`${name}: the box is ${Math.round(b.width)}px wide`);
    if (Math.min(...lines.map((q) => q.left)) < b.right)
      bad.push(`${name}: the words are under the box, not beside it`);
    if (mid < first.top || mid > first.bottom)
      bad.push(`${name}: the box is not on the first line of its words`);
    const hint = lab.querySelector('.hint');
    if (hint) {
      const label = document.createRange();
      label.setStartAfter(box);
      label.setEndBefore(hint);
      const tops = [...label.getClientRects()].filter((q) => q.width > 1).map((q) => q.top);
      if (Math.max(...tops) > hint.getClientRects()[0].top + 2)
        bad.push(`${name}: the label and its (hint) are two columns side by side`);
    }
  }
  return JSON.stringify({rows, bad});
})()"""


@pytest.mark.parametrize("width", [1920, 800])
def test_a_tick_box_row_reads_as_one_run_of_words_beside_its_box(
        browser, app_url, width):
    """A `label.check-row` is a flex row, and a bare text node plus a
    `<span class="hint">` are TWO flex items — so "Minimize to the tray when I
    launch a game" and "(reopen from the tray icon…)" were two columns side by
    side. At EVERY width for "While gaming": the Settings column stops at
    720px. And in a dialog, `.modal label`'s column rule stacked the box above
    its words and stretched it 434px across Launch options.

    Read from what is painted: the box is box-sized, the words start beside it
    on its line, and no word of the label sits below where its hint begins."""
    _width(browser, width)
    try:
        bad, rows = [], 0
        _go(browser, f"{app_url}/#/settings/general",
            "document.querySelector('#settings-panel').childElementCount")
        for tab in SETTINGS_TABS:
            browser.eval(f"location.hash = '#/settings/{tab}'")
            _wait = time.time() + 10
            while time.time() < _wait and not browser.eval(
                    f"!!document.querySelector('.settings-tab.active[href$=\"/{tab}\"]')"
                    " && document.querySelector('#settings-panel')?.childElementCount > 0"):
                time.sleep(0.2)
            time.sleep(0.5)                 # launchers arrive from /api/games
            res = json.loads(browser.eval(TICK_ROWS_JS))
            rows += res["rows"]
            bad += [f"{tab}: {b}" for b in res["bad"]]
        _go(browser, f"{app_url}/#/game/1", "document.querySelector('#launch-opts')")
        browser.eval("document.querySelector('#launch-opts').click()")
        time.sleep(0.4)
        res = json.loads(browser.eval(TICK_ROWS_JS))
        assert res["rows"] >= 2, f"Launch options painted no tick rows: {res}"
        rows += res["rows"]
        bad += [f"launch options: {b}" for b in res["bad"]]
        assert rows >= 40, f"only {rows} tick rows measured — the walk missed tabs"
        assert not bad, f"@{width}px:\n" + "\n".join(bad)
    finally:
        _width(browser, 1400, 900)
