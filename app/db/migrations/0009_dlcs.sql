-- DLC / expansion list for a game (IGDB dlcs + expansions, and Steam appdetails
-- 'dlc' at view time). JSON array of {igdb_id, name, cover_url}.
ALTER TABLE games ADD COLUMN dlcs TEXT NOT NULL DEFAULT '[]';
