-- 0039: "Out of Early Access" — the day to come back.
--
-- Some games the user has played are still in Early Access. orbit remembers which,
-- from Steam's own store answer (appdetails genre 70, "Early Access"), and
-- notices the day one of them reaches 1.0:
--   early_access             1 = Steam lists the game as Early Access,
--                            0 = Steam answered and it is not,
--                            NULL = Steam has never ANSWERED for it (never
--                            asked, or every ask failed). A failed check
--                            writes nothing here, so it can never read as
--                            "left Early Access" (app/early_access.py).
--   early_access_checked_at  when Steam last answered — the daily re-check of
--                            an Early Access game is due a day after this.
--   left_early_access_at     when orbit saw a game it knew as Early Access
--                            answer "not any more". Home's banner shows the
--                            game for a week from here; the bell says it once.
ALTER TABLE games ADD COLUMN early_access INTEGER;
ALTER TABLE games ADD COLUMN early_access_checked_at TEXT;
ALTER TABLE games ADD COLUMN left_early_access_at TEXT;
