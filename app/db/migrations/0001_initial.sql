CREATE TABLE games (
  id INTEGER PRIMARY KEY,
  title TEXT NOT NULL,
  sort_title TEXT NOT NULL,
  provider TEXT NOT NULL,
  provider_game_id TEXT,
  install_dir TEXT,
  exe_path TEXT,
  launch_uri TEXT,
  installed INTEGER NOT NULL DEFAULT 1,
  igdb_id INTEGER,
  sgdb_id INTEGER,
  summary TEXT,
  genres TEXT,
  developer TEXT,
  publisher TEXT,
  release_date TEXT,
  rating REAL,
  multiplayer TEXT NOT NULL DEFAULT 'unknown',
  multiplayer_user_set INTEGER NOT NULL DEFAULT 0,
  match_status TEXT NOT NULL DEFAULT 'unmatched',
  cover_path TEXT,
  background_path TEXT,
  icon_path TEXT,
  favorite INTEGER NOT NULL DEFAULT 0,
  hidden INTEGER NOT NULL DEFAULT 0,
  total_playtime_secs INTEGER NOT NULL DEFAULT 0,
  last_played_at TEXT,
  added_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  UNIQUE(provider, provider_game_id)
);

CREATE TABLE tags (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  color TEXT NOT NULL
);

CREATE TABLE game_tags (
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  tag_id INTEGER NOT NULL REFERENCES tags(id) ON DELETE CASCADE,
  PRIMARY KEY (game_id, tag_id)
);

CREATE TABLE play_sessions (
  id INTEGER PRIMARY KEY,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  started_at TEXT NOT NULL,
  ended_at TEXT,
  duration_secs INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE saved_views (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  filter_json TEXT NOT NULL,
  sort_json TEXT NOT NULL,
  created_at TEXT NOT NULL
);

CREATE INDEX idx_games_provider ON games(provider);
CREATE INDEX idx_sessions_game ON play_sessions(game_id);
