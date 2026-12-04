"""SQLite connection factory and numbered-migration runner."""
import sqlite3
from pathlib import Path

MIGRATIONS_DIR = Path(__file__).parent / "migrations"


BUSY_TIMEOUT_SECS = 5.0


def connect(db_path: str | Path) -> sqlite3.Connection:
    # The busy timeout is given to sqlite3.connect itself, so it is in force
    # BEFORE the first statement below — `PRAGMA journal_mode = WAL` needs a
    # lock, and against a database another thread is writing it waits instead
    # of failing (guarded by test_a_new_connection_waits_for_a_locked_database).
    conn = sqlite3.connect(str(db_path), timeout=BUSY_TIMEOUT_SECS)
    try:
        conn.execute(f"PRAGMA busy_timeout = {int(BUSY_TIMEOUT_SECS * 1000)}")
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        # A server thread, the playtime watcher, the achievement poller, the
        # metadata worker and the scheduler all hold their own connection to
        # this one file. Under the default rollback journal a writer locks the
        # database at commit and every reader stops dead: measured on a
        # real library, a first-sync-sized transaction blocked the
        # Library's 2-second poll for 1638 ms — 1.3 ms with WAL. It never
        # raised, because the busy timeout absorbed it, so it read as "orbit
        # hiccups during a sync". Both pragmas belong here rather than on one
        # caller (server.py set the timeout on the poller's connection alone
        # for several rounds).
        conn.execute("PRAGMA journal_mode = WAL")
    except BaseException:
        # A file that is not a database fails on the first pragma. The half-made
        # connection still holds the file open, and on Windows nothing can
        # delete or rename it until the garbage collector happens by — a
        # restore could not even clean up the bad file it had refused.
        conn.close()
        raise
    return conn


def latest_schema_version() -> int:
    """Highest migration number available in this build (the schema an import
    can safely restore to)."""
    return max((int(p.name.split("_")[0]) for p in MIGRATIONS_DIR.glob("*.sql")),
               default=0)


def migrate(conn: sqlite3.Connection) -> int:
    """Apply pending numbered migrations; return the resulting schema version.

    Each migration is ONE transaction — its script and the version bump commit
    together or not at all (SQLite DDL is transactional). `executescript` on its
    own commits statement by statement, so a script that failed halfway used to
    leave its first half applied under the old version number, and every later
    start re-ran it and died on "duplicate column name" (audit PERS-10).

    `foreign_keys` stays ON throughout: the pragma is a no-op inside a
    transaction, so a script cannot switch it off — which is why a migration
    must never DROP or rebuild a table other tables point at (the DROP would
    cascade-delete their rows; docs/data.md)."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_meta (version INTEGER NOT NULL)")
    row = conn.execute("SELECT version FROM schema_meta").fetchone()
    if row is None:
        conn.execute("INSERT INTO schema_meta (version) VALUES (0)")
        current = 0
    else:
        current = row["version"]
    conn.commit()

    for path in sorted(MIGRATIONS_DIR.glob("*.sql")):
        number = int(path.name.split("_")[0])
        if number > current:
            script = path.read_text(encoding="utf-8")
            try:
                conn.executescript(
                    f"BEGIN;\n{script}\n;\n"
                    f"UPDATE schema_meta SET version = {number};\nCOMMIT;")
            except BaseException:
                if conn.in_transaction:
                    conn.rollback()
                raise
            current = number
    return current
