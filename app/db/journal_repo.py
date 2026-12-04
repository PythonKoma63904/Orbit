"""Game journal entries (migration 0019) — timestamped notes to your
future self ("where I left off", "what's next"), newest first."""
from __future__ import annotations

from datetime import datetime, timezone
from sqlite3 import Connection

KINDS = {"left_off", "next", "idea", "note"}
MAX_BODY = 2000


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def add_entry(conn: Connection, game_id: int, kind: str, body: str) -> dict:
    cur = conn.execute(
        "INSERT INTO journal (game_id, created_at, kind, body) VALUES (?, ?, ?, ?)",
        (game_id, _now(), kind, body))
    conn.commit()
    row = conn.execute("SELECT * FROM journal WHERE id = ?",
                       (cur.lastrowid,)).fetchone()
    return dict(row)


def list_entries(conn: Connection, game_id: int) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM journal WHERE game_id = ? ORDER BY created_at DESC, id DESC",
        (game_id,))]


def delete_entry(conn: Connection, game_id: int, entry_id: int) -> bool:
    deleted = conn.execute(
        "DELETE FROM journal WHERE id = ? AND game_id = ?",
        (entry_id, game_id)).rowcount > 0
    conn.commit()
    return deleted
