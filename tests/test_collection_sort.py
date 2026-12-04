"""Per-collection sort (`idea-per-collection-sort`) — the column, the repo, the
route, and the one vocabulary shared with the frontend.

The migration is the part that can hurt: it runs on a real library with real
rows, so the tests below apply it to a POPULATED database that stops at the
previous version, and check the rows, the integrity and the foreign keys on
both sides of it — an empty-database migration test proves almost nothing.
"""
import pathlib
import re

import pytest

from app import db
from app.db import collections_repo
from app.server import create_app

JS = (pathlib.Path(__file__).resolve().parents[1]
      / "app" / "web" / "js" / "collection-derive.js")


def _migrate_to(conn, upto: int) -> None:
    """Apply migrations 0001..upto — an older library, as it really is on disk."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_meta (version INTEGER NOT NULL)")
    conn.execute("INSERT INTO schema_meta (version) VALUES (0)")
    for path in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        number = int(path.name.split("_")[0])
        if number <= upto:
            conn.executescript(path.read_text(encoding="utf-8"))
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("UPDATE schema_meta SET version = ?", (number,))
    conn.commit()


def _seed(conn):
    # Raw SQL, not games_repo: the database is at an OLDER schema here, and
    # today's writers expect today's (0030's game_id_floor, for one).
    conn.executemany(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " install_dir, exe_path, installed, added_at, updated_at)"
        " VALUES (?, ?, 'steam', ?, 'C:\\X', ?, 1, 'x', 'x')",
        [("Alpha", "alpha", "1", "C:\\X\\a.exe"),
         ("Beta", "beta", "2", "C:\\X\\b.exe")])
    conn.commit()
    ids = [r["id"] for r in conn.execute("SELECT id FROM games ORDER BY id")]
    col = collections_repo.create_collection(conn, "Co-op night")
    collections_repo.add_games(conn, col["id"], ids)
    return col["id"], ids


@pytest.fixture
def conn(tmp_path):
    c = db.connect(tmp_path / "t.db")
    db.migrate(c)
    return c


@pytest.fixture
def client(tmp_path):
    return create_app(tmp_path).test_client()


def test_the_sort_column_exists_and_starts_empty(conn):
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(user_collections)")}
    assert "sort" in cols
    cid, _ = _seed(conn)
    assert collections_repo.get_collection(conn, cid)["sort"] is None


def test_each_collection_remembers_its_own_sort(conn):
    a = collections_repo.create_collection(conn, "Co-op night")["id"]
    b = collections_repo.create_collection(conn, "2025 finished")["id"]
    collections_repo.set_sort(conn, a, "playtime")
    assert collections_repo.get_collection(conn, a)["sort"] == "playtime"
    assert collections_repo.get_collection(conn, b)["sort"] is None
    collections_repo.set_sort(conn, b, "release")
    assert collections_repo.get_collection(conn, a)["sort"] == "playtime"


def test_the_route_saves_and_reports_a_sort(client):
    cid = client.post("/api/user-collections",
                      json={"name": "Co-op night"}).get_json()["id"]
    res = client.patch(f"/api/user-collections/{cid}", json={"sort": "playtime"})
    assert res.status_code == 200
    assert client.get(f"/api/user-collections/{cid}").get_json()["sort"] == "playtime"


def test_a_sort_the_app_does_not_know_is_refused(client):
    cid = client.post("/api/user-collections",
                      json={"name": "Co-op night"}).get_json()["id"]
    res = client.patch(f"/api/user-collections/{cid}", json={"sort": "vibes"})
    assert res.status_code == 400
    assert client.get(f"/api/user-collections/{cid}").get_json()["sort"] == ""


def test_renaming_still_works_and_still_needs_a_name(client):
    cid = client.post("/api/user-collections",
                      json={"name": "Co-op night"}).get_json()["id"]
    assert client.patch(f"/api/user-collections/{cid}",
                        json={"name": "Friday"}).get_json()["name"] == "Friday"
    assert client.patch(f"/api/user-collections/{cid}", json={}).status_code == 400


def test_the_key_list_is_the_same_on_both_sides():
    """The column holds these strings, so Python validates them and JS offers
    them. Two lists, one vocabulary — a key added to one and not the other is a
    control that saves a value the server rejects."""
    js = JS.read_text(encoding="utf-8")
    block = js.split("COLLECTION_SORTS = [", 1)[1].split("];", 1)[0]
    keys = tuple(re.findall(r'\["([a-z_]+)"', block))
    assert keys == collections_repo.COLLECTION_SORTS, (
        f"JS offers {keys}, the server accepts {collections_repo.COLLECTION_SORTS}")


def test_the_migration_is_safe_on_a_library_that_already_has_rows(tmp_path):
    """The real case: a populated database at the previous version."""
    previous = db.latest_schema_version() - 1
    conn = db.connect(tmp_path / "old.db")
    _migrate_to(conn, previous)
    cid, ids = _seed(conn)
    before = {t: conn.execute(f"SELECT COUNT(*) n FROM {t}").fetchone()["n"]
              for t in ("games", "user_collections", "user_collection_games")}
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"

    version = db.migrate(conn)

    assert version == db.latest_schema_version()
    after = {t: conn.execute(f"SELECT COUNT(*) n FROM {t}").fetchone()["n"]
             for t in ("games", "user_collections", "user_collection_games")}
    assert after == before
    assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert collections_repo.get_collection(conn, cid)["sort"] is None
    collections_repo.set_sort(conn, cid, "playtime")
    assert [g["id"] for g in collections_repo.games_in_user_collection(conn, cid)] \
        == sorted(ids, key=lambda i: i)


def test_migrating_twice_changes_nothing(tmp_path):
    conn = db.connect(tmp_path / "old.db")
    _migrate_to(conn, db.latest_schema_version() - 1)
    cid, _ = _seed(conn)
    first = db.migrate(conn)
    collections_repo.set_sort(conn, cid, "release")
    second = db.migrate(conn)
    assert first == second == db.latest_schema_version()
    assert collections_repo.get_collection(conn, cid)["sort"] == "release"
