# Data: folder, settings, database, backup

Sources: `app/config.py`, `app/db/__init__.py`, `app/db/migrations/*.sql`,
`app/db/*_repo.py`, `app/sync/connections_repo.py`, `app/backup.py`,
`app/game_files.py`, `app/atomic.py`, `app/single_instance.py`,
`app/wallpaper.py`, `app/wallpaper_auto.py`, `app/save_backup.py`.

## The data folder

`config.get_data_dir()`:

1. `UNILIB_DATA_DIR` if set (tests and verification copies use this);
2. Windows: `%APPDATA%\Universal Library`;
3. elsewhere: `$XDG_DATA_HOME/Universal Library` or
   `~/.local/share/Universal Library`.

`ensure_data_layout` creates `media/covers`, `media/backgrounds`,
`media/icons`, `media/screenshots`, `media/wishlist`, `exports`, `logs`.
Everything else is created on demand.

| Path | Written by | What |
|---|---|---|
| `library.db` (+ `-wal`, `-shm`) | everything via `app/db` | The SQLite library (WAL mode). |
| `settings.json` | `app/config.py` | User settings. Holds the IGDB/SteamGridDB/ITAD API keys. |
| `settings.json.bad-<stamp>` | `app/config.py` | A copy of a settings file that could not be parsed. |
| `connections.json` | `app/sync/connections_repo.py` | Store-account tokens / keys and sync state, one entry per connector. Never put in a backup. |
| `orbit.port` | `app/single_instance.py` | The port the running orbit serves on (read by a second launch and by the installer). Removed at exit. |
| `logs/app.log` (+ `.1`…`.5`) | `app/log.py` | Rotating log, 1 MB per file. |
| `media/` | metadata worker, art routes | Art, named by game id: `covers/`, `backgrounds/`, `logos/`, `icons/` (`<id>.<ext>`, `<id>.igdb.<ext>`, `<id>-custom.<ext>`, `<id>-<surface>.<ext>`), `screenshots/<id>/`, `wishlist/` (keyed by wishlist id), `shortcut-icons/<id>.ico`. |
| `media/.thumbs/<width>/` | `/media/thumb/` route | Resized WebP cache. Derived; excluded from backups. |
| `webview/` | WebView2 | The window's persistent browser profile (localStorage, HTTP cache). |
| `exports/` | backup, Stats poster | Default destination of backup zips and of the year poster `orbit-<year>-in-games.png`. |
| `save-backups/<game id>/` | `app/save_backup.py` | Save-game snapshots, taken when a session ends. The root can be moved with `save_backup.dest`. |
| `wallpapers/` | `app/wallpaper.py` | Finished wallpaper images Windows points at (newest 24 kept), plus `auto.json` — this PC's wallpaper state for rotation/undo. Never backed up. |
| `library.db.incoming`, `media.incoming`, `*.replaced` | `app/backup.py` | Transient staging during a restore. |

All small JSON state files are written through `app/atomic.py`: one lock per
path, a unique temp file per write, then `os.replace`.

### What a game id names outside the database

`app/game_files.py` lists it: art files under `media/`, the thumbnail cache,
`media/shortcut-icons/<id>.ico`, save snapshots, `achievement_unlocks` rows
(no foreign key) and id-keyed settings (`game_art`, `junk_reviewed`,
`display.home_excluded`). Deleting a game calls `game_files.forget`; at
start-up `sweep_orphans` clears art, unlock rows and id-keyed settings for ids
no game owns (save snapshots of a vanished game are **kept**), and raises the
id floor past every id still named on disk. An empty library clears nothing.

## settings.json

`DEFAULT_SETTINGS` in `app/config.py` is the schema. Reading lays the file
over the defaults key by key (`_sanitized`): a value of the wrong type or out
of range is replaced by its default (logged by name, never by value), unknown
top-level keys survive, and keys listed in `DEAD_KEYS` are pruned. UTF-8 with
or without BOM and UTF-16 files are accepted. An unparsable file is copied to
`settings.json.bad-<stamp>`, orbit runs on defaults, and the broken file is
left in place until a real change is saved.

Writing from the UI goes through `PUT /api/settings` → `config.apply_patch`:
the client sends only what changed; groups merge key by key; lists, maps and
scalars replace whole; `null` resets a non-group key to its default; a wrong
type, an out-of-range number, an unknown top-level key, an invalid hotkey
(or two hotkeys on one combo), an unknown `store_region` and a
`save_backup.dest` folder orbit cannot create or write into
(`routes._check_snapshot_folder`) are refused with a `SettingsError`
(HTTP 400, `{"error", "field"}`).

`GET /api/settings` returns the whole file, API keys included, to the page;
`GET /api/settings/defaults` returns `DEFAULT_SETTINGS`.

A dict whose default is **non-empty** is a *group* (merged); a dict whose
default is `{}` is a *map* keyed by library ids (replaced whole) —
`config.is_group`.

### Keys and defaults

| Key | Default | Meaning |
|---|---|---|
| `port` | `8756` | Preferred local port (1–65535). Falls back to a free port if busy. |
| `scan_roots` | `[]` | Linked folders scanned for standalone games (each sub-folder = a game). |
| `igdb_client_id`, `igdb_client_secret` | `""` | Twitch/IGDB credentials. |
| `sgdb_api_key` | `""` | SteamGridDB key. |
| `itad_api_key` | `""` | IsThereAnyDeal key (wishlist prices, bundles, Epic deals). |
| `official_stores_only` | `false` | Price comparison ignores key resellers. |
| `store_region` | `""` | Country code for prices; `""` = follow the Windows region. A pre-existing file with `onboarded: true` and no key reads as `"DE"`. |
| `followed_studios` | `null` | `null` = not set up, else a list. |
| `hotkeys` | `{enabled: true, journal: "ctrl+alt+j", summon: "ctrl+alt+o"}` | Global shortcuts. Read once at start-up. |
| `autostart` | `{enabled: false, boot_to_couch: false}` | Mirror of the per-user Windows Run entry; jump into couch mode at start if a pad is connected. |
| `collection_covers`, `collection_leads`, `folder_art`, `game_art` | `{}` | Per-id art choices (maps). `game_art["<id>"]` holds per-surface picks (`hero`, `home`, `cover`, `thumb`). |
| `hidden_captures`, `junk_reviewed` | `[]` | Hidden screenshots; ids confirmed as real games in the "not a game" review. |
| `auto_scan` | `{on_start: true, interval_hours: 6, include_account_sync: true}` | Scheduler. `interval_hours` 0–168; 0 = off. |
| `tray` | `{minimize_on_launch: true}` | Hide the window to the tray when a game is launched. |
| `discord` | `{enabled: false, app_id: ""}` | Discord Rich Presence (needs your own Discord application id). |
| `save_backup` | `{keep: 5, dest: ""}` | Snapshots kept per game (1–50); destination root (`""` = data folder). |
| `wallpaper` | `{rotate: false, every_mins: 30, source: "most_played", collection_id: 0, follow_play: false}` | Desktop wallpaper automation; `every_mins` 10–1440; `source` is `most_played`, `favorites` or `collection`. |
| `onboarded` | `false` | The first-run wizard has been completed. |
| `auto_update` | `false` | Update orbit automatically from its GitHub releases (`app/updater.py`). Off until the user turns it on, in Settings → Automation → Updates or on the wizard's last step. |
| `display` | group, see below | Everything about how the UI looks. |

`display` keys: `poster_size` (`"m"`), `library_view` (`"grid"`),
`show_titles` (false), `hero_trailer` (true), `launch_splash` (true),
`merge_duplicates` (true), `accent` (`""`), `theme` (`"midnight"`),
`art_accent` (true), `accents` (`{}` map, accent per theme), `start_page`
(`"home"`), `default_sort` (`"title"`), `reduce_motion` (`"off"`),
`clean_covers` (false), `glass_badges` (true: the badges on covers are
frosted glass; false = a plain backing, no blur), `logo_titles` (false),
`couch` (group:
`autoEnter: "prompt"`, `openOn: "resume"`, `hideNoController: false`,
`sounds: false`, `attractIdleMins: 4` (fractional allowed),
`attractPool: "all"`, `look: ""`, `cardSize: "m"`), `nav` (group of booleans,
all true: `collections`, `wishlist`, `stats`, `tags`, `saved_views`,
`favorites`, `backlog`, `store`, `home`, `finished`), `hidden_providers`
(`[]`), `pinned_collections` (`[]`), `notifications` (`"toast"`),
`store_alerts` (`"deals"`: `deals` | `free` | `off`), `home_excluded` (`[]`),
`home_rows` (group of booleans, all true: `collections`, `continue_playing`,
`untouched`, `favorites`, `free`, `top_rated`, `recommended`, `updated`,
`added`, `deals`, `wishlist_drops`, `coming_up`, `coming`, `backlog`),
`home_order` (`null` or a list), `sidebar_w` (230), `wall_only` (false),
`wishlist_sort` (`"added"`).

`tests/test_settings_schema.py` checks both directions: every default key is
read somewhere, and every `display.*` key the UI reads is declared.

## The database

SQLite, one file, opened only through `app/db/__init__.py:connect()`
(WAL, `busy_timeout` 5 s, `foreign_keys` ON). Schema version lives in
`schema_meta(version)`. Migrations are `app/db/migrations/NNNN_name.sql`
(currently 0001–0033), applied in order at every start by `migrate()`, each
inside one transaction together with its version bump. Because
`foreign_keys` is ON during migrations, a migration must not DROP or rebuild
a table that other tables reference (the DROP would cascade-delete rows).

### Tables (final shape after 0033)

**`games`** — one row per game, `UNIQUE(provider, provider_game_id)`.
- Identity: `id` (plain INTEGER PRIMARY KEY — ids are kept from being reused
  by `game_id_floor`, see below), `title`, `sort_title`, `sort_as`,
  `provider` (`steam`, `epic`, `gog`, `battlenet`, `xbox`, `ubisoft`,
  `manual`, or `folder-<hash>` for linked-folder games), `provider_game_id`.
- Install/launch: `install_dir`, `exe_path`, `launch_uri`, `launch_args`,
  `play_actions` (JSON list), `installed`, `owned`, `store_url`, `sidekicks`
  (JSON), `no_splash`, `install_size_bytes`, `size_measured_at`.
- Metadata: `igdb_id`, `sgdb_id`, `summary`, `genres`, `themes`, `keywords`,
  `franchises` (JSON), `developer`, `publisher`, `release_date`, `rating`,
  `critics_rating`, `videos`, `multiplayer` (`lan|lan_online|online|none|unknown`),
  `multiplayer_user_set` (legacy), `coop`, `controller_support`, `dlcs`
  (JSON), `hltb_main_secs`, `hltb_extra_secs`, `hltb_full_secs`,
  `match_status`, `match_strikes`, `updated_at_provider`.
- Art paths: `cover_path`, `background_path`, `icon_path`, `logo_path`.
- User state: `favorite`, `hidden`, `user_rating`, `completion_status`
  (default `unset`), `notes`, `user_locked` (JSON list of fields a scan or
  metadata refresh must not overwrite).
- Time: `total_playtime_secs`, `last_played_at`,
  `account_playtime_secs`, `account_last_played_at`, `manual_playtime_secs`,
  `added_at`, `updated_at`.

**`play_sessions`** — `id`, `game_id`→games (cascade), `kind`
(`game` | `client`), `started_at`, `ended_at`, `duration_secs`.
`UNIQUE(game_id, kind, started_at)`.

**`open_sessions`** — running sessions saved once a minute
(`game_id`, `kind`, `started_at`, `last_seen`, `duration_secs`;
PK `(game_id, kind)`). Filed at next start.

**`playtime_mode`** — one row, `counts_client` 0/1: whether a game's
"client" time (League of Legends' client) counts as its playtime.

**`counted_sessions`** (VIEW) — the sessions that count as play under the
current `playtime_mode`. With the switch off: `kind = 'game'`. On: every
client session plus any game session no client session covers.

**`tags`** (`name` unique, `color`) and **`game_tags`** (cascade both ways).

**`saved_views`** — named library filter+sort (`filter_json`, `sort_json`).

**`user_collections`** (`name` unique, `sort`) and
**`user_collection_games`** (cascade both ways).

**`wishlist`** — `title`, `url`, `cover_path`, `added_at`, `igdb_id`,
`igdb_checked_at`, `release_date`, `source` (`manual` or an import source)
+ `source_id`, `tier` (default `must`), ITAD price fields (`itad_id`,
`last_price_cents`, `last_regular_cents`, `last_price_cut`,
`last_price_shop`, `last_price_url`, `last_checked_at`, `price_currency`),
alert fields (`alert_below_cents`, `alert_currency`, `notified_price_cents`,
`drop_ack_cents`), `history_synced_at`.

**`wishlist_price_history`** — `(wishlist_id, at, shop)` PK, `cents`,
`regular_cents`, `cut`.

**`save_backups`** — per-game save path, `enabled`, `last_backup_at`.

**`achievements_cache`** — per-game JSON snapshot + `fetched_at`.

**`achievement_unlocks`** — `(game_id, api_name)` PK, `source`
(`steam` | `manual` | `orbit`), `unlocked_at`. No foreign key: `game_id 0`
holds orbit's own library-wide achievements. A trigger deletes a game's rows
when the game is deleted.

**`journal`** — per-game notes (`kind` default `note`, `body`, `created_at`).

**`notices`** — the notification bell: `kind`, `ref` (`UNIQUE(kind, ref)`),
`title`, `body`, `url`, `image`, `created_at`, `seen_at`.

**`game_id_floor`** — one row: the highest game id ever used. Every insert
into `games` names its id explicitly as `max(floor, max(id)) + 1`
(`games_repo.NEXT_GAME_ID`) and a trigger raises the floor, so a deleted
game's id is never handed to a new game.

### Repositories

`app/db/games_repo.py` (games, sessions, stats queries; `record_session` is
idempotent and grow-only; `is_play` is the one definition of a session that
counts as a day played: it has an `ended_at` and lasted more than zero
seconds), `tags_repo.py`, `views_repo.py`, `collections_repo.py`,
`wishlist_repo.py`, `journal_repo.py`.

A detected game that disappears is flagged `installed = 0`, never deleted
(`upsert_detected`). A scan does not overwrite a hand-typed title, a
Fix-match title or a re-linked path (fields named in `user_locked` and
related locks).

## Backup and restore

`app/backup.py`; UI in Settings; routes `POST /api/backup/export`,
`GET /api/backup/status`, `POST /api/backup/inspect`,
`POST /api/backup/import`.

**Export** writes one zip (default `<data>/exports/`): a consistent copy of
`library.db` made with the SQLite backup API, `settings.json` (API keys
removed unless "include secrets" is asked), `media/` without `.thumbs` and
`.tmp` files, `save-backups/`, and `manifest.json` written **last** (schema
version, counts, a settings fingerprint). `connections.json` is never
included.

**Import** replaces the library:
1. Refuse a zip missing `library.db` or `manifest.json`, an unreadable
   manifest, or a schema newer than this build.
2. Stage the database beside the live one (`library.db.incoming`), run
   `PRAGMA quick_check`, migrate it to the current schema; stage media.
3. Swap, keeping the old library reachable via a hard link; any failure
   takes every completed step back.
4. Save snapshots are merged in, never replaced.
5. Settings (unless declined) are laid over the current ones by
   `restored_settings`: groups merge; maps and lists replace whole; a key the
   backup lacks keeps its current value; API keys (`SECRET_KEYS` =
   IGDB id/secret, SGDB, ITAD) come back only if the backup carries a
   non-empty value; `THIS_PC_KEYS` (`port`, `autostart.enabled`,
   `store_region`) keep this PC's values.

Tests: `tests/test_backup.py`, `tests/test_ui_restore.py`.
