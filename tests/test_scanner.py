from pathlib import Path

from app import scanner


def _mk(tmp_path, rel, size=2000):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * size)
    return p


def test_id_is_stable_and_path_normalized():
    a = scanner.source_id_for_path("C:\\Games")
    b = scanner.source_id_for_path("c:/games/")  # different case / slash / trailing
    assert a == b
    assert a.startswith("folder-") and len(a) == len("folder-") + 8


def test_default_name_is_last_segment():
    assert scanner.default_name_for_path("C:\\Games\\RPGs") == "RPGs"


def test_clean_title_humanizes_and_strips_version():
    assert scanner.clean_title("Hollow_Knight") == "Hollow Knight"
    assert scanner.clean_title("Stardew.Valley") == "Stardew Valley"
    assert scanner.clean_title("Celeste v1.4.0") == "Celeste"


def test_clean_title_strips_scene_tags():
    # invented folder names, one per tag shape
    cases = {
        "Star.Harbor.v1.0.9.CODEX": "Star Harbor",
        "Paper.Lanterns.FitGirl.Repack": "Paper Lanterns",
        "Copper.Mines.2.v1.0.2": "Copper Mines 2",
        "Neon Drift 2077 v2.31 SKIDROW": "Neon Drift 2077",
        "Iron Vale Build 12345678": "Iron Vale",
        "Knights are Coming! Rock & Road B12345678": "Knights are Coming! Rock & Road",
        "XY9.Update.v364.933.TENOKE": "XY9",
        "Tea.With.Your.Friends.v1.0.4.example.com": "Tea With Your Friends",
    }
    for raw, expect in cases.items():
        assert scanner.clean_title(raw) == expect, raw


def test_clean_title_keeps_name_starting_with_marker_word():
    # the first token is never junk, so a real name survives
    assert scanner.clean_title("Build.A.Bridge") == "Build A Bridge"


def test_protocolselector_exe_ignored(tmp_path):
    _mk(tmp_path, "RallyH6/rallyprotocolselector.exe", size=9000)
    _mk(tmp_path, "RallyH6/rallyhorizon6.exe", size=1000)
    games = scanner.scan_root(str(tmp_path))
    assert Path(games[0].exe_path).name == "rallyhorizon6.exe"


def test_each_subfolder_is_one_game(tmp_path):
    _mk(tmp_path, "Hollow Knight/hollow_knight.exe")
    _mk(tmp_path, "Hades/Hades.exe")
    games = scanner.scan_root(str(tmp_path))
    by_title = {g.title: g for g in games}
    assert set(by_title) == {"Hollow Knight", "Hades"}
    assert by_title["Hades"].launch_uri is None
    assert Path(by_title["Hades"].exe_path).name == "Hades.exe"
    assert by_title["Hades"].install_dir == str(tmp_path / "Hades")


def test_nested_exe_is_found(tmp_path):
    _mk(tmp_path, "Cyberpunk 2077/bin/x64/Cyberpunk2077.exe")
    games = scanner.scan_root(str(tmp_path))
    assert len(games) == 1
    assert games[0].title == "Cyberpunk 2077"
    assert Path(games[0].exe_path).name == "Cyberpunk2077.exe"


def test_blacklisted_exes_ignored(tmp_path):
    _mk(tmp_path, "Witcher 3/unins000.exe")
    _mk(tmp_path, "Witcher 3/vcredist_x64.exe")
    _mk(tmp_path, "Witcher 3/witcher3.exe")
    games = scanner.scan_root(str(tmp_path))
    assert Path(games[0].exe_path).name == "witcher3.exe"


def test_subfolder_with_no_exe_is_skipped(tmp_path):
    (tmp_path / "Savegames").mkdir()
    (tmp_path / "Savegames" / "save.dat").write_text("x")
    assert scanner.scan_root(str(tmp_path)) == []


def test_exe_score_prefers_name_match_then_size(tmp_path):
    _mk(tmp_path, "Doom/launcher.exe", size=9000)   # bigger but unrelated name
    _mk(tmp_path, "Doom/Doom.exe", size=1000)        # name matches folder
    games = scanner.scan_root(str(tmp_path))
    assert Path(games[0].exe_path).name == "Doom.exe"


def test_skip_under_excludes_launcher_dirs(tmp_path):
    _mk(tmp_path, "common/Portal 2/portal2.exe")
    skip = [str(tmp_path / "common")]
    assert scanner.scan_root(str(tmp_path / "common"), skip_under=skip) == []


def test_reparse_predicate_skips_links(tmp_path):
    _mk(tmp_path, "Linked/game.exe")
    games = scanner.scan_root(
        str(tmp_path), is_reparse=lambda p: Path(p).name == "Linked")
    assert games == []


def test_missing_root_returns_empty(tmp_path):
    assert scanner.scan_root(str(tmp_path / "nope")) == []
