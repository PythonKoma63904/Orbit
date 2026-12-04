import sys as _sys

from app.providers import xbox

# these tests are about parsing what a launcher wrote; the install paths in
# them are made up, so the folder check (only_what_is_on_disk) is told they exist
ON_DISK = lambda path: True  # noqa: E731


def test_xbox_packages_empty_off_windows(monkeypatch):
    monkeypatch.setattr(xbox.sys, "platform", "linux")
    monkeypatch.setitem(_sys.modules, "winreg", None)  # import winreg -> ImportError
    assert xbox.list_xbox_game_packages() == []


def test_detect_builds_games_with_shell_launch_uri():
    lister = lambda: [{
        "name": "Forza Horizon 5", "package_id": "Microsoft.624F8B84B80_8wekyb",
        "install_location": "C:\\XboxGames\\Forza",
        "aumid": "Microsoft.624F8B84B80_8wekyb3d8bbwe!App"}]
    games = xbox.XboxProvider(lister=lister, is_dir=ON_DISK).detect_installed()
    assert len(games) == 1
    g = games[0]
    assert g.provider_game_id == "Microsoft.624F8B84B80_8wekyb"
    assert g.title == "Forza Horizon 5"
    assert g.install_dir == "C:\\XboxGames\\Forza"
    assert g.launch_uri == "shell:AppsFolder\\Microsoft.624F8B84B80_8wekyb3d8bbwe!App"


def test_skips_packages_missing_name_or_id():
    lister = lambda: [{"package_id": "", "name": "x", "aumid": "y!App"},
                      {"package_id": "z", "name": None, "aumid": "y!App"}]
    assert xbox.XboxProvider(lister=lister, is_dir=ON_DISK).detect_installed() == []


def test_xbox_not_installed_returns_empty():
    assert xbox.XboxProvider(lister=lambda: []).detect_installed() == []
