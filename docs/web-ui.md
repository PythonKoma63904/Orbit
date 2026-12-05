# The web UI

Everything under `app/web/` is served as static files by Flask (no build
step, no bundler, no framework). The page is plain HTML, CSS and ES modules,
shown inside the pywebview/WebView2 window (or any browser with `--browser`).

## Files

- `app/web/index.html` — the shell: sidebar, `#view`, the start-up screen,
  the toast stack, the What's-new dialog. Loads `/css/app.css`, then
  `/css/motion.css`, then the module `/js/app.js`. It also contains
  classic (non-module) inline scripts for the start-up screen, so it shows
  activity while the module graph is still loading.
- `app/web/js/app.js` — boot: registers routes, wires the sidebar, toasts,
  notification polling, the What's-new pill, the command palette and the
  controller hook (`window.__orbitPad`, called from Python by the pad
  watcher).
- `app/web/js/router.js` — hash router. `route(prefix, view)` registers a
  view; `navigate()` takes the first path segment of `location.hash`, builds a
  **fresh `#view` element** for every navigation and replaces the old one
  (inside `document.startViewTransition` when available and motion is not
  reduced), restores the scroll position, and fires `orbit:view-ready` when
  the view's promise settles. Unknown routes render Home.
- `app/web/js/views/*.js` — one module per screen.
- `app/web/changelog.json` — the What's-new entries; the **first entry's
  `version` is the app version** (also used by `packaging/build.ps1`).
- `app/web/fonts/` — bundled fonts (OFL licence); nothing is loaded from a
  font CDN.
- `app/web/favicon.ico|png|svg` — app icon (the `.ico` is also the window,
  tray and exe icon).

### Routes

| Hash | View module |
|---|---|
| `#/` | `views/home.js` |
| `#/welcome` | `views/onboarding.js` (first-run wizard: API keys, folders, the update switch) |
| `#/library[/…]` | `views/library.js` (cover wall / list, filters, bulk select) |
| `#/game/<id>` | `views/game.js` |
| `#/collection/<key>` | `views/collection.js` |
| `#/backlog` | `views/backlog.js` |
| `#/wishlist`, `#/wl-game/<id>` | `views/wishlist.js`, `views/wishlist-game.js` |
| `#/store` | `views/store.js` |
| `#/discover` | `views/discover.js` (Game Pass catalogue) |
| `#/stats` | `views/stats.js` (scrolling "story" deck; derivations in `stats-derive.js`) |
| `#/achievements` | `views/achievements.js` |
| `#/calendar` | `views/calendar.js` (release calendar) |
| `#/studio/<id>` | `views/studio.js` |
| `#/storage` | `views/storage.js` (install sizes, "free up space") |
| `#/wallpaper` | `views/wallpaper.js` (Wallpaper room) |
| `#/settings[/<tab>]` | `views/settings.js` (+ `settings-wallpaper.js`) |
| `#/connections` | redirects to `#/settings/connections` (`views/connections.js`) |
| `#/fullscreen` | `views/fullscreen.js` (couch mode) |

## Data flow

Flask JSON API → `js/api.js` → a view module → DOM. `api.js` is the only
module that calls `fetch` for the API: it sends JSON, turns any error into an
`Error` whose message is a readable sentence (the server's `error` field, or
a generic one), and keeps a small games cache (`games-cache.js`). There is no
client-side store; values derived from API data live in `*-derive.js`
modules, which are pure and tested with Node (`tests/js/`).

Because `#view` is replaced on every navigation, a view must not bind a
`document`/`window` listener per render (guarded by a UI test), and async
work should check `view.isConnected` before painting.

### Shared modules (one implementation each)

| Concern | Module |
|---|---|
| HTML escaping, playtime and date formatting | `text.js` (`esc`, `formatPlaytime`, `formatDate`) |
| Prices | `money.js` (`fmtMoney`; currency from `GET /api/region`) |
| Icons (inline Lucide paths) | `icons.js` (`icon(name)`; unknown names fall back to a gamepad) |
| Dialogs (alert/confirm/prompt/choice/colour) | `dialogs.js` |
| Rich hover card | `hover-card.js`; one-line tips use the `data-tip` attribute |
| Card shelves | `strip-nav.js`, `shelf-util.js` |
| Hover actions on a card | `card-actions.js` |
| Trailers | `trailer.js` (Steam HLS first, else the IGDB YouTube id via youtube-nocookie, else nothing) |
| Art-less covers | `cover-fallback.js` |
| Per-surface art choice | `game-art.js` |
| Playtime / last-played reads | `game-signals.js` |
| Toasts, undo bar | `toast.js`, `undo-bar.js` |
| Context menu, command palette | `context-menu.js`, `command-palette.js` |
| Themes and "Looks" | `theme.js`, `looks.js` (Cinema, OLED, Midnight, Daylight, Quiet) |
| Notification bell / polling | `notify-bell.js` |
| Running game indicator, task strip | `taskbar.js` |

Several of these are enforced by `tests/test_js_hygiene.py` (one `esc`, no
native `alert/confirm/prompt`, playtime read through `game-signals.js`,
media URLs built in one place, every `icon()` name exists, no emoji, no
`title="…"` attributes, the rich hover card built in one place).

## CSS

`app/web/css/app.css` contains **no rules**: it is an ordered list of
`@import`s of the files in `app/web/css/surfaces/` (one per screen or
component). The import order is the cascade; the last two files
(`fit-whole-cards.css`, `library-toolbar.css`) are deliberate late overrides.
`motion.css` is linked after `app.css` and therefore wins ties.
`tests/css_sources.py:resolve()` inlines the manifest in order (plus
`motion.css`) for every CSS guard, and `tests/test_css_manifest.py` fails on
a missing import or an unimported surface file.

Tokens live in `surfaces/tokens-and-base.css` (`:root`): colours (`--bg`
`#131417`, `--accent` `#8c6bdf`, …), depth (`--card-glow`,
`--card-glow-rest`, `--shadow-1..3`), `--shelf-bleed`, `--np-dock-h`,
`--bulk-bar-h`, and the stacking ladder:

| Token | z-index | Layer |
|---|---|---|
| `--z-taskbar` | 20 | bottom task strip |
| `--z-edge-tab` | 25 | wall-only mode's edge tab |
| `--z-dock` | 45 | now-playing dock |
| `--z-panel` | 60 | notification panel |
| `--z-bar` | 120 | bulk-select / undo bar |
| `--z-lightbox` | 140 | screenshot lightbox |
| `--z-modal` | 150 | dialogs and scrims |
| `--z-palette` | 200 | command palette |
| `--z-popup` | 210 | context menu, custom `<select>` list |
| `--z-tip` | 220 | hover card |
| `--z-toast` | 800 | toasts |
| `--z-progress` | 1000 | navigation progress bar |

Theme presets (`surfaces/theme-presets.css`) override tokens under
`html[data-theme="oled"|"nebula"|"light"|"contrast"]`; the default
(`midnight`) is `:root` itself.

Rules enforced by tests (`tests/test_js_hygiene.py` and the CSS tests):

- `[hidden] { display: none !important }` is declared once, in
  `tokens-and-base.css`; no component may add its own `[hidden]` rule.
- No `aspect-ratio`; a `repeat(auto-fill, …)` grid track must be a fixed
  length (never `minmax(…, 1fr)`); `grid-auto-rows` must not be intrinsic.
  (Reason given in the code: WebView2 mis-paints intrinsic grid rows.)
  Sizes that must follow the window are computed in JS and handed to CSS as
  pixel custom properties (`--fit-w`, `--fit-h`).
- Every `position: fixed` layer uses a `--z-*` token, not a literal.
- Reduced motion zeroes delays as well as durations.
- Hover lift: every selector that moves an element on hover/focus is
  registered with a clearance budget in `tests/test_card_hover_clearance.py`
  (so scrollers and sticky bars leave room for it).
- Card glow: an element that glows to `var(--card-glow)` must rest with
  `var(--card-glow-rest)` (`tests/test_card_glow.py`).

## The JSON API

`app/api/routes.py`, blueprint mounted at `/api`. Grouped by prefix (method
counts approximate; read the file for exact bodies):

| Prefix | Purpose |
|---|---|
| `/app`, `/app/quit`, `/window/show`, `/window/fullscreen` | Identity (`{"app":"orbit","quitting":…}`), quit, show window, toggle OS fullscreen |
| `/games…` | List, detail, PATCH fields, delete, manual add, launch, relink, open folder, install/uninstall, tags, captures, journal, save backup, art, store extras, trailer, DLC, time-to-beat, achievements, news, PCGamingWiki, save candidates, shortcut, bulk edit, "unlaunchable" review |
| `/providers/scan` | Scan installed games now |
| `/folders…`, `/dialog/pick-folder`, `/dialog/pick-file` | Linked folders: list/add/edit/remove/scan/confirm/move; native pickers (window mode) |
| `/tags…`, `/views…`, `/user-collections…`, `/collections…` | Tags, saved views, user collections, automatic collections (franchise/series etc.) |
| `/wishlist…` | Wishlist CRUD, import, Game Pass / demo flags, prices, price history, drops, rematch, art, trailer |
| `/store/…`, `/deals`, `/catalog/gamepass` | Store page feeds (free, on sale, cheap, upcoming, Epic deals, DLC deals, prices, news) |
| `/studios…` | Followed studios and their upcoming games |
| `/notices…`, `/notify/native` | Notification bell; native tray balloon |
| `/settings`, `/settings/defaults` | GET / PUT (patch) settings |
| `/backup/…` | Export, status, inspect, import |
| `/connections…` | Store accounts: status, connect (key), login / login-window / login-complete (OAuth), sync, sync-all, disconnect |
| `/metadata/…` | Status, queue, refresh, controller refresh, benched, search, plus `/games/<id>/match` |
| `/playtime/active`, `/playtime/client-time`, `/now-playing…` | Running game, client-time switch, end a session |
| `/stats`, `/stats/year-image…` | Stats data; the "year in games" PNG poster (`app/year_image.py`) |
| `/achievements/…` | orbit badges, summary |
| `/wallpaper…` | Screens, set, the wall, files, undo, automation state, next |
| `/captures/…` | Take a screenshot / record a clip (`app/screen_capture.py`) |
| `/storage…`, `/controller/battery`, `/autostart`, `/region`, `/open-url`, `/artsearch`, `/art/localize` | Misc |

Writes are protected by the local-origin guard in `app/server.py`
(see [architecture.md](architecture.md#the-local-origin-guard)).

## Couch mode

`#/fullscreen` (`views/fullscreen.js`, the largest view) is a TV-style
"10-foot" interface over the same API, entered from the UI, by
`autostart.boot_to_couch`, or offered when a controller wakes the window
(`display.couch.autoEnter`). `POST /api/window/fullscreen` toggles OS
fullscreen; Python marks `_FULLSCREEN` so the pad watcher stays out of the
way.

Input is pure and Node-tested in `js/fs-input.js`:
- `gamepadEvent(pad, prev)` maps the standard Gamepad layout to edges:
  d-pad/left stick (dominant axis, 0.5 dead-zone) → direction; A (0) select;
  B (1) back; X (2) details; Y (3) search; LB/RB (4/5) previous/next tab;
  LT (6) favourite / wishlist toggle; RT (7) symbols page in the on-screen
  keyboard; Start (9) quick menu.
- `dasRepeat` gives held directions auto-repeat (300 ms delay, 85 ms
  interval).
- `glyphSet(padStyle(id))` picks Xbox or PlayStation button glyphs.
- `makeStage` is the screen stack: `push` floats a layer (overlay, menu,
  lightbox, exit prompt), `open` replaces the stage above the browse view
  (game page, search, genre grid, "show all"), `tab` resets the stack, `pop`
  is B.

Couch preferences are persisted under `settings.display.couch` (so they are
in backups) through `couch-prefs.js`.

Outside the page, `app/controller_watch.py` reads controllers through XInput
(Xbox) and winmm (other pads) even when the WebView has no focus, and when
the main window is foreground and not already in couch mode it shows the
window and calls `window.__orbitPad(mask)`.

## Wallpaper

Python side: `app/wallpaper.py` (geometry, rendering with Pillow into
`<data>/wallpapers/`, and `WindowsDesktop` over the shell's
`IDesktopWallpaper` COM interface, per monitor) and `app/wallpaper_auto.py`
(rotation every `wallpaper.every_mins` from most-played / favourites / a
collection, and "follow play": the running game's art spread across all
screens once it has run past the launcher hand-off window). Both switches are
off by default. The user's own wallpaper per screen is remembered in
`<data>/wallpapers/auto.json` and put back when automation is switched off.
UI: "Set as wallpaper" on the game page, the Wallpaper room
(`views/wallpaper.js`, `wallpaper-picker.js`, `wallpaper-derive.js`) and
Settings (`settings-wallpaper.js`). Tests always replace the desktop with
`tests/wallpaper_fake.FakeDesktop`; `tests/conftest.py` makes the real setter
raise.

## Region and prices

`app/region.py:current(settings)` returns `{country, currency, following,
windows}`: `settings.store_region` if set, else the Windows home location
(`GetUserDefaultGeoName`, then `GetUserGeoID`/`GetGeoInfoW`, then the user
locale's region), else **DE / EUR**. Only countries in `region.COUNTRIES`
are accepted. Every store fetcher in `server.py` is called with this country
at call time and store caches are keyed by it. The browser reads it once
from `GET /api/region` and formats every price through `js/money.js`. A
wishlist row stores the currency of its price snapshot and of its alert
(`price_currency`, `alert_currency`); after a region switch the snapshot is
dropped rather than converted and an alert set in another currency is paused.

## Notifications

`app/notices.py` writes one-shot rows into `notices` (kinds: `release`,
`freebie`, `freenow`, `bundle`, `achievement`, `update`, plus folder-rename
questions)
during the scheduler cycle and from the achievement poller. The page polls
`GET /api/notices` every 90 s (`app.js`) and shows toasts or tray balloons according to
`display.notifications`; `display.store_alerts` (`deals` | `free` | `off`)
gates which store notices are raised at all
(`notices.store_alert_allowed`).
