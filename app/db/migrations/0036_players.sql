-- 0036: how many of you tonight .
--
-- IGDB's multiplayer_modes was always fetched and everything but "co-op: yes"
-- (0031) was thrown away. Keep the numbers:
--   players_online  the most players IGDB says can play online (onlinemax /
--                   onlinecoopmax, the biggest across its platform rows)
--   players_local   the most on ONE PC (offlinemax / offlinecoopmax)
--   same_screen     1 = two or more can play on one screen (local co-op,
--                   split-screen or local versus), 0 = IGDB says no or says
--                   nothing, NULL = never asked. The worker's light `coop` job
--                   fills all three for every matched game where this is NULL.
--   players_typed   the number the user typed, typed on the game page where IGDB has none.
--                   Nothing but that PATCH writes it: not a fetch, not the
--                   backfill, not a scan (tests/test_players.py).
-- A number below 2 is stored as NULL: one player is not a party.
ALTER TABLE games ADD COLUMN players_online INTEGER;
ALTER TABLE games ADD COLUMN players_local INTEGER;
ALTER TABLE games ADD COLUMN same_screen INTEGER;
ALTER TABLE games ADD COLUMN players_typed INTEGER;
