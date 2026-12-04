-- Strike/bench system for the metadata fetcher.
-- Each automatic fetch that leaves a game unmatched/needs_review adds a strike;
-- once match_strikes reaches games_repo.STRIKE_LIMIT the game is "benched" and
-- the background scheduler stops re-queuing it on every launch (it kept pulling
-- the same hopeless titles forever). Persists across restarts so launches stay
-- quiet; the user re-tries from the Settings "Couldn't match" section, and any
-- successful match resets it to 0.
ALTER TABLE games ADD COLUMN match_strikes INTEGER NOT NULL DEFAULT 0;
