"""Sleep, Restart and Shut down from couch mode's ☰ menu (app/power.py).

Nothing here may reach the real calls — conftest makes `_sleep_real` and
`_shutdown_real` raise, and every route test injects a fake `POWER`.
"""
import re
import threading
from pathlib import Path

import pytest

from app import power
from app.server import create_app
from tests.test_couch_devices import (HEADPHONES, OLED_SPEAKERS, FakeAudio,
                                      FakePlacer, FakeWindow)
from tests.wallpaper_fake import BIG, FakeDesktop

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path)
    app.config["POWER_CALLS"] = calls = []
    app.config["POWER"] = calls.append
    return app


def _game(app, title="Terraria"):
    from app import db
    conn = db.connect(Path(app.config["DATA_DIR"]) / "library.db")
    cur = conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id, installed,"
        " added_at, updated_at, install_dir) VALUES (?, ?, 'manual', ?, 1, '2026-01-01',"
        " '2026-01-01', 'C:\\Games\\T')", (title, title.lower(), title))
    conn.commit()
    gid = cur.lastrowid
    conn.close()
    return gid


def test_sleep_goes_through_the_injected_call(app):
    r = app.test_client().post("/api/power", json={"action": "sleep"})
    assert r.status_code == 200 and r.get_json() == {"ok": True, "action": "sleep"}
    assert app.config["POWER_CALLS"] == ["sleep"]


def test_a_running_game_is_named_and_nothing_happens(app):
    gid = _game(app)
    app.config["WATCHER"].open_game_ids = lambda: [gid]
    c = app.test_client()
    for action in ("sleep", "restart", "shutdown"):
        r = c.post("/api/power", json={"action": action})
        assert r.status_code == 409
        assert "Terraria is still running" in r.get_json()["error"]
    assert app.config["POWER_CALLS"] == []
    assert c.get("/api/power").get_json() == {"running": {"id": gid, "title": "Terraria"}}


def test_a_launcher_hand_off_counts_as_running(app):
    """A stub that vanished and is awaiting its game is `held`: not "played",
    but powering off now would still cut the evening short."""
    from app.playtime.watcher import PlaytimeWatcher
    clock = {"m": 0.0}
    paths = {"now": ["c:\\games\\t\\launcher.exe"]}
    w = PlaytimeWatcher(on_session_end=lambda *a: None,
                        process_paths=lambda: paths["now"],
                        mono=lambda: clock["m"])
    gid = _game(app)
    w.track(gid, "C:\\Games\\T")
    w.tick()
    paths["now"] = []
    for m in (10, 21):                           # gone for 21 s: held as a hand-off
        clock["m"] = m                           # (ticks under the sleep gap)
        w.tick()
    assert w.active_game_ids() == [] and w.open_game_ids() == [gid]
    app.config["WATCHER"] = w
    assert app.test_client().post("/api/power", json={"action": "shutdown"}).status_code == 409


def test_an_unknown_action_does_nothing(app):
    for body in ({"action": "hibernate"}, {}, {"action": None}):
        assert app.test_client().post("/api/power", json=body).status_code == 400
    assert app.config["POWER_CALLS"] == []


def test_restart_and_shutdown_file_sessions_and_put_the_sound_back_first(app):
    order = []
    watcher = app.config["WATCHER"]
    watcher.flush_all = lambda: order.append("flush")
    app.config["POWER"] = order.append
    audio = FakeAudio()
    app.config.update(COUCH_AUDIO=audio, COUCH_PLACER=FakePlacer(on=BIG),
                      WALLPAPER_DESKTOP=FakeDesktop(), WEBVIEW_WINDOW=FakeWindow([]),
                      WINDOW_FULLSCREEN=lambda: None)
    c = app.test_client()
    c.put("/api/settings", json={"couch_devices": {"sound": OLED_SPEAKERS}})
    c.post("/api/window/fullscreen", json={"on": True})
    assert audio.current[0] == OLED_SPEAKERS
    c.post("/api/power", json={"action": "shutdown"})
    assert order == ["flush", "shutdown"]
    assert audio.current[0] == HEADPHONES        # tomorrow's desk wakes on the headphones


def test_sleep_leaves_the_sessions_and_the_couch_sound_alone(app):
    order = []
    app.config["WATCHER"].flush_all = lambda: order.append("flush")
    audio = FakeAudio()
    app.config.update(COUCH_AUDIO=audio, COUCH_PLACER=FakePlacer(on=BIG),
                      WALLPAPER_DESKTOP=FakeDesktop(), WEBVIEW_WINDOW=FakeWindow([]),
                      WINDOW_FULLSCREEN=lambda: None)
    c = app.test_client()
    c.put("/api/settings", json={"couch_devices": {"sound": OLED_SPEAKERS}})
    c.post("/api/window/fullscreen", json={"on": True})
    c.post("/api/power", json={"action": "sleep"})
    assert order == []                           # the user wakes up still on the sofa
    assert audio.current[0] == OLED_SPEAKERS


def test_a_failure_is_said_in_words(app):
    def fails(action):
        raise power.PowerError("Windows didn't go to sleep (error 5).")
    app.config["POWER"] = fails
    r = app.test_client().post("/api/power", json={"action": "sleep"})
    assert r.status_code == 500
    assert r.get_json()["error"] == "Windows didn't go to sleep (error 5)."


def test_an_unexpected_failure_is_still_a_sentence(app):
    app.config["POWER"] = lambda action: 1 / 0
    r = app.test_client().post("/api/power", json={"action": "restart"})
    assert r.status_code == 500 and r.get_json()["error"] == "Windows didn't start the restart."


def test_a_call_that_is_still_busy_is_on_its_way():
    """SetSuspendState only returns after the PC wakes up: the route must not
    wait for it, and the request thread must not be the one that sleeps."""
    gate = threading.Event()
    seen = []

    def sleeps(action):
        seen.append(threading.current_thread().name)
        gate.wait(5)
    power.start("sleep", sleeps, wait=0.2)
    gate.set()
    assert seen == ["power-sleep"]


def test_act_names_each_real_call(monkeypatch):
    got = []
    monkeypatch.setattr(power, "_sleep_real", lambda: got.append("sleep"))
    monkeypatch.setattr(power, "_shutdown_real", got.append)
    for a in power.ACTIONS:
        power.act(a)
    assert got == ["sleep", "/r", "/s"]
    with pytest.raises(ValueError):
        power.act("hibernate")


def test_sleep_asks_for_sleep_not_hibernation():
    """bHibernate, bForce, bWakeupEventsDisabled = FALSE, FALSE, FALSE — and
    never through rundll32, which hands the function its own window handle as
    bHibernate and HIBERNATES a PC with hibernation on (this one is)."""
    class Fn:
        def __call__(self, *args):
            self.args = args
            return 1

    class Dll:
        SetSuspendState = Fn()
    dll = Dll()
    power._suspend(dll)
    assert dll.SetSuspendState.args == (0, 0, 0)
    code = (ROOT / "app" / "power.py").read_text(encoding="utf-8")
    code = re.sub(r'"""(?:.|\n)*?"""', "", code)
    code = re.sub(r"#.*", "", code)
    assert "rundll32" not in code.lower()


def test_a_sleep_windows_refuses_is_a_sentence():
    class Fn:
        def __call__(self, *args):
            return 0

    class Dll:
        SetSuspendState = Fn()
    with pytest.raises(power.PowerError, match="Windows didn't go to sleep"):
        power._suspend(Dll())


def test_the_real_calls_are_wired_and_the_suite_cannot_reach_them(tmp_path):
    real = create_app(tmp_path).config["POWER"]
    assert real is power.act
    for action in power.ACTIONS:
        with pytest.raises(AssertionError, match="REAL"):
            real(action)
