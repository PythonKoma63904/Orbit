# Building, running and packaging

Sources: `requirements.txt`, `requirements-lock.txt`, `packaging/*`,
`app/__main__.py`, `app/web/changelog.json`.

## Requirements

- Windows 10/11 with the **WebView2 runtime** (pywebview's Windows backend
  uses it; it ships with current Windows).
- Python **3.14** is what the project's virtual environment uses
  (`.venv`, pinned set in `requirements-lock.txt`). No minimum version is
  declared anywhere in the repository; this manual has not tested older
  versions.
- Optional for the full test suite: **Node.js** (runs `tests/js/*.test.mjs`)
  and **Microsoft Edge** (headless UI tests). Without them those tests skip
  and a warning prints at the top of the pytest run.

Runtime dependencies (`requirements.txt`): Flask, waitress, pywebview,
psutil, vdf, requests, pystray, Pillow (≥ 13), windows-capture (HDR-correct
screenshots), imageio-ffmpeg (H.264 encoder for clip recording); pytest for
tests. `requirements-lock.txt` pins every transitive package (including
pythonnet/clr_loader for pywebview, numpy and opencv-python pulled in by
windows-capture, and PyInstaller for packaging).

## Set up and run from source

```powershell
py -3.14 -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements-lock.txt
.\.venv\Scripts\python -m app              # app window
.\.venv\Scripts\python -m app --browser    # serve + open in the default browser
.\.venv\Scripts\python -m app --headless   # serve only
```

To run against a scratch library instead of your real one, set
`UNILIB_DATA_DIR` to an empty (or copied) folder first:

```powershell
$env:UNILIB_DATA_DIR = "$env:TEMP\orbit-dev"; .\.venv\Scripts\python -m app
```

Because the single-instance lock is per data folder, this runs beside an
installed orbit. If port 8756 is busy it picks a free port (see `orbit.port`
in that folder or the log).

On first start orbit opens the welcome wizard (`#/welcome`). Game info and
art need a free IGDB (Twitch) key pair, a SteamGridDB key, or both, entered in
Settings; each works on its own, see [metadata.md](metadata.md).

## Version and changelog

The app version is the `version` of the **first** entry in
`app/web/changelog.json`. The UI's What's-new window reads the same file;
`packaging/build.ps1` passes it to the installer; `packaging/smoke_test.py`
checks the packaged copy matches.

## Packaging (`packaging/`)

| File | Role |
|---|---|
| `orbit_main.py` | Frozen entry point: `multiprocessing.freeze_support()` then `app.__main__.main()`. |
| `orbit.spec` | PyInstaller spec. Bundles `app/web` and `app/db/migrations` at their source-tree paths, every `app.*` submodule (many are imported lazily), and everything from `webview`, `clr_loader`, `pythonnet` and `pystray`; excludes pytest, PyInstaller and `webview.__pyinstaller`, drops OpenCV's `opencv_videoio_ffmpeg` DLL, and copies the MSVC runtime DLLs (`msvcp140*.dll`, `vcruntime140*.dll`, `concrt140.dll`) from the build machine's System32. `ORBIT_CONSOLE=1` keeps a console; `ORBIT_ONEFILE=1` builds one exe. Icon: `app/web/favicon.ico`. |
| `build.ps1` | Runs PyInstaller into `dist\`, copies `LICENSE`, `THIRD_PARTY_NOTICES.md` and `licenses\` beside the exe; `-Installer` compiles `orbit.iss` with Inno Setup 6 (`winget install -e --id JRSoftware.InnoSetup`). |
| `orbit.iss` | Inno Setup script: per-user install (`PrivilegesRequired=lowest`) to `{autopf}\orbit`, Start-menu entry, optional desktop icon, output `dist\orbit-setup-<version>.exe`. |
| `smoke_test.py` | Boots the **frozen** exe with `--headless` on port 8799 against a throwaway data folder and checks the shipped files (changelog version, CSS manifest resolves, key JS/CSS features present, migrations shipped). |
| `make_shortcut.ps1` | Creates Desktop + Start-menu shortcuts that run a source checkout with the venv's `pythonw.exe` (no console, no build). |
| `README.md` | Packaging notes. |

```powershell
powershell -ExecutionPolicy Bypass -File packaging\build.ps1              # dist\orbit\ (send the whole folder)
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -OneFile     # dist\orbit.exe
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Console     # with a debug console
powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Installer   # + dist\orbit-setup-<version>.exe
.\.venv\Scripts\python packaging\smoke_test.py
```

Installer behaviour (`orbit.iss` `[Code]`):
- Before installing or uninstalling, it reads
  `%APPDATA%\Universal Library\orbit.port` (default 8756), checks
  `GET /api/app` answers as orbit, and `POST`s `/api/app/quit` (no `Origin`
  header, so the local-origin guard admits it). It waits up to 20 s and
  checks the process list via WMI.
- Uninstall removes the program files and, only if they point at this
  install, the `orbit` Run value (autostart) and the `orbit://` protocol
  key. **The data folder is never deleted** by the installer or uninstaller.
- `SetupMutex=orbitSetupRunning`: a second setup started while one runs
  exits instead of copying into the same folder.
- `PrivilegesRequiredOverridesAllowed=commandline dialog`, so a silent update
  can pass `/ALLUSERS` or `/CURRENTUSER` and land on the install it replaces.

## Releases are what installed copies update from

With **Update orbit automatically** on, an installed orbit reads
`https://api.github.com/repos/PythonKoma63904/Orbit/releases/latest`
(`app/updater.py`). Every release is therefore a contract:

- the tag is `v<version>` and the version is newer than the last release;
- it is not a draft or a prerelease;
- it carries exactly one asset named `orbit-setup-<version>.exe`, built by
  `packaging\build.ps1 -Installer`, whose download URL starts with
  `https://github.com/PythonKoma63904/Orbit/releases/download/` and for which
  GitHub publishes a `sha256:` digest.

A release that breaks any of these is never installed; a bad installer that keeps them reaches every copy with the switch
on, so smoke-test it before publishing.

orbit starts the installer with
`/SILENT /SUPPRESSMSGBOXES /NORESTART /NOCANCEL /ALLUSERS|/CURRENTUSER /DIR=<its folder> /LOG=<data>\logs\update-install.log`
plus one of two switches that `orbit.iss` reads with `{param:…}`:

| Switch | Sent by | What `orbit.iss` does |
|---|---|---|
| `/relaunch=1` | **Restart and update** | a `[Run]` entry (`runasoriginaluser`, `Check: RelaunchAsked`) opens the new orbit after a silent install |
| `/afterquit=1` | installing on close | `CloseRunningOrbit` first waits for the closing orbit to exit before asking it to quit or forcing it |

Renaming a switch on either side breaks updating silently (Inno Setup ignores
unknown switches); `tests/test_installer_updater.py` checks both sides.
It installs only into a copy the installer put there (found under the
`Uninstall\{7C2A9F41-5B8E-4D06-9C1B-0F3E6A2D8B55}_is1` key), never from
source or from `dist\orbit`. It is refused while a game runs ("Restart and
update") and skipped while Windows shuts down (installing on close).

## Registry and OS integration written at run time

- `HKCU\Software\Classes\orbit` — `orbit://` protocol handler
  (`app/shortcuts.py:register_protocol`, every window-mode start).
- `HKCU\Software\Microsoft\Windows\CurrentVersion\Run\orbit` (+ the
  `StartupApproved\Run` flag) — only when "Start with Windows" is enabled
  (`app/autostart.py`, launches with `--minimized`).
- Per-game `.url` desktop shortcuts with an `.ico` made from the cover
  (`POST /api/games/<id>/shortcut`, `app/shortcuts.py`), launching
  `orbit://launch/<id>`.
- AppUserModelID `orbit.desktop.app`.

## Licence

GPL-3.0 (`LICENSE`); third-party notices in `THIRD_PARTY_NOTICES.md` and
`licenses/`; font licence in `app/web/fonts/OFL.txt`. Adding or upgrading a
dependency means updating its row in `THIRD_PARTY_NOTICES.md` and its
licence file under `licenses/third-party/<name>/` —
`tests/test_release_licences.py` fails otherwise.
