-- 0035: playtime from every source, in one place: the hours of every launcher
-- are added together, and the user can pick one source per game instead.
-- docs/playtime.md, "Hours from every source".
--
-- 1. Hours another program reports for a game: one row per game per SOURCE.
--    A source is `<who told us>:<where it was played>` — 'galaxy:xbox' is
--    "GOG Galaxy says this many hours on Xbox". An import replaces its own
--    rows (every 'galaxy:%' row) and touches nothing else: not orbit's own
--    sessions, not the account's number, not the hours the user typed.
CREATE TABLE IF NOT EXISTS playtime_sources (
  game_id        INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  source         TEXT    NOT NULL,
  secs           INTEGER NOT NULL CHECK (secs >= 0),
  last_played_at TEXT,
  PRIMARY KEY (game_id, source)
);

-- 2. The user's choice, per game, of which number counts: NULL = the highest (the
--    default), 'orbit' = what orbit timed, 'account' = the store account's
--    number, or a `playtime_sources.source`. A scan never writes it.
ALTER TABLE games ADD COLUMN playtime_pick TEXT;

-- 3. What the playtime readers need from (1), kept ON the game's row so every
--    `SELECT * FROM games` already carries it and `games_repo.effective_playtime`
--    stays a function of one row. Written by ONE function,
--    `games_repo.refresh_imported_hours`, and nothing else:
--      imported_playtime_secs  the highest imported number (NULL = none)
--      picked_import_secs      the number of the source `playtime_pick` names,
--                              when that is an imported source this game has
--      imported_last_played_at the newest date any imported source reports
ALTER TABLE games ADD COLUMN imported_playtime_secs INTEGER;
ALTER TABLE games ADD COLUMN picked_import_secs INTEGER;
ALTER TABLE games ADD COLUMN imported_last_played_at TEXT;

-- 4. When each importer last ran, and what the file looked like then, so the
--    scheduled scan re-reads it only when it changed — and only once the user has
--    pressed the button at least once.
CREATE TABLE IF NOT EXISTS playtime_imports (
  via         TEXT PRIMARY KEY,
  file_stamp  TEXT,
  imported_at TEXT NOT NULL,
  games       INTEGER NOT NULL DEFAULT 0,
  added       INTEGER NOT NULL DEFAULT 0
);
