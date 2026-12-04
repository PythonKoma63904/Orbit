-- Wave 1 organization layer. completion_status (backlog), notes, and a custom
-- "sort as" override on games; plus user-defined (manual) collections.
-- completion_status ∈ unset · plan · playing · beaten · completed · abandoned.
ALTER TABLE games ADD COLUMN completion_status TEXT NOT NULL DEFAULT 'unset';
ALTER TABLE games ADD COLUMN notes TEXT NOT NULL DEFAULT '';
ALTER TABLE games ADD COLUMN sort_as TEXT;          -- custom "sort as" override

CREATE TABLE user_collections (
  id INTEGER PRIMARY KEY,
  name TEXT NOT NULL UNIQUE,
  created_at TEXT NOT NULL
);
CREATE TABLE user_collection_games (
  collection_id INTEGER NOT NULL REFERENCES user_collections(id) ON DELETE CASCADE,
  game_id INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
  PRIMARY KEY (collection_id, game_id)
);
