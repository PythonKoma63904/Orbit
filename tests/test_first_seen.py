"""`games.first_seen_at` — when orbit first saw a game arrive (migration 0037).

The game page's "Still refundable on Steam" line counts Steam's 14 days from
this stamp, so it has to mean "this game came in AFTER orbit already knew the
store's library". `added_at` cannot say that: orbit's first sync of an account
inserts every game the user has owned for years with `added_at = now`, and all of
them would have looked two hours old. The rule: games owned
before orbit was set up never show it.

  * the FIRST owned sync of a store stamps nothing, and un-stamps anything a
    scan stamped before it (a game installed a week before the account was connected
    account is still a game owned before orbit knew the library);
  * after that, a game that arrives - from the sync, or from the install scan
    when the user installs a purchase before the next 6-hourly sync - is stamped;
  * the migration back-fills a library that already exists, from `added_at`,
    leaving out the store's first big batch and anything that came in a crowd.
"""
import sqlite3

from app import db
from app.db import games_repo
from app.providers.base import DetectedGame
from app.sync.base import OwnedGame


def _conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def _seen(conn, title):
    return conn.execute("SELECT first_seen_at FROM games WHERE title = ?",
                        (title,)).fetchone()[0]


def test_the_first_sync_of_a_store_stamps_nothing(tmp_path):
    conn = _conn(tmp_path)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "Old A"),
                                            OwnedGame("2", "Old B")])
    assert _seen(conn, "Old A") is None and _seen(conn, "Old B") is None


def test_a_game_a_later_sync_brings_in_is_stamped(tmp_path):
    conn = _conn(tmp_path)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "Old A")])
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "Old A"),
                                            OwnedGame("3", "HOOD")])
    assert _seen(conn, "Old A") is None
    stamp = _seen(conn, "HOOD")
    assert stamp and stamp.endswith("+00:00")      # ISO UTC, like added_at


def test_a_purchase_installed_before_the_next_sync_is_stamped_by_the_scan(tmp_path):
    """A purchase is installed at once, and the install scan sees it first. The sync
    that then confirms it is owned must keep that stamp, not clear it."""
    conn = _conn(tmp_path)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "Old A")])
    games_repo.upsert_detected(conn, "steam", [DetectedGame("3", "HOOD", None)])
    first = _seen(conn, "HOOD")
    assert first
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "Old A"),
                                            OwnedGame("3", "HOOD")])
    assert _seen(conn, "HOOD") == first


def test_a_game_present_at_the_first_sync_is_never_stamped(tmp_path):
    """orbit's first launch scans what is installed (nothing known yet, so no
    stamp); a game installed a few days later IS stamped by that scan - but it
    may be years old, and the first account sync is what says so."""
    conn = _conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "Installed", None)])
    assert _seen(conn, "Installed") is None
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Installed", None), DetectedGame("2", "Reinstalled", None)])
    assert _seen(conn, "Reinstalled")
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "Installed"),
                                            OwnedGame("2", "Reinstalled")])
    assert _seen(conn, "Reinstalled") is None


def test_stores_are_counted_apart(tmp_path):
    conn = _conn(tmp_path)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "Steam Old")])
    games_repo.upsert_owned(conn, "gog", [OwnedGame("1", "GOG Old")])
    assert _seen(conn, "GOG Old") is None


# ---- the back-fill for a library that already exists ------------------------

def _db_before_0037(tmp_path, monkeypatch):
    import shutil
    old = tmp_path / "migrations-before-0037"
    old.mkdir()
    for p in db.MIGRATIONS_DIR.glob("*.sql"):
        if int(p.name.split("_")[0]) < 37:
            shutil.copy(p, old / p.name)
    real = db.MIGRATIONS_DIR
    monkeypatch.setattr(db, "MIGRATIONS_DIR", old)
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    monkeypatch.setattr(db, "MIGRATIONS_DIR", real)
    return conn


def _insert(conn, gid, title, provider, added_at):
    conn.execute("INSERT INTO games (id, title, sort_title, provider,"
                 " provider_game_id, added_at, updated_at) VALUES"
                 " (?, ?, ?, ?, ?, ?, ?)",
                 (gid, title, title.lower(), provider, str(gid), added_at, added_at))


def test_the_migration_backfills_what_came_after_the_first_big_batch(tmp_path, monkeypatch):
    """Shaped like a real library: a batch of installed games at the first launch,
    owned games one sync later, then purchases one or two at a time."""
    conn = _db_before_0037(tmp_path, monkeypatch)
    gid = 1
    for i in range(33):                              # first launch's install scan
        _insert(conn, gid, f"installed {i}", "steam", f"2026-06-12T16:13:{i:02d}+00:00")
        gid += 1
    for i in range(114):                             # the first account sync
        _insert(conn, gid, f"owned {i}", "steam", "2026-06-14T16:01:54+00:00")
        gid += 1
    for i in range(4):                               # ...spilling into the next minutes
        _insert(conn, gid, f"spill {i}", "steam", "2026-06-14T16:02:03+00:00")
        gid += 1
    _insert(conn, gid, "Outer Wilds", "steam", "2026-10-29T14:12:40+00:00"); gid += 1
    _insert(conn, gid, "HOOD", "steam", "2026-12-04T18:45:59+00:00"); gid += 1
    for i in range(12):                              # a crowd: a library, not a purchase
        _insert(conn, gid, f"bundle {i}", "steam", "2026-11-20T10:00:00+00:00")
        gid += 1
    _insert(conn, gid, "GOG first", "gog", "2026-06-13T10:18:01+00:00"); gid += 1
    _insert(conn, gid, "GOG later", "gog", "2026-08-01T09:00:00+00:00"); gid += 1
    _insert(conn, gid, "GOG first 2", "gog", "2026-06-13T10:18:01+00:00"); gid += 1
    conn.commit()

    assert db.migrate(conn) == db.latest_schema_version()

    assert _seen(conn, "HOOD") == "2026-12-04T18:45:59+00:00"
    assert _seen(conn, "Outer Wilds") == "2026-10-29T14:12:40+00:00"
    assert _seen(conn, "GOG later") == "2026-08-01T09:00:00+00:00"
    for title in ("installed 0", "owned 0", "spill 0", "bundle 0",
                  "GOG first", "GOG first 2"):
        assert _seen(conn, title) is None, title


def test_first_seen_is_a_plain_nullable_column(tmp_path):
    conn = _conn(tmp_path)
    cols = {r[1]: r for r in conn.execute("PRAGMA table_info(games)")}
    assert "first_seen_at" in cols and cols["first_seen_at"][3] == 0  # nullable
    try:
        conn.execute("SELECT first_seen_at FROM games").fetchall()
    except sqlite3.Error as exc:                      # pragma: no cover
        raise AssertionError(exc)
