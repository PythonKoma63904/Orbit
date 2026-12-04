"""A detector reports what is on the disk — not what a launcher forgot to forget.

On a real PC (2026-10-27, read-only): GOG's registry still named one game and
Battle.net's uninstall list another, and neither folder existed. Both came
back from `detect_installed()` as installed games — GOG's with an exe path that
cannot run, Battle.net's with no exe and no launch URI at all — so the Library
showed two cards whose Play button could only error.

The way out is the sweep that already exists: a game the detector stops
reporting becomes `installed = 0` and is never deleted, so it
keeps its playtime and returns by itself when the folder does.
"""
import json
import os

from app import db
from app.db import games_repo
from app.providers import battlenet, epic, gog, ubisoft, xbox
from app.providers.base import DetectedGame


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


# --- the helper -----------------------------------------------------------------

def test_the_helper_drops_a_missing_folder_and_keeps_the_rest(tmp_path):
    from app.providers.base import only_what_is_on_disk
    here = tmp_path / "Here"
    here.mkdir()
    games = [DetectedGame("1", "Here", str(here)),
             DetectedGame("2", "Gone", str(tmp_path / "Gone")),
             DetectedGame("3", "Nowhere to look", None)]
    kept = only_what_is_on_disk(games)
    assert [g.provider_game_id for g in kept] == ["1", "3"]


def test_the_helper_asks_the_injected_check_not_the_disk():
    from app.providers.base import only_what_is_on_disk
    asked = []

    def is_dir(path):
        asked.append(path)
        return path == "X:\\yes"

    kept = only_what_is_on_disk([DetectedGame("1", "a", "X:\\yes"),
                                 DetectedGame("2", "b", "X:\\no")], is_dir=is_dir)
    assert [g.title for g in kept] == ["a"]
    assert asked == ["X:\\yes", "X:\\no"]


# --- every launcher-backed detector uses it (real folders, no injection) ----------

def test_gog_omits_a_game_whose_folder_is_gone(tmp_path):
    cyberpunk = tmp_path / "Cyberpunk 2077"
    cyberpunk.mkdir()
    reader = lambda: [
        {"gameID": "1", "gameName": "Cyberpunk 2077", "path": str(cyberpunk),
         "launchCommand": str(cyberpunk / "prelauncher.exe") + " "},
        {"gameID": "2", "gameName": "Pocket Comet", "path": str(tmp_path / "Pocket Comet"),
         "launchCommand": str(tmp_path / "Pocket Comet" / "PocketComet.exe") + " "}]
    games = gog.GOGProvider(reader=reader).detect_installed()
    assert [g.title for g in games] == ["Cyberpunk 2077"]


def test_gog_launch_command_loses_the_trailing_space_gog_writes():
    """A real registry: "...\\prelauncher.exe " — a space that is not part of
    any file name and was stored in the row verbatim."""
    reader = lambda: [{"gameID": "1", "gameName": "G", "path": "C:\\G",
                       "launchCommand": "C:\\G\\g.exe "}]
    g = gog.GOGProvider(reader=reader, is_dir=lambda p: True).detect_installed()[0]
    assert g.exe_path == "C:\\G\\g.exe"


def test_gog_without_any_exe_stores_none_not_an_empty_string():
    reader = lambda: [{"gameID": "1", "gameName": "G", "path": "C:\\G"}]
    g = gog.GOGProvider(reader=reader, is_dir=lambda p: True).detect_installed()[0]
    assert g.exe_path is None


def test_battlenet_omits_a_game_whose_folder_is_gone(tmp_path):
    reader = lambda: [
        {"key_name": "Clockwork Captain", "display_name": "Clockwork Captain",
         "install_location": str(tmp_path / "Clockwork Captain")},
        {"key_name": "Overwatch", "display_name": "Overwatch",
         "install_location": str(tmp_path)}]
    games = battlenet.BattleNetProvider(reader=reader).detect_installed()
    assert [g.title for g in games] == ["Overwatch"]


def test_epic_omits_a_manifest_whose_folder_is_gone(tmp_path):
    manifests = tmp_path / "Manifests"
    manifests.mkdir()
    there = tmp_path / "Skyward"
    there.mkdir()
    for name, folder in (("skyward", there), ("ghost", tmp_path / "Ghost")):
        (manifests / f"{name}.item").write_text(json.dumps({
            "AppName": name, "DisplayName": name.title(),
            "InstallLocation": str(folder)}), encoding="utf-8")
    games = epic.EpicProvider(manifest_dir=manifests).detect_installed()
    assert [g.provider_game_id for g in games] == ["skyward"]


def test_ubisoft_omits_an_install_whose_folder_is_gone(tmp_path):
    there = tmp_path / "Anno 1800"
    there.mkdir()
    reader = lambda: [
        {"game_id": "1", "install_dir": str(there).replace("\\", "/") + "/"},
        {"game_id": "2", "install_dir": str(tmp_path / "Far Cry").replace("\\", "/") + "/"},
        {"game_id": "3", "install_dir": None}]          # nothing to check: kept
    games = ubisoft.UbisoftProvider(reader=reader).detect_installed()
    assert [g.provider_game_id for g in games] == ["1", "3"]


def test_xbox_omits_a_package_whose_folder_is_gone(tmp_path):
    there = tmp_path / "Forza"
    there.mkdir()
    lister = lambda: [
        {"name": "Forza", "package_id": "a", "install_location": str(there),
         "aumid": "a!App"},
        {"name": "Ghost", "package_id": "b",
         "install_location": str(tmp_path / "Ghost"), "aumid": "b!App"}]
    games = xbox.XboxProvider(lister=lister).detect_installed()
    assert [g.title for g in games] == ["Forza"]


# --- ...and the sweep does the rest ------------------------------------

def test_a_game_whose_folder_goes_is_flagged_not_deleted_and_comes_back(tmp_path):
    conn = make_conn(tmp_path)
    folder = tmp_path / "Clockwork Captain"
    folder.mkdir()
    reader = lambda: [{"key_name": "Clockwork Captain",
                       "display_name": "Clockwork Captain",
                       "install_location": str(folder)}]
    provider = battlenet.BattleNetProvider(reader=reader,
                                           find_exe=lambda f: None)

    games_repo.upsert_detected(conn, "battlenet", provider.detect_installed())
    games_repo.record_session(conn, 1, "2026-01-01T00:00:00+00:00",
                              "2026-01-01T02:00:00+00:00", 7200)
    os.rmdir(folder)

    result = games_repo.upsert_detected(conn, "battlenet", provider.detect_installed())

    assert result["missing"] == 1
    row = dict(conn.execute("SELECT * FROM games WHERE id = 1").fetchone())
    assert row["installed"] == 0
    assert row["total_playtime_secs"] == 7200          # no playtime is lost

    folder.mkdir()                                     # the drive is back
    games_repo.upsert_detected(conn, "battlenet", provider.detect_installed())
    assert conn.execute("SELECT installed FROM games WHERE id = 1").fetchone()[0] == 1
    assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 1
