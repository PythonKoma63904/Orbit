"""Launch splash: a frameless art window covers the store client's
hand-off; closes when the watcher first sees the game, on Esc/click (js api),
or after a failsafe timeout. All timing/window/webview bits injected."""
import pytest

from app import db as _db
from app import splash
from app.db import games_repo
from app.server import create_app


class FakeWindow:
    def __init__(self):
        self.destroyed = 0

    def destroy(self):
        self.destroyed += 1


class FakeWatcher:
    def __init__(self, seen_after=999):
        self.calls = 0
        self.seen_after = seen_after
        self.gid = None

    def active_game_ids(self):
        self.calls += 1
        return [self.gid] if self.calls >= self.seen_after else []


def _controller(watcher, *, setting=True, factory_fail=False,
                windows=None):
    windows = windows if windows is not None else []

    def factory(url, api):
        if factory_fail:
            raise RuntimeError("no webview")
        w = FakeWindow()
        w.url, w.api = url, api
        windows.append(w)
        return w

    return splash.SplashController(
        window_factory=factory, watcher=watcher,
        settings_loader=lambda: {"display": {"launch_splash": setting}},
        base_url="http://127.0.0.1:9999", sleep=lambda s: None), windows


def test_disabled_paths():
    c, _ = _controller(FakeWatcher(), setting=False)
    assert c.show_for({"id": 1, "no_splash": 0}, wait=True) is False
    c2, _ = _controller(FakeWatcher())
    assert c2.show_for({"id": 1, "no_splash": 1}, wait=True) is False
    c3 = splash.SplashController(window_factory=None, watcher=FakeWatcher(),
                                 settings_loader=lambda: {},
                                 base_url="http://x")
    assert c3.show_for({"id": 1, "no_splash": 0}, wait=True) is False


def test_closes_when_the_watcher_sees_the_game():
    watcher = FakeWatcher(seen_after=3)
    watcher.gid = 7
    c, windows = _controller(watcher)
    assert c.show_for({"id": 7, "no_splash": 0}, wait=True) is True
    assert len(windows) == 1
    assert windows[0].destroyed == 1
    assert "/splash/7" in windows[0].url
    assert watcher.calls >= 3                    # waited for the sighting


def test_closes_on_failsafe_timeout_when_never_seen():
    c, windows = _controller(FakeWatcher(seen_after=10**9))
    assert c.show_for({"id": 7, "no_splash": 0}, timeout=0.4, wait=True) is True
    assert windows[0].destroyed == 1


def test_closes_when_the_page_asks_via_the_js_api():
    watcher = FakeWatcher(seen_after=10**9)
    c, windows = _controller(watcher)

    # close from "the page" after the window exists: hook the factory result
    orig_show = c.show_for
    assert orig_show({"id": 7, "no_splash": 0}, timeout=5,
                     before_wait=lambda: windows[0].api.close(),
                     wait=True) is True
    assert windows[0].destroyed == 1


def test_factory_failure_is_swallowed():
    c, _ = _controller(FakeWatcher(), factory_fail=True)
    assert c.show_for({"id": 1, "no_splash": 0}, wait=True) is False


def test_splash_html_escapes_and_uses_art():
    html = splash.splash_html({
        "id": 3, "title": "<Mudfrog> & Friends", "provider": "steam",
        "background_path": "backgrounds/3.png", "cover_path": "covers/3.png",
        "logo_path": "logos/3.png"})
    assert "&lt;Mudfrog&gt; &amp; Friends" in html
    assert "/media/backgrounds/3.png" in html
    assert "/media/logos/3.png" in html
    assert "Steam" in html                        # provider label in the line
    assert "<Mudfrog>" not in html


def test_splash_route_and_no_splash_patch(tmp_path):
    app = create_app(tmp_path)
    client = app.test_client()
    exe = tmp_path / "g.exe"
    exe.write_bytes(b"MZ")
    gid = client.post("/api/games/manual",
                      json={"title": "Mudfrog", "exe_path": str(exe)}).get_json()["id"]
    page = client.get(f"/splash/{gid}")
    assert page.status_code == 200
    assert b"Mudfrog" in page.data
    assert client.get("/splash/999").status_code == 404
    r = client.patch(f"/api/games/{gid}", json={"no_splash": True})
    assert r.get_json()["no_splash"] == 1
    r = client.patch(f"/api/games/{gid}", json={"no_splash": False})
    assert r.get_json()["no_splash"] == 0
