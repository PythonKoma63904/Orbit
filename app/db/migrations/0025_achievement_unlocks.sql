-- One row per unlocked achievement, whatever unlocked it.
--
-- PRIMARY KEY (game_id, api_name) IS the uniqueness constraint the poller
-- relies on: polling the same running game every 90 seconds must not be able
-- to record the same unlock twice, and a manual tick must not be able to
-- duplicate one Steam already reported. Every writer uses INSERT OR IGNORE and
-- reads back what it actually wrote.
--
-- `source` is 'steam' | 'manual' | 'orbit'. game_id 0 means an orbit
-- achievement about the whole library rather than about one game — which is
-- why there is no foreign key here.
CREATE TABLE IF NOT EXISTS achievement_unlocks (
  game_id     INTEGER NOT NULL,
  api_name    TEXT    NOT NULL,
  source      TEXT    NOT NULL,
  unlocked_at TEXT    NOT NULL,
  PRIMARY KEY (game_id, api_name)
);
