import sys as _sys

from app.providers import gog

# these tests are about parsing what a launcher wrote; the install paths in
# them are made up, so the folder check (only_what_is_on_disk) is told they exist
ON_DISK = lambda path: True  # noqa: E731


def test_gog_registry_read_returns_empty_off_windows(monkeypatch):
    monkeypatch.setattr(gog.sys, "platform", "linux")
    monkeypatch.setitem(_sys.modules, "winreg", None)  # import winreg -> ImportError
    assert gog.read_gog_games_from_registry() == []


def test_detect_builds_games_from_registry_entries():
    reader = lambda: [
        {"key_name": "1900000004", "gameID": "1900000004",
         "gameName": "The Witcher 3", "path": "C:\\GOG\\Witcher3",
         "exe": "C:\\GOG\\Witcher3\\witcher3.exe"}]
    games = gog.GOGProvider(reader=reader, is_dir=ON_DISK).detect_installed()
    assert len(games) == 1
    g = games[0]
    assert g.provider_game_id == "1900000004"
    assert g.title == "The Witcher 3"
    assert g.install_dir == "C:\\GOG\\Witcher3"
    assert g.exe_path == "C:\\GOG\\Witcher3\\witcher3.exe"
    assert g.launch_uri is None  # DRM-free: direct exe


def test_prefers_launch_command_over_exe():
    reader = lambda: [{"gameID": "1", "gameName": "G", "path": "C:\\G",
                       "exe": "C:\\G\\g.exe",
                       "launchCommand": "C:\\G\\g.exe --opengl"}]
    games = gog.GOGProvider(reader=reader, is_dir=ON_DISK).detect_installed()
    assert games[0].exe_path == "C:\\G\\g.exe --opengl"


def test_falls_back_to_key_name_when_no_gameid():
    reader = lambda: [{"key_name": "42", "gameName": "G", "path": "C:\\G",
                       "exe": "C:\\G\\g.exe"}]
    games = gog.GOGProvider(reader=reader, is_dir=ON_DISK).detect_installed()
    assert games[0].provider_game_id == "42"


def test_skips_entries_without_name():
    reader = lambda: [{"gameID": "1", "path": "C:\\G"}]
    assert gog.GOGProvider(reader=reader, is_dir=ON_DISK).detect_installed() == []


def test_skips_dlc_and_component_entries(monkeypatch):
    """GOG registers DLC and components as their own keys, marked with
    `dependsOn` and carrying no exe. They became phantom library cards whose
    Play button errors out, and each claimed the base game's whole install
    size on the Free-up-space page (a real registry: Lantern Drift +
    'Ember Isles' + 'Modkit', all pointing at one 98 GB folder)."""
    reader = lambda: [
        {"gameID": "1900000001", "gameName": "Lantern Drift",
         "path": "D:\\GOG\\LanternDrift", "exe": "D:\\GOG\\LanternDrift\\bin\\ld.exe"},
        {"gameID": "1900000002", "gameName": "Lantern Drift: Ember Isles",
         "path": "D:\\GOG\\LanternDrift", "dependsOn": "1900000001"},
        {"gameID": "1900000003", "gameName": "Lantern Drift Modkit",
         "path": "D:\\GOG\\LanternDrift", "dependsOn": 1900000001},
    ]
    games = gog.GOGProvider(reader=reader, is_dir=ON_DISK).detect_installed()
    assert [g.title for g in games] == ["Lantern Drift"]


def test_registry_reader_asks_for_dependson(monkeypatch):
    """The skip above only works if the reader actually returns the field."""
    import inspect
    assert "dependsOn" in inspect.getsource(gog.read_gog_games_from_registry)


def test_gog_not_installed_returns_empty():
    assert gog.GOGProvider(reader=lambda: []).detect_installed() == []
