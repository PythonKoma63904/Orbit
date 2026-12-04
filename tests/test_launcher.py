import pytest

from app.launcher import GameLaunchError, launch_game


def test_uri_launch_uses_opener():
    opened = []
    launch_game({"launch_uri": "steam://rungameid/620", "exe_path": None},
                uri_opener=opened.append)
    assert opened == ["steam://rungameid/620"]


def test_direct_exe_spawns_with_install_dir_as_cwd(tmp_path):
    exe = tmp_path / "game" / "game.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    spawned = []
    launch_game({"launch_uri": None, "exe_path": str(exe)},
                process_spawner=lambda args, cwd: spawned.append((args, cwd)))
    assert spawned == [([str(exe)], str(exe.parent))]


def test_missing_exe_raises_relink_error():
    with pytest.raises(GameLaunchError, match="re-link"):
        launch_game({"launch_uri": None, "exe_path": "C:\\gone\\game.exe"})


def test_no_launch_target_raises():
    with pytest.raises(GameLaunchError):
        launch_game({"launch_uri": None, "exe_path": None})


def test_launch_args_appended(tmp_path):
    exe = tmp_path / "g" / "g.exe"
    exe.parent.mkdir()
    exe.write_bytes(b"MZ")
    spawned = []
    launch_game({"launch_uri": None, "exe_path": str(exe),
                 "launch_args": "-windowed -dx11"},
                process_spawner=lambda args, cwd: spawned.append((args, cwd)))
    assert spawned == [([str(exe), "-windowed", "-dx11"], str(exe.parent))]


def test_play_action_exe(tmp_path):
    cfg = tmp_path / "g" / "config.exe"
    cfg.parent.mkdir()
    cfg.write_bytes(b"MZ")
    spawned = []
    launch_game({"launch_uri": "steam://x", "exe_path": None},
                action={"name": "Config", "target": str(cfg), "args": "--setup"},
                process_spawner=lambda args, cwd: spawned.append((args, cwd)))
    assert spawned == [([str(cfg), "--setup"], str(cfg.parent))]


def test_riot_game_routes_through_riot_client(tmp_path):
    # a League install: the game exe under Riot Games\League of Legends\Game and
    # the bootstrapper under Riot Games\Riot Client. Launching the exe directly
    # errors, so launch_game must spawn the client with the product flags.
    root = tmp_path / "Riot Games"
    exe = root / "League of Legends" / "Game" / "League of Legends.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    client = root / "Riot Client" / "RiotClientServices.exe"
    client.parent.mkdir(parents=True)
    client.write_bytes(b"MZ")
    spawned = []
    launch_game({"launch_uri": None, "exe_path": str(exe)},
                process_spawner=lambda args, cwd: spawned.append((args, cwd)))
    assert spawned == [([str(client), "--launch-product=league_of_legends",
                         "--launch-patchline=live"], str(client.parent))]


def test_riot_game_without_client_raises_clear_error(tmp_path, monkeypatch):
    # neutralise the standard install fallbacks so the test box's own Riot
    # install (if any) can't satisfy the lookup — there's no client in tmp.
    monkeypatch.setattr("app.riot._default_client_roots", lambda: [])
    exe = tmp_path / "League of Legends" / "Game" / "League of Legends.exe"
    exe.parent.mkdir(parents=True)
    exe.write_bytes(b"MZ")
    with pytest.raises(GameLaunchError, match="Riot Client"):
        launch_game({"launch_uri": None, "exe_path": str(exe)},
                    process_spawner=lambda args, cwd: None)


def test_play_action_uri():
    opened = []
    launch_game({"launch_uri": None, "exe_path": None},
                action={"name": "Wiki", "target": "https://x", "is_uri": True},
                uri_opener=opened.append)
    assert opened == ["https://x"]


def test_default_uri_opener_is_open_external(monkeypatch):
    seen = []
    monkeypatch.setattr("app.launcher.open_external", lambda t: seen.append(t))
    launch_game({"launch_uri": "steam://rungameid/620", "exe_path": None})
    assert seen == ["steam://rungameid/620"]
