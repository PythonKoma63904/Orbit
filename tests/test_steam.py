import sys as _sys
from pathlib import Path

from app.providers import steam


def test_steam_registry_read_returns_none_off_windows(monkeypatch):
    monkeypatch.setattr(steam.sys, "platform", "linux")
    monkeypatch.setitem(_sys.modules, "winreg", None)  # import winreg -> ImportError
    assert steam.read_steam_root_from_registry() is None

LIBRARYFOLDERS = '''"libraryfolders"
{
\t"0"
\t{
\t\t"path"\t\t"C:\\\\Program Files (x86)\\\\Steam"
\t\t"label"\t\t""
\t}
\t"1"
\t{
\t\t"path"\t\t"D:\\\\SteamLibrary"
\t}
}'''

MANIFEST_PORTAL2 = '''"AppState"
{
\t"appid"\t\t"620"
\t"name"\t\t"Portal 2"
\t"StateFlags"\t\t"4"
\t"installdir"\t\t"Portal 2"
\t"LastUpdated"\t\t"1765720000"
}'''

MANIFEST_DOWNLOADING = '''"AppState"
{
\t"appid"\t\t"413150"
\t"name"\t\t"Stardew Valley"
\t"StateFlags"\t\t"1026"
\t"installdir"\t\t"Stardew Valley"
}'''


def test_parse_library_folders_extracts_all_paths():
    paths = steam.parse_library_folders(LIBRARYFOLDERS)
    assert paths == [Path("C:/Program Files (x86)/Steam"),
                     Path("D:/SteamLibrary")]


def test_parse_app_manifest_reads_fields():
    info = steam.parse_app_manifest(MANIFEST_PORTAL2)
    assert info == {"appid": "620", "name": "Portal 2",
                    "installdir": "Portal 2", "state_flags": 4,
                    "last_updated": "2025-12-14T13:46:40+00:00"}


def test_parse_app_manifest_without_lastupdated():
    info = steam.parse_app_manifest(MANIFEST_DOWNLOADING)
    assert info["last_updated"] is None


def test_parse_app_manifest_garbage_returns_none():
    assert steam.parse_app_manifest('"NotAppState" { }') is None


MANIFEST_REDIST = '''"AppState"
{
\t"appid"\t\t"228980"
\t"name"\t\t"Steamworks Common Redistributables"
\t"StateFlags"\t\t"4"
\t"installdir"\t\t"Steamworks Shared"
}'''


def make_steam_tree(tmp_path):
    """A minimal but structurally real Steam install in a temp dir."""
    steam_root = tmp_path / "Steam"
    steamapps = steam_root / "steamapps"
    (steamapps / "common" / "Portal 2").mkdir(parents=True)
    escaped = str(steam_root).replace("\\", "\\\\")
    lib_vdf = ('"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"'
               + escaped + '"\n\t}\n}')
    (steamapps / "libraryfolders.vdf").write_text(lib_vdf, encoding="utf-8")
    (steamapps / "appmanifest_620.acf").write_text(
        MANIFEST_PORTAL2, encoding="utf-8")
    return steam_root


def test_detect_installed_builds_games(tmp_path):
    root = make_steam_tree(tmp_path)
    provider = steam.SteamProvider(steam_root_finder=lambda: root)
    games = provider.detect_installed()
    assert len(games) == 1
    game = games[0]
    assert game.provider_game_id == "620"
    assert game.title == "Portal 2"
    assert game.launch_uri == "steam://rungameid/620"
    assert game.install_dir.endswith("Portal 2")


def test_steam_not_installed_returns_empty():
    provider = steam.SteamProvider(steam_root_finder=lambda: None)
    assert provider.detect_installed() == []


def test_blacklisted_and_incomplete_apps_skipped(tmp_path):
    root = make_steam_tree(tmp_path)
    steamapps = root / "steamapps"
    (steamapps / "appmanifest_228980.acf").write_text(
        MANIFEST_REDIST, encoding="utf-8")
    (steamapps / "appmanifest_413150.acf").write_text(
        MANIFEST_DOWNLOADING, encoding="utf-8")
    provider = steam.SteamProvider(steam_root_finder=lambda: root)
    games = provider.detect_installed()
    assert [g.provider_game_id for g in games] == ["620"]


def test_broken_manifest_does_not_kill_detection(tmp_path):
    root = make_steam_tree(tmp_path)
    (root / "steamapps" / "appmanifest_999.acf").write_text(
        "{{{not vdf", encoding="utf-8")
    provider = steam.SteamProvider(steam_root_finder=lambda: root)
    assert len(provider.detect_installed()) == 1


def test_steam_present_but_unreadable_raises(tmp_path):
    import pytest
    from app.providers.base import ProviderError
    empty_root = tmp_path / "Steam"
    empty_root.mkdir()
    provider = steam.SteamProvider(steam_root_finder=lambda: empty_root)
    with pytest.raises(ProviderError):
        provider.detect_installed()
