"""Close the launcher orbit had to open .

When orbit starts an Epic, Ubisoft or Battle.net game (optionally Steam) and
that launcher was NOT already running, orbit opened it — so a minute after the
game ends, orbit closes it again. A launcher the user had open themselves is never
touched, and only the processes orbit saw its own launch create are ended:
never anything picked by name alone. Epic, Ubisoft and Battle.net have no
polite quit, so they are ended the way Task Manager does; Steam is asked
(`steam://exit`).

Every test here uses fakes: no real process is listed for a decision or ended.
"""
from collections import namedtuple

import pytest

from app import config, launcher_close
from app.launcher_close import CLOSE_AFTER_SECS, LauncherCloser, launcher_for

Proc = namedtuple("Proc", "pid ppid name created")

EPIC_URI = "com.epicgames.launcher://apps/fn%3Aabc%3AFortnite?action=launch&silent=true"
UBI_URI = "uplay://launch/635/0"
BNET_URI = "battlenet://WTCG"
STEAM_URI = "steam://rungameid/418371"


class World:
    """The PC as the closer sees it: a clock, a process list, a foreground
    window, a watcher — and a record of everything it tried to do."""

    def __init__(self, settings=None):
        self.t = 1_000_000.0
        self.procs: list[Proc] = [Proc(4, 0, "system", 1.0),
                                  Proc(900, 4, "explorer.exe", 10.0)]
        self.active: list[int] = []
        self.fg = None
        self.ended: list[int] = []
        self.asked: list[str] = []
        self.timers: list = []
        self.settings = settings or config.DEFAULT_SETTINGS
        self.next_pid = 5000

    def spawn(self, name, parent=900, dt=1.0):
        self.t += dt
        self.next_pid += 4
        p = Proc(self.next_pid, parent, name, self.t)
        self.procs.append(p)
        return p

    def closer(self, **kw):
        args = dict(
            settings=lambda: self.settings,
            active_game_ids=lambda: list(self.active),
            list_processes=lambda: list(self.procs),
            now=lambda: self.t,
            foreground_pid=lambda: self.fg,
            schedule=lambda secs, fn: self.timers.append((secs, fn)),
            end_process=lambda p: self.ended.append(p.pid) or True,
            ask_to_quit=self.asked.append)
        args.update(kw)
        return LauncherCloser(**args)

    def run_timers(self):
        due, self.timers = self.timers, []
        for secs, fn in due:
            assert secs == CLOSE_AFTER_SECS
            self.t += secs
            fn()


def _epic_starts(world):
    root = world.spawn("EpicGamesLauncher.exe")
    helpers = [world.spawn("EpicWebHelper.exe", root.pid) for _ in range(3)]
    return root, helpers


# --- which launcher -----------------------------------------------------------

@pytest.mark.parametrize("uri, key", [
    (EPIC_URI, "epic"), (UBI_URI, "ubisoft"), (BNET_URI, "battlenet"),
    (STEAM_URI, "steam"), ("goggalaxy://openGameView/1", None),
    ("shell:AppsFolder\\x", None), (None, None), ("", None)])
def test_the_launcher_comes_from_the_link_orbit_opens(uri, key):
    found = launcher_for(uri)
    assert (found.key if found else None) == key


def test_the_ticks_default_to_epic_ubisoft_and_battlenet_but_not_steam():
    assert config.DEFAULT_SETTINGS["close_launchers"] == {
        "epic": True, "ubisoft": True, "battlenet": True, "steam": False}


# --- the main story -------------------------------------------------------------

def test_a_launcher_orbit_opened_is_closed_a_minute_after_the_game():
    w = World()
    closer = w.closer()
    unrelated = w.spawn("notepad.exe")
    closer.before_launch(7, EPIC_URI)               # Epic was not running
    root, helpers = _epic_starts(w)
    game = w.spawn("FortniteClient.exe", root.pid)
    w.active = [7]
    w.t += 3600
    w.procs.remove(game)                            # the user quits
    w.active = []
    closer.on_session_end(7)
    assert w.ended == [], "closed at once — it waits a minute"
    w.run_timers()
    # its helpers first, so the launcher cannot start them again; then it
    assert w.ended == [h.pid for h in reversed(helpers)] + [root.pid]
    assert unrelated.pid not in w.ended
    assert w.asked == []


def test_a_launcher_user_had_open_is_never_touched():
    w = World()
    root, _ = _epic_starts(w)                       # the user's, from this morning
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    w.t += 600
    closer.on_session_end(7)
    assert w.timers == [], "the user's launcher was taken for one orbit started"
    w.run_timers()
    assert w.ended == []


def test_a_launcher_user_reopens_after_the_game_is_kept():
    """The user closed it themselves, then opened it again before the minute was up:
    that copy was not created by orbit's launch."""
    w = World()
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    root, _ = _epic_starts(w)
    w.t += 600
    closer.on_session_end(7)
    w.procs = [p for p in w.procs if "epic" not in p.name.lower()]
    w.t += 10
    _epic_starts(w)                                 # the user's own, after the game
    w.run_timers()
    assert w.ended == []


def test_nothing_is_ended_by_name_alone():
    """An Epic launcher started BEFORE orbit's launch (a second user session,
    a leftover) is never in what orbit ends, even beside one orbit started."""
    w = World()
    closer = w.closer()
    old = Proc(77, 900, "EpicGamesLauncher.exe", w.t - 5000)
    closer.before_launch(7, EPIC_URI)
    w.procs.append(old)               # appears in the list only after the check
    root, helpers = _epic_starts(w)
    w.t += 600
    closer.on_session_end(7)
    w.run_timers()
    assert old.pid not in w.ended
    assert root.pid in w.ended


def test_a_game_still_running_under_the_launcher_keeps_it_open():
    """Something orbit doesn't know is running under it — a game the user started
    from the launcher itself. Ending the launcher could end that game."""
    w = World()
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    root, _ = _epic_starts(w)
    w.spawn("RocketLeague.exe", root.pid)
    w.t += 600
    closer.on_session_end(7)
    w.run_timers()
    assert w.ended == []


def test_its_own_background_helper_does_not_block_and_is_left_alone():
    """Battle.net's Agent.exe restarts Battle.net when it is killed — it is
    known, so it never blocks, and it is never ended."""
    w = World()
    closer = w.closer()
    closer.before_launch(3, BNET_URI)
    stub = w.spawn("Battle.net Launcher.exe")
    root = w.spawn("Battle.net.exe", stub.pid)
    w.procs.remove(stub)
    agent = w.spawn("Agent.exe", root.pid)
    cef = w.spawn("Battle.net.exe", root.pid)
    w.t += 600
    closer.on_session_end(3)
    w.run_timers()
    assert w.ended == [cef.pid, root.pid]
    assert agent.pid not in w.ended


def test_user_is_using_the_launcher_now_so_it_stays():
    w = World()
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    root, helpers = _epic_starts(w)
    w.t += 600
    closer.on_session_end(7)
    w.fg = helpers[0].pid              # its window is the one in front
    w.run_timers()
    assert w.ended == []


def test_another_game_through_the_same_launcher_keeps_it_until_that_one_ends():
    w = World()
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    root, _ = _epic_starts(w)
    closer.before_launch(8, EPIC_URI)  # launcher already up — but it is ours
    w.active = [8]
    w.t += 600
    closer.on_session_end(7)
    w.run_timers()
    assert w.ended == [], "closed under the second game"
    w.active = []
    w.t += 600
    closer.on_session_end(8)
    w.run_timers()
    assert root.pid in w.ended


def test_a_game_that_is_starting_again_keeps_it():
    """The user pressed Play again (or the game restarts itself to patch) before the
    minute was up: that launch has not had its session end yet."""
    w = World()
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    root, _ = _epic_starts(w)
    w.t += 600
    closer.on_session_end(7)
    closer.before_launch(7, EPIC_URI)
    w.run_timers()
    assert w.ended == []


def test_steam_is_asked_politely_and_only_when_ticked():
    w = World()
    closer = w.closer()
    closer.before_launch(1, STEAM_URI)          # off by default
    w.spawn("steam.exe")
    w.t += 600
    closer.on_session_end(1)
    w.run_timers()
    assert w.asked == [] and w.ended == []

    w = World(settings={"close_launchers": {"steam": True}})
    closer = w.closer()
    closer.before_launch(1, STEAM_URI)
    root = w.spawn("steam.exe")
    w.spawn("steamwebhelper.exe", root.pid)
    w.t += 600
    closer.on_session_end(1)
    w.run_timers()
    assert w.asked == ["steam://exit"]
    assert w.ended == [], "Steam is asked to quit, never ended"


def test_a_tick_turned_off_meanwhile_is_obeyed():
    w = World()
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    _epic_starts(w)
    w.settings = {"close_launchers": {"epic": False}}
    w.t += 600
    closer.on_session_end(7)
    w.run_timers()
    assert w.ended == []


def test_a_launch_that_failed_leaves_nothing_behind():
    """The link never opened, so the next Epic the user opens themselves must not be
    taken for one orbit started."""
    w = World()
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    closer.launch_failed(7)
    _epic_starts(w)                     # the user's, later
    w.t += 600
    closer.on_session_end(7)
    w.run_timers()
    assert w.ended == [] and w.timers == []


def test_a_game_orbit_did_not_start_through_a_launcher_schedules_nothing():
    w = World()
    closer = w.closer()
    closer.on_session_end(12)
    assert w.timers == []


def test_a_recycled_pid_is_not_its_parent():
    """Windows reuses PIDs: a process whose recorded parent id now belongs to
    a NEWER process is not that process's child."""
    w = World()
    closer = w.closer()
    closer.before_launch(7, EPIC_URI)
    root, _ = _epic_starts(w)
    # an older process whose long-dead parent had the id the launcher has now
    w.procs.append(Proc(31337, root.pid, "obs64.exe", root.created - 100))
    w.t += 600
    closer.on_session_end(7)
    w.run_timers()
    assert root.pid in w.ended and 31337 not in w.ended


def test_unarmed_it_decides_but_does_nothing():
    """create_app builds it unarmed — a test server or a test can never end a
    process. __main__ arms it (like it starts the other workers)."""
    w = World()
    closer = w.closer(end_process=None, ask_to_quit=None)
    closer.before_launch(7, EPIC_URI)
    _epic_starts(w)
    w.t += 600
    closer.on_session_end(7)
    assert w.timers == [], "an unarmed closer keeps no timers"


def test_the_real_ending_checks_it_is_still_the_same_process():
    """Between the decision and the end, the PID could have been reused."""
    calls = []

    class FakePsutilProcess:
        def __init__(self, pid):
            self.pid = pid

        def create_time(self):
            return 500.0

        def terminate(self):
            calls.append(self.pid)

    end = launcher_close._end_if_same
    assert end(Proc(10, 1, "x.exe", 500.0), FakePsutilProcess) is True
    assert end(Proc(11, 1, "x.exe", 499.0), FakePsutilProcess) is False
    assert calls == [10]


def test_no_test_can_reach_the_real_ending():
    """conftest's guard: arming a closer inside a test gets the refusal."""
    closer = World().closer(end_process=None, ask_to_quit=None)
    closer.arm()
    with pytest.raises(AssertionError, match="REAL launcher closer"):
        closer._end(Proc(1, 0, "x.exe", 1.0))


def test_the_launch_route_asks_before_it_opens_the_link(tmp_path, monkeypatch):
    from app import db
    from app.server import create_app
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        " launch_uri, installed, added_at, updated_at) VALUES (5, 'Hearthstone',"
        " 'hearthstone', 'battlenet', 'wtcg', ?, 1, '2026-01-01',"
        " '2026-01-01')", (BNET_URI,))
    conn.commit()
    conn.close()
    order = []

    class Spy:
        def before_launch(self, gid, uri):
            order.append(("before", gid, uri))

        def launch_failed(self, gid):
            order.append(("failed", gid))

    app.config["LAUNCHER_CLOSER"] = Spy()
    monkeypatch.setattr("app.launcher.open_external",
                        lambda uri, **kw: order.append(("open", uri)))
    assert app.test_client().post("/api/games/5/launch").status_code == 200
    assert order == [("before", 5, BNET_URI), ("open", BNET_URI)]

    def refuse(uri, **kw):
        raise OSError(1155, "No application is associated")
    monkeypatch.setattr("app.launcher.open_external", refuse)
    order.clear()
    assert app.test_client().post("/api/games/5/launch").status_code == 409
    assert order == [("before", 5, BNET_URI), ("failed", 5)]


def test_the_session_end_hook_tells_the_closer(tmp_path):
    from app import db
    from app.server import create_app
    app = create_app(tmp_path)
    closer = app.config["LAUNCHER_CLOSER"]
    assert isinstance(closer, LauncherCloser)
    assert not closer.armed, "create_app must build it unarmed"
    conn = db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        " installed, added_at, updated_at) VALUES (5, 'Hades', 'hades', 'epic',"
        " 'h', 1, '2026-01-01', '2026-01-01')")
    conn.commit()
    conn.close()
    told = []

    class Spy:
        def on_session_end(self, gid):
            told.append(gid)
    app.config["LAUNCHER_CLOSER"] = Spy()
    hook = app.config["WATCHER"]._on_session_end
    hook(5, "2026-12-06T10:00:00+00:00", "2026-12-06T11:00:00+00:00", 3600)
    # League's lobby closing is not the game ending
    hook(5, "2026-12-06T12:00:00+00:00", "2026-12-06T12:30:00+00:00", 1800,
         "client")
    assert told == [5]


def test_main_arms_it_but_never_in_the_headless_smoke_test():
    from pathlib import Path
    main = (Path(__file__).resolve().parent.parent / "app" / "__main__.py"
            ).read_text(encoding="utf-8")
    assert 'app.config["LAUNCHER_CLOSER"].arm()' in main
    arm_line = next(line for line in main.splitlines()
                    if 'LAUNCHER_CLOSER"].arm()' in line)
    before = main.split(arm_line)[0].splitlines()[-1]
    assert "headless" in before
