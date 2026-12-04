"""Read/write access to user-defined (manual) collections.

Distinct from the auto-derived franchise collections in games_repo
(`list_collections`): these are hand-made groupings the user curates
("Co-op night", "2025 finished"). Backed by the user_collections /
user_collection_games tables (migration 0010).
"""
from __future__ import annotations

from datetime import datetime, timezone
from sqlite3 import Connection


# The orders a collection may remember (0027). This tuple is the server's half
# of one vocabulary — `COLLECTION_SORTS` in app/web/js/collection-derive.js is
# the other, and tests/test_collection_sort.py fails if they drift, because a
# control offering a key the route rejects saves nothing and says nothing.
#
# There is deliberately no "recently added": `games.added_at` is when orbit
# IMPORTED the game (a whole library reads the day of its first scan), and the join table
# records no date at all, so the sort would look right and be a lie — the same
# reason the pile has no "longest owned".
COLLECTION_SORTS = ("title", "last_played", "playtime", "release", "my_rating")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_collection(conn: Connection, cid: int) -> dict | None:
    row = conn.execute("SELECT * FROM user_collections WHERE id = ?",
                       (cid,)).fetchone()
    return dict(row) if row else None


def list_user_collections(conn: Connection) -> list[dict]:
    """All user collections with member count + a cover thumb (first member
    with art), newest naming order."""
    out = []
    for c in conn.execute(
            "SELECT * FROM user_collections ORDER BY name COLLATE NOCASE"):
        col = dict(c)
        members = conn.execute(
            "SELECT g.cover_path FROM user_collection_games ucg "
            "JOIN games g ON g.id = ucg.game_id "
            "WHERE ucg.collection_id = ? AND g.hidden = 0",
            (col["id"],)).fetchall()
        col["count"] = len(members)
        col["cover_path"] = next(
            (m["cover_path"] for m in members if m["cover_path"]), None)
        out.append(col)
    return out


def create_collection(conn: Connection, name: str) -> dict:
    cur = conn.execute(
        "INSERT INTO user_collections (name, created_at) VALUES (?, ?)",
        (name, _now()))
    conn.commit()
    return get_collection(conn, cur.lastrowid)


def rename_collection(conn: Connection, cid: int, name: str) -> dict | None:
    if get_collection(conn, cid) is None:
        return None
    conn.execute("UPDATE user_collections SET name = ? WHERE id = ?", (name, cid))
    conn.commit()
    return get_collection(conn, cid)


def set_sort(conn: Connection, cid: int, sort: str) -> dict | None:
    """Remember this collection's own order (0027). The caller validates the
    key against COLLECTION_SORTS; "" clears it back to the default."""
    if get_collection(conn, cid) is None:
        return None
    conn.execute("UPDATE user_collections SET sort = ? WHERE id = ?",
                 (sort or None, cid))
    conn.commit()
    return get_collection(conn, cid)


def delete_collection(conn: Connection, cid: int) -> bool:
    deleted = conn.execute("DELETE FROM user_collections WHERE id = ?",
                           (cid,)).rowcount > 0
    conn.commit()  # membership rows cascade
    return deleted


def add_games(conn: Connection, cid: int, game_ids: list[int]) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO user_collection_games (collection_id, game_id)"
        " VALUES (?, ?)", [(cid, int(g)) for g in game_ids])
    conn.commit()


def remove_games(conn: Connection, cid: int, game_ids: list[int]) -> None:
    conn.executemany(
        "DELETE FROM user_collection_games WHERE collection_id = ? AND game_id = ?",
        [(cid, int(g)) for g in game_ids])
    conn.commit()


def set_collection_games(conn: Connection, cid: int, game_ids: list[int]) -> None:
    conn.execute("DELETE FROM user_collection_games WHERE collection_id = ?", (cid,))
    add_games(conn, cid, game_ids)


def games_in_user_collection(conn: Connection, cid: int) -> list[dict]:
    rows = conn.execute(
        "SELECT g.* FROM games g "
        "JOIN user_collection_games ucg ON ucg.game_id = g.id "
        "WHERE ucg.collection_id = ? AND g.hidden = 0 "
        "ORDER BY COALESCE(g.sort_as, g.sort_title) COLLATE NOCASE",
        (cid,)).fetchall()
    return [dict(r) for r in rows]


def collections_for_game(conn: Connection, game_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT c.id, c.name FROM user_collections c "
        "JOIN user_collection_games ucg ON ucg.collection_id = c.id "
        "WHERE ucg.game_id = ? ORDER BY c.name COLLATE NOCASE", (game_id,))]
