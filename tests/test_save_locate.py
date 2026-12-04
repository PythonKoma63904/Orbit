"""Auto-detected save folders (round 2): parse PCGW save templates,
expand the path placeholders, keep only folders that exist. Fetch injected —
no network."""
from pathlib import Path

from app import save_locate


WIKITEXT = r"""
{{Game data|
{{Game data/saves|Windows|{{p|game}}\Saves\}}
{{Game data/saves|Windows|{{p|userprofile\Documents}}\My Games\Foo\{{p|uid}}\}}
{{Game data/saves|OS X|{{p|osxhome}}/Library/Foo}}
}}
"""


def test_parse_pulls_only_windows_rows():
    rows = save_locate.parse_save_templates(WIKITEXT)
    assert len(rows) == 2
    assert rows[0].startswith("{{p|game}}")


def test_expand_fills_placeholders(tmp_path):
    got = save_locate.expand_path(r"{{p|game}}\Saves\ ",
                                  install_dir=str(tmp_path))
    assert got == str(tmp_path) + "\\Saves\\"
    docs = save_locate.expand_path(
        r"{{p|userprofile\Documents}}\My Games\Foo\{{p|uid}}\ ")
    assert docs.startswith(str(Path.home() / "Documents"))
    assert "*" in docs                        # uid becomes a wildcard
    # non-Windows / unrooted rows are dropped
    assert save_locate.expand_path("{{p|osxhome}}/Library/Foo") is None
    assert save_locate.expand_path("") is None


def test_existing_dirs_globs_and_filters(tmp_path):
    (tmp_path / "Saves").mkdir()
    (tmp_path / "u1" / "remote").mkdir(parents=True)
    (tmp_path / "u2" / "remote").mkdir(parents=True)
    assert save_locate.existing_dirs(str(tmp_path / "Saves")) == \
        [str(tmp_path / "Saves")]
    assert save_locate.existing_dirs(str(tmp_path / "nope")) == []
    hits = save_locate.existing_dirs(str(tmp_path / "*" / "remote"))
    assert len(hits) == 2


def test_candidates_end_to_end(tmp_path):
    save_locate.reset_cache()
    (tmp_path / "Saves").mkdir()
    payload = {"parse": {"wikitext": {"*":
        r"{{Game data/saves|Windows|{{p|game}}\Saves\}}"}}}
    got = save_locate.candidates(page="Foo", install_dir=str(tmp_path),
                                 get=lambda url: payload)
    assert got == [str(tmp_path / "Saves")]
    # errors -> honest empty
    save_locate.reset_cache()
    assert save_locate.candidates(
        page="Foo", get=lambda url: (_ for _ in ()).throw(OSError)) == []


def test_save_candidates_route_injectable(tmp_path):
    from app.server import create_app
    from app.db import games_repo
    from app import db as _db
    app = create_app(tmp_path)
    conn = _db.connect(app.config["DB_PATH"])
    from app.providers.base import DetectedGame
    games_repo.upsert_detected(conn, "steam",
                               [DetectedGame("620", "Portal 2", "C:\\X")])
    gid = games_repo.list_games(conn)[0]["id"]
    conn.close()
    app.config["SAVE_CANDIDATES_FETCHER"] = lambda game: ["C:\\found"]
    res = app.test_client().get(f"/api/games/{gid}/save-candidates").get_json()
    assert res == {"candidates": ["C:\\found"]}
    assert app.test_client().get(
        "/api/games/999/save-candidates").status_code == 404
