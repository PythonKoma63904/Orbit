ALTER TABLE games ADD COLUMN user_locked TEXT NOT NULL DEFAULT '[]';
UPDATE games SET user_locked = '["multiplayer"]' WHERE multiplayer_user_set = 1;
