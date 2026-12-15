-- 0040: a game's hours are the SUM of every launcher.
-- Each launcher's recorded hours are added together, and the game page shows
-- the hours recorded by each launcher next to them. This replaces the
-- 0035 rule (the HIGHEST of every source). The model:
-- docs/playtime.md.
--
-- A launcher read twice is still ONE launcher: Steam's account number and GOG
-- Galaxy's reading of Steam are the same clock, so the game's own store counts
-- once, the larger reading. That needs the import's reading of the game's own
-- store apart from the other launchers:
--   store_import_secs       the largest import reading of the game's OWN store
--                           (the launcher named by games.provider) — weighed
--                           against account_playtime_secs, never added to it
--   imported_playtime_secs  now: every OTHER launcher an import reports, each
--                           launcher once (its largest reading), added up
--                           (was: the highest import of all)
--
-- Both are written by ONE function from here on,
-- `games_repo.refresh_imported_hours`. This UPDATE is that function's answer
-- for a library imported under the old rule, written once in SQL; it is proven
-- identical to the function by
-- test_migration_0040_rewrites_the_columns_exactly_as_the_refresh_would.
-- A source's launcher is what follows the first ':' (`galaxy:xbox` -> xbox),
-- or the whole source when nothing does — `games_repo.launcher_of`.
ALTER TABLE games ADD COLUMN store_import_secs INTEGER;

UPDATE games SET
  store_import_secs = (
    SELECT MAX(s.secs) FROM playtime_sources s
     WHERE s.game_id = games.id
       AND COALESCE(NULLIF(substr(s.source, instr(s.source, ':') + 1), ''), s.source)
           = games.provider),
  imported_playtime_secs = (
    SELECT SUM(s.secs) FROM playtime_sources s
     WHERE s.game_id = games.id
       AND COALESCE(NULLIF(substr(s.source, instr(s.source, ':') + 1), ''), s.source)
           != games.provider
       -- one reading per launcher: the largest (ties: the first source by name)
       AND NOT EXISTS (
         SELECT 1 FROM playtime_sources t
          WHERE t.game_id = s.game_id
            AND COALESCE(NULLIF(substr(t.source, instr(t.source, ':') + 1), ''), t.source)
              = COALESCE(NULLIF(substr(s.source, instr(s.source, ':') + 1), ''), s.source)
            AND (t.secs > s.secs OR (t.secs = s.secs AND t.source < s.source))));
