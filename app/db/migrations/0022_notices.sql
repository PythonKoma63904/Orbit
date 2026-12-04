-- 0022: generic one-shot notices (wave 2 alerts: release day, free games,
-- free-right-now, bundle matches — and, since the achievement poller files its
-- unlocks here too, achievements) + cached wishlist release dates.
-- UNIQUE(kind, ref) = an event can only ever fire once, so every checker is
-- idempotent and re-runs are free.
CREATE TABLE notices (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    kind       TEXT NOT NULL,             -- release | freebie | freenow | bundle | achievement
    ref        TEXT NOT NULL,             -- dedupe key per kind
    title      TEXT NOT NULL,
    body       TEXT DEFAULT '',
    url        TEXT DEFAULT '',
    image      TEXT,
    created_at TEXT NOT NULL,
    seen_at    TEXT,
    UNIQUE (kind, ref)
);
ALTER TABLE wishlist ADD COLUMN release_date TEXT;
