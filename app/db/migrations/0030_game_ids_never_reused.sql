-- 0030: a game's id is never handed to another game (audit PERS-05).
--
-- `games.id` is a plain INTEGER PRIMARY KEY, so SQLite gives a new row
-- max(id) + 1 — and after the newest game is deleted, the next game added gets
-- ITS id. Everything orbit files under a game's id then belonged to the new
-- one: the art in media\ (which the metadata worker reuses when it finds a file
-- there), hand-ticked achievement_unlocks (no foreign key), save snapshots in
-- save-backups\<id>\ and the id-keyed settings (game_art, junk_reviewed,
-- display.home_excluded). A real library already had a deleted id
-- whose cover, hero, logo and screenshots were still on disk.
--
-- AUTOINCREMENT would need `games` rebuilt, and a rebuild is a DROP: with
-- foreign_keys ON (it is, for every migration) that would cascade-delete every
-- play session, tag, journal entry and collection membership. So instead:
--
-- 1. `game_id_floor` holds the highest id any game has ever had. Every insert
--    in games_repo names its id explicitly as one past it (NEXT_GAME_ID), and
--    a trigger moves the floor up with every insert, whoever made it. Seeded
--    here from the ids the database can see; `app/game_files.py` raises it
--    past any id still named on disk or in settings at start-up.
CREATE TABLE IF NOT EXISTS game_id_floor (id INTEGER NOT NULL);
INSERT INTO game_id_floor (id)
  SELECT MAX(COALESCE((SELECT MAX(id) FROM games), 0),
             COALESCE((SELECT MAX(game_id) FROM achievement_unlocks), 0))
  WHERE NOT EXISTS (SELECT 1 FROM game_id_floor);
CREATE TRIGGER IF NOT EXISTS game_id_floor_follows_inserts
  AFTER INSERT ON games
  WHEN NEW.id > (SELECT id FROM game_id_floor)
BEGIN
  UPDATE game_id_floor SET id = NEW.id;
END;

-- 2. achievement_unlocks has no foreign key (game_id 0 is orbit's own,
--    library-wide achievements), so nothing removed a deleted game's unlocks.
--    Whatever deletes a game row — a manual delete, a removed folder, the scan
--    folding a renamed id — now takes them with it.
CREATE TRIGGER IF NOT EXISTS a_deleted_game_takes_its_unlocks
  AFTER DELETE ON games
  WHEN OLD.id <> 0
BEGIN
  DELETE FROM achievement_unlocks WHERE game_id = OLD.id;
END;
