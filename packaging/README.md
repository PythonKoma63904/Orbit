# Packaging / launching orbit

## Easy launcher (your PC) — recommended

You already have the `.venv` set up, so you don't need a heavy installer to *use*
orbit — just a double-click icon. Run this once:

```
powershell -ExecutionPolicy Bypass -File packaging\make_shortcut.ps1
```

It puts an **orbit** shortcut on your Desktop and in the Start menu, pointing at
the venv's **windowless** Python (`pythonw.exe -m app`) with the orbit icon — so
double-clicking it opens the app with **no terminal window**. Re-run it any time
(e.g. after moving the folder); it just overwrites the shortcuts. Delete the
`orbit.lnk` files to remove them.

> Why this works: the app sets a Windows AppUserModelID at startup
> (`branding.APP_ID`), so the taskbar shows it as its own app with the orbit
> icon, not as Python.

## Sharing orbit with a PC that has no Python

### Send a single file (recommended for "give it to a mate")

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -OneFile
```

Produces **`dist\orbit.exe`** — one self-contained file (it was ~25 MB in July
2026; the app has grown a lot since — check the file after building). Send just
that file; the recipient double-clicks it. No Python, no venv, no terminal, nothing
else to copy. It unpacks itself to a temp folder on launch, so the *first* start
takes a few extra seconds; after that it's normal.

> ⚠️ The **one-folder** build below is NOT a single file. Its `orbit.exe` is only
> a launcher and needs the whole `_internal` folder next to it — sending the .exe
> on its own fails with *"Failed to load Python DLL … python314.dll … The
> specified module could not be found."* Use `-OneFile`, or zip the whole folder.

### Send a folder (faster start; for a future installer)

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1
```

That runs PyInstaller (spec: `packaging\orbit.spec`) and produces **`dist\orbit\`**
— a folder with `orbit.exe` plus everything it needs (~274 MB, measured on the
2026-09-04 build). **Zip the whole
`dist\orbit` folder** and send it; the recipient unzips and double-clicks
`orbit.exe`. No Python, no venv, no terminal window. Starts faster than the
single-file build because nothing is unpacked at launch.

Notes for the recipient's PC:
- **WebView2 Runtime** must be present for the window to render. It ships with
  Windows 11 and with any recent Microsoft Edge, so virtually every machine has
  it. If the window comes up blank, install "Microsoft Edge WebView2 Runtime".
- Their library data lives in `%APPDATA%\Universal Library` (created on first
  run) — independent of yours, and not included in the zip.

Rebuild any time after code changes — it's the same one command. Add `-Console`
to get a debug terminal that prints startup tracebacks
(`packaging\build.ps1 -Console`).

### How the spec handles the known landmines
- `app/web/` and `app/db/migrations/` are collected as **data files** mirroring
  the package layout, so `Path(__file__).parent / "web"` (server.py) and
  `/ "migrations"` (db/__init__.py) resolve inside the frozen bundle.
- **pywebview + pythonnet + clr_loader + pystray** are pulled whole via
  `collect_all`, plus a `clr` hidden-import — this is the WebView2 backend, the
  one part most likely to break under PyInstaller. Verified opening a real
  window on this machine.
- `--noconsole` is the default (set `ORBIT_CONSOLE=1` to flip it); the app logs
  to `%APPDATA%\Universal Library\logs`, so no console is needed in normal use.

### The installer (shipped 2026-07-04)

```
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Installer
```

Builds the one-folder dist and compiles **`dist\orbit-setup-<version>.exe`**
(~72 MB after round 27; the version is the newest `app\web\changelog.json` entry) from
`packaging\orbit.iss` — a normal Windows installer: pick the folder (defaults
to a per-user install, no admin prompt), Start-menu entry, optional desktop
icon, launch-when-done, and a clean **uninstaller** in Windows' Apps list.
Installing, upgrading (just run a newer setup over it) and uninstalling never
touch your library data in `%APPDATA%\Universal Library`.

A running orbit is **asked** to close first (its `/api/app/quit` door, on the
port in `%APPDATA%\Universal Library\orbit.port` — the same as the tray's
Quit, so the game you are playing is saved to your playtime). Only an orbit
that doesn't answer is closed by force, and then only orbit itself — a game
orbit started keeps running (the old `taskkill /T` killed it too). Uninstalling
removes only orbit's own files from the install folder (never a folder you
picked and everything in it), and its Start-with-Windows entry and orbit://
link handler when they point at this install.

**orbit's own updater runs this same setup** (`app/updater.py`, see
`docs/building-and-packaging.md`):
silently (`/SILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL`), into the folder
it runs from (`/DIR=`), in the install mode it was installed with
(`/CURRENTUSER` or `/ALLUSERS`, which is why `PrivilegesRequiredOverridesAllowed`
includes `commandline`), and with one of two switches `orbit.iss` reads:
`/relaunch=1` opens the new orbit afterwards ("Restart and update"), and
`/afterquit=1` waits for an orbit that is closing by itself before anything
is forced (installing on close). `SetupMutex` allows one setup at a time, so a
second one just exits. So **a release must ship this installer** as
`orbit-setup-<version>.exe` on the GitHub release, under the tag
`v<version>`. That asset name and tag are what the updater looks for, and
GitHub's SHA-256 for that asset is what it checks.

After building: `.venv\Scripts\python packaging\smoke_test.py` boots the
frozen exe `--headless` against a throwaway data folder (no window, tray,
hotkeys or registry changes) and closes it through the same quit door.

One-time requirement: the free Inno Setup compiler —
`winget install -e --id JRSoftware.InnoSetup` (already installed on this PC,
2026-07-04).

### Licence and notices (round 27 — orbit is GPL-3.0)

orbit is released under the **GNU GPL v3** (`LICENSE`, the unmodified text
from gnu.org). Three things travel with every build:

- `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses/` — `build.ps1` copies them
  into `dist\orbit\` right after PyInstaller, so both the zipped folder and the
  installer (which ships `dist\orbit\*`) carry them; `orbit.iss` also shows
  `LICENSE` on the setup's licence page (`LicenseFile=`).
- `app\web\fonts\OFL.txt` — the fonts' SIL OFL text and copyright lines.
- the ffmpeg **source offer** (the bundled `imageio-ffmpeg` binary is the
  gyan.dev 7.1 "essentials" build, GPL-3.0) — in `THIRD_PARTY_NOTICES.md` §1.

**Adding or upgrading a dependency** means adding/updating its row in
`THIRD_PARTY_NOTICES.md` (name + version as in `requirements-lock.txt`) and its
licence file under `licenses/third-party/<name>/`; `tests/test_release_licences.py`
fails otherwise. The licence files were copied from each package's own
`*.dist-info` (`License-File:` entries), the standalone texts (LGPL-3.0, MPL-2.0,
Apache-2.0, CC0, Lucide/Feather ISC+MIT, WebView2 SDK BSD-3, PSF) from their
projects' canonical URLs.

**Kept out of the build** (`orbit.spec`): the `PyInstaller` package and
`webview.__pyinstaller` (build tools, GPL-2.0 modules that pywebview's hook
imported by accident) and OpenCV's `opencv_videoio_ffmpeg*.dll` (LGPL-2.1,
~30 MB; orbit only reaches `cv2.imwrite` through windows-capture — clips are
encoded by imageio-ffmpeg's own ffmpeg). `smoke_test.py` asserts all of it.

The app still also runs from source with `python -m app` for development.
