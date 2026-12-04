from app import db
from app.db import games_repo, tags_repo
from app.providers.base import DetectedGame


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def _game(conn, title):
    games_repo.add_detected_games(
        conn, "steam", [DetectedGame(title, title, "C:\\X",
                                     exe_path="C:\\X\\g.exe")])
    return [g for g in games_repo.list_games(conn) if g["title"] == title][0]["id"]


def test_create_list_update_delete_tag(tmp_path):
    conn = make_conn(tmp_path)
    tag = tags_repo.create_tag(conn, "RPG", "#8b5cf6")
    assert tag["id"] and tag["name"] == "RPG" and tag["color"] == "#8b5cf6"

    listed = tags_repo.list_tags(conn)
    assert len(listed) == 1 and listed[0]["count"] == 0

    tags_repo.update_tag(conn, tag["id"], {"name": "Role-playing", "color": "#22c55e"})
    got = tags_repo.get_tag(conn, tag["id"])
    assert got["name"] == "Role-playing" and got["color"] == "#22c55e"

    assert tags_repo.delete_tag(conn, tag["id"]) is True
    assert tags_repo.list_tags(conn) == []
    assert tags_repo.delete_tag(conn, 999) is False


def test_assign_and_filter_tags(tmp_path):
    conn = make_conn(tmp_path)
    rpg = tags_repo.create_tag(conn, "RPG", "#8b5cf6")
    coop = tags_repo.create_tag(conn, "Co-op", "#22c55e")
    a, b = _game(conn, "Alpha"), _game(conn, "Beta")

    tags_repo.set_game_tags(conn, a, [rpg["id"], coop["id"]])
    assert {t["name"] for t in tags_repo.tags_for_game(conn, a)} == {"RPG", "Co-op"}

    # set replaces the whole set
    tags_repo.set_game_tags(conn, a, [rpg["id"]])
    assert {t["name"] for t in tags_repo.tags_for_game(conn, a)} == {"RPG"}

    # bulk add / remove
    tags_repo.add_tag_to_games(conn, coop["id"], [a, b])
    counts = {t["name"]: t["count"] for t in tags_repo.list_tags(conn)}
    assert counts["Co-op"] == 2
    tags_repo.remove_tag_from_games(conn, coop["id"], [b])
    assert {t["name"] for t in tags_repo.tags_for_game(conn, b)} == set()


def test_list_games_includes_tag_ids(tmp_path):
    conn = make_conn(tmp_path)
    rpg = tags_repo.create_tag(conn, "RPG", "#8b5cf6")
    a = _game(conn, "Alpha")
    _game(conn, "Beta")
    tags_repo.set_game_tags(conn, a, [rpg["id"]])
    by_title = {g["title"]: g for g in games_repo.list_games(conn)}
    assert by_title["Alpha"]["tag_ids"] == [rpg["id"]]
    assert by_title["Beta"]["tag_ids"] == []
