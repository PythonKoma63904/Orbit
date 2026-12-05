# Architecture

orbit is one Python process that serves a local web app and shows it in a
native window. Everything in this page is read from `app/__main__.py`,
`app/server.py`, `app/single_instance.py`, `app/log.py`, `app/db/__init__.py`
and `app/config.py`.

## Start-up sequence

Entry point: `python -m app` (`app/__main__.py`). The packaged build runs
`packaging/orbit_main.py`, which calls the same `main()`.

Command-line flags (`_parse_args`):

| Flag | Effect |
|---|---|
| *(none)* | Normal mode: server + pywebview window + tray + hotkeys + pad watcher. |
| `--browser` | Serve, then open the UI in the default browser after 1 s. No window, tray, hotkeys or pad watcher. |
| `--headless` | Serve only — no window, browser tab, tray, hotkeys or `orbit://` registration. Used by the packaged-build smoke test. |
| `--minimized` | Create the window hidden (autostart uses this). |
| `orbit://…` (positional) | A protocol link, e.g. `orbit://launch/<id>`. |

`main()` runs in this order:

1. `_set_windows_app_id()` — sets the Windows AppUserModelID `orbit.desktop.app`
   (`app/branding.py`) so the taskbar groups orbit as its own app.
2. Resolve the data directory (`config.get_data_dir()`) and create its
   sub-folders (`config.ensure_data_layout`). See [data.md](data.md).
3. **Single-instance claim** (`single_instance.claim`) — before logging,
   database access or any thread. See below. A second launch hands itself to
   the running orbit and exits here.
4. `setup_logging(<data>/logs)` — rotating `app.log` (1 MB × 5 backups) plus
   console output when a console exists. Uncaught exceptions and dying threads
   are logged (`sys.excepthook`, `threading.excepthook`).
5. Load settings and save them once (writes defaults on first run; never
   overwrites an unreadable file — see [data.md](data.md)).
6. Bind `127.0.0.1:<settings.port>` (default **8756**) with
   `SO_EXCLUSIVEADDRUSE`. If that port is taken, bind a free port instead.
   The actual port is written to `<data>/orbit.port`.
7. `create_app(base)` (`app/server.py`) — runs migrations, builds the Flask
   app and every worker object (not yet started).
8. File play sessions a killed previous run left open
   (`games_repo.close_open_sessions`) and sweep files left by deleted games
   (`game_files.sweep_orphans`).
9. Create the waitress server on the bound socket with **16 threads**
   (`SERVE_THREADS`).
10. Start background workers (next section).
11. Window mode: run waitress on a daemon thread, create the pywebview window
    (1280×800, min 960×600, background `#131417`, hidden if `--minimized`),
    the launch-splash controller, the tray icon, the controller watcher, the
    global hotkeys, register the `orbit://` protocol, forward a cold-start
    `orbit://` link after 2 s, optionally jump to couch mode after 3 s
    (`autostart.boot_to_couch` and a controller is connected), then
    `webview.start()` — which blocks until the window closes.
    Browser/headless mode: `server.run()` blocks on the main thread.
12. Shutdown (`finally`): set `QUITTING`, flush the running play session
    first, stop the server, stop the tray, then stop every worker. The very
    last step is `Updater.install_on_exit()`: with **Update orbit
    automatically** on and a verified installer downloaded, it starts that
    installer (`/afterquit=1`, which waits for this process to exit). It does
    nothing when an installer or uninstaller asked orbit to quit, or while
    Windows is shutting down.

The pywebview profile is persistent: `private_mode=False` and
`storage_path=<data>/webview` (`_webview_start_kwargs`), so the page's
`localStorage` survives restarts. The window icon is `app/web/favicon.ico`.

## Threads and workers

All are constructed in `create_app` and stored in `app.config`, then started
by `__main__._serve`. Tests construct the app without starting them.

| `app.config` key | Class | Module | Job |
|---|---|---|---|
| `WATCHER` | `PlaytimeWatcher` | `app/playtime/watcher.py` | Sees running games, records play sessions. See [playtime.md](playtime.md). |
| `METADATA_WORKER` | `MetadataWorker` | `app/metadata/queue.py` | Fetches IGDB metadata and art. See [metadata.md](metadata.md). |
| `SCAN_SCHEDULER` | `ScanScheduler` | `app/scheduler.py` | Periodic scan + account sync + notices check. |
| `ACHIEVEMENT_POLLER` | `AchievementPoller` | `app/achievement_poll.py` | Steam achievement unlocks while a game runs. |
| `WALLPAPER_AUTO` | `WallpaperAuto` | `app/wallpaper_auto.py` | Desktop wallpaper rotation / follow-the-game. Inert unless enabled. |
| `UPDATER` | `Updater` | `app/updater.py` | orbit's own updates from its GitHub releases: check, download, verify, install. Asks GitHub by itself only with `auto_update` on; **Check now** works either way. |
| *(local)* | `PresenceUpdater` | `app/discord_presence.py` | Discord Rich Presence for the running game. Off by default. |
| *(local)* | `ControllerWatcher` | `app/controller_watch.py` | Window mode only. Reads XInput / winmm pads regardless of focus. |
| *(local)* | `HotkeyListener` | `app/hotkeys.py` | Window mode only. Global shortcuts (default Ctrl+Alt+J, Ctrl+Alt+O). |
| *(local)* | tray icon | `app/tray.py` (pystray) | Window mode only. Show/hide, scan now, quit, now-playing line. |

Other `app.config` entries are injected functions so tests can replace the
network: `DEALS_FETCHER`, `EPIC_FREE_FETCHER`, `STEAM_FREE_FETCHER`,
`GOG_GIVEAWAY_FETCHER`, `COMING_SOON_FETCHER`, `STEAM_SEARCH_FETCHER`,
`EPIC_DEALS_FETCHER`, `STORE_EXTRAS_FETCHER`, `DLC_RESOLVER`,
`TRAILER_FETCHER`, `NEWS_FETCHER`, `ACHIEVEMENTS_FETCHER`, `CATALOG_FETCHER`,
`IGDB_FACTORY`, `SGDB_FACTORY`, `ITAD_KEY_GETTER`, `HAS_KEYS`, `SCAN_ROOT`,
`CAPTURES_STEAM_ROOT`, `CAPTURES_DIR`, `WALLPAPER_DESKTOP`. Window-mode-only
entries set by `__main__`: `WEBVIEW_WINDOW`, `LOGIN_WINDOW_OPENER`, `SPLASH`,
`TRAY_NOTIFY`, `QUIT_APP`.

Session end hook (`server.create_app.end_session`): when the watcher files a
session it runs on the watcher thread with its own DB connection, records the
session, then (for `kind == "game"` only) runs the save backup for that game
and closes "sidekick" programs orbit started with `close_on_exit`.

## Single instance

`app/single_instance.py`. One orbit per **data folder**:

- A named Windows mutex `Local\orbit-<sha1(normcase(abspath(data dir)))[:16]>`.
  Because it is per folder, a copy of the data directory
  (`UNILIB_DATA_DIR`) can run beside the real one. Off Windows the lock is
  always free.
- If the mutex is held, the new launch asks the running one on the port in
  `orbit.port` (else the configured port): `GET /api/app` must answer
  `{"app": "orbit"}` and not `quitting`. If so it either `POST`s
  `/api/window/show` or forwards the `orbit://` link, and exits.
- It keeps trying for up to 20 s (`CLAIM_WAIT_SECS`). A holder that never
  answers is treated as hung; the new launch then boots anyway (logged).

## The HTTP server

- Flask app factory: `app/server.py:create_app`. Static files are `app/web/`
  served at `/`. The JSON API is the blueprint `app/api/routes.py` under
  `/api` (about 170 routes — see [web-ui.md](web-ui.md#the-json-api)).
- Non-API routes: `/` (index.html), `/splash/<id>` (launch splash page),
  `/hotkey/journal` and `/hotkey/summon` (hotkey popup pages, HTML built in
  `app/hotkey_pages.py`), `/media/<path>` (files under `<data>/media`), and
  `/media/thumb/<width>/<path>` (a resized WebP, width clamped to 32–1920,
  cached under `<data>/media/.thumbs/<width>/`; alpha is preserved; any decode
  failure serves the original).
- Every response except `/media/*` is sent `Cache-Control: no-store`, so a new
  build's JS/CSS is never served stale from the persistent WebView profile.

### The local-origin guard

`app/server.py:_answer_only_orbit` is an app-wide `before_request` hook:

- The `Host` header must be `127.0.0.1`, `localhost` or `[::1]` (any port).
  This defeats DNS rebinding.
- A `POST/PUT/PATCH/DELETE` that carries an `Origin` must carry orbit's own
  (`scheme://host:port`), and `Sec-Fetch-Site`, when present, must be
  `same-origin` or `none`. A write with **no** `Origin` passes — that is how
  orbit's own Python callers (`single_instance.py`, `shortcuts.py`) and the
  installer's quit request talk to it.
- A refusal is logged and answered 403 (JSON `{"error": …}` under `/api/`,
  plain text elsewhere).

Tests: `tests/test_local_origin_guard.py`.

## Windows other than the main one

All are pywebview windows created from `__main__`:

- **Launch splash** (`app/splash.py`, `SplashController`): frameless,
  full-screen, on-top window showing the game's art while a launcher starts;
  closes when the watcher sees the game, on Esc, or after a timeout. Per-game
  opt-out column `games.no_splash`; global switch `display.launch_splash`.
- **Hotkey popups**: frameless on-top windows at `/hotkey/journal` (480×320)
  and `/hotkey/summon` (560×460), with a tiny JS API (`close`, `hide`,
  `show`).
- **Login windows** (`app/sync/login_window.py`): in-app WebView2 windows that
  capture an OAuth redirect, a page body, local storage or cookies for store
  sign-in. See [stores.md](stores.md).

## Database access

`app/db/__init__.py:connect()` is the only connection factory. Every
connection gets `busy_timeout = 5000 ms`, `foreign_keys = ON`,
`journal_mode = WAL`, and `sqlite3.Row` rows. Each thread opens its own
connection. `migrate()` applies `app/db/migrations/NNNN_*.sql` in order, each
wrapped in one `BEGIN … COMMIT` together with the version bump in
`schema_meta`. Details: [data.md](data.md).

## Settings access

`app/config.py`: `load_settings` (memoised by file stamp + a save generation
counter), `save_settings` (atomic write via `app/atomic.py`), and
`update_settings(base, mutate)` which holds a process-wide `RLock` across
read-modify-write. `PUT /api/settings` uses `apply_patch`, which merges a
partial patch against the schema in `DEFAULT_SETTINGS`. Details:
[data.md](data.md#settingsjson).

## Platform support

The code is Windows-first: providers read the Windows registry, the
single-instance lock is a Windows mutex, the pad watcher uses XInput/winmm,
wallpapers use the Windows desktop API. `config.get_data_dir()` has an
XDG fallback for Linux and most Windows-only calls return empty off Windows,
but nothing in the repository tests or packages a non-Windows build.
