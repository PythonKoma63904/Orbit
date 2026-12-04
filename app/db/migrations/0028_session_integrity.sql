-- 0028: a play session can only be recorded once, and a running one lives on
-- disk, not only in memory (the playtime-integrity round).
--
-- 1. One session IS its (game, start). `record_session` now inserts with
--    INSERT OR IGNORE against this unique index, so a writer the watcher
--    retries (the session-end hook used to raise AFTER committing, and the
--    same session was inserted again every 5 seconds) cannot file it twice.
--
--    A database that already holds such twins would make CREATE UNIQUE INDEX
--    fail — and orbit refuse to start — so they are folded into one first,
--    keeping the oldest row. Each twin had also been ADDED to the game's
--    total when it was inserted, so the total comes back down by exactly the
--    copies removed: a TEMP trigger does that inside the DELETE statement
--    itself, which keeps the two halves one atomic step (written when
--    migrations did not run in a transaction; since PERS-10 db.migrate()
--    wraps every script in one, which is why no script may say BEGIN or
--    COMMIT itself). A real library had no
--    twins when this was written; this is a net.
CREATE TEMP TRIGGER IF NOT EXISTS dedupe_sessions_fix_total
  AFTER DELETE ON play_sessions
BEGIN
  UPDATE games SET total_playtime_secs = MAX(0, total_playtime_secs - OLD.duration_secs)
   WHERE id = OLD.game_id;
END;
DELETE FROM play_sessions WHERE id NOT IN
  (SELECT MIN(id) FROM play_sessions GROUP BY game_id, started_at);
DROP TRIGGER IF EXISTS dedupe_sessions_fix_total;
CREATE UNIQUE INDEX IF NOT EXISTS idx_sessions_game_start
  ON play_sessions(game_id, started_at);

-- 2. The watcher's heartbeat: every running session, rewritten once a minute
--    (one row per game). A killed or crashed orbit, a Windows shutdown or the
--    installer's taskkill used to lose the whole session; the next start now
--    files what is left here, ending at `last_seen` with the length measured
--    so far (`games_repo.close_open_sessions`). `record_session` deletes a
--    session's row in the same transaction that files it. CASCADE: a game
--    deleted mid-session takes its heartbeat with it.
CREATE TABLE IF NOT EXISTS open_sessions (
  game_id       INTEGER PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
  started_at    TEXT    NOT NULL,
  last_seen     TEXT    NOT NULL,
  duration_secs INTEGER NOT NULL DEFAULT 0
);
