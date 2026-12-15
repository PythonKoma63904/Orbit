"""Starting a launcher's game without the launcher's window jumping forward

Steam: when steam.exe is NOT running, start it `-silent` (tray only) first and
then send the usual steam://rungameid link. When it IS running, the link is
all that is sent — today's behaviour. Epic: `silent=true` is in the link
(both forms). Nothing here starts a real process: conftest refuses it.
"""
from pathlib import Path

import pytest

from app import launch_quiet
from app.launch_quiet import QuietLaunch
from app.launcher import launch_game
from app.providers import epic

STEAM_LINK = "steam://rungameid/620"


class Recorder:
    def __init__(self, *, running=False, exe="C:/Steam/steam.exe", error=None):
        self.running = running
        self.exe = exe
        self.error = error
        self.spawned = []
        self.opened = []

    def spawn(self, argv, cwd):
        self.spawned.append((list(argv), cwd))
        if self.error is not None:
            raise self.error

    def quiet(self, enabled=True):
        return QuietLaunch(enabled=lambda: enabled,
                           find_steam=lambda: self.exe,
                           is_running=lambda: self.running,
                           spawn=self.spawn)


def test_steam_starts_quietly_when_it_is_not_running():
    rec = Recorder(running=False)
    launch_game({"launch_uri": STEAM_LINK, "exe_path": None},
                uri_opener=rec.opened.append, quiet=rec.quiet())
    # steam.exe -silent first, then the usual link, the link untouched
    assert rec.spawned == [(["C:/Steam/steam.exe", "-silent"],
                            str(Path("C:/Steam/steam.exe").parent))]
    assert rec.opened == [STEAM_LINK]


def test_steam_already_running_gets_todays_link():
    rec = Recorder(running=True)
    launch_game({"launch_uri": STEAM_LINK, "exe_path": None},
                uri_opener=rec.opened.append, quiet=rec.quiet())
    assert rec.spawned == []          # Steam is running: change nothing
    assert rec.opened == [STEAM_LINK]


def test_epic_link_says_silent():
    plain = epic.build_launch_uri({"namespace": "", "catalog_item_id": "",
                                   "app_name": "Sugar"})
    namespaced = epic.build_launch_uri({"namespace": "ns", "catalog_item_id": "cat",
                                        "app_name": "Sugar"})
    assert plain.endswith("?action=launch&silent=true")
    assert namespaced.endswith("?action=launch&silent=true")


def test_a_quiet_start_that_fails_falls_back_to_the_link():
    # steam.exe refused to start: the link is still sent, the launch is not lost
    rec = Recorder(running=False, error=OSError(2, "not found"))
    launch_game({"launch_uri": STEAM_LINK, "exe_path": None},
                uri_opener=rec.opened.append, quiet=rec.quiet())
    assert rec.opened == [STEAM_LINK]


def test_steam_exe_not_found_falls_back_to_the_link():
    rec = Recorder(running=False, exe=None)
    launch_game({"launch_uri": STEAM_LINK, "exe_path": None},
                uri_opener=rec.opened.append, quiet=rec.quiet())
    assert rec.spawned == []
    assert rec.opened == [STEAM_LINK]


def test_the_tick_off_keeps_todays_link():
    rec = Recorder(running=False)
    launch_game({"launch_uri": STEAM_LINK, "exe_path": None},
                uri_opener=rec.opened.append, quiet=rec.quiet(enabled=False))
    assert rec.spawned == []
    assert rec.opened == [STEAM_LINK]


def test_only_steam_links_are_started_quietly():
    rec = Recorder(running=False)
    launch_game({"launch_uri": "battlenet://WTCG", "exe_path": None},
                uri_opener=rec.opened.append, quiet=rec.quiet())
    assert rec.spawned == []
    assert rec.opened == ["battlenet://WTCG"]


def test_the_real_steam_start_is_refused_in_tests(monkeypatch):
    # conftest makes the real start raise; a test that reaches it fails here
    with pytest.raises(AssertionError):
        launch_quiet._spawn_real(["steam.exe", "-silent"], "C:/Steam")
