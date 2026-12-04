"""Game journal (additions round): timestamped per-game entries with a
kind ('left_off' | 'next' | 'idea' | 'note'), newest first, cascading with
the game. Routes validate kind/body and 404 unknown games/entries."""
import pytest

from app import db as _db
from app.db import games_repo, journal_repo
from app.server import create_app


def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


def test_add_list_delete_roundtrip(tmp_path):
    conn = _conn(tmp_path)
    games_repo.add_manual_game(conn, "Lantern Drift", "C:\\G\\ld.exe")
    gid = games_repo.list_games(conn)[0]["id"]
    e1 = journal_repo.add_entry(conn, gid, "left_off",
                                "Docked at Ember Isle — map in the chest.")
    e2 = journal_repo.add_entry(conn, gid, "next", "Craft 2 batteries.")
    entries = journal_repo.list_entries(conn, gid)
    assert [e["id"] for e in entries] == [e2["id"], e1["id"]]   # newest first
    assert entries[1]["kind"] == "left_off"
    assert entries[0]["created_at"]                              # timestamped
    assert journal_repo.delete_entry(conn, gid, e1["id"]) is True
    assert journal_repo.delete_entry(conn, gid, 999) is False
    assert len(journal_repo.list_entries(conn, gid)) == 1


def test_entries_cascade_with_the_game(tmp_path):
    conn = _conn(tmp_path)
    games_repo.add_manual_game(conn, "Lantern Drift", "C:\\G\\ld.exe")
    gid = games_repo.list_games(conn)[0]["id"]
    journal_repo.add_entry(conn, gid, "note", "hello")
    games_repo.delete_game(conn, gid)
    assert conn.execute("SELECT COUNT(*) c FROM journal").fetchone()["c"] == 0


@pytest.fixture()
def client(tmp_path):
    return create_app(tmp_path).test_client()


def _gid(client):
    exe = client.application.config["DATA_DIR"] / "g.exe"
    exe.write_bytes(b"MZ")
    return client.post("/api/games/manual",
                       json={"title": "Lantern Drift", "exe_path": str(exe)}).get_json()["id"]


def test_journal_routes(client):
    gid = _gid(client)
    r = client.post(f"/api/games/{gid}/journal",
                    json={"kind": "left_off", "body": "Docked at Ember Isle."})
    assert r.status_code == 201
    eid = r.get_json()["id"]
    client.post(f"/api/games/{gid}/journal", json={"body": "plain note"})  # kind optional
    entries = client.get(f"/api/games/{gid}/journal").get_json()
    assert len(entries) == 2 and entries[1]["id"] == eid
    assert entries[1]["kind"] == "left_off" and entries[0]["kind"] == "note"
    assert client.delete(f"/api/games/{gid}/journal/{eid}").get_json()["ok"] is True
    assert len(client.get(f"/api/games/{gid}/journal").get_json()) == 1


def test_journal_routes_validate(client):
    gid = _gid(client)
    assert client.post(f"/api/games/{gid}/journal",
                       json={"kind": "bogus", "body": "x"}).status_code == 400
    assert client.post(f"/api/games/{gid}/journal",
                       json={"kind": "note", "body": "  "}).status_code == 400
    assert client.post(f"/api/games/{gid}/journal",
                       json={"body": "y" * 3000}).status_code == 400
    assert client.post("/api/games/999/journal",
                       json={"body": "x"}).status_code == 404
    assert client.get("/api/games/999/journal").status_code == 404
    assert client.delete(f"/api/games/{gid}/journal/12345").status_code == 404
