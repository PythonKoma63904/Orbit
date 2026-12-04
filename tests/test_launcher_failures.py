r"""Launching: Windows argument rules, plain-spoken failures, no double start.

Audit findings PS-05, PS-06 and PS-22 (repro `c_launch_args_and_opener_errors`):

* Per-game launch options were split with `shlex` in POSIX mode, which treats a
  backslash as an escape character: `-savedir D:\Saves\one` reached the game as
  `D:Savesone`. Windows has its own rules (`CommandLineToArgvW`) and they are
  the only ones a Windows program expects.
* A launch that failed for any reason but a missing file — no handler for
  `battlenet://` or `uplay://` (WinError 1155), a program that needs
  administrator rights (740), access denied — escaped as an `OSError` and
  became an HTTP 500 "INTERNAL SERVER ERROR" with nothing a user could read.
* A sidekick with an empty target was `Path("")` — a directory that exists —
  and started `Popen(["."])`; `close_sidekicks` promised a wait it never did;
  two quick clicks on Play started a direct-exe game twice.
"""
import ctypes
import subprocess
import sys

import pytest

from app import launcher
from app.launcher import GameLaunchError, LaunchGuard, _split_args, launch_game


# --- PS-05: the arguments --------------------------------------------------------------

def test_a_windows_path_in_the_options_keeps_its_backslashes():
    assert _split_args(r'-savedir D:\Saves\one -cfg "C:\My Games\a.ini" -x') == [
        "-savedir", r"D:\Saves\one", "-cfg", r"C:\My Games\a.ini", "-x"]


def test_nothing_in_means_nothing_out():
    assert _split_args(None) == [] and _split_args("") == [] and _split_args("  \t ") == []


def test_quotes_group_and_an_escaped_quote_is_literal():
    assert _split_args(r'-name "say \"hi\"" -x') == ["-name", 'say "hi"', "-x"]


def test_a_quote_after_an_even_run_of_backslashes_closes_the_argument():
    # "C:\dir\\" -> C:\dir\   (two backslashes are one; the quote closes)
    assert _split_args('"C:\\dir\\\\" -x') == ["C:\\dir\\", "-x"]


def test_an_empty_quoted_argument_is_an_argument():
    assert _split_args('a "" b') == ["a", "", "b"]


def test_an_unclosed_quote_takes_the_rest_instead_of_failing():
    assert _split_args('-cfg "C:\\My Games\\a.ini') == ["-cfg", "C:\\My Games\\a.ini"]


_ORACLE_CASES = [
    r'-savedir D:\Saves\one -cfg "C:\My Games\a.ini" -x',
    "-windowed -dx11",
    r'"C:\Program Files\x\y.cfg"',
    r'-name "say \"hi\"" -x',
    '"C:\\dir\\\\" -x',
    '"C:\\dir\\" -x',
    r'a\\b "c d\\" e',
    "  spaced   out  ",
    "-tab\tseparated\t-x",
    '""',
    'a "" b',
    r'-path="C:\My Games\x" -k',
    r'a\\\"b',
    r'a\\\\"b c" d',
    '-q "unfinished one',
    r"C:\no\spaces\here.exe /flag:value",
    '"a b"c "d"e f',
]


@pytest.mark.skipif(sys.platform != "win32", reason="the oracle is a Windows API")
@pytest.mark.parametrize("text", _ORACLE_CASES)
def test_the_splitter_agrees_with_commandlinetoargvw(text):
    """The real thing, as an oracle: what Windows itself would hand a program
    started with this command line. (argv[0] is parsed by different rules, so a
    dummy program name goes in front and comes off again.)"""
    shell32 = ctypes.WinDLL("shell32", use_last_error=True)
    shell32.CommandLineToArgvW.restype = ctypes.POINTER(ctypes.c_wchar_p)
    shell32.CommandLineToArgvW.argtypes = [ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_int)]
    kernel32 = ctypes.WinDLL("kernel32")
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    n = ctypes.c_int(0)
    argv = shell32.CommandLineToArgvW("x " + text, ctypes.byref(n))
    try:
        want = [argv[i] for i in range(1, n.value)]
    finally:
        kernel32.LocalFree(argv)
    assert _split_args(text) == want


# --- PS-06: a failed launch says why, in words ------------------------------------------

def _oserror(code, message="boom"):
    return OSError(code, message)


def test_no_handler_for_a_launcher_link_names_the_launcher():
    def opener(uri):
        raise _oserror(1155, "No application is associated with the specified file")
    with pytest.raises(GameLaunchError) as caught:
        launch_game({"launch_uri": "battlenet://WTCG"}, uri_opener=opener)
    assert "Battle.net" in str(caught.value)


@pytest.mark.parametrize("uri,launcher", [
    ("steam://rungameid/620", "Steam"),
    ("uplay://launch/1234/0", "Ubisoft Connect"),
    ("com.epicgames.launcher://apps/x?action=launch", "Epic"),
    ("goggalaxy://openGameView/1", "GOG Galaxy"),
    ("shell:AppsFolder\\Pkg!App", "Xbox"),
])
def test_every_launcher_link_failure_names_its_launcher(uri, launcher):
    def opener(target):
        raise _oserror(1155)
    with pytest.raises(GameLaunchError) as caught:
        launch_game({"launch_uri": uri}, uri_opener=opener)
    assert launcher in str(caught.value)


def test_a_bad_apps_folder_target_is_a_launch_error_not_a_500():
    def opener(target):
        raise FileNotFoundError(2, "The system cannot find the file specified")
    with pytest.raises(GameLaunchError):
        launch_game({"launch_uri": "shell:AppsFolder\\Gone!App"}, uri_opener=opener)


def test_access_denied_starting_an_exe_is_explained(tmp_path):
    exe = tmp_path / "g" / "g.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")

    def spawner(argv, cwd):
        raise PermissionError(13, "Access is denied")
    with pytest.raises(GameLaunchError) as caught:
        launch_game({"exe_path": str(exe)}, process_spawner=spawner)
    assert "g.exe" in str(caught.value) and "denied" in str(caught.value)


def test_an_exe_that_needs_administrator_rights_is_retried_through_the_shell(tmp_path):
    """CreateProcess refuses (WinError 740); ShellExecute is what shows the UAC
    prompt — so the launch goes round again that way, arguments and folder kept."""
    exe = tmp_path / "g" / "g.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    shell = []

    def spawner(argv, cwd):
        raise _oserror(740, "The requested operation requires elevation")

    def opener(target, **kw):
        shell.append((target, kw))
    launch_game({"exe_path": str(exe), "launch_args": '-windowed -cfg "C:\\My Games\\a.ini"'},
                uri_opener=opener, process_spawner=spawner)
    assert shell == [(str(exe), {"arguments": subprocess.list2cmdline(
        ["-windowed", "-cfg", "C:\\My Games\\a.ini"]), "cwd": str(exe.parent)})]


def test_declining_the_administrator_prompt_is_said_plainly(tmp_path):
    exe = tmp_path / "g.exe"
    exe.write_bytes(b"MZ")

    def spawner(argv, cwd):
        raise _oserror(740)

    def opener(target, **kw):
        raise _oserror(1223, "The operation was canceled by the user")
    with pytest.raises(GameLaunchError) as caught:
        launch_game({"exe_path": str(exe)}, uri_opener=opener, process_spawner=spawner)
    assert "cancel" in str(caught.value).lower()


def test_any_other_os_error_still_becomes_a_launch_error(tmp_path):
    exe = tmp_path / "g.exe"
    exe.write_bytes(b"MZ")

    def spawner(argv, cwd):
        raise _oserror(193, "%1 is not a valid Win32 application")
    with pytest.raises(GameLaunchError) as caught:
        launch_game({"exe_path": str(exe)}, process_spawner=spawner)
    assert "g.exe" in str(caught.value)


def test_a_failing_play_action_is_explained_too(tmp_path):
    cfg = tmp_path / "config.exe"
    cfg.write_bytes(b"MZ")

    def spawner(argv, cwd):
        raise PermissionError(13, "Access is denied")
    with pytest.raises(GameLaunchError):
        launch_game({"launch_uri": "steam://x"}, action={"target": str(cfg)},
                    process_spawner=spawner)

    def opener(target):
        raise _oserror(1155)
    with pytest.raises(GameLaunchError):
        launch_game({}, action={"target": "uplay://x", "is_uri": True}, uri_opener=opener)


def test_a_missing_exe_still_says_relink():
    with pytest.raises(GameLaunchError, match="re-link"):
        launch_game({"exe_path": "C:\\gone\\game.exe"})


# --- PS-22: sidekicks and the double click ------------------------------------------------

def test_an_empty_sidekick_target_starts_nothing():
    spawned = []
    game = {"id": 41, "sidekicks": '[{"name": "x", "target": ""},'
                                   ' {"name": "y", "target": "   "},'
                                   ' {"name": "z"}]'}
    assert launcher.start_sidekicks(
        game, process_spawner=lambda argv, cwd=None: spawned.append(argv),
        process_iter=lambda: []) == 0
    assert spawned == []


def test_closing_sidekicks_waits_for_them_to_go():
    events = []

    class Proc:
        def terminate(self):
            events.append("terminate")

        def wait(self, timeout=None):
            events.append("wait")

    launcher._SIDEKICKS[77] = [Proc(), Proc()]
    assert launcher.close_sidekicks(77) == 2
    assert events == ["terminate", "terminate", "wait", "wait"]


def test_a_sidekick_that_will_not_die_cannot_hold_up_the_session_end():
    class Stuck:
        def terminate(self):
            pass

        def wait(self, timeout=None):
            raise subprocess.TimeoutExpired("x", timeout)

    launcher._SIDEKICKS[78] = [Stuck()]
    assert launcher.close_sidekicks(78) == 1


def test_a_second_play_within_a_moment_is_the_first_one_again(tmp_path):
    exe = tmp_path / "g" / "g.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    spawned = []
    clock = [100.0]
    guard = LaunchGuard(window=3.0, clock=lambda: clock[0])
    game = {"id": 5, "exe_path": str(exe)}

    def go():
        return launch_game(game, process_spawner=lambda a, cwd: spawned.append(a),
                           guard=guard)
    assert go() is True
    clock[0] = 101.0
    assert go() is False                    # the double click
    clock[0] = 104.5
    assert go() is True                     # a real second launch, later
    assert len(spawned) == 2


def test_the_double_click_guard_is_per_game(tmp_path):
    exe = tmp_path / "g.exe"
    exe.write_bytes(b"MZ")
    spawned = []
    guard = LaunchGuard(window=3.0, clock=lambda: 1.0)
    for gid in (1, 2):
        assert launch_game({"id": gid, "exe_path": str(exe)}, guard=guard,
                           process_spawner=lambda a, cwd: spawned.append(a)) is True
    assert len(spawned) == 2


def test_a_launcher_link_is_never_held_back_by_the_guard():
    opened = []
    guard = LaunchGuard(window=3.0, clock=lambda: 1.0)
    for _ in range(2):
        launch_game({"id": 1, "launch_uri": "steam://rungameid/620"},
                    uri_opener=opened.append, guard=guard)
    assert len(opened) == 2


def test_a_launch_that_failed_does_not_count_as_started(tmp_path):
    exe = tmp_path / "g.exe"
    exe.write_bytes(b"MZ")
    guard = LaunchGuard(window=3.0, clock=lambda: 1.0)
    calls = []

    def spawner(argv, cwd):
        calls.append(1)
        if len(calls) == 1:
            raise PermissionError(13, "Access is denied")
    game = {"id": 3, "exe_path": str(exe)}
    with pytest.raises(GameLaunchError):
        launch_game(game, process_spawner=spawner, guard=guard)
    assert launch_game(game, process_spawner=spawner, guard=guard) is True


def test_launch_game_says_it_launched():
    assert launch_game({"launch_uri": "steam://rungameid/1"}, uri_opener=lambda u: None) is True


def test_a_spawn_that_blows_up_in_some_other_way_does_not_swallow_the_retry(tmp_path):
    exe = tmp_path / "g.exe"
    exe.write_bytes(b"MZ")
    guard = LaunchGuard(window=3.0, clock=lambda: 1.0)
    calls = []

    def spawner(argv, cwd):
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("not an OSError at all")
    game = {"id": 4, "exe_path": str(exe)}
    with pytest.raises(RuntimeError):
        launch_game(game, process_spawner=spawner, guard=guard)
    assert launch_game(game, process_spawner=spawner, guard=guard) is True
