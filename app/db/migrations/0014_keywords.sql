-- IGDB keywords = granular gameplay descriptors (roguelike, tower defense,
-- bullet hell, soulslike…) the broad genres/themes don't capture. Populated on
-- the next metadata refresh; powers the "Genre & style" filter facet.
ALTER TABLE games ADD COLUMN keywords TEXT;
