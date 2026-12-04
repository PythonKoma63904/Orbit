-- 0032: League of Legends' client time is recorded beside its match time, and
-- one switch decides which of the two is League's playtime (round 26:
-- record "both"). docs/playtime.md, "League of Legends client time".
--
-- 1. A session gets a KIND. `game` is what every session has always been (the
--    game's own program running — for League, a match). `client` is the game
--    being OPEN at all: any process in its client folder, the match included.
--    A session is now its (game, kind, start): the first tick after orbit
--    starts watching a League already in a match sees the match and the
--    client at the same instant, and the old (game, start) key swallowed one.
ALTER TABLE play_sessions ADD COLUMN kind TEXT NOT NULL DEFAULT 'game';
DROP INDEX IF EXISTS idx_sessions_game_start;
CREATE UNIQUE INDEX idx_sessions_game_kind_start
  ON play_sessions(game_id, kind, started_at);

-- 2. The heartbeat holds one running session per game AND kind. Rebuilt (its
--    key changes); nothing references open_sessions, so the DROP cascades
--    nowhere. Its rows are copied across — they are an evening in progress.
CREATE TABLE open_sessions_new (
  game_id       INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  kind          TEXT    NOT NULL DEFAULT 'game',
  started_at    TEXT    NOT NULL,
  last_seen     TEXT    NOT NULL,
  duration_secs INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (game_id, kind)
);
INSERT INTO open_sessions_new (game_id, started_at, last_seen, duration_secs)
  SELECT game_id, started_at, last_seen, duration_secs FROM open_sessions;
DROP TABLE open_sessions;
ALTER TABLE open_sessions_new RENAME TO open_sessions;

-- 3. The switch. It lives HERE, not in settings.json, because the view below
--    reads it: every surface that asks "which sessions are play?" asks this
--    one view, so the Stats deck and a library card cannot disagree. And a
--    backup restores it together with the totals it was applied to.
CREATE TABLE IF NOT EXISTS playtime_mode (
  counts_client INTEGER NOT NULL DEFAULT 0 CHECK (counts_client IN (0, 1))
);
INSERT INTO playtime_mode (counts_client)
  SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM playtime_mode);

-- 4. THE definition of a session that counts as play. Switch off (default):
--    the game's own sessions, exactly as before. Switch on: every client
--    session, plus any game session no client session of that game covers
--    (all of League's matches from before client time was recorded) — a match
--    inside an open client is already in the client's time, never twice.
CREATE VIEW counted_sessions AS
SELECT s.* FROM play_sessions s
 WHERE CASE WHEN (SELECT counts_client FROM playtime_mode LIMIT 1) = 1
       THEN s.kind = 'client'
            OR NOT EXISTS (
              SELECT 1 FROM play_sessions c
               WHERE c.game_id = s.game_id AND c.kind = 'client'
                 AND c.started_at <= s.started_at
                 AND c.ended_at >= s.ended_at)
       ELSE s.kind = 'game' END;
