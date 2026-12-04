# Metadata and artwork

Sources: `app/metadata/queue.py`, `app/metadata/igdb.py`,
`app/metadata/sgdb.py`, `app/metadata/matcher.py`,
`app/metadata/media_cache.py`, `app/store_meta.py`, `app/server.py`.

## Keys

Each key works on its own (`app.config["HAS_KEYS"]` is true when either
factory returns a client; `METADATA_KEYS` says which):

- **IGDB only**: matching, details and IGDB's own cover, artwork (as hero)
  and screenshots. No logos or icons.
- **SteamGridDB only**: `process_art_only` finds the game by Steam/GOG id or
  by name and downloads cover, hero, logo and icon. No match, so no details;
  Fix match (`/api/metadata/search`, `/api/games/<id>/match`) answers 409
  asking for IGDB keys. A game that already has its SGDB id and a cover makes
  no request on later passes; one SGDB can't find collects strikes.
- **Both**: SteamGridDB's art first, IGDB fills the details and the gaps.

With neither, the scheduler never enqueues metadata work and games show the
title from the store or folder name, with a generated placeholder cover
(`app/web/js/cover-fallback.js`).

- **IGDB**: a Twitch developer application's Client ID + Client Secret
  (`igdb_client_id`, `igdb_client_secret`). `TwitchAuth` gets an app token
  from `id.twitch.tv/oauth2/token` and caches it; `create_app` keeps one
  `TwitchAuth` per credential pair for the life of the process. Requests to
  `api.igdb.com/v4` are spaced at least 0.26 s apart (IGDB allows 4/s per
  client) and a 429 is retried up to 4 times honouring `Retry-After`.
- **SteamGridDB**: an API key (`sgdb_api_key`) sent as a Bearer token to
  `www.steamgriddb.com/api/v2`.

## The worker

`MetadataWorker` (`app/metadata/queue.py`) is one background thread
(`metadata-worker`) with an in-memory queue (lost on exit; automatic passes
re-enqueue what is still missing). After a job that touched an API it waits so
jobs start at least 0.30 s apart. It is fed by:
- the scheduler after each cycle: new ids from account sync,
  `enqueue_unmatched(respect_strikes=True)` and `enqueue_coop_missing()`;
- the UI: `POST /api/metadata/refresh` (all / missing / one game),
  `POST /api/metadata/controller-refresh`, `POST /api/games/<id>/match`
  (user-chosen IGDB id, "Fix match"), `POST /api/metadata/benched/retry`.

State is visible through `GET /api/metadata/status` and
`GET /api/metadata/queue` (the Settings fetch queue and the taskbar progress).
A game whose automatic attempts fail `games_repo.STRIKE_LIMIT` times is
"benched" (`match_strikes`) and skipped by automatic passes until retried by
hand. Failure text shown in the UI never quotes the exception (which could
contain a URL with a secret).

## Matching pipeline (`process_game`)

1. **Fix match**: if the user picked an IGDB id, art and match-derived
   fields of the old match are forgotten first; the title is renamed to the
   match unless the title is locked.
2. **Reuse** a prior `confirmed`/`auto` match without searching.
3. **Id bridge**: Steam appid or GOG id → IGDB via `external_games`
   (status `auto`; downgraded to `needs_review` if the names are implausibly
   different).
4. **Title search**: a cleaned query (`matcher.search_title` strips ™/®,
   edition suffixes…), retried once with words split
   (`spaced_title`, e.g. `MYTHTheDarkAges`). `choose_match` scores
   candidates: below 0.72 → no match; `auto` needs ≥ 0.90 and a clear margin
   (≥ 0.03 over the runner-up, or an exact 1.0 alone); otherwise
   `needs_review`. A row that already had an `igdb_id` and now finds nothing
   becomes `needs_review`, not `unmatched`.
5. **Details**: `game_by_id` → `parse_game` (summary, genres, themes,
   keywords, franchises, developer/publisher, release date, ratings, videos,
   DLCs, `multiplayer` via `derive_multiplayer`, `coop` via `derive_coop`).
6. **Controller support** (only if empty): Steam `appdetails` for the
   game's appid (bridged via IGDB for non-Steam games) → `full`/`partial`/`none`.
7. **Time to beat** (only if empty): IGDB `game_time_to_beats` → `hltb_*`
   columns (the column names are historical; HowLongToBeat is no longer
   used).
8. **Art**: SteamGridDB id by Steam/GOG id, else by name search; first static
   600×900 grid (cover), hero, logo, icon. Fallbacks from IGDB images
   (`images.igdb.com`): `cover_big_2x` cover, `1080p` artwork/screenshot as
   hero, `screenshot_big` screenshots.
9. `media_cache.download_media` downloads into `<data>/media/…` (atomic
   writes, files checked by magic bytes so an HTML error page is never kept
   as a picture), then `games_repo.apply_metadata` writes the row, honouring
   `user_locked`.

`match_status` values: `unmatched`, `needs_review`, `auto`, `confirmed`.

## Custom art

- `GET /api/artsearch`, `GET /api/games/<id>/art-options` list SteamGridDB
  alternatives; `POST /api/games/<id>/art` downloads a pick as
  `<id>-custom.<ext>`.
- `POST /api/games/<id>/art-surface` (`app/art_surface.py`) sets a picture
  for one surface only (`hero`, `home`, `cover`, `thumb`), stored in
  `settings.game_art`; resolved in the browser by `app/web/js/game-art.js`.
- `POST /api/art/localize` downloads a remote art URL into `media/`.
- `POST /api/games/<id>/reset-info` removes every user lock on the row and
  the game's custom cover/background files, so the next fetch may rewrite
  everything.

## Other per-game information (fetched on demand, cached in memory)

| Route | Module | Source |
|---|---|---|
| `/api/games/<id>/store-extras` | `store_meta.fetch_store_extras` | Steam current players (`ISteamUserStats/GetNumberOfCurrentPlayers`), reviews (`store.steampowered.com/appreviews`), `appdetails` |
| `/api/games/<id>/trailer` | `store_meta.fetch_trailer` | Steam `appdetails` movies → HLS URL + thumbnail |
| `/api/games/<id>/dlc` | `store_meta.resolve_dlc` | Steam `appdetails` per DLC |
| `/api/games/<id>/hltb` | IGDB | row cache, else one IGDB time-to-beat call |
| `/api/games/<id>/achievements` | `app/achievements.py` | Steam `GetSchemaForGame` + `GetPlayerAchievements` (needs the Steam connection's key + SteamID), merged with local unlocks |
| `/api/games/<id>/news` | `app/game_news.py` | Steam `ISteamNews/GetNewsForApp` (keyless) |
| `/api/games/<id>/pcgw` | `app/pcgw.py` | PCGamingWiki cargo API (page URL) |
| `/api/games/<id>/save-candidates` | `app/save_locate.py` | PCGamingWiki wikitext save-location templates, expanded and checked on disk |

Non-Steam games reach Steam endpoints by bridging their IGDB id to a Steam
appid (`IGDBClient.steam_appid_by_game_id`).
