<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/wordmark-dark.png">
    <img alt="orbit, a universal game launcher for Windows 10 and 11" src="docs/readme/wordmark-light.png" width="540">
  </picture>
</p>

<p align="center">
  Universal game launcher. I got tired of opening five launchers to find a game,<br>
  so I made one that shows them all together, plus a few extras.
</p>

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/readme/tags-dark.png">
    <img alt="Windows 10 / 11 · Controller supported · Free · GPL-3.0" src="docs/readme/tags-light.png" width="676">
  </picture>
</p>

<p align="center">
  <a href="https://github.com/PythonKoma63904/Orbit/releases/latest"><b>Download</b></a> &nbsp;·&nbsp;
  <a href="#features">Features</a> &nbsp;·&nbsp;
  <a href="#controls">Controls</a> &nbsp;·&nbsp;
  <a href="#build-from-source">Build</a>
</p>

<p align="center">
  <img src="docs/screenshots/home.webp" width="100%" alt="orbit's Home page: the big banner switches from Mass Effect to Final Fantasy VII Rebirth, the pointer rests on three covers in the Jump back in shelf, and the banner goes back to Mass Effect">
</p>

My games were spread over Steam, Epic, GOG, the Xbox app, Ubisoft Connect and Battle.net, and finding one meant opening them one at a time. So I built orbit: it reads what every launcher has installed (and, if you sign in, the games you own but haven't installed) and puts it all on one wall of cover art. Press **Play** and orbit starts the game through its own launcher where it needs one.

**Works with** Steam · Epic Games · GOG · Xbox / Microsoft Store · Ubisoft Connect · Battle.net · any game folder (EA app, Riot, DRM-free)

<p align="center"><img src="docs/readme/divider.png" width="100%" alt=""></p>

## Features

<table>
  <tr>
    <td width="58%"><img src="docs/screenshots/library.webp" width="100%" alt="The library's cover wall: the pointer rests on a few covers and each one brings up a card with the game's summary, hours and controller support"></td>
    <td>
      <h3>One wall for everything</h3>
      <p>Every game you own, from every launcher, on one wall of covers.</p>
      <p>Rest on a cover for what it is and your hours. Search by name, or try <code>genre:rpg hours:&gt;10</code>.</p>
    </td>
  </tr>
</table>
<br>

<table>
  <tr>
    <td>
      <h3>Every game gets a page</h3>
      <p>Key art, the trailer, screenshots, your hours, time to beat, patch notes, DLC and achievements.</p>
      <p>Plus a journal for where you left off, and save backups.</p>
    </td>
    <td width="58%"><img src="docs/screenshots/game.webp" width="100%" alt="Baldur's Gate 3's page scrolling from its key art down through the details and back up"></td>
  </tr>
</table>
<br>

<table>
  <tr>
    <td width="58%"><img src="docs/screenshots/store.webp" width="100%" alt="The Store page: the pointer rests on two Steam deals that show a cheaper price at another shop in purple, next to a key icon, opens Free to grab with this week's free game from Epic and next week's, rests on it, and goes back to On sale"></td>
    <td>
      <h3>Deals and free games</h3>
      <p>The Store page has Steam's sale, cheap finds, and upcoming games picked for your taste. The purple price with the key icon is the cheapest price across shops; it needs a free IsThereAnyDeal key.</p>
      <p>Plus this week's free games from Epic, Steam and GOG, also on Home, so you never miss one.</p>
    </td>
  </tr>
</table>
<br>

<table>
  <tr>
    <td>
      <h3>Your series, grouped</h3>
      <p>Own two or more games from a series and orbit groups them: Fallout, Tomb Raider, The Witcher.</p>
      <p>Its page lists the whole series, with what you're missing one click from your wishlist. Uses your IGDB key.</p>
    </td>
    <td width="58%"><img src="docs/screenshots/collections.webp" width="100%" alt="The Tomb Raider series page: the three games this player owns as big cards, then the whole series in release order, owned games ticked and the rest dimmed; the pointer rests on Tomb Raider (1996), the owned 2013 reboot and Tomb Raider I-III Remastered"></td>
  </tr>
</table>
<br>

<table>
  <tr>
    <td width="58%"><img src="docs/screenshots/couch.webp" width="100%" alt="Couch mode moved with a controller: along the Continue playing shelf and down a row and back, with the art above changing to the game in focus; then Start opens the Quick menu, Browse all genres opens the genre grid, and B goes back to the shelf"></td>
    <td>
      <h3>Couch mode</h3>
      <p>Pick up an Xbox or PlayStation controller and orbit offers a full-screen mode for the TV.</p>
      <p>Big art, shelves and a genre grid you move through with the stick, and button prompts that match your pad.</p>
    </td>
  </tr>
</table>
<br>

<table>
  <tr>
    <td>
      <h3>A wishlist that watches prices</h3>
      <p>Import your Steam and GOG wishlists and set the price you'd pay.</p>
      <p>A free IsThereAnyDeal key adds the cheapest shop, a year of prices and a price alert.</p>
    </td>
    <td width="58%"><img src="docs/screenshots/wishlist.webp" width="100%" alt="The wishlist: the pointer rests on three games, and each shows a card with a year of its prices"></td>
  </tr>
</table>
<br>

<table>
  <tr>
    <td width="58%"><img src="docs/screenshots/folders.webp" width="100%" alt="Settings, Game folders: Add folder, the path E:\EA Games typed in, orbit lists the five games it found there to confirm, the EA Games folder appears in the sidebar, and a click on it shows its five games with their covers"></td>
    <td>
      <h3>Your own game folders</h3>
      <p>Games from the EA app, Riot or a DRM-free installer? Point orbit at their folder.</p>
      <p>It finds the games inside, you tick the ones to add, and the folder gets a place in the sidebar, its games one click away.</p>
    </td>
  </tr>
</table>

Also inside: a Backlog that picks something for tonight, achievements (Steam's pop up while you play), your own collections and tags, wallpapers from your games' art, five looks and your own accent colour.

<sub>Every clip here shows a made-up demo library built by <a href="tools/demo_library.py"><code>tools/demo_library.py</code></a>: invented playtime, an invented player. Game art belongs to its publishers.</sub>

<p align="center"><img src="docs/readme/divider.png" width="100%" alt=""></p>

## Get it

**You need** Windows 10 or 11 (64-bit) and Microsoft's **WebView2 runtime**, which draws orbit's window. Windows 11 always has it, and most Windows 10 PCs got it with Microsoft Edge. If the window stays blank, install the "Evergreen" runtime from Microsoft's [WebView2 page](https://developer.microsoft.com/microsoft-edge/webview2/).

1. Download **`orbit-setup-<version>.exe`** from [Releases](https://github.com/PythonKoma63904/Orbit/releases/latest).
2. Run it. It installs for your Windows user and adds a Start-menu entry.
3. **"Windows protected your PC"?** The installer isn't code-signed (signing certificates cost money), so Microsoft SmartScreen doesn't know it yet. Click **More info**, then **Run anyway**. If you'd rather not, [build it from source](#build-from-source).

On first start, a welcome screen asks for the free keys (you can skip it) and scans your launchers. Everything else is in **Settings**. To update, run a newer setup file, or turn on **Update orbit automatically** (on the welcome screen or in Settings → Automation) and orbit installs new versions from this page when you close it. Either way it keeps your library.

**One free key is enough.** Without any key orbit still finds, launches and times your games, and the Store, deals and patch notes work. A key adds the artwork and game details: get **IGDB** or **SteamGridDB** (each takes about a minute), or both for the most.

<details>
<summary><b>All four keys: what each adds and where to get it</b></summary>
<br>

| Key | What it adds | Where to get it |
|---|---|---|
| **IGDB** (Client ID + Client Secret) | Summary, genres, release date, rating, time to beat; IGDB's covers, artwork and screenshots; Fix match, series checklists and studio pages | [dev.twitch.tv/console/apps](https://dev.twitch.tv/console/apps) → *Register Your Application*. OAuth Redirect URL: `https://localhost` (it must be https; it's never used). Client Type: *Confidential*. Open the app, copy the **Client ID**, press **New Secret** and copy that too. |
| **SteamGridDB** | Covers, backgrounds, logos and icons, usually the nicest art | [steamgriddb.com](https://www.steamgriddb.com) → sign in with Steam → Profile → Preferences → API → generate a key |
| **IsThereAnyDeal** | The cheapest price across shops for wishlist games, price history and alerts, bundles, DLC deals | [isthereanydeal.com/apps](https://isthereanydeal.com/apps/) → register an app → copy its API key |
| **Steam Web API** | Your *owned* Steam games (not just installed ones), Steam playtime, achievements and wishlist import | [steamcommunity.com/dev/apikey](https://steamcommunity.com/dev/apikey) (any domain name works). Paste it with your profile name in Settings → Connections → Steam. Your Steam profile's *Game details* must be Public. |

With only IGDB you get details and IGDB's art. With only SteamGridDB you get artwork but no details. With both, SteamGridDB's art comes first and IGDB fills in the rest.

The IGDB, SteamGridDB and IsThereAnyDeal keys go in **Settings → General**. GOG, Epic, Xbox, Ubisoft Connect and Battle.net connect in **Settings → Connections**: you sign in on the store's own login page, and orbit keeps the session it's given, never your password. The EA app and Riot have no connector, so add the folder they install to (**Settings → Game folders → Add folder**).

</details>

<p align="center"><img src="docs/readme/divider.png" width="100%" alt=""></p>

## Controls

**In the app**

| Press | To |
|---|---|
| <kbd>Ctrl</kbd>&nbsp;+&nbsp;<kbd>K</kbd> | Open the command palette: find any game, jump to a page, or let orbit pick something |
| <kbd>/</kbd> | Jump to the search box |
| <kbd>Esc</kbd> | Close whatever is open |
| <kbd>M</kbd> | In couch mode: open or close the Quick menu |

**Anywhere in Windows**, even with a game running (change or turn them off in Settings → Automation)

| Press | To |
|---|---|
| <kbd>Ctrl</kbd>&nbsp;+&nbsp;<kbd>Alt</kbd>&nbsp;+&nbsp;<kbd>O</kbd> | Summon orbit: a small search box over anything. Type a game, press <kbd>Enter</kbd>, and it launches. |
| <kbd>Ctrl</kbd>&nbsp;+&nbsp;<kbd>Alt</kbd>&nbsp;+&nbsp;<kbd>J</kbd> | A quick note over the game you're playing. <kbd>Enter</kbd> saves it to that game's journal; the camera button takes a screenshot. |

**With a controller** (couch mode). On a PlayStation pad the prompts switch to PlayStation's buttons by themselves.

| Press | To |
|---|---|
| Stick or D-pad | Move |
| <kbd>A</kbd> / <kbd>✕</kbd> | Open |
| <kbd>B</kbd> / <kbd>○</kbd> | Back |
| <kbd>X</kbd> / <kbd>□</kbd> | Details |
| <kbd>Y</kbd> / <kbd>△</kbd> | Search |
| <kbd>LB</kbd>&nbsp;<kbd>RB</kbd>&nbsp;/&nbsp;<kbd>L1</kbd>&nbsp;<kbd>R1</kbd> | Previous / next tab |
| <kbd>LT</kbd> / <kbd>L2</kbd> | Put it on your list or take it off (the heart on a game, the wishlist on a store card) |
| <kbd>RT</kbd> / <kbd>R2</kbd> | Symbols on the on-screen keyboard |
| <kbd>Start</kbd> | Quick menu |

<p align="center"><img src="docs/readme/divider.png" width="100%" alt=""></p>

## Save data

Everything orbit knows lives in one folder on your PC, **`%APPDATA%\Universal Library`**: the library database, settings (including your API keys), store logins (`connections.json`), artwork, logs and backups. orbit has no account and no server of its own, so none of it is uploaded, and it doesn't send usage data or crash reports. It only looks for new versions on its GitHub page if you turn on **Update orbit automatically** (Settings → Automation, off by default) or press **Check now**.

- **Settings → Backup & data → Export** writes one zip with the library, artwork, settings and save-game snapshots. It leaves out your API keys unless you tick the box, and never holds store logins. Restoring it brings your settings back without blanking keys the backup doesn't have.
- Uninstalling removes the program and leaves that folder alone. Delete the folder and orbit forgets everything.
- Outside that folder, orbit only writes the `orbit://` link handler and, if you turn it on, the "start with Windows" entry (both in your user registry, both removed by the uninstaller), plus any desktop shortcut or save-backup folder you ask for.

orbit talks to game stores and game databases to show you things; if one can't be reached, that section is just empty. The full list, with the code that makes each call, is in [docs/network.md](docs/network.md).

<details>
<summary><b>Which hosts, and when</b></summary>
<br>

**Always, with no keys or accounts** (when you open the page that needs it, or for notifications during a library scan):

| Who | Why |
|---|---|
| Steam store and Steam Web API (`store.steampowered.com`, `api.steampowered.com`, Steam's image/video CDN) | Store page, deals, coming soon, search, a game's reviews, player count, trailer, DLC, controller support, patch notes |
| Epic Games Store | This week's free games |
| GOG (`www.gog.com`) | The current giveaway |
| Xbox Game Pass catalogue (`catalog.gamepass.com`, `displaycatalog.mp.microsoft.com`) | The Game Pass page |
| PCGamingWiki | A game's wiki page and where its saves are |
| YouTube (`youtube-nocookie.com`, `i.ytimg.com`) | A trailer when Steam has none (only for games IGDB knows a video for) |

Store requests carry your region (a country code) so prices are in your currency. Store notifications can be switched off in Settings → Appearance ("What the shops may tell you about").

**With keys:**

| Who | Key |
|---|---|
| Twitch (`id.twitch.tv`) for a token, then IGDB (`api.igdb.com`, `images.igdb.com`) | IGDB |
| SteamGridDB (`www.steamgriddb.com` and its image host) | SteamGridDB |
| IsThereAnyDeal (`api.isthereanydeal.com`) | IsThereAnyDeal |

**With a connected account:** that store's own login and library servers (Steam Web API, GOG, Microsoft/Xbox Live, Epic, Battle.net, Ubisoft Connect).

**Local only, not the internet:** Discord status goes to the Discord app on your PC (off by default). The app's own web server listens on `127.0.0.1` only and refuses requests from other web pages.

</details>

<p align="center"><img src="docs/readme/divider.png" width="100%" alt=""></p>

## For developers

### Build from source

You need Windows 10/11, **Python 3.14** (what orbit is developed and tested on) and Git.

```powershell
git clone https://github.com/PythonKoma63904/Orbit
cd Orbit
py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-lock.txt
.\.venv\Scripts\python -m app              # the app window
.\.venv\Scripts\python -m app --browser    # or: in your default browser
```

To try it without touching your own library, point it at an empty folder first: `$env:UNILIB_DATA_DIR = "$env:TEMP\orbit-dev"`. Or serve the demo library these clips were recorded from. It downloads public Steam store art and never reads or changes anything on your PC:

```powershell
.\.venv\Scripts\python tools\demo_library.py "$env:TEMP\orbit-demo" --serve 8790
# then open http://127.0.0.1:8790/
```

<details>
<summary><b>Build the installer</b></summary>
<br>

Needs Inno Setup 6 (`winget install -e --id JRSoftware.InnoSetup`):

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Installer
.\.venv\Scripts\python packaging\smoke_test.py   # boots the built exe and checks it
```

The installer lands in `dist\`. Details: [docs/building-and-packaging.md](docs/building-and-packaging.md).

</details>

### Run the tests

```powershell
.\.venv\Scripts\python -m pytest
```

Install **Node.js** and **Microsoft Edge** for the full run; without them the front-end unit tests and the headless-browser UI tests are skipped, and a warning at the top of the run says so. A full run takes several minutes; add `-k "not test_ui_"` to skip the browser tests. More in [docs/testing.md](docs/testing.md).

### The docs

Before you start, read the developer manual: [docs/README.md](docs/README.md). The stack is fixed: Python, Flask, plain HTML/CSS/JavaScript and pywebview, with no front-end build step. Many of the project's rules are enforced by tests; if a guard test fails, fix the code, not the guard. Issues and pull requests are welcome.

<p align="center"><img src="docs/readme/divider.png" width="100%" alt=""></p>

## Credits and licence

orbit is free software under the **GNU General Public License v3.0** ([LICENSE](LICENSE)). Everything it ships with keeps its own licence: see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), which also says where to get FFmpeg's source, and the `licenses/` folder.

orbit uses the IGDB, SteamGridDB and IsThereAnyDeal public APIs with your own keys and isn't affiliated with them. Steam, Epic Games, GOG, Xbox, Microsoft Store, Game Pass, Ubisoft Connect, Battle.net, EA, Riot and all game names, covers and logos belong to their owners; orbit is an independent project and is not affiliated with, endorsed by or sponsored by any of them.

<p align="center">
  <sub>MADE BY</sub><br>
  <a href="https://github.com/PythonKoma63904"><b>PythonKoma63904</b></a>
  <br><br>
  <sub>GAME INFORMATION</sub><br>
  <a href="https://www.igdb.com"><b>IGDB</b></a> (owned by Twitch)
  <br><br>
  <sub>ARTWORK</sub><br>
  <a href="https://www.steamgriddb.com"><b>SteamGridDB</b></a> and its community of artists
  <br><br>
  <sub>PRICES</sub><br>
  <a href="https://isthereanydeal.com"><b>IsThereAnyDeal</b></a>
  <br><br>
  <sub>SAVE LOCATIONS</sub><br>
  <a href="https://www.pcgamingwiki.com"><b>PCGamingWiki</b></a>
  <br><br>
  <sub>CLIP RECORDING</sub><br>
  <a href="https://ffmpeg.org"><b>FFmpeg</b></a> (GPL-3.0), shipped unmodified as a separate program
  <br><br><br>
  <b>Thank you for using.</b>
</p>
