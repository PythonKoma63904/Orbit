"""orbit updates itself from its GitHub releases — only when the user says so.

`settings.auto_update` is False until the user turns it on (Settings →
Automation → Updates, or the welcome wizard's last step), and with it off orbit
never contacts GitHub by itself — "Check now" in Settings is always a click.

With it on, a background thread asks GitHub for the newest release a couple of
minutes after start (never in the launch path) and every few hours after that.
A NEWER version's installer is downloaded to %TEMP%\\orbit-update and checked
against the SHA-256 GitHub publishes for it. Then a notice says it is ready
("restart now", from the toast, the bell or Settings), and if the user
doesn't, it installs when orbit is closed.

What it trusts: only `orbit-setup-<version>.exe`, only from this repo's release
download URL, only with a matching digest — checked again right before it runs.
When it acts: never over a game being played (a restart would end the session
being timed), never while Windows shuts down, and only into a copy the
installer put there (its uninstall entry names this folder). A source run or a
zipped folder hears about the new version and is pointed at the download page.

The installer does the replacing, exactly as when it is run by hand: it asks
the running orbit to quit through /api/app/quit (the tray's Quit) and keeps the
library. `/relaunch=1` and `/afterquit=1` are read by packaging/orbit.iss.
The release contract is in docs/building-and-packaging.md.
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sys
import tempfile
import threading
import time
from datetime import datetime, timezone
from pathlib import Path

logger = logging.getLogger(__name__)

REPO = "PythonKoma63904/Orbit"
LATEST_API = f"https://api.github.com/repos/{REPO}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPO}/releases/latest"
DOWNLOAD_PREFIX = f"https://github.com/{REPO}/releases/download/"
# packaging/orbit.iss AppId — Inno records an install under "<AppId>_is1"
UNINSTALL_KEY = (r"Software\Microsoft\Windows\CurrentVersion\Uninstall"
                 r"\{7C2A9F41-5B8E-4D06-9C1B-0F3E6A2D8B55}_is1")
WEB_DIR = Path(__file__).parent / "web"
FIRST_CHECK_SECS = 120          # out of the launch path, always
CHECK_EVERY_SECS = 6 * 3600
# An installer that works closes this orbit within seconds. One that hasn't
# after this long never took over (a refused permission prompt, a crash): say
# so and offer the button again, rather than "Installing…" for ever.
INSTALL_GIVE_UP_SECS = 180
TIMEOUT_SECS = 20
USER_AGENT = "orbit/1.0"

NOT_INSTALLED = ("This copy of orbit wasn't set up with its installer, so it "
                 "can't update itself. Download the new version from GitHub.")
GAME_RUNNING = ("A game is running. orbit updates once you're done playing — "
                "or when you close orbit.")


class UpdateError(Exception):
    """Something an update can't get past. The message is shown to the user as is."""


# ---- pure ----------------------------------------------------------------------

def parse_version(text) -> tuple[int, int, int] | None:
    m = re.fullmatch(r"v?(\d+)\.(\d+)\.(\d+)", str(text or "").strip())
    return tuple(int(n) for n in m.groups()) if m else None


def current_version(web_dir: Path = WEB_DIR) -> str:
    """The version this orbit IS — the newest changelog entry, the same number
    packaging/build.ps1 stamps on the installer."""
    log = json.loads((web_dir / "changelog.json").read_text(encoding="utf-8"))
    return log[0]["version"]


def read_release(data) -> dict:
    """GitHub's /releases/latest answer, reduced to what an update needs —
    or UpdateError for anything orbit won't run."""
    if not isinstance(data, dict):
        raise UpdateError("GitHub's answer couldn't be read.")
    version = parse_version(data.get("tag_name"))
    if version is None or data.get("draft") or data.get("prerelease"):
        raise UpdateError("GitHub has no finished orbit release right now.")
    text = ".".join(str(n) for n in version)
    name = f"orbit-setup-{text}.exe"
    asset = next((a for a in data.get("assets") or []
                  if isinstance(a, dict) and a.get("name") == name), None)
    if asset is None:
        raise UpdateError(f"orbit {text} is on GitHub, but its installer isn't "
                          "there yet.")
    url = str(asset.get("browser_download_url") or "")
    if not url.startswith(DOWNLOAD_PREFIX):
        raise UpdateError(f"orbit {text}'s installer isn't where orbit's own "
                          "releases are, so orbit won't use it.")
    digest = str(asset.get("digest") or "")
    sha = digest[len("sha256:"):] if digest.startswith("sha256:") else ""
    if not re.fullmatch(r"[0-9a-f]{64}", sha):
        raise UpdateError(f"GitHub gives no checksum for orbit {text}'s "
                          "installer, and orbit won't run what it can't check.")
    size = asset.get("size")
    return {"version": text, "name": name, "asset_url": url,
            "size": size if isinstance(size, int) and size > 0 else None,
            "sha256": sha,
            "page": str(data.get("html_url") or RELEASES_PAGE)}


def installer_args(*, mode: str, app_dir, relaunch: bool, log=None) -> list[str]:
    """The installer's command line. /SILENT shows only its progress window;
    /NOCANCEL because a cancel after [InstallDelete] would leave no program.
    /relaunch=1 starts the new orbit afterwards ("Restart now"); /afterquit=1
    waits for the orbit that is closing by itself (packaging/orbit.iss)."""
    args = ["/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL",
            "/ALLUSERS" if mode == "all" else "/CURRENTUSER",
            f"/DIR={app_dir}"]
    if log:
        args.append(f"/LOG={log}")
    args.append("/relaunch=1" if relaunch else "/afterquit=1")
    return args


def install_mode(exe, *, read_app_path=None) -> str | None:
    """"user" or "all" when `exe` is the orbit.exe the installer put there —
    its uninstall entry names this very folder — else None."""
    if exe is None:
        return None
    read = read_app_path or _registry_app_path
    here = os.path.normcase(os.path.abspath(str(Path(exe).parent)))
    for mode in ("user", "all"):
        try:
            recorded = read(mode)
        except Exception:
            recorded = None
        if recorded and os.path.normcase(
                os.path.abspath(str(recorded).rstrip("\\/"))) == here:
            return mode
    return None


# ---- the real doors (each replaced in tests) -------------------------------------

def _registry_app_path(mode: str) -> str | None:
    if sys.platform != "win32":
        return None
    import winreg
    hive = winreg.HKEY_CURRENT_USER if mode == "user" else winreg.HKEY_LOCAL_MACHINE
    # the installer runs in 32-bit mode, so an all-users entry lives in the
    # 32-bit view (WOW6432Node); HKCU's Uninstall key has only one view
    access = winreg.KEY_READ | (winreg.KEY_WOW64_32KEY if mode == "all" else 0)
    try:
        with winreg.OpenKey(hive, UNINSTALL_KEY, 0, access) as key:
            for value in ("Inno Setup: App Path", "InstallLocation"):
                try:
                    return str(winreg.QueryValueEx(key, value)[0])
                except OSError:
                    continue
    except OSError:
        return None
    return None


def fetch_latest() -> dict:
    """GitHub's answer for the newest release. Raises UpdateError — a failure is
    never handed back as "nothing new"."""
    import requests
    try:
        r = requests.get(LATEST_API, timeout=TIMEOUT_SECS, headers={
            "Accept": "application/vnd.github+json", "User-Agent": USER_AGENT})
    except requests.RequestException as exc:
        raise UpdateError("GitHub couldn't be reached. orbit tries again later.") from exc
    if r.status_code == 404:
        raise UpdateError("There is no orbit release on GitHub yet.")
    if r.status_code in (403, 429):
        raise UpdateError("GitHub asked orbit to slow down. It tries again later.")
    if r.status_code != 200:
        raise UpdateError(f"GitHub answered with an error ({r.status_code}). "
                          "orbit tries again later.")
    try:
        return r.json()
    except ValueError as exc:
        raise UpdateError("GitHub's answer couldn't be read.") from exc


def download_file(url: str, dest: Path, progress) -> None:
    import requests
    try:
        with requests.get(url, stream=True, timeout=TIMEOUT_SECS,
                          headers={"User-Agent": USER_AGENT}) as r:
            if r.status_code != 200:
                raise UpdateError(f"The download failed ({r.status_code}). "
                                  "orbit tries again later.")
            if not r.url.startswith("https://"):
                raise UpdateError("The download wasn't sent securely, so orbit "
                                  "stopped it.")
            done = 0
            with open(dest, "wb") as f:
                for chunk in r.iter_content(1 << 20):
                    f.write(chunk)
                    done += len(chunk)
                    progress(done)
    except requests.RequestException as exc:
        raise UpdateError("The download was cut off. orbit tries again later.") from exc


def sha256_of(path: Path) -> str:
    with open(path, "rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def launch_installer(path: Path, args: list[str]) -> None:
    """Started on its own, so it outlives the orbit it is about to replace."""
    import subprocess
    flags = (getattr(subprocess, "DETACHED_PROCESS", 0)
             | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    subprocess.Popen([str(path), *args], close_fds=True, creationflags=flags,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL)


def windows_shutting_down() -> bool:
    """SM_SHUTTINGDOWN: orbit is closing because Windows is. An installer
    started now could be cut off half-way through replacing the program."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        return bool(ctypes.windll.user32.GetSystemMetrics(0x2000))
    except Exception:
        return True        # can't tell: don't start an installer on a maybe


def _spawn(fn) -> None:
    threading.Thread(target=fn, daemon=True, name="update-install").start()


# ---- the updater -------------------------------------------------------------------

class Updater:
    """idle → checking → current | available → downloading → ready → installing,
    or error. One check or download at a time; settings re-read at each step."""

    def __init__(self, *, current: str, settings, fetch=fetch_latest,
                 download=download_file, launch=launch_installer, folder=None,
                 exe=None, mode_of=install_mode, game_running=lambda: False,
                 on_ready=None, shutting_down=windows_shutting_down,
                 log_dir=None, spawn=_spawn, clock=time.monotonic):
        self.current = current
        self._clock = clock
        self._installing_at = 0.0
        self._outside = False
        self._settings = settings
        self._fetch = fetch
        self._download = download
        self._launch = launch
        self._folder = Path(folder or Path(tempfile.gettempdir()) / "orbit-update")
        self._exe = Path(exe) if exe else None
        self._mode_of = mode_of
        self._game_running = game_running
        self._on_ready = on_ready
        self._shutting_down = shutting_down
        self._log_dir = Path(log_dir) if log_dir else None
        self._spawn = spawn
        self._lock = threading.Lock()       # the state below
        self._busy = threading.Lock()       # one check / download at a time
        self._state = "idle"
        self._release: dict | None = None
        self._file: Path | None = None
        self._message: str | None = None
        self._progress = 0.0
        self._checked_at: str | None = None
        self._announced: set[str] = set()
        self._mode: str | None = None
        self._mode_known = False
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    # -- what it knows

    def auto(self) -> bool:
        try:
            return self._settings().get("auto_update") is True
        except Exception:
            return False

    def _install_mode(self) -> str | None:
        if not self._mode_known:
            self._mode = self._mode_of(self._exe)
            self._mode_known = True
        return self._mode

    def can_install(self) -> bool:
        return self._install_mode() is not None

    def status(self) -> dict:
        # settings and the registry are read OUTSIDE the lock — nothing
        # slow is ever done while holding it
        auto, can = self.auto(), self.can_install()
        with self._lock:
            self._give_up_on_a_stale_install()
            rel = self._release
            return {"current": self.current, "auto": auto,
                    "state": self._state,
                    "latest": rel["version"] if rel else None,
                    "page": rel["page"] if rel else RELEASES_PAGE,
                    "can_install": can,
                    "message": self._message,
                    "progress": round(self._progress, 3),
                    "checked_at": self._checked_at}

    def _give_up_on_a_stale_install(self) -> None:
        """Caller holds the lock."""
        if (self._state == "installing"
                and self._clock() - self._installing_at > INSTALL_GIVE_UP_SECS):
            self._state = "ready"
            self._message = ("The installer didn't finish, so orbit is still "
                             "on this version. Try again, or download it from "
                             "GitHub.")

    def _set(self, **kw) -> None:
        with self._lock:
            for k, v in kw.items():
                setattr(self, "_" + k, v)

    # -- asking GitHub

    def check(self) -> dict:
        """Ask GitHub once. Never downloads; returns the status."""
        if not self._busy.acquire(blocking=False):
            return self.status()
        try:
            self._check()
        finally:
            self._busy.release()
        return self.status()

    def _check(self) -> None:
        with self._lock:
            if self._state in ("downloading", "installing"):
                return                      # mid-way: the answer is known
            ready = self._state == "ready"
            if not ready:
                self._state, self._message = "checking", None
        try:
            rel = read_release(self._fetch())
        except UpdateError as exc:
            # a ready download stays ready: GitHub being down says nothing
            # about the installer already checked on disk
            if not ready:
                self._set(state="error", message=str(exc))
            logger.info("update check: %s", exc)
            return
        except Exception:
            logger.exception("update check failed")
            if not ready:
                self._set(state="error",
                          message="The update check failed. orbit tries again later.")
            return
        stamp = datetime.now(timezone.utc).isoformat(timespec="seconds")
        if parse_version(rel["version"]) <= parse_version(self.current):
            self._set(state="current", release=rel, file=None, message=None,
                      checked_at=stamp)
            if self.can_install():
                self._tidy(keep=None)
            return
        with self._lock:
            self._checked_at = stamp
            if ready and self._release and self._release["version"] == rel["version"]:
                return                      # already downloaded and checked
            self._release, self._file, self._progress = rel, None, 0.0
            self._state, self._message = "available", None

    def check_now(self) -> dict:
        """"Check now" (and switching the setting on): ask GitHub once, and
        with the switch on start the download in the background, exactly as
        the schedule would."""
        self.check()
        if self.auto() and self.can_install():
            with self._lock:
                go = self._state == "available"
                if go:
                    self._state, self._progress = "downloading", 0.0
            if go:
                self._spawn(self.download)
        return self.status()

    # -- downloading

    def download(self, *, announce: bool | None = None) -> dict:
        """Fetch the available release's installer and check it. Returns the
        status; a bad download ends in "error" and leaves nothing on disk.

        WAITS for a check in flight (at most its 20 s timeout) rather than
        giving up: the callers are background threads, and a click's worker
        that gave up left the screen at "Downloading… 0%" for good. A second download arriving after the first sees "ready" and
        does nothing."""
        self._busy.acquire()
        try:
            self._get(self.auto() if announce is None else announce)
        finally:
            self._busy.release()
        return self.status()

    def _get(self, announce: bool) -> None:
        with self._lock:
            rel = self._release
            if self._state not in ("available", "downloading") or rel is None:
                return
        if not self.can_install():
            return
        self._folder.mkdir(parents=True, exist_ok=True)
        self._tidy(keep=rel["name"])
        final = self._folder / rel["name"]
        if not (final.is_file() and self._matches(final, rel)):
            part = self._folder / (rel["name"] + ".part")
            self._set(state="downloading", progress=0.0, message=None)
            size = rel["size"] or 0

            def progress(done):
                if size:
                    self._set(progress=min(done / size, 1.0))
            try:
                self._download(rel["asset_url"], part, progress)
                ok = self._matches(part, rel)
            except UpdateError as exc:
                self._drop(part)
                self._set(state="error", message=str(exc))
                return
            except Exception:
                logger.exception("update download failed")
                self._drop(part)
                self._set(state="error",
                          message="The download failed. orbit tries again later.")
                return
            if not ok:
                self._drop(part)
                logger.warning("orbit %s's installer did not match GitHub's "
                               "checksum — thrown away", rel["version"])
                self._set(state="error", message=(
                    f"The download of orbit {rel['version']} didn't pass its "
                    "check, so orbit threw it away. It tries again later."))
                return
            os.replace(part, final)
        self._set(state="ready", file=final, progress=1.0, message=None)
        logger.info("orbit %s is downloaded and checked", rel["version"])
        if announce and self._on_ready and rel["version"] not in self._announced:
            self._announced.add(rel["version"])
            try:
                self._on_ready(rel["version"])
            except Exception:
                logger.exception("announcing the update failed")

    def _matches(self, path: Path, rel: dict) -> bool:
        try:
            if rel["size"] and path.stat().st_size != rel["size"]:
                return False
            return sha256_of(path) == rel["sha256"]
        except OSError:
            return False

    @staticmethod
    def _drop(path: Path) -> None:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            pass

    def _tidy(self, keep: str | None) -> None:
        """The folder is orbit's own: everything but the one installer still
        wanted goes (older versions, a half download)."""
        try:
            for p in self._folder.iterdir():
                if p.name != keep and p.is_file():
                    self._drop(p)
        except OSError:
            pass

    # -- installing

    def install(self, *, relaunch: bool = True, mind_games: bool = True,
                closing: bool = False) -> dict:
        """Start the checked installer. Raises UpdateError with the reason it
        can't, and then nothing has been started."""
        with self._lock:
            self._give_up_on_a_stale_install()
            rel, path = self._release, self._file
            if self._state != "ready" or rel is None or path is None:
                raise UpdateError("There's no downloaded update to install yet.")
        mode = self._install_mode()
        if mode is None:
            raise UpdateError(NOT_INSTALLED)
        if mind_games and self._game_running():
            raise UpdateError(GAME_RUNNING)
        # Once orbit is closing, only the close itself installs (`closing`):
        # a click's download that finished mid-shutdown must not reopen orbit
        # behind the user, or start a setup while Windows shuts down.
        if self._stop.is_set() and not closing:
            raise UpdateError("orbit is closing.")
        # Hashed again right before it runs, and OUTSIDE the lock (72 MB). What
        # stays open is a file swapped between this hash and the launch — only
        # something already running as the same user could do that, and it
        # could do worse directly.
        intact = self._matches(path, rel)
        with self._lock:
            self._give_up_on_a_stale_install()
            if self._state != "ready" or self._file != path:
                raise UpdateError("The update is already being installed.")
            if not intact:
                self._file, self._state = None, "available"
                self._drop(path)
                raise UpdateError("The downloaded update changed on disk, so "
                                  "orbit threw it away. It downloads it again.")
            self._state, self._message = "installing", None
            self._installing_at = self._clock()
        log = self._log_dir / "update-install.log" if self._log_dir else None
        args = installer_args(mode=mode, app_dir=self._exe.parent,
                              relaunch=relaunch, log=log)
        try:
            self._launch(path, args)
        except OSError as exc:
            logger.exception("starting the installer failed")
            self._set(state="ready")
            raise UpdateError("Windows wouldn't start the installer. Try again, "
                              "or run it from GitHub.") from exc
        logger.info("installing orbit %s (%s, relaunch=%s)", rel["version"],
                    mode, relaunch)
        return self.status()

    def request_install(self) -> dict:
        """"Restart and update" / "Update now": install what is ready, or
        download it first (in the background) and then install."""
        if not self.can_install():
            raise UpdateError(NOT_INSTALLED)
        if self._game_running():
            raise UpdateError(GAME_RUNNING)
        with self._lock:
            state = self._state
        if state == "ready":
            return self.install()
        if state != "available":
            raise UpdateError("There's no new version to install.")

        def get_then_install():
            self.download(announce=False)
            try:
                self.install()
            except UpdateError as exc:
                if self.status()["state"] == "ready":
                    self._set(message=str(exc))
        # said at once, so the screen shows the download starting rather than
        # the button it just pressed; _get carries on from here
        self._set(state="downloading", progress=0.0, message=None)
        self._spawn(get_then_install)
        return self.status()

    def closed_from_outside(self) -> None:
        """/api/app/quit was knocked on. Nothing in orbit's own window uses that
        door — the installer, the uninstaller and the smoke test do — so this
        close is never the user's, and the downloaded update must not start a
        SECOND setup beside the one closing orbit, or put orbit back while it
        is being uninstalled."""
        self._outside = True

    def install_on_exit(self) -> bool:
        """orbit is closing: a ready update installs now — only with the switch
        on, only when the USER closed it, never while Windows shuts down, and never
        twice."""
        try:
            if self._outside:
                return False
            with self._lock:
                self._give_up_on_a_stale_install()
                if self._state != "ready":
                    return False
            if not self.auto() or self._shutting_down():
                return False
            self.install(relaunch=False, mind_games=False, closing=True)
            return True
        except UpdateError as exc:
            logger.info("no update on close: %s", exc)
            return False
        except Exception:
            logger.exception("installing the update on close failed")
            return False

    # -- the thread

    def poll_once(self) -> None:
        """One scheduled round — only with the switch on."""
        if not self.auto():
            return
        self.check()
        if self.status()["state"] == "available" and self.can_install():
            self.download(announce=True)

    def _run(self) -> None:
        if self._stop.wait(FIRST_CHECK_SECS):
            return
        while True:
            try:
                self.poll_once()
            except Exception:
                logger.exception("update round failed")
            if self._stop.wait(CHECK_EVERY_SECS):
                return

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="updater")
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()

    def join(self, timeout=None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def is_alive(self) -> bool:
        return self._thread is not None and self._thread.is_alive()
