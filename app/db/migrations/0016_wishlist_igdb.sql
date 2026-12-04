-- Remember which IGDB game a wishlist entry is, so its card can open a real
-- in-app detail page with full metadata (cover, summary, screenshots, genres).
ALTER TABLE wishlist ADD COLUMN igdb_id INTEGER;
