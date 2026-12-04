"""Read/write access to saved_views (named filter + sort views).

The user saves the current library filter/sort as a reusable view (e.g.
"LAN + installed"). filter_json / sort_json are opaque, versioned client
payloads (the frontend serializes its filter model with `"v": 1`).
"""
from __future__ import annotations

import json
from datetime import datetime, timezone
from sqlite3 import Connection


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_view(conn: Connection, view_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM saved_views WHERE id = ?",
                       (view_id,)).fetchone()
    return dict(row) if row else None


def list_views(conn: Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM saved_views ORDER BY name COLLATE NOCASE")]


def create_view(conn: Connection, name: str, filter_obj, sort_obj) -> dict:
    cur = conn.execute(
        "INSERT INTO saved_views (name, filter_json, sort_json, created_at)"
        " VALUES (?, ?, ?, ?)",
        (name, json.dumps(filter_obj), json.dumps(sort_obj), _now()))
    conn.commit()
    return get_view(conn, cur.lastrowid)


def rename_view(conn: Connection, view_id: int, name: str) -> dict | None:
    if get_view(conn, view_id) is None:
        return None
    conn.execute("UPDATE saved_views SET name = ? WHERE id = ?", (name, view_id))
    conn.commit()
    return get_view(conn, view_id)


def delete_view(conn: Connection, view_id: int) -> bool:
    deleted = conn.execute("DELETE FROM saved_views WHERE id = ?",
                           (view_id,)).rowcount > 0
    conn.commit()
    return deleted
