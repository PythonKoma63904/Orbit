"""Read/write access to the wishlist table."""
from __future__ import annotations

import unicodedata
from datetime import datetime, timezone
from sqlite3 import Connection


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ™ ® © ℠ are letters to NFKD ("™" decomposes to "TM"), so they are dropped
# BEFORE normalising or "ELDEN RING™" would become "eldenringtm".
_TRADEMARKS = str.maketrans("", "", "™®©℠")


def loose_title(title: str | None) -> str:
    """A title reduced to what makes it THE game: case-folded letters and
    digits, no leading "the", no ™/®, no accents, no punctuation or spacing.

    `games_repo.make_sort_title` only lower-cases and drops "the ", so
    "ELDEN RING™" (what Steam's store calls it) and "elden ring" were two
    different games to the wishlist's duplicate check — the importer added a
    second copy of every title a store dressed up, and the Add button did too.
    This is the same idea as `price_compare._loose`, plus the accent and
    "the" folding the wishlist already had from `make_sort_title`; it is a
    SUPERSET of that equivalence, so nothing that used to match stops matching.
    """
    t = (title or "").translate(_TRADEMARKS).strip().casefold()
    if t.startswith("the "):
        t = t[4:]
    return "".join(c for c in unicodedata.normalize("NFKD", t) if c.isalnum())


def owned_keys(conn: Connection) -> set[str]:
    """`loose_title` of every game in the library — one pass, so a caller that
    needs the owned flag for many rows (the grid, a notice checker) does not
    run one query per row."""
    return {loose_title(r["title"]) for r in conn.execute(
        "SELECT title FROM games")} - {""}


def add_item(conn: Connection, title: str, url: str,
             igdb_id: int | None = None) -> dict:
    """Add — or return the entry that is already there.

    The ＋Wishlist button sits on every store/deal/Game Pass card and always
    starts as a plus, so pressing it twice used to create a second row: the
    game showed twice, toasted twice on a price drop, and the "what fits €20"
    picker spent its price twice. The importer already deduped like this.
    """
    existing = conn.execute(
        "SELECT id FROM wishlist WHERE"
        " (igdb_id IS NOT NULL AND igdb_id = ?) OR title = ?"
        " ORDER BY id LIMIT 1", (igdb_id, title)).fetchone()
    if existing is None:                       # ...also match on the loose title
        want = loose_title(title)
        for row in conn.execute("SELECT id, title FROM wishlist"):
            if want and loose_title(row["title"]) == want:
                existing = row
                break
    if existing is not None:
        return get_item(conn, existing["id"])
    cur = conn.execute(
        "INSERT INTO wishlist (title, url, igdb_id, added_at) VALUES (?, ?, ?, ?)",
        (title, url, igdb_id, _now()))
    conn.commit()
    return get_item(conn, cur.lastrowid)


def get_item(conn: Connection, item_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM wishlist WHERE id = ?",
                       (item_id,)).fetchone()
    return dict(row) if row else None


def list_items(conn: Connection) -> list[dict]:
    """Newest first; `owned` flags titles that exist in the library."""
    owned = owned_keys(conn)
    out = []
    for row in conn.execute(
            "SELECT * FROM wishlist ORDER BY added_at DESC, id DESC"):
        item = dict(row)
        item["owned"] = loose_title(item["title"]) in owned
        out.append(item)
    return out


UPDATABLE = {"title", "url", "cover_path", "igdb_id", "alert_below_cents",
             "alert_currency", "tier"}


def update_item(conn: Connection, item_id: int, fields: dict) -> dict | None:
    sets = {k: v for k, v in fields.items() if k in UPDATABLE}
    if get_item(conn, item_id) is None or not sets:
        return get_item(conn, item_id)
    assign = ", ".join(f"{k} = ?" for k in sets)
    conn.execute(f"UPDATE wishlist SET {assign} WHERE id = ?",
                 (*sets.values(), item_id))
    conn.commit()
    return get_item(conn, item_id)


def save_price_history(conn: Connection, item_id: int, points, *,
                       synced_at: str | None = None) -> int:
    """Store ITAD price events for one row; returns how many landed.

    INSERT OR REPLACE against the (wishlist_id, at, shop) primary key, because
    every re-sync deliberately overlaps the window already on disk.

    **It owns its transaction: the rows and the optional `synced_at` stamp land
    together and are COMMITTED before this returns.** It used to leave the
    commit to the caller, which looped over per-row network fetches — so the
    write lock opened by row 1 was still held while rows 2..N were fetched
    (26 s on a real wishlist; a concurrent `record_session` died on "database
    is locked"). A function that writes and does not commit hands its caller a
    lock it never asked for.
    """
    rows = [(item_id, p["at"], p["cents"], p.get("regular_cents"),
             p.get("cut") or 0, p.get("shop") or "")
            for p in points or [] if p.get("at") and p.get("cents") is not None]
    if rows:
        conn.executemany(
            "INSERT OR REPLACE INTO wishlist_price_history"
            " (wishlist_id, at, cents, regular_cents, cut, shop)"
            " VALUES (?, ?, ?, ?, ?, ?)", rows)
    if synced_at is not None:
        conn.execute("UPDATE wishlist SET history_synced_at = ? WHERE id = ?",
                     (synced_at, item_id))
    conn.commit()
    return len(rows)


def price_history(conn: Connection, *, since: str,
                  item_id: int | None = None) -> dict[str, list[dict]]:
    """{wishlist_id(str): [{at, cents, cut, shop}…]} since an ISO timestamp,
    oldest first. Keyed by STRING id to match /gamepass and /demos, whose
    flags the wishlist grid already looks up by `el.dataset.wlid`."""
    sql = ("SELECT wishlist_id, at, cents, cut, shop FROM wishlist_price_history"
           " WHERE at >= ?" + (" AND wishlist_id = ?" if item_id else "")
           + " ORDER BY at")
    args = (since, item_id) if item_id else (since,)
    out: dict[str, list[dict]] = {}
    for r in conn.execute(sql, args):
        out.setdefault(str(r["wishlist_id"]), []).append(
            {"at": r["at"], "cents": r["cents"], "cut": r["cut"],
             "shop": r["shop"]})
    return out


def delete_item(conn: Connection, item_id: int) -> bool:
    deleted = conn.execute("DELETE FROM wishlist WHERE id = ?",
                           (item_id,)).rowcount > 0
    conn.commit()
    return deleted
