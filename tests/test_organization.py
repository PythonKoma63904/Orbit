from app import db
from app.db import games_repo
from app.providers.base import DetectedGame


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def _game(conn, title="Alpha"):
    games_repo.add_detected_games(
        conn, "steam", [DetectedGame(title, title, "C:\\X",
                                     exe_path="C:\\X\\g.exe")])
    return [g for g in games_repo.list_games(conn) if g["title"] == title][0]["id"]


def test_migration_0010_columns_and_tables(tmp_path):
    conn = make_conn(tmp_path)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(games)")}
    assert {"completion_status", "notes", "sort_as"} <= cols
    tables = {r["name"] for r in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"user_collections", "user_collection_games"} <= tables


def test_completion_default_and_set(tmp_path):
    conn = make_conn(tmp_path)
    gid = _game(conn)
    assert games_repo.get_game(conn, gid)["completion_status"] == "unset"
    games_repo.set_completion(conn, gid, "playing")
    assert games_repo.get_game(conn, gid)["completion_status"] == "playing"


def test_favorite_default_and_toggle(tmp_path):
    conn = make_conn(tmp_path)
    gid = _game(conn)
    assert games_repo.get_game(conn, gid)["favorite"] == 0
    games_repo.set_favorite(conn, gid, True)
    assert games_repo.get_game(conn, gid)["favorite"] == 1
    games_repo.set_favorite(conn, gid, False)
    assert games_repo.get_game(conn, gid)["favorite"] == 0


def test_user_collections_membership(tmp_path):
    from app.db import collections_repo
    conn = make_conn(tmp_path)
    a, b = _game(conn, "Alpha"), _game(conn, "Beta")
    col = collections_repo.create_collection(conn, "Co-op night")
    collections_repo.add_games(conn, col["id"], [a, b])
    assert collections_repo.list_user_collections(conn)[0]["count"] == 2
    assert {g["title"] for g in collections_repo.games_in_user_collection(conn, col["id"])} == {"Alpha", "Beta"}
    collections_repo.remove_games(conn, col["id"], [b])
    assert [c["name"] for c in collections_repo.collections_for_game(conn, a)] == ["Co-op night"]
    assert collections_repo.collections_for_game(conn, b) == []
    assert collections_repo.delete_collection(conn, col["id"]) is True
    assert collections_repo.list_user_collections(conn) == []


def test_notes_set(tmp_path):
    conn = make_conn(tmp_path)
    gid = _game(conn)
    assert games_repo.get_game(conn, gid)["notes"] == ""
    games_repo.set_notes(conn, gid, "left off at the swamp")
    assert games_repo.get_game(conn, gid)["notes"] == "left off at the swamp"


def test_sort_as_overrides_order(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.add_detected_games(conn, "steam", [
        DetectedGame("a", "Alpha", "C:\\A", exe_path="C:\\A\\a.exe"),
        DetectedGame("z", "Zelda", "C:\\Z", exe_path="C:\\Z\\z.exe"),
    ])
    zid = [g for g in games_repo.list_games(conn) if g["title"] == "Zelda"][0]["id"]
    games_repo.set_sort_as(conn, zid, "AAA Zelda")
    assert [g["title"] for g in games_repo.list_games(conn)][0] == "Zelda"
    games_repo.set_sort_as(conn, zid, "")  # clear -> back to default order
    assert [g["title"] for g in games_repo.list_games(conn)][0] == "Alpha"


def test_delete_by_provider(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.add_detected_games(conn, "folder-x", [
        DetectedGame("a", "A", "C:\\A", exe_path="C:\\A\\a.exe")])
    games_repo.add_detected_games(conn, "steam", [
        DetectedGame("b", "B", "C:\\B", exe_path="C:\\B\\b.exe")])
    assert games_repo.delete_by_provider(conn, "folder-x") == 1
    assert {g["title"] for g in games_repo.list_games(conn)} == {"B"}
