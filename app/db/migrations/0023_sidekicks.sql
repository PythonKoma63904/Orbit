-- 0023: per-game sidekick apps (wave 7) — companion exes started with the
-- launch (Discord, mod managers), optionally closed when the session ends.
-- JSON: [{"name": "...", "target": "C:\\...\\x.exe", "close_on_exit": true}]
ALTER TABLE games ADD COLUMN sidekicks TEXT;
