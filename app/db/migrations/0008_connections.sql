-- Account-sync (connectors) columns. owned = confirmed in an account
-- library via sync; kept separate from installed (the detector owns that).
ALTER TABLE games ADD COLUMN owned INTEGER NOT NULL DEFAULT 0;
ALTER TABLE games ADD COLUMN account_playtime_secs INTEGER;
ALTER TABLE games ADD COLUMN account_last_played_at TEXT;
ALTER TABLE games ADD COLUMN store_url TEXT;
