"""The game page, wishlist, store, calendar and storage views, DRIVEN (audit V2-xx).

Static checks cannot see any of these: each one is a behaviour — a race between
two tab clicks, a menu that must close on a click elsewhere, a late answer from
the previous draw, a clock that is an hour ahead of UTC. So this drives real
headless Edge over CDP against a seeded server, and every case was run against the
code it replaced first (red check) — each docstring says what that code did.

Skips loudly without Edge, like the other nets.
"""
import datetime
import json
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the game/wishlist/store/calendar net DID NOT RUN. "
    "Check by hand before trusting this build: switch Store tabs quickly (the "
    "results must belong to the tab you are on); open a game's ⋯ menu and click "
    "elsewhere / press Esc (it closes); Edit info → type → Cancel → reopen "
    "(your typing is gone); open the calendar on a day with two releases (both "
    "are visible and clickable)."))


# ----------------------------------------------------------------- the world

class Env:
    """The seeded server and what was put in it."""


def _utc(days_ago=0):
    return (datetime.datetime.now(datetime.timezone.utc)
            - datetime.timedelta(days=days_ago)).isoformat(timespec="seconds")


def _add_game(conn, title, provider="steam", pgid=None, **cols):
    row = {"title": title, "sort_title": title.lower(), "provider": provider,
           "provider_game_id": pgid or title, "owned": 1, "installed": 0,
           "added_at": "2026-01-01", "updated_at": "2026-01-01", **cols}
    conn.execute(f"INSERT INTO games ({', '.join(row)}) VALUES "
                 f"({', '.join('?' * len(row))})", tuple(row.values()))
    return conn.execute("SELECT id FROM games WHERE title = ?", (title,)).fetchone()[0]


def _deals(prefix, n):
    return [{"appid": 1000 + i, "name": f"{prefix}-{i}", "discount_percent": 50,
             "final_price": 499, "original_price": 999, "currency": "EUR",
             "image": None, "store_url": f"https://store.example/{prefix}/{i}",
             "source": "steam"} for i in range(n)]


@pytest.fixture(scope="module")
def env(tmp_path_factory):
    from waitress.server import create_server

    from app import config, db
    from app.db import wishlist_repo
    from app.server import create_app

    data = tmp_path_factory.mktemp("gws")
    config.save_settings(data, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(data)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    # the store's honest "nothing": every source answers, with nothing
    app.config["EPIC_FREE_FETCHER"] = lambda: {"now": [], "next": []}
    app.config["STEAM_FREE_FETCHER"] = lambda: []
    app.config["GOG_GIVEAWAY_FETCHER"] = lambda: []
    app.config["STORE_EXTRAS_FETCHER"] = lambda appid: {}    # a dict, like the real one

    e = Env()
    e.app, e.data = app, data
    conn = db.connect(app.config["DB_PATH"])
    e.rail = _add_game(
        conn, "Rail Test", pgid="4242", installed=1, rating=74.0,
        critics_rating=None, genres='["Strategy"]',
        last_played_at="2026-08-17T18:00:00+00:00",          # orbit's own: OLD
        account_last_played_at="2026-10-04T12:00:00+00:00",  # Steam's: newer
        hltb_main_secs=1500, hltb_extra_secs=36000, hltb_full_secs=5400)
    e.yesterday = _add_game(conn, "Played Yesterday", pgid="777",
                            last_played_at=_utc(40), account_last_played_at=_utc(1))
    e.idle = _add_game(conn, "Long Idle", provider="manual", pgid="idle",
                       last_played_at=_utc(60))
    e.dlc = _add_game(conn, "Dlc Race", pgid="9001")
    e.zero = _add_game(conn, "Zero Size", provider="manual", pgid="z", installed=1,
                       install_dir="C:\\zero", install_size_bytes=0)
    e.big = _add_game(conn, "Big Size", provider="manual", pgid="b", installed=1,
                      install_dir="C:\\big", install_size_bytes=9_000_000_000)

    today = datetime.date.today()
    e.month = today.strftime("%Y-%m")

    def wish(title, release=None):
        item = wishlist_repo.add_item(conn, title, f"https://store.example/{title}")
        if release:
            conn.execute("UPDATE wishlist SET release_date = ? WHERE id = ?",
                         (release, item["id"]))
        conn.commit()
        return item["id"]
    e.wl_must = wish("Alert Must")
    e.wl_someday = wish("Alert Someday")
    conn.execute("UPDATE wishlist SET tier = 'someday' WHERE id = ?", (e.wl_someday,))
    d15, d20 = today.replace(day=15).isoformat(), today.replace(day=20).isoformat()
    e.two = [wish("Twin One", d15), wish("Twin Two", d15)]
    e.five = [wish(f"Crowd {i}", d20) for i in range(5)]
    # two games on sale, for "What fits" and the alert dialog's price of today
    e.sale_a, e.sale_b = wish("Sale Cheap"), wish("Sale Dear")
    for wid, cents, cut in ((e.sale_a, 999, 50), (e.sale_b, 1500, 25)):
        conn.execute("UPDATE wishlist SET last_price_cents = ?, last_price_cut = ?,"
                     " price_currency = 'EUR' WHERE id = ?", (cents, cut, wid))
    conn.commit()
    conn.close()

    c = app.test_client()
    for gid in (e.yesterday, e.idle):
        c.post(f"/api/games/{gid}/journal", json={"kind": "left_off", "body": "docked at the crane"})

    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    e.port = server.effective_port
    e.url = f"http://127.0.0.1:{e.port}"
    yield e
    server.close()


@pytest.fixture(scope="module")
def browser(env):
    b = Browser(EDGE)
    yield b
    b.close()


# ------------------------------------------------------------------- helpers

def go(b, env, hash_, width=1400, height=900):
    b.resize(width, height)
    b.goto(f"{env.url}/?t={time.time_ns()}{hash_}")      # hash_ carries its own "#"


def until(b, expr, timeout=15.0, why=""):
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if b.eval(f"!!({expr})"):
                return
        except RuntimeError:
            pass
        time.sleep(0.15)
    try:      # say what the page looked like — "never became true" alone says nothing
        seen = b.eval("JSON.stringify({href: location.href, errs: window.__errs,"
                      " view: ((document.getElementById('view') || {}).innerHTML"
                      " || '').slice(0, 240)})")
    except Exception as exc:                       # noqa: BLE001
        seen = f"(page unreadable: {exc})"
    pytest.fail((why or f"{expr} never became true") + f"\n  page: {seen}")


def api(b, path):
    return json.loads(b.eval(f"fetch({json.dumps(path)}).then((r) => r.text())",
                             await_promise=True))


def stub_fetch(b):
    """Page-side fetch interception: record every call, answer chosen routes.
    `window.__stubs['GET /api/wishlist'] = async () => new Response(...)`."""
    b.eval("""(() => {
      if (window.__stubbed) return;
      window.__stubbed = true; window.__calls = []; window.__stubs = {};
      const real = window.fetch.bind(window);
      window.fetch = async (input, init) => {
        const url = typeof input === 'string' ? input : input.url;
        const method = ((init && init.method) || 'GET').toUpperCase();
        const path = new URL(url, location.href).pathname;
        window.__calls.push(method + ' ' + path);
        const h = window.__stubs[method + ' ' + path];
        if (h) { const r = await h(init); if (r) return r; }
        return real(input, init);
      };
    })()""")


def respond(b, route, js_body):
    """Make `route` answer with the JS expression `js_body` (a Response)."""
    b.eval(f"window.__stubs[{json.dumps(route)}] = async () => ({js_body})")


def visible(b, sel):
    return b.eval(f"(() => {{ const e = document.querySelector({json.dumps(sel)});"
                  " return !!e && getComputedStyle(e).display !== 'none'; })()")


def tab_to(b, cls, presses=80):
    """Press a REAL Tab until the focused element carries `cls`; True if it did."""
    for _ in range(presses):
        for t in ("keyDown", "keyUp"):
            b.ws.call("Input.dispatchKeyEvent", {"type": t, "key": "Tab", "code": "Tab",
                                                 "windowsVirtualKeyCode": 9})
        if b.eval(f"document.activeElement.classList.contains({json.dumps(cls)})"):
            return True
    return False


def press_enter(b):
    b.ws.call("Input.dispatchKeyEvent", {"type": "keyDown", "key": "Enter", "code": "Enter",
                                         "windowsVirtualKeyCode": 13, "text": "\r"})
    b.ws.call("Input.dispatchKeyEvent", {"type": "keyUp", "key": "Enter", "code": "Enter",
                                         "windowsVirtualKeyCode": 13})


def open_dialog_text(b):
    """The prompt/choice dialog that is actually painting (never the hidden ones
    that live in index.html)."""
    return json.loads(b.eval("""JSON.stringify((() => {
      const d = [...document.querySelectorAll('#app-dialog')]
        .filter((o) => getComputedStyle(o).display !== 'none')[0];
      return d ? { hint: (d.querySelector('.hint') || {}).textContent || '',
                   msg: (d.querySelector('.dlg-msg') || {}).textContent || '' } : null;
    })())"""))


# ======================================================================= STORE

def test_store_tabs_never_paint_the_previous_tab_under_the_new_one(env, browser):
    """V2-03. A slow "On sale" load that finished AFTER a quick click on "Under
    €5" painted the sale cards under the Under-€5 tab: only `view.isConnected` was
    checked, and the observer was assigned after the await."""
    def fetch(start=0, sort=None, max_cents=None, **kw):
        if sort is None:
            time.sleep(1.6)                        # the slow tab
            return {"deals": _deals("SLOW", 4), "more": False, "next": 4}
        return {"deals": _deals("CHEAP", 4), "more": False, "next": 4}
    env.app.config["STEAM_SEARCH_FETCHER"] = fetch
    env.app.config["EPIC_DEALS_FETCHER"] = lambda: []
    b = browser
    go(b, env, "#/store/onsale")
    until(b, "document.querySelector('.store-tab[data-tab=cheap]')")
    b.eval("document.querySelector('.store-tab[data-tab=cheap]').click()")
    time.sleep(2.6)                                # both loads have long finished
    state = json.loads(b.eval("""JSON.stringify({
      on: document.querySelector('.store-tab.on').dataset.tab,
      names: [...document.querySelectorAll('.deal-name')].map((e) => e.textContent.trim()) })"""))
    assert state["on"] == "cheap"
    assert state["names"] and all(n.startswith("CHEAP") for n in state["names"]), (
        f"the Under-€5 tab is showing another tab's cards: {state['names']}")


def test_store_says_it_could_not_reach_the_store_and_does_not_remember_it(env, browser):
    """V2-10. Every endpoint is fail-soft (200 with empty lists), so the Store
    printed "No store sales right now" to a machine that was simply offline — a
    cause nobody had checked — and cached the empty grid so the tab stayed empty."""
    from app.store_errors import StoreUnreachable
    state = {"up": False}

    def fetch(start=0, sort=None, max_cents=None, **kw):
        if not state["up"]:
            raise StoreUnreachable("steam did not answer")
        return {"deals": _deals("BACK", 3), "more": False, "next": 3}
    env.app.config["STEAM_SEARCH_FETCHER"] = fetch
    b = browser
    go(b, env, "#/store/onsale")
    until(b, "document.querySelector('.store-body .hint')")
    text = b.eval("document.querySelector('.store-body').innerText")
    assert "Couldn't reach the store" in text, text
    assert "No store sales" not in text, "named a cause (no sales) it cannot know"
    assert visible(b, ".store-retry")
    # the store comes back; "Try again" asks again — the failure was not kept
    state["up"] = True
    b.eval("document.querySelector('.store-retry').click()")
    until(b, "[...document.querySelectorAll('.deal-name')].some((e) => e.textContent.startsWith('BACK'))")


def test_the_free_tab_tells_nothing_free_from_could_not_ask(env, browser):
    """V2-10, the other tab: an honest empty answer keeps its old sentence."""
    b = browser
    go(b, env, "#/store/free")
    until(b, "document.querySelector('.store-body .hint')")
    assert "Nothing free to claim" in b.eval("document.querySelector('.store-body').innerText")

    def boom():
        raise RuntimeError("down")
    env.app.config["EPIC_FREE_FETCHER"] = boom
    try:
        go(b, env, "#/store/free")
        until(b, "document.querySelector('.store-body .hint')")
        text = b.eval("document.querySelector('.store-body').innerText")
        assert "Couldn't reach the store" in text and "Nothing free" not in text, text
    finally:
        env.app.config["EPIC_FREE_FETCHER"] = lambda: {"now": [], "next": []}


def test_back_to_a_store_tab_restores_where_the_user_was_scrolled(env, browser):
    """V2-19. The Store changed its hash with a bare history.replaceState, so the
    router's idea of "the page on screen" stayed on the tab it was opened on and
    Back from another page found no scroll spot for the tab the user had actually left."""
    env.app.config["STEAM_SEARCH_FETCHER"] = lambda start=0, sort=None, **kw: {
        "deals": _deals("SCROLL" if sort else "FIRST", 60), "more": False, "next": 60}
    b = browser
    go(b, env, "#/store/onsale")
    until(b, "document.querySelectorAll('.deal-card').length >= 40")
    b.eval("document.querySelector('.store-tab[data-tab=cheap]').click()")
    until(b, "[...document.querySelectorAll('.deal-name')].some((e) => e.textContent.startsWith('SCROLL'))")
    time.sleep(0.5)
    want = b.eval("""(() => { const v = document.getElementById('view');
      v.scrollTop = Math.min(600, v.scrollHeight - v.clientHeight); return v.scrollTop; })()""")
    assert want >= 150, f"the store wall is too short to prove anything ({want}px of scroll)"
    b.eval("location.hash = '#/wishlist'")
    until(b, "document.getElementById('grid') || document.getElementById('empty')")
    b.eval("history.back()")
    until(b, "[...document.querySelectorAll('.deal-name')].some((e) => e.textContent.startsWith('SCROLL'))")
    until(b, f"Math.abs(document.getElementById('view').scrollTop - {want}) <= 6", timeout=5,
          why="Back did not put the Under-€5 tab back where it had been scrolled")
    assert b.eval("location.hash") == "#/store/cheap"


# ================================================================== GAME PAGE

def test_the_game_menu_closes_on_a_click_elsewhere_and_on_escape(env, browser):
    """V2-09. The ⋯ menu closed only through its own button (or by picking
    something): it sat open over the page for as long as nobody reached for it."""
    b = browser
    go(b, env, f"#/game/{env.rail}")
    until(b, "document.querySelector('#edit-btn')")
    for how in ("click", "escape"):
        b.eval("document.querySelector('#edit-btn').click()")
        assert visible(b, "#edit-dropdown"), "the menu did not open"
        if how == "click":
            b.eval("document.querySelector('.game-head').dispatchEvent("
                   "new MouseEvent('click', {bubbles: true}))")
        else:
            b.eval("document.body.dispatchEvent(new KeyboardEvent('keydown',"
                   " {key: 'Escape', bubbles: true}))")
        assert not visible(b, "#edit-dropdown"), f"still open after {how}"
    # a click INSIDE the menu on something that is not an action keeps it open
    b.eval("document.querySelector('#edit-btn').click()")
    b.eval("document.querySelector('.menu-sep').dispatchEvent("
           "new MouseEvent('click', {bubbles: true}))")
    assert visible(b, "#edit-dropdown")


def test_edit_info_opens_on_the_games_own_values_after_a_cancel(env, browser):
    """V2-08. Cancel left the typed text in the inputs; the next Save compared it
    with the game, found a "change", sent it — and LOCKED the field for good."""
    b = browser
    go(b, env, f"#/game/{env.rail}")
    until(b, "document.querySelector('#edit-info')")
    b.eval("document.querySelector('#edit-btn').click(); document.querySelector('#edit-info').click()")
    assert visible(b, "#info-modal")
    assert b.eval("document.querySelector('#ed-title').value") == "Rail Test"
    b.eval("document.querySelector('#ed-title').value = 'TYPED AND ABANDONED';"
           "document.querySelector('#ed-sortas').value = 'zzz';"
           "document.querySelector('#ed-cancel').click()")
    assert not visible(b, "#info-modal")
    b.eval("document.querySelector('#edit-btn').click(); document.querySelector('#edit-info').click()")
    assert b.eval("document.querySelector('#ed-title').value") == "Rail Test"
    assert b.eval("document.querySelector('#ed-sortas').value") == ""
    b.eval("document.querySelector('#ed-save').click()")          # nothing changed
    time.sleep(1.0)
    game = api(b, f"/api/games/{env.rail}")
    assert game["title"] == "Rail Test" and not game.get("sort_as"), game.get("sort_as")


def test_the_rail_says_rating_and_dates_it_by_the_newest_play(env, browser):
    """V2-04 / V2-05 / V2-14. The stars said "critic score" for IGDB's users +
    critics blend (the rail's own Critics row disagreed); "last played" took
    orbit's date whenever it existed (17 Aug while Steam said 4 Oct); time to beat
    rounded 25 minutes to "0 h"."""
    b = browser
    go(b, env, f"#/game/{env.rail}")
    until(b, "document.querySelector('.stars') && document.querySelector('#hltb-card:not([hidden]) .hltb-row')")
    tip = b.eval("document.querySelector('.stars').dataset.tip")
    assert "rating" in tip and "critic score" not in tip, tip
    stats = json.loads(b.eval("""JSON.stringify([...document.querySelectorAll('.rail-stat.sm')]
      .map((s) => [s.querySelector('span').textContent, s.querySelector('b').textContent]))"""))
    last = dict(map(tuple, stats))["last played"]
    assert last == "4 Oct 2026", f"the newer (Steam) date was ignored: {stats}"
    hltb = json.loads(b.eval("JSON.stringify([...document.querySelectorAll('#hltb-card .hltb-row b')]"
                             ".map((e) => e.textContent))"))
    assert hltb == ["25 min", "10 h", "1 h 30 min"], hltb


def test_the_journal_reminder_does_not_fire_on_a_game_played_yesterday(env, browser):
    """V2-05. The 21-day "where was I?" ribbon read orbit's own date only, so a
    game played yesterday on Steam (and not launched through orbit for weeks) still
    greeted the user as if they had been away for months."""
    b = browser
    go(b, env, f"#/game/{env.idle}")                  # control: really idle
    until(b, "document.querySelector('#jr-entries .jr-entry')")
    assert visible(b, "#jr-ribbon"), "the control (60 idle days) should show the ribbon"
    go(b, env, f"#/game/{env.yesterday}")
    until(b, "document.querySelector('#jr-entries .jr-entry')")
    assert not visible(b, "#jr-ribbon"), "played yesterday, yet told 'where you left off'"


def test_a_late_answer_from_the_previous_draw_cannot_double_the_dlc_chips(env, browser):
    """V2-11. renderGame() re-draws into the SAME #view after an edit, and every
    fire-and-forget fetch queries `view` after its await: the previous draw's late
    DLC answer landed in the new page and every card carried two price chips."""
    calls = {"resolve": 0}

    def resolve(appids):
        calls["resolve"] += 1
        if calls["resolve"] == 1:
            time.sleep(1.5)                             # the first draw's answer is LATE
        return [{"name": f"DLC {n}", "image": None, "store_url": f"https://x/{n}"} for n in "AB"]

    def prices(names):
        time.sleep(1.0)
        return {n: {"cents": 499, "cut": 0} for n in names}
    env.app.config["STORE_EXTRAS_FETCHER"] = lambda appid: {"dlc_appids": [1, 2]}
    env.app.config["DLC_RESOLVER"] = resolve
    env.app.config["DLC_PRICES_FETCHER"] = prices
    b = browser
    try:
        go(b, env, f"#/game/{env.dlc}")
        until(b, "document.querySelector('.my-star')")
        b.eval("document.querySelector('.my-star[data-n=\"3\"]').click()")   # → a second draw
        until(b, "document.querySelectorAll('.dlc-card').length === 2", timeout=10)
        time.sleep(4.0)                                 # every late answer has landed
        chips = json.loads(b.eval("JSON.stringify([...document.querySelectorAll('.dlc-card')]"
                                  ".map((c) => c.querySelectorAll('.dlc-price').length))"))
        assert chips == [1, 1], f"price chips per DLC card: {chips}"
    finally:
        env.app.config["DLC_RESOLVER"] = None
        env.app.config["STORE_EXTRAS_FETCHER"] = lambda appid: {}
        env.app.config["DLC_PRICES_FETCHER"] = lambda *a, **k: []


def test_a_failed_fix_match_pick_says_so_in_the_list(env, browser):
    """V2-13. A pick the server refused did nothing visible: an unhandled
    rejection, and the modal sitting there as if it were still working."""
    b = browser
    go(b, env, f"#/game/{env.rail}")
    until(b, "document.querySelector('#fix-match')")
    stub_fetch(b)
    respond(b, "GET /api/metadata/search",
            "new Response(JSON.stringify([{igdb_id: 7, name: 'Some Game', year: 1700000000}]),"
            " {status: 200})")
    respond(b, f"POST /api/games/{env.rail}/match",
            "new Response(JSON.stringify({error: 'IGDB would not take that one.'}), {status: 502})")
    b.eval("document.querySelector('#edit-btn').click(); document.querySelector('#fix-match').click()")
    until(b, "document.querySelector('#match-results li:not(.match-error)')")
    b.eval("document.querySelector('#match-results li').click()")
    until(b, "document.querySelector('#match-results .match-error')")
    assert "IGDB would not take that one." in b.eval(
        "document.querySelector('#match-results').innerText")
    assert visible(b, "#match-modal"), "the modal closed over a failure"


def test_a_per_place_art_choice_is_a_local_file_and_the_page_gets_its_wash(env, browser):
    """V2-02. A per-place choice was saved as the artwork site's URL. A
    cross-origin picture TAINTS the canvas the page's colour wash is read from (so
    the page never got one) and is blank offline. The choice is a file under
    media/ now; one saved the old way is moved over, once, in the background."""
    from PIL import Image

    from app import config
    media = env.data / "media" / "backgrounds"
    media.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (64, 36), (230, 40, 40)).save(media / "src-red.png")
    # `localhost` is a different ORIGIN from the page's 127.0.0.1, which is what makes
    # the old way taint the canvas — and the server's own guard allows both hosts
    remote = f"http://localhost:{env.port}/media/backgrounds/src-red.png"
    s = config.load_settings(env.data)
    s["game_art"] = {str(env.rail): {"hero": remote}}
    config.save_settings(env.data, s)
    b = browser
    go(b, env, f"#/game/{env.rail}")
    local = f"backgrounds/{env.rail}-hero.png"
    until(b, f"document.querySelector('.hero') && document.querySelector('.hero').style"
             f".backgroundImage.includes('{local}')", timeout=20,
          why="the remote choice was never moved onto disk")
    assert (env.data / "media" / local).is_file()
    assert config.load_settings(env.data)["game_art"][str(env.rail)]["hero"] == local
    until(b, "document.documentElement.style.getPropertyValue('--accent').startsWith('rgb(')",
          timeout=10, why="the page got no colour wash from a local picture")
    r, g_, b_ = [int(x) for x in b.eval(
        "document.documentElement.style.getPropertyValue('--accent').match(/\\d+/g).join(',')"
    ).split(",")]
    assert r > g_ and r > b_, f"a red picture should wash the page reddish, got {(r, g_, b_)}"
    # and a NEW per-place pick is downloaded, never stored as a URL
    res = json.loads(b.eval(f"""fetch('/api/games/{env.rail}/art-surface',
      {{method: 'POST', headers: {{'Content-Type': 'application/json'}},
        body: JSON.stringify({{surface: 'home', url: {json.dumps(remote)}}})}}).then((r) => r.text())""",
                            await_promise=True))
    assert res["path"] == f"backgrounds/{env.rail}-home.png"
    assert config.load_settings(env.data)["game_art"][str(env.rail)]["home"] == res["path"]
    s = config.load_settings(env.data)
    s["game_art"] = {}
    config.save_settings(env.data, s)


def test_the_game_page_leaves_no_document_listener_behind(env, browser):
    """V2-09 / V2-15 / FE-18. The page re-draws into the same #view after every
    edit, and the tag editor's own `click` listener was removed only by some LATER
    click: one more on `document` per draw. The route guard in
    test_ui_interaction never opens a game (its data dir is empty)."""
    b = browser
    go(b, env, "#/")
    until(b, "document.getElementById('view') && document.getElementById('view').innerHTML.length > 0")
    b.eval("""(() => {
      window.__gAdds = 0; window.__gRems = 0;
      const add = EventTarget.prototype.addEventListener;
      const rem = EventTarget.prototype.removeEventListener;
      EventTarget.prototype.addEventListener = function (t, f, o) {
        if (this === document || this === window) window.__gAdds++;
        return add.call(this, t, f, o);
      };
      EventTarget.prototype.removeEventListener = function (t, f, o) {
        if (this === document || this === window) window.__gRems++;
        return rem.call(this, t, f, o);
      };
    })()""")

    def net():
        return json.loads(b.eval("JSON.stringify(window.__gAdds - window.__gRems)"))

    def redraw(n):
        """Click a rating star (which re-draws the page into the same #view) and
        wait for a NEW page — the old one is stamped, so it cannot be mistaken."""
        # A click that does NOT bubble: a real click reaches `document`, and the old
        # tag editor's stale listeners removed themselves on exactly that — which
        # hid the leak behind the test's own clicking.
        b.eval("document.querySelector('.game-page').dataset.old = '1';"
               f"document.querySelector('.my-star[data-n=\"{n}\"]').dispatchEvent("
               "new MouseEvent('click', {bubbles: false}))")
        until(b, "document.querySelector('.game-page:not([data-old])')"
                 " && document.querySelector('.tag-add')", timeout=12)
        time.sleep(0.3)

    def visit():
        b.eval(f"location.hash = '#/game/{env.rail}'")
        until(b, "document.querySelector('.tag-add')", timeout=10)
        time.sleep(0.3)
        for n in (1, 2, 3):                              # three in-place re-draws
            redraw(n)
        b.eval("location.hash = '#/library'")
        time.sleep(0.6)
    visit()
    visit()                                              # warm-up: one-time binds landed
    settled = net()
    for _ in range(2):
        visit()
    grew = net() - settled
    assert grew == 0, f"{grew} document/window listener(s) left behind by the game page"


# ============================================================ WISHLIST + ALERTS

def test_both_price_alert_prompts_say_the_same_true_thing(env, browser):
    """V2-01. The card's bell said "Leave empty to alert on any price drop", the
    detail page "Leave empty to stop alerting" + "no price alert set", the card
    took 0 and the page refused it — and the backend does neither of those: an
    empty price leaves the tier's default rules ON."""
    b = browser
    go(b, env, "#/wishlist")
    sel = f".wl-card[data-wlid=\"{env.wl_must}\"] .wl-bell"
    until(b, f"document.querySelector('{sel}')")
    b.eval(f"document.querySelector('{sel}').click()")
    until(b, "document.querySelector('#app-dialog .hint')")
    card = open_dialog_text(b)
    assert "Someday" in card["hint"] and "Must" in card["hint"], card
    assert "stop" not in card["hint"].lower() and "any price drop" not in card["hint"]
    b.eval("(() => { const d = document.getElementById('app-dialog');"
           " d.querySelector('.dlg-input').value = '0';"
           " d.querySelector('[data-v=\"__ok\"]').click(); })()")
    deadline, row = time.time() + 8, {}
    while time.time() < deadline and row.get("alert_below_cents") != 0:
        time.sleep(0.2)
        row = next(r for r in api(b, "/api/wishlist") if r["id"] == env.wl_must)
    assert row["alert_below_cents"] == 0, "the card must take 0 (the server does)"
    # the detail page: same hint, and it takes a price too
    go(b, env, f"#/wl-game/{env.wl_must}")
    until(b, "document.querySelector('#view #bell')")
    b.eval("document.querySelector('#view #bell').click()")
    until(b, "document.querySelector('#app-dialog .hint')")
    page = open_dialog_text(b)
    assert page["hint"] == card["hint"], (page, card)
    assert page["msg"] == card["msg"] or "drops below" in page["msg"]
    b.eval("(() => { const d = document.getElementById('app-dialog');"
           " d.querySelector('.dlg-input').value = '7,5';"
           " d.querySelector('[data-v=\"__ok\"]').click(); })()")
    until(b, "document.body.innerText.includes('alert below €7.50')", timeout=10)
    # clearing it is NOT "alerts off": a Must row says what it still does
    b.eval("document.querySelector('#view #bell').click()")
    until(b, "document.querySelector('#app-dialog .dlg-input')")
    b.eval("(() => { const d = document.getElementById('app-dialog');"
           " d.querySelector('.dlg-input').value = '';"
           " d.querySelector('[data-v=\"__ok\"]').click(); })()")
    until(b, "document.body.innerText.includes('alerts on every real sale')", timeout=10)
    assert "no price alert" not in b.eval("document.body.innerText").lower()
    go(b, env, f"#/wl-game/{env.wl_someday}")
    until(b, "document.body.innerText.includes('Someday tier')", timeout=10)
    assert "alerts only at an all-time low" in b.eval("document.body.innerText")


def test_what_fits_says_what_is_left_of_the_budget(env, browser):
    """qa30-budget-left: the sum beside "What fits" also says what is left of
    the budget — "= €9.99 · €10.01 left" — in the region's money."""
    b = browser
    go(b, env, "#/wishlist")
    until(b, "document.querySelector('#wl-budget') && !document.querySelector('#wl-budget').hidden")
    b.eval("(() => { const i = document.getElementById('wl-budget-in'); i.value = '20';"
           " i.dispatchEvent(new Event('input', {bubbles: true})); })()")
    until(b, "document.getElementById('wl-budget-sum').textContent.trim()")
    assert b.eval("document.getElementById('wl-budget-sum').textContent")         == " = €9.99 · €10.01 left"
    b.eval("(() => { const i = document.getElementById('wl-budget-in'); i.value = '5';"
           " i.dispatchEvent(new Event('input', {bubbles: true})); })()")
    until(b, "document.getElementById('wl-budget-sum').textContent.includes('nothing')")
    assert "left" not in b.eval("document.getElementById('wl-budget-sum').textContent"), (
        "nothing fits: there is no haul to have money left over from")


def test_the_alert_dialog_says_todays_price_and_says_nothing_when_unknown(env, browser):
    """qa30-alert-price: the price-alert dialog shows what the game costs today,
    on the card's bell and the game page's alike — and a game with no known
    price shows no price at all (never "€0.00")."""
    b = browser
    for route, opener in ((f"#/wishlist", f".wl-card[data-wlid=\"{env.sale_a}\"] .wl-bell"),
                          (f"#/wl-game/{env.sale_a}", "#view #bell")):
        go(b, env, route)
        until(b, f"document.querySelector({json.dumps(opener)})")
        b.eval(f"document.querySelector({json.dumps(opener)}).click()")
        until(b, "document.querySelector('#app-dialog .dlg-msg')")
        msg = open_dialog_text(b)["msg"]
        assert "€9.99 today" in msg, (route, msg)
        b.eval("document.querySelector('#app-dialog [data-v=\"__cancel\"]').click()")
        until(b, "![...document.querySelectorAll('#app-dialog')]"
                 ".some((d) => getComputedStyle(d).display !== 'none')")
    go(b, env, "#/wishlist")
    bell = f".wl-card[data-wlid=\"{env.wl_someday}\"] .wl-bell"
    until(b, f"document.querySelector({json.dumps(bell)})")
    b.eval(f"document.querySelector({json.dumps(bell)}).click()")
    until(b, "document.querySelector('#app-dialog .dlg-msg')")
    msg = open_dialog_text(b)["msg"]
    assert "today" not in msg and "0.00" not in msg, msg
    b.eval("document.querySelector('#app-dialog [data-v=\"__cancel\"]').click()")


def test_a_wishlist_that_cannot_load_is_an_error_with_a_retry_not_a_spinner(env, browser):
    """V2-12. The router swallows a view's rejected promise, so a failed load left
    "Loading your wishlist…" on screen for good."""
    b = browser
    go(b, env, "#/")
    until(b, "document.getElementById('view').innerHTML.length > 0")
    stub_fetch(b)
    b.eval("window.__stubs['GET /api/wishlist'] = async () => { throw new TypeError('Failed to fetch'); }")
    b.eval("location.hash = '#/wishlist'")
    until(b, "document.querySelector('#view [data-retry]')", timeout=10,
          why="the failed load left no way out of the loading screen")
    assert "Couldn't load your wishlist" in b.eval("document.getElementById('view').innerText")
    b.eval("delete window.__stubs['GET /api/wishlist']; document.querySelector('[data-retry]').click()")
    until(b, "document.getElementById('grid')", timeout=10)


# ================================================================== CALENDAR

@pytest.mark.parametrize("width", [1920, 1024])
def test_two_releases_on_one_day_share_the_cell_and_the_columns_are_pixels(env, browser, width):
    """V2-07. Each release was `position: absolute; inset: 0`, so two on one day sat
    exactly on top of one another; and the grid was `repeat(7, 1fr)` over fixed
    rows (a stretching track over a fixed row)."""
    b = browser
    go(b, env, "#/calendar", width=width)
    until(b, "document.querySelectorAll('.cal-ev').length >= 2", timeout=10)
    assert b.eval("document.getElementById('cal-month').textContent") == \
        datetime.date.today().strftime("%B %Y")
    boxes = json.loads(b.eval("""JSON.stringify([...document.querySelectorAll('.cal-cell.has-ev')].map((c) => {
      const cr = c.getBoundingClientRect();
      const dr = c.querySelector('.cal-day').getBoundingClientRect();
      return { cell: [cr.left, cr.top, cr.right, cr.bottom], dayBottom: dr.bottom,
               tiles: [...c.querySelectorAll('.cal-ev, .cal-more')].map((t) => {
                 const r = t.getBoundingClientRect();
                 return [r.left, r.top, r.right, r.bottom, t.className, t.textContent.trim()]; }) }; }))"""))
    twin = next(c for c in boxes if len(c["tiles"]) == 2 and all(t[4] == "cal-ev" for t in c["tiles"]))
    crowd = next(c for c in boxes if any(t[4] == "cal-more" for t in c["tiles"]))
    for cell in (twin, crowd):
        tiles = cell["tiles"]
        # on a shared day the number must not sit ON a title (it did: "12" over
        # "Dave the Diver", "25" over "Pocket Comet") — the stack starts below it
        assert cell["dayBottom"] <= tiles[0][1] + 1, (
            f"the day number overlaps the first release: {cell['dayBottom']} vs {tiles[0]}")
        for a in range(len(tiles)):
            assert tiles[a][3] - tiles[a][1] >= 14, f"a tile is too thin to read: {tiles[a]}"
            assert cell["cell"][0] - 1 <= tiles[a][0] and tiles[a][2] <= cell["cell"][2] + 1
            assert cell["cell"][1] - 1 <= tiles[a][1] and tiles[a][3] <= cell["cell"][3] + 1
            for c2 in range(a + 1, len(tiles)):
                assert tiles[a][3] <= tiles[c2][1] + 1 or tiles[c2][3] <= tiles[a][1] + 1, (
                    f"two releases overlap: {tiles[a]} / {tiles[c2]}")
    assert [t[5] for t in crowd["tiles"]][-1] == "+3 more"      # five releases: two tiles + "+3 more"
    cols = json.loads(b.eval("""JSON.stringify((() => {
      const g = document.querySelector('.cal-grid'); const cs = getComputedStyle(g);
      return { cols: cs.gridTemplateColumns, w: g.clientWidth,
               padL: parseFloat(cs.paddingLeft), padR: parseFloat(cs.paddingRight),
               over: document.getElementById('view').scrollWidth - document.getElementById('view').clientWidth };
    })())"""))
    px = cols["cols"].split()
    assert len(px) == 7 and all(p.endswith("px") for p in px), cols["cols"]
    used = sum(float(p[:-2]) for p in px) + 6 * 6 + cols["padL"] + cols["padR"]
    assert abs(used - cols["w"]) <= 1.5, f"the seven columns do not fill the page: {cols}"
    assert cols["over"] <= 1, f"the calendar scrolls sideways at {width}px"


def test_the_plus_n_more_chip_lists_every_release_of_that_day(env, browser):
    b = browser
    go(b, env, "#/calendar")
    until(b, "document.querySelector('.cal-more')", timeout=10)
    b.eval("document.querySelector('.cal-more').click()")
    until(b, "document.querySelector('#app-dialog [data-v=\"4\"]')", timeout=5,
          why="the +N more chip opened nothing")
    assert b.eval("[...document.querySelectorAll('#app-dialog [data-v]')]"
                  ".filter((x) => x.dataset.v !== '__cancel').length") == 5
    b.eval("document.querySelector('#app-dialog [data-v=\"0\"]').click()")
    until(b, "location.hash.startsWith('#/wl-game/')", timeout=5)


def test_the_calendar_opens_on_the_local_month_and_rings_the_local_day(env):
    """V2-06. `new Date().toISOString().slice(0, 10)` is the UTC date: for the
    first hour or two after local midnight it is yesterday — the calendar opened
    on LAST month on the 1st. Clock frozen at 2026-10-31 23:30 UTC in Auckland
    (UTC+13): it is already 1 November there."""
    b = Browser(EDGE)
    try:
        b.ws.call("Emulation.setTimezoneOverride", {"timezoneId": "Pacific/Auckland"})
        b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": """(() => {
          const Real = Date, fixed = Real.parse('2026-10-31T23:30:00Z');
          class Fake extends Real {
            constructor(...a) { if (a.length === 0) super(fixed); else super(...a); }
            static now() { return fixed; }
          }
          window.Date = Fake; })();"""})
        b.goto(f"{env.url}/?t={time.time_ns()}#/calendar")
        until(b, "document.getElementById('cal-month')", timeout=10)
        assert b.eval("document.getElementById('cal-month').textContent") == "November 2026"
        assert b.eval("document.querySelector('.cal-cell.today .cal-day').textContent.trim()") == "1"
    finally:
        b.close()


def test_back_to_the_calendar_lands_on_the_month_the_user_left(env, browser):
    """QA r31 P09. The month was a local of the render, so Back from a release
    rebuilt the calendar on TODAY's month: browse to October, open a release,
    press Back, and it said December again."""
    b = browser
    go(b, env, "#/calendar")
    until(b, "document.getElementById('cal-next')", timeout=10)
    today = datetime.date.today().replace(day=1)
    nxt = (today + datetime.timedelta(days=32)).replace(day=1)
    b.eval("document.getElementById('cal-next').click()")
    until(b, f"document.getElementById('cal-month').textContent === {json.dumps(nxt.strftime('%B %Y'))}")
    b.eval("location.hash = '#/storage'")
    until(b, "document.querySelector('.st-row')", timeout=10)
    b.eval("history.back()")
    until(b, "document.getElementById('cal-month')", timeout=10)
    time.sleep(0.4)
    assert b.eval("document.getElementById('cal-month').textContent") == nxt.strftime("%B %Y"), \
        "Back put the calendar on a different month from the one that was left"
    # the sidebar's plain link still means "this month"
    go(b, env, "#/calendar")
    until(b, "document.getElementById('cal-month')", timeout=10)
    assert b.eval("document.getElementById('cal-month').textContent") == today.strftime("%B %Y")


def test_today_takes_the_calendar_home_and_only_shows_away_from_it(env, browser):
    """qa30-cal-today: a Today button beside the month, there only when the
    month on screen is not this one; it goes back to the plain #/calendar."""
    b = browser
    go(b, env, "#/calendar")
    until(b, "document.getElementById('cal-month')", timeout=10)
    assert not b.eval("!!document.getElementById('cal-today')"), "Today shown on today's month"
    b.eval("document.getElementById('cal-next').click()")
    until(b, "document.getElementById('cal-today')")
    b.eval("document.getElementById('cal-today').click()")
    until(b, "!document.getElementById('cal-today')")
    assert b.eval("document.getElementById('cal-month').textContent")         == datetime.date.today().strftime("%B %Y")
    assert b.eval("location.hash") == "#/calendar"


def test_the_jump_names_the_year_only_when_it_is_another_year(env, browser):
    """qa30-cal-today: "Back to December" read as THIS year's December from a
    month in the next year. The empty month's jump says the year when it
    crosses one, and only then."""
    b = browser
    today = datetime.date.today()
    name = today.strftime("%B")
    for ym, word in ((f"{today.year + 1}-{today.month:02d}", "Back to"),
                     (f"{today.year - 1}-{today.month:02d}", "Jump to")):
        go(b, env, f"#/calendar/{ym}")
        until(b, "document.getElementById('cal-jump')", timeout=10)
        assert b.eval("document.getElementById('cal-jump').textContent.trim()")             == f"{word} {name} {today.year}", ym
        assert f"in {name} {today.year}." in b.eval(
            "document.querySelector('.cal-empty p').textContent"), ym
    # one month on, in the same year: no year to say
    nxt = (today.replace(day=1) + datetime.timedelta(days=32)).replace(day=1)
    if nxt.year == today.year:
        go(b, env, f"#/calendar/{nxt:%Y-%m}")
        until(b, "document.getElementById('cal-month')", timeout=10)
        jump = b.eval("(document.getElementById('cal-jump') || {}).textContent || ''").strip()
        assert jump in ("", f"Back to {name}"), jump


def test_a_release_tile_is_reached_and_opened_with_the_keyboard(env, browser):
    """QA r31 P09. A release tile was an `<a>` with no href: Tab never stopped on
    it, so the one way to open a wishlist game from the calendar needed a mouse."""
    b = browser
    go(b, env, "#/calendar")
    until(b, "document.querySelectorAll('.cal-ev').length >= 2", timeout=10)
    assert tab_to(b, "cal-ev"), "Tab never reached a release tile"
    press_enter(b)
    until(b, "location.hash.startsWith('#/wl-game/')", timeout=5,
          why="Enter on a focused release tile opened nothing")


# =================================================================== STORAGE

def test_free_up_space_prints_zero_as_zero_and_survives_a_failed_load(env, browser):
    """V2-17 / V2-12. A measured 0-byte install read "1 MB"; a load that failed
    left the loading pane on screen (raw fetch, no res.ok check)."""
    b = browser
    go(b, env, "#/storage")
    until(b, "document.querySelector('.st-row')", timeout=10)
    rows = json.loads(b.eval("""JSON.stringify([...document.querySelectorAll('.st-row')].map((r) =>
      [r.querySelector('b').textContent, r.querySelector('.st-gb').textContent,
       r.querySelector('.st-bar i').style.width]))"""))
    by = {t: (size, bar) for t, size, bar in rows}
    assert by["Zero Size"] == ("0 MB", "0%"), by
    assert by["Big Size"][0] == "9.0 GB" and by["Big Size"][1] == "100%", by
    go(b, env, "#/")
    until(b, "document.getElementById('view').innerHTML.length > 0")
    stub_fetch(b)
    b.eval("window.__stubs['GET /api/storage'] = async () => new Response('x', {status: 500})")
    b.eval("location.hash = '#/storage'")
    until(b, "document.querySelector('#view [data-retry]')", timeout=10,
          why="a failed load left the loading screen up")


def test_a_storage_row_is_reached_and_opened_with_the_keyboard(env, browser):
    """QA r31 P09. A row was a <div> with only a click listener: no Tab stop,
    no Enter — the page was mouse-only."""
    b = browser
    go(b, env, "#/storage")
    until(b, "document.querySelector('.st-row')", timeout=10)
    assert tab_to(b, "st-row"), "Tab never reached a storage row"
    want = b.eval("document.activeElement.getAttribute('href')")
    press_enter(b)
    until(b, f"location.hash === {json.dumps(want)} && location.hash.startsWith('#/game/')",
          timeout=5, why="Enter on a focused storage row opened nothing")


LONG = "Starfall Legion: Iron Vanguard 2 - Public Test Server"


@pytest.mark.parametrize("size", [(1920, 1080), (1280, 720), (1024, 720), (800, 600)])
def test_storage_titles_use_the_room_beside_them_and_the_bars_stay_aligned(env, browser, size):
    """QA r31 P09. The title column was a flat 220px at every width: at 1920 a
    long title was cut while 1200px of bar sat empty beside it. And it says
    "installs", because it lists every install — the sidebar's Installed counts
    games, folding a demo or a test build into the full one."""
    b = browser
    go(b, env, "#/", width=size[0], height=size[1])
    until(b, "document.getElementById('view').innerHTML.length > 0")
    stub_fetch(b)
    rows = [{"id": 900 + i, "title": t, "cover_path": None, "provider": "steam",
             "install_dir": f"C:\\g{i}", "install_size_bytes": (3 - i) * 10**9,
             "size_measured_at": "2026-11-01T00:00:00+00:00"}
            for i, t in enumerate([LONG, "Short", "Skyward Realms Online Free Trial"])]
    respond(b, "GET /api/storage",
            f"new Response({json.dumps(json.dumps({'games': rows}))}, "
            "{headers: {'Content-Type': 'application/json'}})")
    b.eval("location.hash = '#/storage'")
    until(b, "document.querySelectorAll('.st-row').length === 3", timeout=10)
    got = json.loads(b.eval("""JSON.stringify({
      hint: document.querySelector('#topbar .hint').textContent,
      cut: [...document.querySelectorAll('.st-row .st-t b')].filter((e) => e.scrollWidth > e.clientWidth + 1).map((e) => e.textContent),
      bars: [...document.querySelectorAll('.st-row .st-bar')].map((e) => Math.round(e.getBoundingClientRect().left)),
      barW: Math.min(...[...document.querySelectorAll('.st-row .st-bar')].map((e) => e.getBoundingClientRect().width)),
      over: document.getElementById('view').scrollWidth - document.getElementById('view').clientWidth })"""))
    assert got["hint"].startswith("3 installs"), got["hint"]
    assert len(set(got["bars"])) == 1, f"the bars no longer start on one line: {got['bars']}"
    assert got["over"] <= 1, f"the list scrolls sideways at {size}"
    assert got["barW"] >= 60, f"the size bar was squeezed to nothing at {size}: {got['barW']}px"
    if size[0] >= 1600:
        assert got["cut"] == [], f"titles cut with room to spare at {size}: {got['cut']}"


# ===================================================================== NOTICES

def _tick_page(b, env, style, native_answers):
    """Boot with the notice feeds stubbed, then wait out the 5-second first tick.
    Returns the list of ack calls the page made."""
    from app import config
    st = config.load_settings(env.data)
    st["display"] = {**st["display"], "notifications": style}
    config.save_settings(env.data, st)
    b.goto("about:blank")
    b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": """(() => {
      window.__calls = []; const real = window.fetch.bind(window);
      const json = (o) => new Response(JSON.stringify(o), {status: 200});
      window.fetch = async (input, init) => {
        const path = new URL(typeof input === 'string' ? input : input.url, location.href).pathname;
        const method = ((init && init.method) || 'GET').toUpperCase();
        window.__calls.push(method + ' ' + path + ' ' + ((init && init.body) || ''));
        if (path === '/api/wishlist/drops' && method === 'GET') return json({active: [], unseen: [
          {id: 901, title: 'Drop One', notified_price_cents: 500, last_price_shop: 'Shop',
           last_price_url: 'https://x/1', cover_path: null, alert_below_cents: null, last_price_cut: 50}]});
        if (path === '/api/notices' && method === 'GET') return json({unseen: [
          {id: 902, kind: 'free', title: 'Free Thing', body: 'grab it', url: null, image: null}], total: 1});
        if (path === '/api/notify/native') {
          const body = JSON.parse(init.body);
          return json({ok: body.title.indexOf('Drop One') === 0 ? __DROP__ : __NOTICE__});
        }
        return real(input, init);
      };
    })();""".replace("__DROP__", native_answers[0]).replace("__NOTICE__", native_answers[1])})
    b.goto(f"{env.url}/?t={time.time_ns()}#/library")
    time.sleep(7.5)
    return json.loads(b.eval("JSON.stringify(window.__calls.filter((c) => c.includes('/ack')))"))


def test_a_notice_is_marked_seen_only_when_it_really_reached_the_user(env):
    """S16. The tick acked a drop/notice the moment it handed it to the tray or the
    toast — even when the tray answered `ok: false` (not up) — so a notice nobody
    saw was gone from the bell. `ok: true` and a toast that really went up still ack."""
    b = Browser(EDGE)
    try:
        calls = _tick_page(b, env, "windows", ("false", "true"))   # drop: not up, notice: up
        assert not any("/wishlist/drops/ack" in c for c in calls), (
            f"the tray did not show the drop, yet it was acked: {calls}")
        assert any("/notices/ack" in c and '"id":902' in c.replace(" ", "") for c in calls), (
            f"the notice the tray DID show was not acked: {calls}")
    finally:
        b.close()
    b = Browser(EDGE)
    try:
        calls = _tick_page(b, env, "toast", ("false", "false"))    # in-app toasts
        # the drop's toast is on screen: acked. The notice's toast is only QUEUED
        # behind it — it has not reached the user yet, so it is NOT acked yet…
        assert any("/wishlist/drops/ack" in c for c in calls), calls
        assert not any("/notices/ack" in c for c in calls), (
            f"a toast that is still queued was marked seen: {calls}")
        assert b.eval("document.querySelectorAll('.app-toast').length") == 1
        # …and the moment its turn comes (the first is dismissed) it is.
        b.eval("document.querySelector('.app-toast-x').click()")
        until(b, "window.__calls.some((c) => c.includes('/notices/ack'))", timeout=6,
              why="the queued toast was shown but never acked")
    finally:
        b.close()
