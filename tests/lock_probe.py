"""A second connection that tries to WRITE right now.

orbit's background steps (the price check, the history sync, the wishlist
import) fetch from the network between their writes. The bug this exists to
catch is a write transaction left open across one of those fetches: the
playtime watcher (`record_session`) then waits on the writer lock for
`busy_timeout` and, past it, fails with "database is locked" — a lost session.
Measured on a real wishlist: 26 s of fetching with the lock held, and a
concurrent `record_session` died after 5.5 s (stores audit, PERS-11).

Hand `probe` to a fake fetcher and call it from inside. It opens its own
connection with `busy_timeout = 0` (so "locked" shows at once rather than
after five seconds), attempts one tiny write and records whether it was
refused. After the run, `probe.locked` must be empty.
"""
import sqlite3

from app import db as _db


class WriteProbe:
    def __init__(self, db_path):
        self.path = db_path
        self.attempts = 0
        self.locked: list[str] = []
        c = _db.connect(db_path)
        c.execute("CREATE TABLE IF NOT EXISTS lock_probe (x INTEGER)")
        c.commit()
        c.close()

    def __call__(self, label: str = "") -> None:
        self.attempts += 1
        other = _db.connect(self.path)
        try:
            other.execute("PRAGMA busy_timeout = 0")
            other.execute("INSERT INTO lock_probe (x) VALUES (1)")
            other.commit()
        except sqlite3.OperationalError as exc:
            self.locked.append(f"{label}: {exc}")
        finally:
            other.close()
