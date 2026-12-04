-- Game journal (additions round): timestamped per-game entries — "where
-- I left off / what's next" notes to your future self, made for coming back
-- to a game after months. Separate from games.notes (freeform scratchpad).
CREATE TABLE journal (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id    INTEGER NOT NULL REFERENCES games(id) ON DELETE CASCADE,
    created_at TEXT    NOT NULL,
    kind       TEXT    NOT NULL DEFAULT 'note',
    body       TEXT    NOT NULL
);
CREATE INDEX idx_journal_game ON journal(game_id, created_at DESC);
