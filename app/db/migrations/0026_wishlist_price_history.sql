-- 0026: price history for wishlist rows (w3-price-history / w3-sale-memory).
--
-- 0018 stores only the CURRENT snapshot on the wishlist row itself, and each
-- check overwrites it — so after two years of running there was still exactly
-- one price per game and nothing to chart. This table is the missing half.
--
-- Rows are ITAD's own recorded price events (/games/history/v2, shape verified
-- live 2026-09-01), not our own polling: waiting for the scan cycle to
-- accumulate a year of snapshots would have shipped a feature that stays
-- hidden until 2027. One event = one shop changing its price at one moment.
--
-- PRIMARY KEY (wishlist_id, at, shop) is the dedupe: re-syncing overlaps the
-- window we already have, and two shops legitimately share a timestamp (ITAD
-- backfills a whole day at 02:00 — seen on Lantern Drift, GOG and Humble
-- both at 2025-09-01T02:00:00+02:00), so the shop has to be part of the key.
--
-- ON DELETE CASCADE: removing a game from the wishlist takes its history with
-- it. `migrate()` re-enables foreign_keys after every script, so this bites.
CREATE TABLE IF NOT EXISTS wishlist_price_history (
  wishlist_id   INTEGER NOT NULL REFERENCES wishlist(id) ON DELETE CASCADE,
  at            TEXT    NOT NULL,
  cents         INTEGER NOT NULL,
  regular_cents INTEGER,
  cut           INTEGER NOT NULL DEFAULT 0,
  shop          TEXT    NOT NULL DEFAULT '',
  PRIMARY KEY (wishlist_id, at, shop)
);

-- When we last ASKED ITAD for this row's history. Not derivable from the table:
-- a game whose price hasn't moved in three months has a newest event three
-- months old, so "newest event" as a freshness signal would re-fetch every
-- single scan cycle for exactly the games that need it least.
ALTER TABLE wishlist ADD COLUMN history_synced_at TEXT;
