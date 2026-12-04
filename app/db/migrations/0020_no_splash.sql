-- Launch splash: per-game opt-out for games that boot instantly.
ALTER TABLE games ADD COLUMN no_splash INTEGER NOT NULL DEFAULT 0;
