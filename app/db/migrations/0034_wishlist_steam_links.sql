-- 0034: Steam-imported wishlist rows get their store link (QA r30, P06-F06).
--
-- The importer only started writing STEAM_STORE (app/wishlist_import.py) after
-- some Steam wishlist rows had already come in with url = '', so the card's
-- Open button answered "only http(s) links can be opened" on those rows. The
-- link is fully determined by the appid, so it is filled in here. Manual rows
-- and rows that already have a link are untouched.
UPDATE wishlist
   SET url = 'https://store.steampowered.com/app/' || source_id || '/'
 WHERE source = 'steam'
   AND COALESCE(source_id, '') <> ''
   AND COALESCE(url, '') = '';
