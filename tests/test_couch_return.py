"""Couch comes back to the front when a game started FROM couch ends
app/couch_return.py, through the real app, the
real launch route and the real watcher. No real window is ever raised: the
window is a fake host and FOREGROUND a fake (conftest refuses the real one).
"""
import json

import pytest

from app import config, db
from app.couch_return import GO_COUCH, TELL_OUTCOME, bring_couch_forward
from app.playtime.watcher import HANDOFF_MAX_SECS, PlaytimeWatcher
from app.server import create_app
from app.window_host import WindowHost
from tests.test_watcher import FakeClock, run

GAME_DIR = r"C:\Games\Hades"
OTHER_DIR = r"C:\Games\Celeste"


class FakeHost:
    def __init__(self):
        self.calls = []
        self.native = type("H", (), {"Handle": 4242})()

    def show(self):
        self.calls.append("show")

    def hide(self):
        self.calls.append("hide")

    def evaluate_js(self, script):
        self.calls.append(("js", script))


class FakeForeground:
    def __init__(self):
        self.brought = []

    def bring(self, hwnd):
        self.brought.append(hwnd)
        return True


class World:
    """A real app with a fake PC: the processes the watcher sees, the clock,
    the window, the foreground call and the 8 s grace timer."""

    def __init__(self, tmp_path, monkeypatch):
        self.app = create_app(tmp_path)
        conn = db.connect(tmp_path / "library.db")
        for gid, title, folder in ((1, "Hades", GAME_DIR),
                                   (2, "Celeste", OTHER_DIR)):
            conn.execute(
                "INSERT INTO games (id, title, sort_title, provider,"
                " provider_game_id, install_dir, exe_path, installed, owned,"
                " added_at, updated_at) VALUES (?, ?, ?, 'local', ?, ?, ?, 1, 1,"
                " '2026-01-01', '2026-01-01')",
                (gid, title, title.lower(), str(gid), folder,
                 folder + r"\game.exe"))
        conn.commit()
        conn.close()
        self.procs, self.clock = [], FakeClock()
        real = self.app.config["WATCHER"]
        self.watcher = PlaytimeWatcher(
            on_session_end=real._on_session_end,      # server.end_session
            process_paths=lambda: list(self.procs),
            now=self.clock.now, mono=self.clock.mono)
        self.app.config["WATCHER"] = self.watcher
        self.host, self.fg = FakeHost(), FakeForeground()
        self.app.config["WEBVIEW_WINDOW"] = self.host
        self.app.config["FOREGROUND"] = self.fg
        self.timers = []
        self.app.config["COUCH_RETURN"]._schedule = (
            lambda delay, fn: self.timers.append((delay, fn)))
        monkeypatch.setattr("app.api.routes.launch_game",
                            lambda game, **kw: True)
        self.client = self.app.test_client()

    def play(self, gid, via=None):
        body = {"via": via} if via else None
        assert self.client.post(f"/api/games/{gid}/launch",
                                json=body).status_code == 200
        self.host.calls.clear()

    def runs(self, folder, secs):
        self.procs.append(folder + r"\game.exe")
        run(self.watcher, self.clock, secs)

    def quits(self, folder):
        self.procs.remove(folder + r"\game.exe")
        run(self.watcher, self.clock, 30)       # past ABSENCE_TIMEOUT_SECS

    def grace_passes(self):
        due, self.timers = self.timers, []
        for delay, fn in due:
            assert delay == 8
            fn()

    @property
    def came_back(self):
        return bool(self.fg.brought) and ("js", GO_COUCH) in self.host.calls


@pytest.fixture
def world(tmp_path, monkeypatch):
    return World(tmp_path, monkeypatch)


def test_a_game_started_from_couch_brings_couch_back_when_it_ends(world):
    world.play(1, via="couch")
    world.runs(GAME_DIR, 300)
    world.quits(GAME_DIR)
    assert not world.came_back          # not before the grace
    world.grace_passes()
    assert world.host.calls[0] == "show"
    assert world.fg.brought == [4242]
    assert ("js", GO_COUCH) in world.host.calls
    # fired once, then disarmed: the next session of it changes nothing
    world.fg.brought.clear()
    world.runs(GAME_DIR, 300)
    world.quits(GAME_DIR)
    world.grace_passes()
    assert world.fg.brought == []


def test_a_game_started_from_the_desktop_never_does(world):
    world.play(1)
    world.runs(GAME_DIR, 300)
    world.quits(GAME_DIR)
    world.grace_passes()
    assert world.timers == [] and not world.came_back
    # a desktop Play after a couch one disarms it too
    world.play(1, via="couch")
    world.play(2)
    world.runs(GAME_DIR, 300)
    world.quits(GAME_DIR)
    world.grace_passes()
    assert not world.came_back


def test_a_second_game_or_a_relaunch_keeps_it_away(world):
    world.play(1, via="couch")
    world.runs(GAME_DIR, 300)
    world.play(2, via="couch")
    world.runs(OTHER_DIR, 120)          # Celeste is running when Hades ends
    world.quits(GAME_DIR)
    world.grace_passes()
    assert not world.came_back
    # Hades restarts itself inside the grace: still away
    world.runs(GAME_DIR, 60)
    world.procs.remove(GAME_DIR + r"\game.exe")
    world.quits(OTHER_DIR)
    world.procs.append(GAME_DIR + r"\game.exe")
    run(world.watcher, world.clock, 5)
    world.grace_passes()
    assert not world.came_back
    # and when the last one is over, couch comes back
    run(world.watcher, world.clock, 120)
    world.quits(GAME_DIR)
    world.grace_passes()
    assert world.came_back


def test_leaving_couch_while_playing_disarms_it(world):
    world.play(1, via="couch")
    world.runs(GAME_DIR, 300)
    assert world.client.post("/api/window/fullscreen",
                             json={"on": False}).status_code == 200
    world.quits(GAME_DIR)
    world.grace_passes()
    assert not world.came_back


def test_a_launcher_stub_is_not_an_ending(world):
    """A stub that lives 10 s and hands over to a game that never comes is
    held, then filed after GRACE as a launch — through the real watcher. That
    filing is not a game ending, so couch stays where it is."""
    world.play(1, via="couch")
    world.runs(GAME_DIR, 10)
    world.procs.clear()
    run(world.watcher, world.clock, 31 * 60)      # held, then filed
    filed = db.connect(world.app.config["DB_PATH"]).execute(
        "SELECT duration_secs FROM play_sessions WHERE game_id = 1").fetchall()
    assert filed and filed[0][0] < HANDOFF_MAX_SECS
    world.grace_passes()
    assert world.timers == [] and not world.came_back


def test_quitting_orbit_never_raises_it(world):
    world.play(1, via="couch")
    world.runs(GAME_DIR, 300)
    world.quits(GAME_DIR)
    world.app.config["QUITTING"] = True
    world.grace_passes()
    assert not world.came_back and world.host.calls == []


def test_the_switch_off_means_off(world):
    config.update_settings(
        world.app.config["DATA_DIR"],
        lambda s: s["display"]["couch"].update(returnAfterGame=False))
    world.play(1, via="couch")
    world.runs(GAME_DIR, 300)
    world.quits(GAME_DIR)
    world.grace_passes()
    assert not world.came_back


def test_the_hotkey_still_only_brings_the_window_forward():
    """Ctrl+Alt+C: show, then couch if the page is elsewhere — exactly as
    before it went through bring_couch_forward. No foreground nudge."""
    host, fg = FakeHost(), FakeForeground()
    bring_couch_forward(host)
    assert host.calls == ["show", ("js", GO_COUCH)]
    assert GO_COUCH == ("if (!location.hash.startsWith('#/fullscreen'))"
                        " location.hash = '#/fullscreen'")
    assert fg.brought == []
    from pathlib import Path
    main = (Path(__file__).resolve().parent.parent / "app" / "__main__.py"
            ).read_text(encoding="utf-8")
    hotkey = main.split("def _open_couch():", 1)[1].split("HotkeyListener(", 1)[0]
    assert "bring_couch_forward(window)" in hotkey
    assert "nudge" not in hotkey.split("#")[0] and "nudge=True" not in hotkey


def test_a_let_go_window_comes_back_in_couch():
    """With "Close the hidden window while I play" on, the window is gone
    while the game runs; the return makes it again, visible, in couch
    geometry, on the couch page."""
    made = []

    class Win:
        def __init__(self, url, **kw):
            self.url, self.kw = url, kw
            self.x = self.y = 0
            self.width, self.height = 1920, 1080
            self.native = type("N", (), {"Handle": 77})()
            self.js = []

        def get_current_url(self):
            return self.url

        def destroy(self):
            pass

        def show(self):
            pass

        def hide(self):
            pass

        def evaluate_js(self, script):
            self.js.append(script)

    class Gui:
        def available(self):
            return True

        def hold(self):
            pass

        def let_go(self):
            pass

    def make(url, **kw):
        made.append(Win(url, **kw))
        return made[-1]

    playing = [7]
    host = WindowHost(
        Win("http://127.0.0.1:1/#/fullscreen"), make_window=make, gui=Gui(),
        switched_on=lambda: True, playing=lambda: playing[0],
        couch_geometry=lambda: {"x": 0, "y": 0, "w": 1280, "h": 800},
        spawn=lambda fn: None)
    host.hide()
    host.check()
    assert host.released
    playing[0] = None
    fg = FakeForeground()
    bring_couch_forward(host, nudge=True, foreground=fg, then_js=TELL_OUTCOME)
    assert not host.released
    win = made[-1]
    assert win.url.endswith("#/fullscreen")
    assert win.kw["fullscreen"] is True and win.kw["hidden"] is False
    assert fg.brought == [77]
    assert win.js == [GO_COUCH, TELL_OUTCOME]


def test_a_couch_play_that_did_not_start_brings_couch_back_with_the_answer(world):
    world.play(1, via="couch")
    outcome = {"state": "nothing", "failed": True}
    world.app.config["COUCH_RETURN"].on_launch_outcome(1, outcome)
    assert world.fg.brought == [4242]
    assert ("js", TELL_OUTCOME) in world.host.calls
    # a Play that started says nothing, and a desktop Play never comes back
    world.fg.brought.clear()
    world.app.config["COUCH_RETURN"].on_launch_outcome(
        1, {"state": "started", "failed": False})
    world.play(1)
    world.app.config["COUCH_RETURN"].on_launch_outcome(1, outcome)
    assert world.fg.brought == []


def test_foreground_is_built_unarmed_and_the_real_call_is_refused(tmp_path):
    app = create_app(tmp_path)
    fg = app.config["FOREGROUND"]
    assert fg.bring(1234) is False            # unarmed: does nothing
    fg.arm()
    with pytest.raises(AssertionError, match="REAL SetForegroundWindow"):
        fg.bring(1234)


def test_the_two_switches_are_settings_that_travel(tmp_path):
    couch = config.DEFAULT_SETTINGS["display"]["couch"]
    assert couch["returnAfterGame"] is True and couch["handheldStart"] is True
    from app import backup
    assert "display" not in json.dumps(getattr(backup, "THIS_PC_KEYS", ()))
