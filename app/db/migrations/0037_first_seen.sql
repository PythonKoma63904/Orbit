-- 0037: games.first_seen_at — when orbit first saw a game ARRIVE.
--
-- The game page's "Still refundable on Steam" line counts Steam's 14 days from
-- here, so it means "came in after orbit already knew this store's library".
-- `added_at` can't say that: the first sync of an account inserts every game
-- the user has owned for years with added_at = now. NULL = present when orbit first
-- learnt the library (or before), and so never "new". From now on
-- games_repo.upsert_owned / upsert_detected write it.
ALTER TABLE games ADD COLUMN first_seen_at TEXT;

-- A library that already exists is back-filled from added_at. Per store, the
-- minute holding the most rows is the first sync (for example 114 Steam games at
-- 2026-06-14 16:01); anything in it, before it, or within ten minutes after it
-- (a sync that ran across the minute) was there from the start. After that, a
-- row counts as an arrival unless its minute holds more than ten of that
-- store's rows - a crowd is a library being read, not a purchase.
UPDATE games
   SET first_seen_at = added_at
 WHERE added_at IS NOT NULL
   AND added_at > strftime('%Y-%m-%dT%H:%M:%S',
         (SELECT substr(b.added_at, 1, 16) FROM games b
           WHERE b.provider = games.provider AND b.added_at IS NOT NULL
           GROUP BY substr(b.added_at, 1, 16)
           ORDER BY COUNT(*) DESC, substr(b.added_at, 1, 16) DESC
           LIMIT 1) || ':00', '+10 minutes')
   AND (SELECT COUNT(*) FROM games c
         WHERE c.provider = games.provider
           AND substr(c.added_at, 1, 16) = substr(games.added_at, 1, 16)) <= 10;
