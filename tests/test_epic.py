from app.providers import epic

# these tests are about parsing what a launcher wrote; the install paths in
# them are made up, so the folder check (only_what_is_on_disk) is told they exist
ON_DISK = lambda path: True  # noqa: E731

ITEM_MANIFEST = """{
  "AppName": "Skyward",
  "DisplayName": "Skyward",
  "InstallLocation": "C:\\\\Games\\\\Skyward",
  "LaunchExecutable": "SkywardGame/Binaries/Win64/Skyward.exe",
  "CatalogNamespace": "sk",
  "CatalogItemId": "abc123"
}"""

ITEM_NO_CATALOG = """{
  "AppName": "Solitaire",
  "DisplayName": "Solitaire",
  "InstallLocation": "C:\\\\Games\\\\Solitaire"
}"""

ITEM_INCOMPLETE = """{
  "AppName": "Half",
  "DisplayName": "Half Installed",
  "InstallLocation": "C:\\\\Games\\\\Half",
  "bIsIncompleteInstall": true
}"""


def test_parse_manifest_reads_fields():
    info = epic.parse_manifest(ITEM_MANIFEST)
    assert info["app_name"] == "Skyward"
    assert info["display_name"] == "Skyward"
    assert info["install_location"] == "C:\\Games\\Skyward"
    assert info["namespace"] == "sk"
    assert info["catalog_item_id"] == "abc123"
    assert info["incomplete"] is False


def test_parse_manifest_missing_fields_returns_none():
    assert epic.parse_manifest('{"DisplayName": "x"}') is None


def test_build_launch_uri_with_catalog():
    info = epic.parse_manifest(ITEM_MANIFEST)
    assert epic.build_launch_uri(info) == (
        "com.epicgames.launcher://apps/sk%3Aabc123%3ASkyward"
        "?action=launch&silent=true")


def test_build_launch_uri_fallback_without_catalog():
    info = epic.parse_manifest(ITEM_NO_CATALOG)
    assert epic.build_launch_uri(info) == (
        "com.epicgames.launcher://apps/Solitaire?action=launch&silent=true")


def make_epic_tree(tmp_path):
    md = tmp_path / "Manifests"
    md.mkdir()
    (md / "skyward.item").write_text(ITEM_MANIFEST, encoding="utf-8")
    return md


def test_detect_installed_builds_games(tmp_path):
    md = make_epic_tree(tmp_path)
    games = epic.EpicProvider(manifest_dir=md, is_dir=ON_DISK).detect_installed()
    assert len(games) == 1
    assert games[0].provider_game_id == "Skyward"
    assert games[0].install_dir == "C:\\Games\\Skyward"
    assert games[0].launch_uri.startswith("com.epicgames.launcher://apps/sk%3A")


def test_epic_not_installed_returns_empty(tmp_path):
    assert epic.EpicProvider(manifest_dir=tmp_path / "nope").detect_installed() == []


def test_incomplete_install_skipped(tmp_path):
    md = make_epic_tree(tmp_path)
    (md / "half.item").write_text(ITEM_INCOMPLETE, encoding="utf-8")
    games = epic.EpicProvider(manifest_dir=md, is_dir=ON_DISK).detect_installed()
    assert [g.provider_game_id for g in games] == ["Skyward"]


def test_broken_manifest_does_not_kill_detection(tmp_path):
    md = make_epic_tree(tmp_path)
    (md / "broken.item").write_text("{not json", encoding="utf-8")
    assert len(epic.EpicProvider(manifest_dir=md, is_dir=ON_DISK).detect_installed()) == 1
