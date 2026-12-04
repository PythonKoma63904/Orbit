"""orbit answers orbit: the Host / Origin guard (security audit, round 25).

orbit listens on 127.0.0.1, and that alone stops nothing. Two holes were
proven with the test client before this guard existed:

  * CROSS-SITE WRITES. Any page open in the user's normal browser can send a
    "simple" request here — a self-submitting HTML form, or fetch() with
    Content-Type text/plain — and no CORS preflight ever asks first;
    `get_json(force=True)` parses either body. A form POST turned an exe that
    was already on disk into a "manual game" and launched it; /api/open-url
    opened the attacker's page; /api/backup/export wrote the API keys wherever
    it was told.
  * DNS REBINDING. A page whose own hostname is re-pointed at 127.0.0.1 is
    SAME-ORIGIN with orbit: it reads every reply (GET /api/settings handed over
    all three API keys) and uses every method (PATCH play_actions to
    `cmd.exe /c …`, then launch — any command at all).

The guard is ONE app-wide before_request hook in app/server.py, so it covers
the API blueprint and the app-level routes (/, static files, /media, /splash,
the hotkey popups) alike:

  * the Host must be 127.0.0.1, localhost or [::1], any port. A rebinding page
    sends its OWN hostname, so this alone defeats rebinding;
  * a write (POST/PUT/PATCH/DELETE) that carries an Origin must carry orbit's
    own — the page was served by this very server — and Sec-Fetch-Site may not
    name another site. A MISSING Origin passes on purpose: Python's urllib and
    requests send none, and orbit's own second-launch and orbit:// hand-offs
    (single_instance.py, shortcuts.py) are exactly those callers. Every browser
    sends an Origin on every write.

The second half of this file replays both attacks in a real (headless) Edge,
because the guard is only as good as the headers a real browser really sends.
"""
import json
import threading
import time
from types import SimpleNamespace

import pytest

from app import config, db, shortcuts, single_instance
from app.server import create_app
from tests.cdp_driver import Browser, find_edge

ORBIT = "127.0.0.1:8756"
OWN_PAGE = {"Host": ORBIT, "Origin": f"http://{ORBIT}",
            "Sec-Fetch-Site": "same-origin"}

# Every way a page that orbit did not serve can identify itself on a write.
FOREIGN_WRITERS = {
    "a page on another site": {"Origin": "https://evil.example",
                               "Sec-Fetch-Site": "cross-site"},
    "Origin alone (no Fetch Metadata)": {"Origin": "https://evil.example"},
    "Fetch Metadata alone": {"Sec-Fetch-Site": "cross-site"},
    "an opaque origin (file://, data:, sandboxed frame)": {"Origin": "null"},
    "a page on another local server": {"Origin": "http://127.0.0.1:5500",
                                       "Sec-Fetch-Site": "same-site"},
}

# What a rebinding page's own requests carry: its hostname, now pointing here.
REBOUND = {"Host": "evil.example:8756", "Origin": "http://evil.example:8756",
           "Sec-Fetch-Site": "same-origin"}

FOREIGN_HOSTS = ["evil.example", "evil.example:8756", "127.0.0.1.nip.io:8756",
                 "7f000001.c0a80001.rbndr.us:8756",
                 "localhost.evil.example:8756", "my-pc:8756", "0.0.0.0:8756"]

# API routes AND app-level ones — the hook must not care which.
EVERY_KIND_OF_PATH = ["/api/settings", "/api/games", "/", "/index.html",
                      "/js/api.js", "/media/covers/1.jpg",
                      "/media/thumb/96/covers/1.jpg", "/splash/1",
                      "/hotkey/journal", "/hotkey/summon", "/no-such-page"]


@pytest.fixture
def orbit(tmp_path, monkeypatch):
    """A library with one manual game whose exe really is on disk — the
    audit's proof needed nothing more — and recorders in place of everything
    that would start a process or open a browser."""
    app = create_app(tmp_path)
    spawned, opened = [], []
    monkeypatch.setattr("app.launcher.subprocess", SimpleNamespace(
        Popen=lambda cmd, cwd=None: spawned.append(cmd)))
    monkeypatch.setattr("app.launcher.open_external", opened.append)
    monkeypatch.setattr("app.api.routes.webbrowser.open", opened.append)
    client = app.test_client()
    exe = tmp_path / "already_on_disk.exe"
    exe.write_bytes(b"MZ")
    gid = client.post("/api/games/manual", json={
        "title": "Mine", "exe_path": str(exe)}).get_json()["id"]
    return SimpleNamespace(app=app, client=client, gid=gid, exe=exe,
                           tmp=tmp_path, spawned=spawned, opened=opened)


def _play_actions(client, gid):
    raw = client.get(f"/api/games/{gid}").get_json().get("play_actions")
    return json.loads(raw) if isinstance(raw, str) else (raw or [])


# ---- Host: the rebinding half ---------------------------------------------

@pytest.mark.parametrize("host", FOREIGN_HOSTS)
def test_a_foreign_host_name_is_refused_on_every_route(orbit, host):
    answered = {path: orbit.client.get(path, headers={"Host": host}).status_code
                for path in EVERY_KIND_OF_PATH}
    assert set(answered.values()) == {403}, (
        f"Host {host!r} was answered: {answered}. A DNS-rebinding page sends "
        "its own hostname; anything but 403 hands it the route")


@pytest.mark.parametrize("host", ["127.0.0.1", ORBIT, "localhost",
                                  "localhost:8756", "[::1]", "[::1]:8756",
                                  "LOCALHOST:8756"])
def test_every_loopback_name_is_answered(orbit, host):
    assert orbit.client.get("/api/app", headers={"Host": host}).status_code == 200
    assert orbit.client.get("/", headers={"Host": host}).status_code == 200


def test_a_rebinding_page_cannot_read_the_api_keys(orbit):
    settings = config.load_settings(orbit.tmp)
    settings.update(igdb_client_secret="SECRET-igdb", sgdb_api_key="SECRET-sgdb",
                    itad_api_key="SECRET-itad")
    config.save_settings(orbit.tmp, settings)
    res = orbit.client.get("/api/settings", headers=REBOUND)
    assert res.status_code == 403
    assert b"SECRET" not in res.data
    # ...while orbit's own window still reads its settings
    mine = orbit.client.get("/api/settings", headers={"Host": ORBIT})
    assert mine.get_json()["sgdb_api_key"] == "SECRET-sgdb"


def test_a_rebinding_page_cannot_turn_a_play_action_into_a_command(orbit):
    res = orbit.client.patch(f"/api/games/{orbit.gid}", headers=REBOUND, json={
        "play_actions": [{"name": "pwn", "target": str(orbit.exe),
                          "args": "/c calc.exe & whoami"}]})
    assert res.status_code == 403
    res = orbit.client.post(f"/api/games/{orbit.gid}/launch", headers=REBOUND,
                            json={"action": 0})
    assert res.status_code == 403
    assert orbit.spawned == []
    assert _play_actions(orbit.client, orbit.gid) == []


# ---- Origin: the cross-site half ------------------------------------------

@pytest.mark.parametrize("how", FOREIGN_WRITERS)
def test_a_write_from_anywhere_but_orbit_is_refused_and_changes_nothing(
        orbit, how):
    h = {"Host": ORBIT, **FOREIGN_WRITERS[how]}
    c, gid, loot = orbit.client, orbit.gid, orbit.tmp / "loot"
    # the audit's proofs, each in a shape a page can really send
    attempts = {
        "wishlist (text/plain)": c.post(
            "/api/wishlist", headers=h, content_type="text/plain",
            data='{"title": "PWNED", "url": "https://evil.example"}'),
        "manual game (text/plain)": c.post(
            "/api/games/manual", headers=h, content_type="text/plain",
            data=json.dumps({"title": "x", "exe_path": str(orbit.exe)})),
        "launch (plain HTML form)": c.post(
            f"/api/games/{gid}/launch", headers=h, data="x=1",
            content_type="application/x-www-form-urlencoded"),
        "open-url": c.post(
            "/api/open-url", headers=h, content_type="text/plain",
            data='{"url": "https://evil.example/malware"}'),
        "backup export with keys": c.post(
            "/api/backup/export", headers=h, content_type="text/plain",
            data=json.dumps({"dest": str(loot), "include_secrets": True})),
        "settings": c.put("/api/settings", headers=h, json={"port": 9999}),
        "patch game": c.patch(f"/api/games/{gid}", headers=h,
                              json={"favorite": 1}),
        "delete game": c.delete(f"/api/games/{gid}", headers=h),
    }
    answered = {k: r.status_code for k, r in attempts.items()}
    assert set(answered.values()) == {403}, f"{how}: {answered}"
    # ...and not one of them left a trace
    assert c.get("/api/wishlist").get_json() == []
    games = c.get("/api/games").get_json()
    assert [(g["title"], bool(g["favorite"])) for g in games] == [("Mine", False)]
    assert orbit.spawned == [] and orbit.opened == []
    assert not loot.exists()
    assert c.get("/api/settings").get_json()["port"] == 8756


@pytest.mark.parametrize("headers", [
    OWN_PAGE,
    {"Host": "localhost:8756", "Origin": "http://localhost:8756",
     "Sec-Fetch-Site": "same-origin"},
    {"Host": ORBIT},
], ids=["orbit's own page", "orbit opened as localhost",
        "a Python caller (no Origin at all)"])
def test_orbit_itself_still_writes(orbit, headers):
    c = orbit.client
    assert c.post("/api/wishlist", headers=headers, json={
        "title": "Hades II",
        "url": "https://store.steampowered.com/app/1145350"}).status_code == 201
    assert c.patch(f"/api/games/{orbit.gid}", headers=headers,
                   json={"favorite": 1}).status_code == 200
    assert c.post(f"/api/games/{orbit.gid}/launch",
                  headers=headers).status_code == 200
    assert orbit.spawned == [[str(orbit.exe)]]


def test_following_a_link_into_orbit_still_opens_it(orbit):
    """Only WRITES are origin-checked. A page on another site cannot read a
    reply anyway (orbit sends no CORS headers), and a link into orbit — say from
    a local page on another port — must still open."""
    for site in ("same-site", "cross-site"):
        res = orbit.client.get("/", headers={"Host": ORBIT,
                                             "Sec-Fetch-Site": site})
        assert res.status_code == 200, site


def test_the_guard_runs_before_routing_so_no_route_is_left_out(orbit):
    """App-level routes live outside the /api blueprint, and a path nothing
    owns would otherwise be a 404/405: all refused before routing decides."""
    h = {"Host": ORBIT, "Origin": "https://evil.example"}
    for path in ("/hotkey/summon", "/splash/1", "/", "/no-such-page"):
        assert orbit.client.post(path, headers=h).status_code == 403, path


def test_the_refusal_reads_as_json_on_the_api_and_plain_text_elsewhere(orbit):
    """api.js throws `body.error` as the message the view shows, so the API's
    refusal must be JSON with an `error` sentence; a page gets plain text."""
    res = orbit.client.post("/api/wishlist", json={}, headers={
        "Host": ORBIT, "Origin": "https://evil.example"})
    assert res.status_code == 403
    assert res.is_json and res.get_json()["error"].strip()
    res = orbit.client.get("/", headers={"Host": "evil.example"})
    assert res.status_code == 403 and res.mimetype == "text/plain"


# ---- orbit's own Python callers, over a real socket -------------------------

@pytest.fixture
def served(orbit):
    from waitress.server import create_server
    server = create_server(orbit.app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield server.effective_port
    server.close()


def test_orbits_own_python_callers_get_through(orbit, served):
    """The second-launch probe (urllib) and the orbit:// hand-off (requests)
    talk to a running orbit over HTTP and send no Origin. Through the real
    stacks, not fakes: a 403 here is a second launch that never surfaces the
    window, and a desktop shortcut that silently does nothing."""
    class Window:
        shown = 0

        def show(self):
            Window.shown += 1

    orbit.app.config["WEBVIEW_WINDOW"] = Window()
    assert single_instance.activate_running(served) is True
    assert Window.shown == 1, "POST /api/window/show was refused"
    orbit.app.config["WEBVIEW_WINDOW"] = None   # launch has no window to tuck
    assert shortcuts.forward_uri_to_running(f"orbit://launch/{orbit.gid}",
                                            served) is True
    assert orbit.spawned == [[str(orbit.exe)]], "the orbit:// launch was refused"


# ---- the same attacks in a real browser -------------------------------------

EDGE = find_edge()
needs_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the in-browser half of the Host/Origin guard "
    "DID NOT RUN. Check by hand: in orbit, favourite a game and change a "
    "setting — both must still save (orbit's own window is allowed to write); "
    "then run this file on a machine that has Edge."))


def _evil_page(environ, start_response):
    start_response("200 OK", [("Content-Type", "text/html")])
    return [b"<!doctype html><title>not orbit</title><body></body>"]


@pytest.fixture(scope="module")
def live(tmp_path_factory):
    """orbit on a real port, an 'attacker' server on another, and an Edge
    that believes evil.example lives at 127.0.0.1 — so one machine plays a
    foreign site AND the end state of DNS rebinding (evil.example:<orbit's
    port> IS orbit, as far as the browser can tell)."""
    from waitress.server import create_server
    with pytest.MonkeyPatch.context() as mp:
        spawned = []
        mp.setattr("app.launcher.subprocess", SimpleNamespace(
            Popen=lambda cmd, cwd=None: spawned.append(cmd)))
        mp.setattr("app.launcher.open_external", spawned.append)
        base = tmp_path_factory.mktemp("origin-guard")
        app = create_app(base)
        for key in list(app.config):
            if key.endswith("_FETCHER"):
                app.config[key] = lambda *a, **k: []
        settings = config.load_settings(base)
        settings["itad_api_key"] = "SECRET-itad-key"
        config.save_settings(base, settings)
        client = app.test_client()
        exe = base / "already_on_disk.exe"
        exe.write_bytes(b"MZ")
        gid = client.post("/api/games/manual", json={
            "title": "Mine", "exe_path": str(exe)}).get_json()["id"]
        conn = db.connect(base / "library.db")      # the journal popup's game
        conn.execute("UPDATE games SET last_played_at = ? WHERE id = ?",
                     ("2026-10-01T20:00:00+00:00", gid))
        conn.commit()
        conn.close()
        orbit_srv = create_server(app, host="127.0.0.1", port=0)
        evil_srv = create_server(_evil_page, host="127.0.0.1", port=0)
        for srv in (orbit_srv, evil_srv):
            threading.Thread(target=srv.run, daemon=True).start()
        browser = Browser(EDGE, extra_args=[
            "--host-resolver-rules=MAP evil.example 127.0.0.1",
            "--no-proxy-server"])
        try:
            yield SimpleNamespace(
                b=browser, client=client, gid=gid, exe=exe, spawned=spawned,
                orbit=f"http://127.0.0.1:{orbit_srv.effective_port}",
                rebound=f"http://evil.example:{orbit_srv.effective_port}",
                evil=f"http://evil.example:{evil_srv.effective_port}")
        finally:
            browser.close()
            orbit_srv.close()
            evil_srv.close()


def _landed(b, url, timeout=10.0):
    """Wait (without navigating) until the page at `url` has loaded."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            if (b.eval("location.href").startswith(url)
                    and b.eval("document.readyState") == "complete"):
                return
        except RuntimeError:
            pass                                # mid-navigation
        time.sleep(0.1)
    raise TimeoutError(f"{url} never finished loading")


def _open(b, url):
    b.goto(url)
    _landed(b, url)


def _wishlist_titles(live):
    return [w["title"] for w in live.client.get("/api/wishlist").get_json()]


@needs_edge
def test_a_page_on_another_site_cannot_write_through_a_real_browser(live):
    b, launches = live.b, len(live.spawned)
    _open(b, f"{live.evil}/")
    # fetch() with text/plain: a "simple request", so no preflight asks first
    b.eval(f"""fetch('{live.orbit}/api/wishlist', {{method: 'POST',
        mode: 'no-cors', headers: {{'Content-Type': 'text/plain'}},
        body: JSON.stringify({{title: 'PWNED-fetch', url: 'https://x.example'}})
        }}).then(() => 1, () => 1)""", await_promise=True)
    # and a plain form — no JS at all on a real attacker's page
    b.eval(f"""(() => {{ const f = document.createElement('form');
        f.method = 'POST'; f.action = '{live.orbit}/api/games/{live.gid}/launch';
        document.body.append(f); f.submit(); }})()""")
    _landed(b, f"{live.orbit}/api/games/{live.gid}/launch")  # orbit answered
    assert "PWNED-fetch" not in _wishlist_titles(live)
    assert len(live.spawned) == launches, "a cross-site form launched the game"


@needs_edge
def test_a_rebinding_page_can_neither_read_nor_write_through_a_real_browser(live):
    b = live.b
    _open(b, f"{live.rebound}/api/app")
    # to the browser these are SAME-ORIGIN requests: nothing but the server's
    # own Host check stands between this page and orbit's replies
    got = json.loads(b.eval("""Promise.all([
        fetch('/api/settings').then(async (r) => [r.status, await r.text()]),
        fetch('/api/wishlist', {method: 'POST',
              headers: {'Content-Type': 'application/json'},
              body: JSON.stringify({title: 'PWNED-rebind',
                                    url: 'https://x.example'})})
          .then((r) => r.status),
    ]).then(JSON.stringify)""", await_promise=True))
    (status, body), wrote = got
    assert status == 403 and "SECRET-itad-key" not in body, (status, body[:200])
    assert wrote == 403
    assert "PWNED-rebind" not in _wishlist_titles(live)


@needs_edge
def test_orbits_own_pages_still_write_through_a_real_browser(live):
    """The headers a real browser attaches to orbit's OWN writes must pass:
    api.js from a page orbit served, the journal popup's save, and the
    summon popup's launch (both build their own fetch, outside api.js)."""
    b, launches = live.b, len(live.spawned)
    _open(b, f"{live.orbit}/hotkey/journal")
    b.eval("""import('/js/api.js').then((api) => Promise.all([
        api.addWishlistItem({title: 'Mine-wish', url: 'https://x.example'}),
        api.patchGame(%d, {favorite: 1})]))""" % live.gid, await_promise=True)
    b.eval("document.getElementById('t').value = 'left off at the bridge';"
           "save()", await_promise=True)
    assert b.eval("JSON.stringify(window.__errs)") == "[]"
    _open(b, f"{live.orbit}/hotkey/summon")
    deadline = time.time() + 10
    while not b.eval("games.length") and time.time() < deadline:
        time.sleep(0.1)                         # the popup's own GET /api/games
    b.eval("filter('Mine'); go()", await_promise=True)
    assert b.eval("JSON.stringify(window.__errs)") == "[]"
    assert "Mine-wish" in _wishlist_titles(live)
    game = live.client.get(f"/api/games/{live.gid}").get_json()
    assert bool(game["favorite"]) is True
    notes = live.client.get(f"/api/games/{live.gid}/journal").get_json()
    assert any(n["body"] == "left off at the bridge" for n in notes), notes
    assert live.spawned[launches:] == [[str(live.exe)]]
