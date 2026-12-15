# Playtime, achievements, save backups

Sources: `app/playtime/watcher.py`, `app/api/routes.py` (launch),
`app/riot.py`, `app/db/games_repo.py`, migrations 0028/0032,
`app/achievement_poll.py`, `app/steam_local_stats.py`,
`app/orbit_achievements.py`, `app/save_backup.py`.

## What gets timed

orbit times a session only for a game **launched from orbit** whose row has
an `install_dir`: `POST /api/games/<id>/launch` calls
`WATCHER.track(game_id, install_dir, client_dir=…)`. Games started outside
orbit, and games without an install folder, are not timed by orbit (their
store-reported `account_playtime_secs` is still shown if an account is
connected; `manual_playtime_secs` can be entered by hand).

## The watcher

`PlaytimeWatcher` polls the process list (`psutil`) every **5 s**. A game is
"running" while any process's exe path lies inside its install folder
(so a game started by Steam on orbit's behalf is still seen).

Constants (`app/playtime/watcher.py`):

| Name | Value | Meaning |
|---|---|---|
| `POLL_INTERVAL_SECS` | 5 | Tick. |
| `FIRST_SIGHT_TIMEOUT_SECS` | 30 min | How long after Play the game may take to appear (patching, store login, lobby). |
| `ABSENCE_TIMEOUT_SECS` | 20 | A session ends this long after the process was last seen. |
| `HANDOFF_MAX_SECS` | 60 | A sighting shorter than this that vanishes is treated as a launcher stub handing off, held rather than filed. |
| `GRACE_SECS` | 10 min | Keep watching after a stub vanishes or a session ends (self-restart, next match). |
| `SLEEP_GAP_SECS` | 15 | A longer gap between ticks means the PC slept: the session ends at its last sighting. |
| `HEARTBEAT_SECS` | 60 | Running sessions are written to `open_sessions`. |
| `MAX_SAVE_ATTEMPTS` | 8 | A failed save is retried with back-off up to 10 min, then dropped. |

Durations are measured with `time.monotonic`; the wall clock only labels
`started_at`/`ended_at`, so changing the system clock cannot produce
negative time.

On exit, `__main__` calls `watcher.flush_all()` first. At the next start,
`games_repo.close_open_sessions` files whatever the heartbeat left in
`open_sessions` (a killed process or a Windows shutdown loses at most a
minute).

### Filing a session

`games_repo.record_session` is idempotent: a session is identified by
`(game_id, kind, started_at)` (unique index); a second copy can only make it
longer. The game's `total_playtime_secs` and `last_played_at` move by what
the row changed in the `counted_sessions` view. After filing, `server.py`
runs the save backup for the game and closes its sidekicks.

### League of Legends client time

For Riot games `riot.watch_folders` returns the match folder and the client
folder; the client is tracked as `kind = 'client'`. `playtime_mode.counts_client`
(`GET/PUT /api/playtime/client-time`) decides whether client time counts as
playtime; the `counted_sessions` view applies the rule so every surface
agrees.

### What counts as a day played

`games_repo.is_play(session)` — the session has an `ended_at` and lasted
more than 0 s. Used by the Stats queries (daily grid, active days, streaks,
session lengths) and by `orbit_achievements`. `totals.sessions` still counts
every launch.

## Achievements

- **Per game, on demand**: `GET /api/games/<id>/achievements` — Steam schema
  and player achievements via the Web API (`app/achievements.py`; needs the
  Steam connection's API key and SteamID; cached in `achievements_cache`),
  merged with stored unlocks. `POST /api/games/<id>/achievements/<api_name>`
  ticks one by hand (`source = 'manual'`).
- **While playing**: `AchievementPoller` (`app/achievement_poll.py`) runs
  every **90 s** but only while the watcher reports a running game. New
  unlocks become `achievement_unlocks` rows and `notices` of kind
  `achievement` (shown as toasts). After a failure it skips 4 polls. Its first
  source is Steam's own local stats cache
  (`<steam>\appcache\stats\UserGameStats_<steamid3>_<appid>.bin` +
  schema file, `app/steam_local_stats.py`) — no key, works with a private
  profile, read-only; the Web API is the second source. Once per launch,
  `sweep_local()` silently records every unlock already in that cache for
  all Steam games (no toasts).
- **orbit's own badges**: `app/orbit_achievements.py`, library-wide, stored
  with `game_id = 0`; `GET /api/achievements/orbit`.

## Save backups

`app/save_backup.py`. A game with a `save_backups` row (path chosen by the
user, optionally suggested by `GET /api/games/<id>/save-candidates`) is
zipped into `<save base>/save-backups/<game id>/` whenever one of its
sessions ends; the newest `save_backup.keep` (default 5) are kept. Routes:
`GET/PUT/DELETE /api/games/<id>/save-backup`, `…/save-backup/run`,
`…/save-backup/restore`.

## Hours from every source

A game can have hours from three kinds of source: what orbit timed
(`total_playtime_secs`), the store account's lifetime number
(`account_playtime_secs`), and imported numbers in `playtime_sources`
(migration 0035), one row per game per source such as `galaxy:xbox`.
`games_repo.effective_playtime` decides the one number every page shows:
the SUM of every launcher, or the single source chosen on the game page
(`games.playtime_pick`). One launcher read twice counts once: the game's own
store is taken as the larger of its two readings (the account number and
GOG Galaxy's reading of the same store). The browser's
`game-signals.js effectiveSecs` mirrors it; both are tested against the same
table, `tests/js/fixtures/playtime-cases.json`.

**GOG Galaxy import** (`app/galaxy_hours.py`, Settings → Your library →
*Bring in hours from GOG Galaxy*). GOG Galaxy 2.0 stores per-platform hours
in `C:\ProgramData\GOG.com\Galaxy\storage\galaxy-2.0.db`. orbit copies
that file (and its `-wal`) to a temporary folder, reads the copy, and only
then writes its own database, in one transaction. Galaxy releases are
matched by release key, then by Galaxy's `allGameReleases` list, then by
normalised title; a played game with no match is added to the library
(owned, not installed; Xbox games keyed by `titleId`). The import never
changes orbit's own timed hours, the account number, hand-entered hours or a
game's title. After the first manual import, the scheduled scan re-reads the
file when its size or modification time changes.
