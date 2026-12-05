# What orbit talks to on the internet

Built by grepping every `http(s)://` literal and host name in `app/` (Python,
JS, HTML) and reading the module that uses it. orbit has **no telemetry and no
server of its own**, and it **checks for updates only when the user switches
that on** (or presses **Check now**). The only listening socket is
`127.0.0.1:<port>` (default 8756). So "nothing leaves the machine" is NOT true: with no key and no account orbit still reads public store pages (below); what is true is *no telemetry, no server of our own, no update check unless the user asks for one*. Every store request carries the user's region (`cc=` / `country=` / `market=`, `app/region.py`).

## Only when the user asks for updates

| Host | Module | Why |
|---|---|---|
| `api.github.com` (`/repos/PythonKoma63904/Orbit/releases/latest`) | `updater.py` | Is there a newer orbit? Asked only with **Update orbit automatically** on (2 min after start, then every 6 h) or on **Check now** (Settings → Automation → Updates). No key, no account. |
| `github.com/PythonKoma63904/Orbit/releases/download/…` → GitHub's release-asset CDN (`release-assets.githubusercontent.com`) | `updater.py` | The installer of a newer version, checked against the SHA-256 GitHub publishes for it before it runs. See [building-and-packaging.md](building-and-packaging.md#releases-are-what-installed-copies-update-from). |

Everything below is fail-soft: an unreachable host yields an empty section,
never a crash. Most Python modules use `requests` or `urllib` with short
timeouts; the user agents sent are `orbit/1.0`, `UniversalLibrary/1.0` or a
generic `Mozilla/5.0` string (no personal data).

## Without any key or account

| Host | Module | Why |
|---|---|---|
| `store.steampowered.com` (`/api/featuredcategories`, `/api/appdetails`, `/search/results/`, `/search/`, `/appreviews/<appid>`) | `store_deals.py`, `steam_upcoming.py`, `steam_search.py`, `store_meta.py`, metadata worker | Store page / Home deals, coming soon, on-sale search, per-game reviews, trailers, DLC details, controller support. `cc=<country>` from `app/region.py`. |
| `api.steampowered.com` (`ISteamNews/GetNewsForApp`, `ISteamUserStats/GetNumberOfCurrentPlayers`, `IStoreBrowseService/GetItems`) | `game_news.py`, `store_meta.py`, `steam_search.py` | Patch notes shelf, current player count; the real (hashed) header art for a page of Store deals, one call a page (the legacy hash-free `header.jpg` answers some apps with a grey "Header Capsule" placeholder). |
| `cdn.cloudflare.steamstatic.com` and other Steam CDN hosts returned by the APIs | `steam_search.py`, `wishlist_import.py`, the web page | Header/poster images; Steam trailer HLS video, played directly by WebView2. |
| `store-site-backend-static.ak.epicgames.com` | `epic_store.py` | Epic's weekly free games. |
| `www.gog.com/en` | `gog_store.py` | GOG giveaway banner (HTML scrape). |
| `catalog.gamepass.com`, `displaycatalog.mp.microsoft.com` | `catalog.py` | PC Game Pass catalogue (community-known endpoints; `market=` follows `app/region.py`, one cache slot keyed by it — since v3.51.1). |
| `www.pcgamingwiki.com/w/api.php` | `pcgw.py`, `save_locate.py` | Wiki page for a game; save-folder locations. |
| `www.youtube-nocookie.com` (embed), `i.ytimg.com` (thumbnail) | `js/trailer.js`, `views/game.js` | Fallback trailer when Steam has none (IGDB video id). |

## With API keys (Settings → keys, stored in `settings.json`)

| Host | Key | Module | Why |
|---|---|---|---|
| `id.twitch.tv/oauth2/token` | IGDB client id + secret | `metadata/igdb.py` | App access token for IGDB. |
| `api.igdb.com/v4` | IGDB | `metadata/igdb.py`, `studios.py`, routes | Matching, game facts, time-to-beat, franchises, studios, Steam-appid bridge. |
| `images.igdb.com` | (none, URLs from IGDB) | `metadata/media_cache.py` | Fallback covers, heroes, screenshots. |
| `www.steamgriddb.com/api/v2` (+ its CDN for the files) | SteamGridDB | `metadata/sgdb.py`, `media_cache.py` | Covers, heroes, logos, icons; art alternatives. |
| `api.isthereanydeal.com` | ITAD | `price_compare.py`, `wishlist_prices.py`, `dlc_deals.py`, `notices.py` | Cheapest price per wishlist game, price history, bundles, Epic deals, DLC deals. |

IGDB and SteamGridDB each work on their own (`HAS_KEYS` is either key): with
only IGDB, the art comes from `images.igdb.com` and SteamGridDB is never
called; with only SteamGridDB, Twitch and IGDB are never called and games get
art but no details or match. See [metadata.md](metadata.md).

## With a connected store account (`connections.json`)

| Host | Connector | Why |
|---|---|---|
| `api.steampowered.com` (`ResolveVanityURL`, `GetOwnedGames`, `ISteamUserStats/GetSchemaForGame`, `GetPlayerAchievements`, `IWishlistService/GetWishlist`) | Steam (Web API key + profile) | Owned games, achievements, wishlist import. The key travels in the query string; `@fail_soft` deliberately does not log transport tracebacks for this reason. |
| `auth.gog.com`, `embed.gog.com`, `api.gog.com` | GOG | Login, token refresh, owned games, wishlist import. |
| `login.live.com`, `user.auth.xboxlive.com`, `xsts.auth.xboxlive.com`, `titlehub.xboxlive.com` | Xbox | Microsoft OAuth → XBL → XSTS → title history. |
| `www.epicgames.com`, `account-public-service-prod03.ol.epicgames.com`, `launcher-public-service-prod06.ol.epicgames.com`, `catalog-public-service-prod06.ol.epicgames.com` | Epic | Login, tokens, owned assets, titles. |
| `account.battle.net` | Battle.net | Only inside the login window (the page's own session). |
| `connect.ubisoft.com`, `public-ubiservices.ubi.com` | Ubisoft Connect | Login window; session refresh; owned games (GraphQL). |

## Local, not internet

- **Discord**: `app/discord_presence.py` writes to the local Discord client's
  IPC named pipe; nothing leaves the PC from orbit (Discord itself then
  shares the status). Off by default.
- **Steam on disk**: `steam_local_stats.py` and `captures.py` read Steam's
  folders read-only.
- **`orbit://` protocol**: registered per user under
  `HKCU\Software\Classes\orbit` (`app/shortcuts.py`); a second process
  forwards links to the running one over `127.0.0.1`.

## Links the UI only opens in the default browser

Help links in Settings / onboarding (`dev.twitch.tv`, `api-docs.igdb.com`,
`www.steamgriddb.com`, `isthereanydeal.com`, `discord.com/developers`),
store pages (`store.steampowered.com/app/…`, search), `www.youtube.com`
(watch a trailer), `www.nexusmods.com` search. These go through
`POST /api/open-url` / `openExternal` and are never fetched by orbit.

## Not verified

The exact host of SteamGridDB's image CDN and of Steam's trailer CDN come
from API replies at run time; they were not observed live for this manual.

Add a host to the right table when a module starts calling one (`grep -rn "https\?://" app/`).
