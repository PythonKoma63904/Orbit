-- 0021: wishlist import (wave 1, additions round 2) — where a row came from
-- plus its alert tier.
-- source: 'manual' | 'steam' | 'gog'; source_id: Steam appid / GOG product id.
-- tier: 'must' (full price alerts + calendar) | 'someday' (all-time-low only).
-- Hand-added rows default to 'must'; imported rows are inserted as 'someday'.
ALTER TABLE wishlist ADD COLUMN source TEXT NOT NULL DEFAULT 'manual';
ALTER TABLE wishlist ADD COLUMN source_id TEXT;
ALTER TABLE wishlist ADD COLUMN tier TEXT NOT NULL DEFAULT 'must';
