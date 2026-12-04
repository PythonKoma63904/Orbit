import sys as _sys

from app.providers import ubisoft as ubi

# these tests are about parsing what a launcher wrote; the install paths in
# them are made up, so the folder check (only_what_is_on_disk) is told they exist
ON_DISK = lambda path: True  # noqa: E731


def test_ubisoft_installs_empty_off_windows(monkeypatch):
    monkeypatch.setattr(ubi.sys, "platform", "linux")
    monkeypatch.setitem(_sys.modules, "winreg", None)  # import winreg -> ImportError
    assert ubi.read_ubisoft_installs() == []


def test_title_from_install_dir():
    assert ubi.title_from_dir(
        "C:/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/games/Anno 1800/"
    ) == "Anno 1800"
    assert ubi.title_from_dir("D:\\Games\\Far Cry 6\\") == "Far Cry 6"
    assert ubi.title_from_dir("") is None
    assert ubi.title_from_dir(None) is None


def test_detect_installed_builds_title_uri_and_clean_dir():
    reader = lambda: [{
        "game_id": "1234",
        "install_dir": "C:/Program Files (x86)/Ubisoft/Ubisoft Game Launcher/games/Anno 1800/",
    }]
    games = ubi.UbisoftProvider(reader=reader, is_dir=ON_DISK).detect_installed()
    assert len(games) == 1
    g = games[0]
    assert g.provider_game_id == "1234"
    assert g.title == "Anno 1800"
    assert g.launch_uri == "uplay://launch/1234/0"
    # forward slashes + trailing slash normalised to a plain Windows path
    assert g.install_dir == \
        "C:\\Program Files (x86)\\Ubisoft\\Ubisoft Game Launcher\\games\\Anno 1800"


def test_detect_falls_back_to_id_when_no_install_dir():
    reader = lambda: [{"game_id": "999", "install_dir": None}]
    g = ubi.UbisoftProvider(reader=reader, is_dir=ON_DISK).detect_installed()[0]
    assert g.title == "Ubisoft game 999"
    assert g.install_dir is None
    assert g.launch_uri == "uplay://launch/999/0"


def test_detect_dedupes_and_skips_blank_ids():
    reader = lambda: [
        {"game_id": "5", "install_dir": "C:/g/Rayman/"},
        {"game_id": "5", "install_dir": "C:/g/Rayman/"},   # dup from the 2nd hive
        {"game_id": "", "install_dir": "C:/g/Nope/"},      # no id -> skipped
    ]
    games = ubi.UbisoftProvider(reader=reader, is_dir=ON_DISK).detect_installed()
    assert [g.provider_game_id for g in games] == ["5"]


def test_ubisoft_not_installed_returns_empty():
    assert ubi.UbisoftProvider(reader=lambda: []).detect_installed() == []
