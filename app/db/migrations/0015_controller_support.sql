-- Controller support level for couch mode: 'full' | 'partial' | 'none'.
-- NULL = unknown (non-Steam game with no Steam-appid bridge yet, or not fetched).
-- Auto-filled from Steam appdetails (categories 28=full / 18=partial); the user
-- can override it by hand (locked against refetch, like multiplayer). Backfills
-- on the next "Fetch metadata for all games".
ALTER TABLE games ADD COLUMN controller_support TEXT;
