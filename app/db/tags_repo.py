"""Read/write access to user tags and game_tags (organization layer).

Tags are 100% user-created (name + colour) — no built-in/auto tags, ever.
The `tags` and `game_tags` tables have existed since migration 0001.
"""
from __future__ import annotations

from sqlite3 import Connection

EDITABLE = {"name", "color"}


def get_tag(conn: Connection, tag_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM tags WHERE id = ?", (tag_id,)).fetchone()
    return dict(row) if row else None


def list_tags(conn: Connection) -> list[dict]:
    """All tags with a count of the non-hidden games carrying each."""
    rows = conn.execute(
        """SELECT t.id, t.name, t.color,
                  COUNT(CASE WHEN g.hidden = 0 THEN 1 END) AS count
           FROM tags t
           LEFT JOIN game_tags gt ON gt.tag_id = t.id
           LEFT JOIN games g ON g.id = gt.game_id
           GROUP BY t.id, t.name, t.color
           ORDER BY t.name COLLATE NOCASE""").fetchall()
    return [dict(r) for r in rows]


def create_tag(conn: Connection, name: str, color: str) -> dict:
    cur = conn.execute("INSERT INTO tags (name, color) VALUES (?, ?)",
                       (name, color))
    conn.commit()
    return get_tag(conn, cur.lastrowid)


def update_tag(conn: Connection, tag_id: int, fields: dict) -> dict | None:
    sets = {k: v for k, v in fields.items() if k in EDITABLE}
    if get_tag(conn, tag_id) is None or not sets:
        return get_tag(conn, tag_id)
    assign = ", ".join(f"{k} = ?" for k in sets)
    conn.execute(f"UPDATE tags SET {assign} WHERE id = ?",
                 (*sets.values(), tag_id))
    conn.commit()
    return get_tag(conn, tag_id)


def delete_tag(conn: Connection, tag_id: int) -> bool:
    deleted = conn.execute("DELETE FROM tags WHERE id = ?",
                           (tag_id,)).rowcount > 0
    conn.commit()  # game_tags rows cascade (ON DELETE CASCADE)
    return deleted


def tags_for_game(conn: Connection, game_id: int) -> list[dict]:
    rows = conn.execute(
        """SELECT t.id, t.name, t.color FROM tags t
           JOIN game_tags gt ON gt.tag_id = t.id
           WHERE gt.game_id = ?
           ORDER BY t.name COLLATE NOCASE""", (game_id,)).fetchall()
    return [dict(r) for r in rows]


def set_game_tags(conn: Connection, game_id: int, tag_ids: list[int]) -> list[dict]:
    """Replace a game's whole tag set with tag_ids."""
    conn.execute("DELETE FROM game_tags WHERE game_id = ?", (game_id,))
    conn.executemany(
        "INSERT OR IGNORE INTO game_tags (game_id, tag_id) VALUES (?, ?)",
        [(game_id, int(t)) for t in tag_ids])
    conn.commit()
    return tags_for_game(conn, game_id)


def add_tag_to_games(conn: Connection, tag_id: int, game_ids: list[int]) -> None:
    conn.executemany(
        "INSERT OR IGNORE INTO game_tags (game_id, tag_id) VALUES (?, ?)",
        [(int(g), tag_id) for g in game_ids])
    conn.commit()


def remove_tag_from_games(conn: Connection, tag_id: int, game_ids: list[int]) -> None:
    conn.executemany(
        "DELETE FROM game_tags WHERE game_id = ? AND tag_id = ?",
        [(int(g), tag_id) for g in game_ids])
    conn.commit()
