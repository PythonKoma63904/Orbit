"""Let go of the window while the user plays.

While a game is REALLY played (the hand-off rule) and orbit's window is in the
tray, the hidden WebView2 window is really closed — measured: every WebView2
process gone within two seconds, about 1 GB on a test PC — and made again when
the game ends (hidden, as it was, so the "2 h added" notice still comes) or
the moment the user asks for it (tray, second launch, couch hotkey, pad).

pywebview ends its GUI loop — and orbit with it — when its last window closes
and can't make a window with none open. `window_host.WinFormsKeepAlive` keeps
the loop: an invisible plain form in pywebview's instance table and a
placeholder in `webview.windows`. That is pywebview's private inside, so a
guard below reads the installed pywebview's source and fails when it changes.

The host itself is tested with fakes; the real lifecycle was proven in the
real window (see the manual's notes on letting go of the window).
"""
from pathlib import Path

import pytest

from app import config
from app.window_host import WindowHost

ROOT = Path(__file__).resolve().parent.parent


class FakeWindow:
    def __init__(self, log, url, kw):
        self.log, self.url, self.kw = log, url, kw
        self.x, self.y, self.width, self.height = 100, 50, 1400, 900
        self.native = object()
        self.alive = True

    def show(self):
        self.log.append("show")

    def hide(self):
        self.log.append("hide")

    def destroy(self):
        self.alive = False
        self.log.append("destroy")

    def get_current_url(self):
        return self.url

    def evaluate_js(self, js):
        return f"ran {js}"

    def create_file_dialog(self, *a, **k):
        return ["C:\\picked.exe"]


class FakeGui:
    def __init__(self, log, available=True):
        self.log = log
        self._available = available

    def available(self):
        return self._available

    def hold(self):
        self.log.append("hold")

    def let_go(self):
        self.log.append("let_go")

    def exit_loop(self):
        self.log.append("exit_loop")


class Rig:
    def __init__(self, switch=True, hidden=False):
        self.log = []
        self.spawned = []
        self.switch = switch
        self.playing = None          # game id really played, or None
        self.couch = None            # pre-couch geometry while in couch
        self.made = []
        self.ended = []

        def make(url, **kw):
            w = FakeWindow(self.log, url, kw)
            self.made.append(w)
            self.log.append(("make", url, kw.get("hidden")))
            return w

        first = FakeWindow(self.log, "http://127.0.0.1:8756/#/game/12", {})
        self.made.append(first)
        self.host = WindowHost(
            first, make_window=make, gui=FakeGui(self.log),
            switched_on=lambda: self.switch,
            playing=lambda: self.playing,
            couch_geometry=lambda: self.couch,
            on_game_ended=lambda gid: self.ended.append((gid, len(self.made))),
            # tests drive check() themselves; this only counts the threads
            spawn=self.spawned.append, hidden=hidden)

    @property
    def current(self):
        return self.made[-1]


def test_the_switch_is_off_until_the_user_turns_it_on():
    assert config.DEFAULT_SETTINGS["tray"]["release_while_playing"] is False


def test_hidden_while_a_game_is_played_the_window_really_closes():
    rig = Rig()
    rig.host.hide()
    rig.host.check()
    assert not rig.host.released, "released before any game was played"
    rig.playing = 12
    rig.host.check()
    assert rig.host.released
    # the loop is held BEFORE the last window goes, or orbit would end
    assert rig.log.index("hold") < rig.log.index("destroy")


def test_started_in_the_tray_it_never_asks_the_unstarted_window_to_hide():
    """Autostart makes the window hidden before webview.start(): calling its
    hide() then would wait forever for a GUI that isn't running yet."""
    rig = Rig(hidden=True)
    assert "hide" not in rig.log and len(rig.spawned) == 1
    rig.playing = 4
    rig.host.check()
    assert rig.host.released


def test_idle_costs_nothing_no_thread_unless_hidden_with_the_switch_on():
    rig = Rig(switch=False)
    rig.host.hide()
    assert rig.spawned == []
    rig = Rig()
    rig.host.show()
    assert rig.spawned == []
    rig.host.hide()
    rig.host.hide()
    assert len(rig.spawned) == 1, "one watcher, not one per hide"


def test_nothing_is_let_go_while_the_user_is_looking():
    rig = Rig()
    rig.playing = 12
    rig.host.check()
    assert not rig.host.released and "destroy" not in rig.log


def test_nothing_is_let_go_with_the_switch_off():
    rig = Rig(switch=False)
    rig.playing = 12
    rig.host.hide()
    rig.host.check()
    assert not rig.host.released


def test_when_the_game_ends_it_comes_back_hidden_where_the_user_was():
    rig = Rig()
    rig.host.hide()
    rig.playing = 12
    rig.host.check()
    rig.playing = None                       # the session was filed
    rig.host.check()
    assert not rig.host.released
    w = rig.current
    assert w.url == "http://127.0.0.1:8756/#/game/12"      # the same page
    # told which game ended BEFORE the new page exists to ask about it
    assert rig.ended == [(12, 1)]
    assert w.kw["hidden"] is True
    assert (w.kw["x"], w.kw["y"], w.kw["width"], w.kw["height"]) == (100, 50,
                                                                    1400, 900)
    assert rig.log[-1] == "let_go", "the keep-alive must go once a window is back"


def test_the_tray_brings_it_back_at_once_mid_game():
    rig = Rig()
    rig.host.hide()
    rig.playing = 12
    rig.host.check()
    rig.host.show()
    w = rig.current
    assert not rig.host.released and w.kw["hidden"] is False
    assert rig.ended == [], "nothing ended: the user opened it mid-game"
    rig.host.check()                        # still playing, but the user is looking
    assert not rig.host.released


def test_hiding_it_again_mid_game_lets_go_again():
    rig = Rig()
    rig.host.hide()
    rig.playing = 12
    rig.host.check()
    rig.host.show()
    rig.host.hide()
    rig.host.check()
    assert rig.host.released and rig.log.count("destroy") == 2


def test_couch_mode_comes_back_as_couch_mode():
    rig = Rig()
    rig.couch = {"x": 10, "y": 20, "w": 1280, "h": 800}
    rig.made[0].url = "http://127.0.0.1:8756/#/fullscreen"
    rig.host.hide()
    rig.playing = 3
    rig.host.check()
    rig.host.show()
    w = rig.current
    assert w.kw["fullscreen"] is True
    # its windowed size is the one couch mode will hand back on exit
    assert (w.kw["x"], w.kw["y"], w.kw["width"], w.kw["height"]) == (10, 20,
                                                                    1280, 800)


def test_a_maximised_window_comes_back_maximised():
    rig = Rig()
    rig.host.on_maximized()
    rig.host.hide()
    rig.playing = 3
    rig.host.check()
    rig.host.show()
    assert rig.current.kw["maximized"] is True
    rig.host.on_restored()
    rig.host.hide()
    rig.host.check()
    rig.host.show()
    assert rig.current.kw["maximized"] is False


def test_asking_whether_it_is_in_front_never_brings_it_back():
    """The pad watcher polls `native` many times a second; that must not
    rebuild a 1 GB window."""
    rig = Rig()
    rig.host.hide()
    rig.playing = 3
    rig.host.check()
    assert rig.host.native is None
    assert rig.host.evaluate_js("1") is None
    assert rig.host.released


def test_the_handle_is_never_read_while_the_window_closes():
    """The pad watcher reads the window's Handle 12.5 times a second from its
    own thread. A WinForms Handle read during Close() makes the handle again
    on the reading thread and the GUI thread waits forever: in the real
    window the second let-go hung orbit, and hammering the read hung the
    first. The read waits for the close and then answers None."""
    import threading
    rig = Rig()
    rig.host.hide()
    rig.playing = 12
    seen = {}

    def destroy():
        reader = threading.Thread(
            target=lambda: seen.setdefault("native", rig.host.native))
        reader.start()
        reader.join(0.3)
        seen["read_during_close"] = not reader.is_alive()
        seen["reader"] = reader
    rig.made[0].destroy = destroy
    rig.host.check()
    seen["reader"].join(2)
    assert seen["read_during_close"] is False, "the Handle was read mid-Close"
    assert seen["native"] is None


def test_anything_else_the_app_asks_of_the_window_brings_it_back_first():
    rig = Rig()
    rig.host.hide()
    rig.playing = 3
    rig.host.check()
    assert rig.host.create_file_dialog(10) == ["C:\\picked.exe"]
    assert not rig.host.released


def test_quitting_while_let_go_ends_the_loop():
    rig = Rig()
    rig.host.hide()
    rig.playing = 3
    rig.host.check()
    rig.host.destroy()
    assert rig.log[-1] == "exit_loop"
    made = len(rig.made)
    rig.host.show()                          # a late tray click: nothing
    assert len(rig.made) == made, "a window was made while orbit quits"


def test_quitting_normally_closes_the_window():
    rig = Rig()
    rig.host.destroy()
    assert rig.log == ["destroy"]


def test_a_failed_rebuild_keeps_tracking_and_says_so():
    """If pywebview refuses to make the window again, orbit keeps running —
    playtime is still being recorded — says so in a tray balloon, and the
    next click tries again. Quitting by itself would lose the evening."""
    rig = Rig()
    rig.host.hide()
    rig.playing = 3
    rig.host.check()
    errors, make = [], rig.host._make
    rig.host._on_error = errors.append

    def boom(url, **kw):
        raise RuntimeError("no")
    rig.host._make = boom
    rig.host.show()
    assert rig.host.released and "exit_loop" not in rig.log
    assert len(errors) == 1 and "Quit" in errors[0]
    rig.host._make = make
    rig.host.show()
    assert not rig.host.released


def test_without_the_keepalive_it_only_hides():
    """pywebview changed underneath (WinFormsKeepAlive.available() is false):
    the switch does nothing rather than end orbit with its window."""
    rig = Rig()
    rig.host._gui = FakeGui(rig.log, available=False)
    rig.host.hide()
    rig.playing = 3
    rig.host.check()
    assert not rig.host.released and "destroy" not in rig.log


# --- the pywebview internals the keep-alive leans on -------------------------

def _pywebview_src(name):
    import importlib.util
    spec = importlib.util.find_spec("webview")
    return (Path(spec.origin).parent / name).read_text(encoding="utf-8")


def test_pywebview_still_works_the_way_the_keepalive_assumes():
    """If this fails after a pywebview upgrade, re-run the experiment before
    trusting the switch."""
    init = _pywebview_src("__init__.py")
    winforms = _pywebview_src("platforms/winforms.py")
    # a window made while `windows` is empty becomes a second 'master'
    assert "uid = 'master' if len(windows) == 0 else" in init
    # the GUI loop ends when the instance table empties
    assert "if len(BrowserView.instances) == 0:" in winforms
    # a 'child' is built on the GUI thread by Invoke on ANY instance
    assert "i = list(BrowserView.instances.values())[0]" in winforms
    assert "i.Invoke(Func[Type](create))" in winforms


def test_the_app_routes_every_main_window_use_through_the_host():
    main = (ROOT / "app" / "__main__.py").read_text(encoding="utf-8")
    assert 'app.config["WEBVIEW_WINDOW"] = host' in main
    assert 'app.config["QUIT_APP"] = host.destroy' in main
    # the tray's Show is the host's show — on a handheld's autostart the
    # first one enters couch through the host too
    assert "show_window=_tray_show, hide_window=host.hide" in main
    tray_show = main.split("def _tray_show():", 1)[1].split("tray = ", 1)[0]
    assert "bring_couch_forward(host)" in tray_show
    assert "host.show()" in tray_show
    assert "window" not in tray_show.replace("bring_couch_forward", "")


def test_the_remade_page_hears_about_the_ended_game_once(tmp_path):
    """POST /api/window/just-ended answers the game left by on_game_ended,
    then nothing — a reload must not say "2 h added" twice."""
    from app import db
    from app.server import create_app
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        " installed, added_at, updated_at) VALUES (12, 'Hades', 'hades',"
        " 'epic', 'h', 1, '2026-01-01', '2026-01-01')")
    conn.commit()
    conn.close()
    client = app.test_client()
    assert client.post("/api/window/just-ended").get_json() == {"game": None}
    app.config["JUST_ENDED"] = 12
    assert client.post("/api/window/just-ended").get_json()["game"]["title"]         == "Hades"
    assert client.post("/api/window/just-ended").get_json() == {"game": None}


def test_the_app_leaves_the_ended_game_where_the_route_reads_it():
    main = (ROOT / "app" / "__main__.py").read_text(encoding="utf-8")
    assert '"JUST_ENDED", gid' in main
