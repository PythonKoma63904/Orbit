import sys as _sys

from app.providers import battlenet as bn

# these tests are about parsing what a launcher wrote; the install paths in
# them are made up, so the folder check (only_what_is_on_disk) is told they exist
ON_DISK = lambda path: True  # noqa: E731


def test_battlenet_entries_empty_off_windows(monkeypatch):
    monkeypatch.setattr(bn.sys, "platform", "linux")
    monkeypatch.setitem(_sys.modules, "winreg", None)  # import winreg -> ImportError
    assert bn.read_blizzard_uninstall_entries() == []


def test_code_for_matches_known_titles():
    assert bn.code_for("Overwatch") == "pro"
    assert bn.code_for("World of Warcraft") == "wow"
    assert bn.code_for("Diablo IV") == "fen"


def test_code_for_unknown_returns_none():
    assert bn.code_for("Some Random Game") is None


def test_detect_known_game_gets_code_and_uri():
    reader = lambda: [{"key_name": "Overwatch",
                       "display_name": "Overwatch",
                       "install_location": "C:\\Games\\Overwatch"}]
    games = bn.BattleNetProvider(reader=reader, is_dir=ON_DISK).detect_installed()
    assert len(games) == 1
    g = games[0]
    assert g.provider_game_id == "pro"
    assert g.title == "Overwatch"
    assert g.install_dir == "C:\\Games\\Overwatch"
    assert g.launch_uri == "battlenet://Pro"


def test_detect_unknown_blizzard_game_uses_key_name_and_finds_its_exe():
    """No product code = no launch URI, which used to ship a Play button that
    could only error (seen on a real library). Fall back to the
    game's own exe like a scanned folder does."""
    reader = lambda: [{"key_name": "Mystery",
                       "display_name": "Mystery Blizzard Game",
                       "install_location": "C:\\Games\\Mystery"}]
    g = bn.BattleNetProvider(
        reader=reader, is_dir=ON_DISK,
        find_exe=lambda loc: f"{loc}\\mystery.exe").detect_installed()[0]
    assert g.provider_game_id == "Mystery"
    assert g.title == "Mystery Blizzard Game"
    assert g.launch_uri is None
    assert g.exe_path == "C:\\Games\\Mystery\\mystery.exe"


def test_the_battlenet_launcher_is_not_a_game():
    """A real library had a card called "Battle.net" — the client's own uninstall
    entry is published by Blizzard like any game."""
    reader = lambda: [{"key_name": "Battle.net", "display_name": "Battle.net",
                       "install_location": "C:\\Apps\\Battle.net"},
                      {"key_name": "Overwatch", "display_name": "Overwatch",
                       "install_location": "C:\\Games\\Overwatch"}]
    games = bn.BattleNetProvider(reader=reader, is_dir=ON_DISK,
                                 find_exe=lambda loc: None).detect_installed()
    assert [g.title for g in games] == ["Overwatch"]


def test_skips_entries_without_display_name():
    reader = lambda: [{"key_name": "x", "install_location": "C:\\x"}]
    assert bn.BattleNetProvider(reader=reader, is_dir=ON_DISK).detect_installed() == []


def test_battlenet_not_installed_returns_empty():
    assert bn.BattleNetProvider(reader=lambda: []).detect_installed() == []
