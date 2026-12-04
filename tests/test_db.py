from app import db


def test_migrate_fresh_db_reaches_latest_version(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    version = db.migrate(conn)
    latest = max(int(p.name.split("_")[0]) for p in db.MIGRATIONS_DIR.glob("*.sql"))
    assert version == latest
    tables = {row["name"] for row in conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"games", "tags", "game_tags", "play_sessions",
            "saved_views", "schema_meta"} <= tables


def test_migrate_is_idempotent(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    first = db.migrate(conn)
    second = db.migrate(conn)
    assert first == second


def test_migration_0008_adds_owned_and_account_columns(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    version = db.migrate(conn)
    assert version >= 8
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(games)")}
    assert {"owned", "account_playtime_secs",
            "account_last_played_at", "store_url"} <= cols
    from app.db import games_repo
    from app.providers.base import DetectedGame
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "G", "C:\\G")])
    assert games_repo.list_games(conn)[0]["owned"] == 0


def test_migration_adds_controller_support_column(tmp_path):
    conn = db.connect(tmp_path / "lib.db")
    db.migrate(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(games)")}
    assert "controller_support" in cols
    conn.close()


def test_foreign_keys_enforced(tmp_path):
    import sqlite3
    import pytest
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute(
            "INSERT INTO play_sessions (game_id, started_at) VALUES (999, 'x')")


def test_every_connection_gets_wal_and_a_busy_timeout(tmp_path):
    """A reader must never wait on a writer — and the pragma belongs HERE.

    orbit runs a Flask server, a playtime watcher, an achievement poller, a
    metadata worker and a scheduler over one SQLite file. In the default
    rollback-journal mode a writer locks the whole database at commit, so the
    Library's 2-second poll simply stops. Measured on a real few-hundred-game
    database with a first-sync-sized transaction: the reader blocked **1638 ms**
    without WAL and **1.3 ms** with it (round 23). No error at that size —
    Python's 5-second busy timeout absorbs it — which is exactly why it was
    invisible: a freeze, not a failure, scaling with library size toward the
    timeout.

    `busy_timeout` was already set, on exactly ONE connection (the achievement
    poller's, in server.py) — the per-component patch this codebase keeps
    re-learning about. Both pragmas live in the factory so every caller,
    including every future one, is covered.
    """
    conn = db.connect(tmp_path / "library.db")
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    assert mode.lower() == "wal", (
        f"db.connect() left journal_mode={mode!r}; a writer will block every "
        f"reader for the length of its transaction")
    assert conn.execute("PRAGMA busy_timeout").fetchone()[0] >= 5000, (
        "db.connect() must set a busy timeout so a contended write waits "
        "rather than raising 'database is locked'")


def test_a_new_connection_waits_for_a_locked_database(tmp_path):
    """The FIRST statement on a connection waits for a lock like every other.

    `PRAGMA journal_mode = WAL` is that first statement, and it needs a lock:
    against a database another connection is writing it must wait out the
    writer, not fail with "database is locked" before the busy timeout exists.
    It does today because sqlite3.connect applies its own `timeout` at open;
    this pins that, so passing `timeout=0` (or moving the pragma) can't quietly
    take it away (audit RT-24 — measured: the old code waited 0.57 s and
    connected, so the reported 0 ms window never existed)."""
    import sqlite3
    import threading
    import time

    path = tmp_path / "busy.db"
    holder = sqlite3.connect(path, isolation_level=None, check_same_thread=False)
    holder.execute("CREATE TABLE t (x)")          # still a rollback-journal file
    holder.execute("BEGIN EXCLUSIVE")
    threading.Timer(0.4, lambda: holder.execute("COMMIT")).start()
    started = time.monotonic()
    conn = db.connect(path)                        # must not raise
    try:
        assert time.monotonic() - started >= 0.3, "it never had to wait?"
        assert conn.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
    finally:
        conn.close()
        holder.close()


def _db_at_version(tmp_path, monkeypatch, version):
    """A database migrated to `version` exactly — the state a user's disk is in
    before this build's newer migrations run on it."""
    import shutil
    old = tmp_path / f"migrations-{version}"
    old.mkdir()
    for p in db.MIGRATIONS_DIR.glob("*.sql"):
        if int(p.name.split("_")[0]) <= version:
            shutil.copy(p, old / p.name)
    real = db.MIGRATIONS_DIR
    monkeypatch.setattr(db, "MIGRATIONS_DIR", old)
    conn = db.connect(tmp_path / "library.db")
    assert db.migrate(conn) == version
    monkeypatch.setattr(db, "MIGRATIONS_DIR", real)
    return conn


def test_migration_0028_dedupes_sessions_without_losing_one(tmp_path, monkeypatch):
    """0028 makes (game, start) unique so a retried write can't record a
    session twice. A database that already HAS such twins (the RT-07 retry
    storm) would make the unique index fail and orbit refuse to start — so the
    twins are folded into one first, and the total they inflated comes back
    down by exactly the copies removed. Every distinct session survives."""
    conn = _db_at_version(tmp_path, monkeypatch, 27)
    conn.execute("INSERT INTO games (id, title, sort_title, provider, added_at,"
                 " updated_at, total_playtime_secs) VALUES"
                 " (1, 'A', 'a', 'steam', 'x', 'x', ?), (2, 'B', 'b', 'steam',"
                 " 'x', 'x', 50)", (3 * 3600 + 100,))
    rows = [(1, "S1", "E1", 3600)] * 3 + [(1, "S2", "E2", 100), (2, "S1", "E1", 50)]
    conn.executemany("INSERT INTO play_sessions (game_id, started_at, ended_at,"
                     " duration_secs) VALUES (?, ?, ?, ?)", rows)
    conn.commit()

    assert db.migrate(conn) == db.latest_schema_version()
    assert [tuple(r) for r in conn.execute(
        "SELECT game_id, started_at, duration_secs FROM play_sessions"
        " ORDER BY id")] == [(1, "S1", 3600), (1, "S2", 100), (2, "S1", 50)]
    assert [tuple(r) for r in conn.execute(
        "SELECT id, total_playtime_secs FROM games ORDER BY id")] == [
        (1, 3700), (2, 50)]
    import sqlite3
    import pytest
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("INSERT INTO play_sessions (game_id, started_at,"
                     " ended_at, duration_secs) VALUES (1, 'S1', 'E1', 1)")
    assert conn.execute(
        "SELECT name FROM sqlite_master WHERE name = 'open_sessions'").fetchone()
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert db.migrate(conn) == db.latest_schema_version()  # idempotent


def _migrations_plus(tmp_path, monkeypatch, name, sql):
    """This build's migrations plus one more, `name` holding `sql`."""
    import shutil
    d = tmp_path / "migrations-plus"
    d.mkdir(exist_ok=True)
    for p in db.MIGRATIONS_DIR.glob("*.sql"):
        shutil.copy(p, d / p.name)
    (d / name).write_text(sql, encoding="utf-8")
    monkeypatch.setattr(db, "MIGRATIONS_DIR", d)
    return d


def test_a_migration_that_fails_halfway_changes_nothing(tmp_path, monkeypatch):
    """A migration is ONE step. `executescript` used to commit every statement
    as it went and the version was bumped only afterwards, so a script that
    failed on its sixth statement left the first five applied with the old
    version on record — and every later start re-ran the script and died on
    "duplicate column name" for ever (audit PERS-10, migrate_partial.py)."""
    import sqlite3
    import pytest
    conn = db.connect(tmp_path / "library.db")
    latest = db.migrate(conn)
    conn.execute("INSERT INTO games (title, sort_title, provider, added_at,"
                 " updated_at) VALUES ('A', 'a', 'steam', 'x', 'x')")
    conn.commit()
    n = latest + 1
    d = _migrations_plus(tmp_path, monkeypatch, f"{n:04d}_half.sql",
                         "ALTER TABLE games ADD COLUMN half_a TEXT;\n"
                         "UPDATE games SET half_a = 'written';\n"
                         "CREATE TABLE half_t (x INTEGER);\n"
                         "ALTER TABLE games ADD COLUMN half_a TEXT;\n")
    with pytest.raises(sqlite3.OperationalError):
        db.migrate(conn)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(games)")}
    assert "half_a" not in cols
    assert conn.execute("SELECT name FROM sqlite_master"
                        " WHERE name = 'half_t'").fetchone() is None
    assert conn.execute("SELECT version FROM schema_meta").fetchone()[0] == latest
    assert not conn.in_transaction
    assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    # the next start, with the script corrected, simply applies it
    (d / f"{n:04d}_half.sql").write_text(
        "ALTER TABLE games ADD COLUMN half_a TEXT;\n", encoding="utf-8")
    assert db.migrate(conn) == n
    assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == 1


def test_no_migration_manages_its_own_transaction():
    """migrate() wraps each script in BEGIN … COMMIT itself; a script with its
    own COMMIT would end that transaction early and bring PERS-10 back, and a
    `PRAGMA foreign_keys` is a silent no-op inside a transaction (a table
    rebuild "with foreign keys off" would cascade-delete every child row —
    PERS-22). A trigger body's `BEGIN … END` is not a transaction."""
    import re
    for p in db.MIGRATIONS_DIR.glob("*.sql"):
        sql = "\n".join(line.split("--", 1)[0]
                        for line in p.read_text(encoding="utf-8").splitlines())
        assert not re.search(r"\b(COMMIT|ROLLBACK|SAVEPOINT|RELEASE|VACUUM)\b",
                             sql, re.I), p.name
        assert not re.search(r"\bBEGIN\s*(TRANSACTION|DEFERRED|IMMEDIATE|"
                             r"EXCLUSIVE)?\s*;", sql, re.I), p.name
        assert not re.search(r"PRAGMA\s+foreign_keys", sql, re.I), p.name
