# orbit — developer manual

orbit (repository [Orbit](https://github.com/PythonKoma63904/Orbit); data folder "Universal Library") is a Windows desktop app that
gathers the games from Steam, Epic, GOG, Battle.net, Xbox / Microsoft Store,
Ubisoft Connect and your own game folders into one library, launches them,
records playtime, fetches artwork and game info, and adds a wishlist with
price tracking, a store/deals page, stats, a controller-driven "couch mode"
and desktop-wallpaper tools.

This manual was written by reading the code at v3.51.0 (December 2026). Where
something could not be verified from the code alone, the page says so.
It is licensed with the project under GPL-3.0.

## Five-minute orientation

- **One process.** `python -m app` starts a Flask app served by waitress on
  `127.0.0.1:8756`, then opens it in a pywebview (WebView2) window. Background
  threads in the same process watch for running games, fetch metadata, scan
  on a schedule and poll achievements. → [architecture.md](architecture.md)
- **One data folder.** `%APPDATA%\Universal Library` holds `library.db`
  (SQLite), `settings.json`, `connections.json` (store logins), `media/`
  (art) and `logs/`. Override with `UNILIB_DATA_DIR`. → [data.md](data.md)
- **Two ways to find games.** *Providers* read what is installed (registry,
  launcher manifests); *sync connectors* sign into store accounts and list
  what you own. They meet on `UNIQUE(provider, provider_game_id)`.
  → [stores.md](stores.md)
- **Art and facts need free keys** (IGDB via Twitch, SteamGridDB); each
  works on its own.
  → [metadata.md](metadata.md)
- **Playtime** is measured by watching processes inside the install folder of
  a game launched from orbit. → [playtime.md](playtime.md)
- **The UI** is plain HTML/CSS/ES modules in `app/web/`, no build step: a
  hash router replaces `#view` per screen; `app.css` is an ordered list of
  `@import`s. → [web-ui.md](web-ui.md)
- **Tests**: `python -m pytest` — Python unit tests, Node suites for the pure
  front-end modules, and headless-Edge UI tests. → [testing.md](testing.md)
- **Shipping**: PyInstaller + Inno Setup via `packaging\build.ps1`.
  → [building-and-packaging.md](building-and-packaging.md)
- **Network**: every outbound host and why. → [network.md](network.md)

## Pages

| Page | Covers |
|---|---|
| [architecture.md](architecture.md) | Start-up order, flags, threads, single instance, HTTP server, local-origin guard, extra windows |
| [data.md](data.md) | Data folder, every `settings.json` key and default, the SQLite schema, backup/restore |
| [stores.md](stores.md) | Providers, sync connectors and their sign-in flows, error model, launching |
| [metadata.md](metadata.md) | IGDB/SteamGridDB pipeline, matching rules, custom art, per-game extras |
| [playtime.md](playtime.md) | The process watcher, sessions, client time, achievements, save backups |
| [web-ui.md](web-ui.md) | Router, views, shared modules, CSS manifest and enforced rules, the JSON API, couch mode, wallpaper, region/prices, notifications |
| [network.md](network.md) | Outbound hosts with and without keys |
| [building-and-packaging.md](building-and-packaging.md) | Setup, run, version, PyInstaller, installer, registry entries |
| [testing.md](testing.md) | Suite layout, families, how to run subsets |

## Repository map

```
app/
  __main__.py          entry point, window/tray/hotkeys/pad wiring
  server.py            Flask factory, worker wiring, /media, origin guard
  config.py            data dir, settings schema + load/save/patch
  api/routes.py        the JSON API (/api/…)
  db/                  connection factory, migrations/, *_repo.py
  providers/           installed-game detection per store
  sync/                account connectors + login windows
  metadata/            IGDB, SteamGridDB, matcher, media cache, worker
  playtime/watcher.py  process watcher
  *.py                 feature modules (backup, launcher, notices, region,
                       wallpaper, store feeds, achievements, …)
  web/                 index.html, js/ (views/, *-derive.js…), css/, fonts/
packaging/             PyInstaller spec, build script, Inno Setup, smoke test
tests/                 pytest files, tests/js Node suites, CDP driver
```

## Contributing

- Keep the stack: Python + Flask + plain HTML/CSS/JS + pywebview. No
  front-end build tools or frameworks.
- Inject dependencies (network, registry, clock, process list) so a test can
  replace them; no test may reach the internet or the real desktop.
- Put derived front-end values in a pure `*-derive.js` module with a Node
  test in `tests/js/`.
- Reuse the shared modules listed in [web-ui.md](web-ui.md#shared-modules-one-implementation-each)
  instead of writing a second version; several are enforced by tests.
- A user-visible change adds an entry to `app/web/changelog.json` and bumps
  the version there. An entry is a headline `title`, one `intro` sentence and
  short notes, each starting `New:`, `Changed:`, `Fixed:` or `Note:`;
  `**bold**` marks a button or setting to find (`tests/test_changelog.py`).
- Run the whole suite, with Node and Edge installed, before sending a change.
- Working with Claude Code? Optional skills that teach an agent how orbit
  is verified live in the [orbit-skills](https://github.com/PythonKoma63904/orbit-skills)
  submodule at `.claude/skills`; fetch them with `git submodule update --init`.
