-- Cached Steam achievements per game (schema + the user's unlocks).
CREATE TABLE achievements_cache (
  game_id INTEGER PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
  json TEXT NOT NULL,
  fetched_at TEXT NOT NULL
);
