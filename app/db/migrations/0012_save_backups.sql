-- Local save-game backups: which folder to snapshot per game (no cloud).
CREATE TABLE save_backups (
  game_id INTEGER PRIMARY KEY REFERENCES games(id) ON DELETE CASCADE,
  save_path TEXT NOT NULL,
  enabled INTEGER NOT NULL DEFAULT 1,
  last_backup_at TEXT
);
