# Stores: local detection, account sync, launching

orbit has two independent ways to learn about games, and they meet on the
same `games` row through `UNIQUE(provider, provider_game_id)`:

- **Providers** (`app/providers/`) find games **installed on this PC** by
  reading launcher files and the Windows registry. No login, no network.
- **Sync connectors** (`app/sync/`) log into a store **account** and list
  every **owned** game with account playtime. They need credentials and the
  network.

A third source is **linked folders** (`settings.scan_roots`,
`app/scanner.py`): each immediate sub-folder of a linked folder is one game
whose launch `.exe` is searched up to 4 levels deep, skipping helper exes
(`unins*`, `setup*`, `*redist*`, crash handlers, …). Their provider id is
`folder-<hash>`. New finds wait for a review dialog in the UI; an automatic
scan only refreshes approved ones. Games can also be added by hand
(`provider = 'manual'`, `POST /api/games/manual`).

## Providers (installed games)

Interface: `app/providers/base.py` — `Provider.detect_installed() ->
list[DetectedGame]`. `ProviderError` means the launcher exists but could not
be read. `only_what_is_on_disk` drops entries whose install folder is gone.

| id | Module | Where it reads | Launch |
|---|---|---|---|
| `steam` | `providers/steam.py` | `HKCU\Software\Valve\Steam\SteamPath` → `steamapps/libraryfolders.vdf` → each library's `appmanifest_*.acf` (also the update time) | `steam://rungameid/<appid>` |
| `epic` | `providers/epic.py` | `%PROGRAMDATA%\Epic\EpicGamesLauncher\Data\Manifests\*.item` | `com.epicgames.launcher://apps/<ns>%3A<cat>%3A<app>?action=launch&silent=true` |
| `gog` | `providers/gog.py` | `HKLM\SOFTWARE\WOW6432Node\GOG.com\Games\<id>`; entries with `dependsOn` (DLC) are skipped | The exe (`launchCommand` or `exe`) directly |
| `battlenet` | `providers/battlenet.py` | Uninstall entries whose publisher is Blizzard, matched against the static `PRODUCTS` table (shared with the account sync) | `battlenet://<code>` |
| `xbox` | `providers/xbox.py` | MSIX packages under `HKCU\Software\Classes\Local Settings\…\AppModel\Repository\Packages` that contain `MicrosoftGame.config`; keyed by package family | `shell:AppsFolder\<AUMID>` |
| `ubisoft` | `providers/ubisoft.py` | `HKLM\SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs\<id>` (`InstallDir`); title = folder name | `uplay://launch/<id>/0` |

`scan_service.scan_installed` runs every provider and calls
`games_repo.upsert_detected`: new games are inserted, known ones refreshed,
games no longer reported are set `installed = 0` (never deleted). Titles and
paths the user pinned by hand are not overwritten.

## Sync connectors (owned games)

Interface: `app/sync/base.py` — `SyncConnector` with `status()`,
`fetch_owned() -> list[OwnedGame]`, and either `connect(creds)` (key
connectors) or `login_url()` + `complete_login(captured)` (login-window
connectors). Credentials and state live in `<data>/connections.json`
(`app/sync/connections_repo.py`), never in `settings.json` or the database,
and are never exported in a backup.

| id | `auth_kind` | How sign-in works | What `fetch_owned` calls |
|---|---|---|---|
| `steam` | key | A Steam Web API key + a profile (SteamID64, profile URL or vanity name, resolved with `ISteamUser/ResolveVanityURL`) | `api.steampowered.com/IPlayerService/GetOwnedGames/v1/` |
| `gog` | oauth | Login window at `auth.gog.com/auth`; the redirect to `embed.gog.com/on_login_success?code=…` is captured (`login_capture = "url"`), code exchanged at `auth.gog.com/token` with GOG Galaxy's public client id | `embed.gog.com` owned products |
| `xbox` | oauth | Login window at `login.live.com/oauth20_authorize.srf` (public Xbox app client id `0000000048093EE3`), redirect `oauth20_desktop.srf` captured; then XBL user token → XSTS token, re-derived every sync | `titlehub.xboxlive.com` title history |
| `epic` | oauth | Login window on `epicgames.com`; the JSON body of `/id/api/redirect` holds an authorization code (`login_capture = "body"`), exchanged with the Epic launcher's public client at `account-public-service-prod03.ol.epicgames.com` | `launcher-public-service-prod06…/assets/Windows`, titles from `catalog-public-service-prod06…` |
| `battlenet` | oauth (browser session) | Login window at `account.battle.net`; JavaScript run inside the signed-in window fetches `/api/games-and-subs` and `/api/classic-games` and hands back the JSON (`login_capture = "json"`) | **Nothing** — re-parses the snapshot captured at login (`syncs_live = False`). To refresh, sign in again. |
| `ubisoft` | oauth (ticket) | Login window at `connect.ubisoft.com`; the session (ticket, sessionId, rememberMeTicket) is lifted from the page's local/session storage (`login_capture = "localstorage"`) | Ubisoft club GraphQL at `public-ubiservices.ubi.com/v1/profiles/me/uplay/graphql` |

The client ids in `gog_sync.py`, `epic_sync.py`, `xbox_sync.py` and
`ubisoft_sync.py` are the stores' own public launcher identities, the same
ones open-source clients (Heroic, Legendary, Minigalaxy, xbox-webapi,
Lutris) use. They are not secrets of this project.

The login windows are created by `app/sync/login_window.py`
(`make_webview_opener`) as separate WebView2 windows, so the user types the
password into the store's own page; orbit receives only the redirect URL,
the response body, the storage blob or cookies the connector asks for.
`POST /api/connections/<id>/login` returns the login URL and whether a login
window is available (`can_window`; false in `--browser` mode). Without one,
the Connections screen (`app/web/js/views/connections.js`) asks for the code
or redirect URL to be pasted and sends it to
`POST /api/connections/<id>/login-complete`.

### Errors: "the store is down" vs "your sign-in died"

All judgement is in `app/sync/base.py`:

- `read_json(resp, name)` is the one place a reply is judged: 401/403 →
  `ConnectorError` (sign-in rejected); a 400 whose OAuth body says
  `invalid_grant`/`invalid_token`/`expired` → `ConnectorError`; any other
  non-2xx, non-JSON, empty or wrong-type reply → `TransientError`.
- `@fail_soft` wraps `fetch_owned` (every connector except Battle.net) and
  turns transport exceptions and parse-shape errors (`TypeError`,
  `KeyError`, `IndexError`, `AttributeError`, `ValueError`) into
  `TransientError`.
- `TransientError` subclasses `ConnectorError`; callers catch
  `TRANSIENT_ERRORS` first and leave the connection marked connected; only a
  real `ConnectorError` sets `needs_reconnect` in `connections.json`.
- Access tokens are refreshed 120 s before expiry, under one lock per
  connector (refresh tokens are single-use); a 401 mid-sync is retried once
  with a fresh token.

Callers: `scan_service.sync_owned` (scheduler), `routes.sync_account`
(`POST /api/connections/<id>/sync`), `routes._autosync` (first sync after
connecting). Results go through `games_repo.upsert_owned`, which sets
`owned = 1`, `account_playtime_secs`, `account_last_played_at`, `store_url`.

### Wishlist import

`app/wishlist_import.py` runs on every scheduler cycle: for a connected
Steam account it calls `IWishlistService/GetWishlist`; for a connected GOG
account `embed.gog.com/user/wishlist.json` and `api.gog.com/products/<id>`.
Imported rows land with `tier = 'someday'`. Import is one-way — orbit never
edits the remote wishlists.

## Launching

`app/launcher.py:launch_game` (route `POST /api/games/<id>/launch`):

1. An explicit play action (`play_actions` entry) runs its target (a URI or
   an exe with args).
2. Else the game's `launch_uri`, opened through the OS (`app/os_open.py`).
3. Else `exe_path` with `launch_args`, working directory = the exe's folder.
   League of Legends, VALORANT and Legends of Runeterra exes are rerouted
   through `RiotClientServices.exe --launch-product=… --launch-patchline=live`
   (`app/riot.py`).
4. "Sidekicks" (companion programs in `games.sidekicks`) are started with
   the game; those marked `close_on_exit` are terminated when the session
   ends. Only processes orbit itself started are ever closed.

A double-click guard (`LaunchGuard`) ignores a second launch of the same
target moments later. Failures raise `GameLaunchError` with a readable
message. Install (`POST /api/games/<id>/install`) opens the game's `store_url` deep
link in its store client; uninstall (`/uninstall`) opens `steam://uninstall/…`
or the Epic uninstall URI, or Windows "Installed apps"
(`ms-settings:appsfeatures`). orbit never downloads or deletes game files.
