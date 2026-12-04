-- 0029: the stores audit round (2026-11).
--
-- 1. wishlist.igdb_checked_at — when orbit last tried to find this row's IGDB
--    game. Release dates, the calendar and the "X is out" notice all hang off
--    `igdb_id`, and only the hand-typed title autocomplete ever set one: most
--    rows of a real wishlist (every Steam import, and the manual ones added from
--    a search link) had none, so its `notices` table never held a single
--    `release` row. The checker now looks the id up (the store id where the
--    row has one, an EXACT title match otherwise) and stamps the attempt here,
--    so a game IGDB does not know yet is asked about once a week, not every
--    scan cycle. NULL = never tried.
ALTER TABLE wishlist ADD COLUMN igdb_checked_at TEXT;

-- 2. Notice titles that START with a Windows emoji. Stored freebie
--    notices begin with a wrapped-gift pictograph (the title builder used to
--    put one there); icons come from icons.js and the bell derives one from the
--    notice's kind, so an emoji in the title is duplicate AND banned. The
--    builder stopped; the rows it had already written still show in the bell.
--    Strip a leading character from the emoji planes (U+1F000..U+1FAFF = 126976
--    ..129791) together with the space or variation selector after it. Only
--    LEADING ones, and only in `title`: an emoji inside a game's own name is
--    that game's data. Re-running it changes nothing, and the numbered runner
--    never runs a script twice anyway.
UPDATE notices
   SET title = ltrim(substr(title, 2), ' ' || char(65039))
 WHERE unicode(title) BETWEEN 126976 AND 129791;
