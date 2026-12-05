"""orbit updates itself from its GitHub releases — only when the user says so.

Every door to the outside is injected: the GitHub answer (`fetch`), the
download, the installer launch, the registry lookup that says whether this is
an installed copy, and "is a game running". No test here reaches the network
or starts a process. The release contract is in docs/building-and-packaging.md.
"""
import hashlib
import json
from pathlib import Path

import pytest

from app import config, updater
from app.updater import UpdateError, Updater

ROOT = Path(__file__).resolve().parents[1]
PAYLOAD = b"MZ pretend installer bytes " * 64
SHA = hashlib.sha256(PAYLOAD).hexdigest()
EXE_DIR = Path(r"C:\Tools\orbit_with_setup")


def release(version="3.99.0", *, sha=SHA, size=len(PAYLOAD), name=None,
            url=None, **over):
    """GitHub's /releases/latest answer, in the shape it really has (fields
    copied from the live v3.57.1 reply, trimmed to what an update reads)."""
    name = name or f"orbit-setup-{version}.exe"
    data = {
        "tag_name": f"v{version}", "name": f"orbit {version}",
        "draft": False, "prerelease": False,
        "html_url": f"https://github.com/PythonKoma63904/Orbit/releases/tag/v{version}",
        "assets": [{
            "name": name, "size": size, "content_type": "application/octet-stream",
            "digest": f"sha256:{sha}" if sha else None,
            "browser_download_url": url or (
                "https://github.com/PythonKoma63904/Orbit/releases/download/"
                f"v{version}/{name}"),
        }],
    }
    data.update(over)
    return data


class Rig:
    """An Updater with every outside door replaced, and a record of what it
    asked those doors to do."""

    def __init__(self, tmp_path, *, current="3.58.0", auto=True, mode="user",
                 answer=None, body=PAYLOAD, game=False, shutting_down=False):
        self.folder = tmp_path / "orbit-update"
        self.settings = {"auto_update": auto}
        self.answer = answer if answer is not None else release()
        self.body = body
        self.game = game
        self.down = shutting_down
        self.fetches = 0
        self.downloads = []
        self.launches = []
        self.ready = []
        self.u = Updater(
            current=current, settings=lambda: self.settings,
            fetch=self.fetch, download=self.download, launch=self.launch,
            folder=self.folder, exe=EXE_DIR / "orbit.exe",
            mode_of=lambda exe: mode,
            game_running=lambda: self.game, on_ready=self.ready.append,
            shutting_down=lambda: self.down, log_dir=tmp_path / "logs",
            spawn=lambda fn: fn())

    def fetch(self):
        self.fetches += 1
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer

    def download(self, url, dest, progress):
        self.downloads.append(url)
        Path(dest).write_bytes(self.body)
        progress(len(self.body))

    def launch(self, path, args):
        self.launches.append((Path(path), list(args)))


# ---- versions and what GitHub says -------------------------------------------

def test_versions_are_compared_as_numbers_not_text():
    assert updater.parse_version("v3.58.0") == (3, 58, 0)
    assert updater.parse_version("3.58.0") == (3, 58, 0)
    assert updater.parse_version("v3.100.0") > updater.parse_version("v3.99.9")
    for junk in ("v3.58", "latest", "", None, "v3.58.0-beta", "3.58.0.1"):
        assert updater.parse_version(junk) is None, junk


def test_the_running_version_is_the_one_the_installer_was_built_from():
    """build.ps1 stamps the installer with changelog.json's newest entry; the
    updater must compare against that same number, never a second copy."""
    log = json.loads((ROOT / "app" / "web" / "changelog.json")
                     .read_text(encoding="utf-8"))
    assert updater.current_version() == log[0]["version"]


def test_a_release_is_read_down_to_what_an_update_needs():
    rel = updater.read_release(release("3.99.0"))
    assert rel == {
        "version": "3.99.0", "name": "orbit-setup-3.99.0.exe",
        "asset_url": "https://github.com/PythonKoma63904/Orbit/releases/"
                     "download/v3.99.0/orbit-setup-3.99.0.exe",
        "size": len(PAYLOAD), "sha256": SHA,
        "page": "https://github.com/PythonKoma63904/Orbit/releases/tag/v3.99.0",
    }


@pytest.mark.parametrize("why, answer", [
    ("a draft", release(draft=True)),
    ("a prerelease", release(prerelease=True)),
    ("a tag that is no version", release(tag_name="nightly")),
    ("no installer for THIS version", release("3.99.0", name="orbit-setup-3.98.0.exe")),
    ("an installer hosted anywhere else",
     release(url="https://example.com/PythonKoma63904/Orbit/releases/download/"
                 "v3.99.0/orbit-setup-3.99.0.exe")),
    ("another repo's release",
     release(url="https://github.com/someone/Orbit/releases/download/"
                 "v3.99.0/orbit-setup-3.99.0.exe")),
    ("no checksum", release(sha=None)),
    ("a checksum that is no sha256", release(sha="abc123")),
    ("not a release at all", ["v3.99.0"]),
])
def test_orbit_refuses_a_release_it_cannot_safely_use(why, answer):
    with pytest.raises(UpdateError):
        updater.read_release(answer)


# ---- checking -----------------------------------------------------------------

def test_a_newer_release_is_offered(tmp_path):
    rig = Rig(tmp_path, auto=False)
    st = rig.u.check()
    assert st["state"] == "available" and st["latest"] == "3.99.0"
    assert st["page"].endswith("/v3.99.0")
    assert rig.downloads == [], "a check alone never downloads with the switch off"


@pytest.mark.parametrize("running", ["3.99.0", "4.0.0"])
def test_the_same_or_an_older_release_is_never_offered(tmp_path, running):
    """A private build ahead of the public release must not 'update' backwards."""
    rig = Rig(tmp_path, current=running)
    assert rig.u.check()["state"] == "current"
    rig.u.poll_once()
    assert rig.downloads == [] and rig.launches == []


def test_a_failed_check_says_why_and_is_not_remembered_as_an_answer(tmp_path):
    rig = Rig(tmp_path, answer=UpdateError("GitHub couldn't be reached"))
    st = rig.u.check()
    assert st["state"] == "error" and "GitHub" in st["message"]
    rig.answer = release()
    assert rig.u.check()["state"] == "available", (
        "the next check must ask again, not repeat the failure")
    assert rig.fetches == 2


def test_a_failed_check_does_not_throw_away_a_download_that_is_ready(tmp_path):
    rig = Rig(tmp_path)
    rig.u.poll_once()
    assert rig.u.status()["state"] == "ready"
    rig.answer = UpdateError("GitHub couldn't be reached")
    assert rig.u.check()["state"] == "ready"
    assert rig.u.install()["state"] == "installing"


# ---- the switch ---------------------------------------------------------------

def test_the_switch_is_off_by_default():
    assert config.DEFAULT_SETTINGS["auto_update"] is False


def test_with_the_switch_off_orbit_never_asks_github_by_itself(tmp_path):
    rig = Rig(tmp_path, auto=False)
    rig.u.poll_once()
    assert rig.fetches == 0 and rig.downloads == []
    assert rig.u.install_on_exit() is False


def test_with_the_switch_on_a_new_version_downloads_and_is_announced_once(tmp_path):
    rig = Rig(tmp_path)
    rig.u.poll_once()
    st = rig.u.status()
    assert st["state"] == "ready" and st["latest"] == "3.99.0"
    assert st["progress"] == 1.0
    assert (rig.folder / "orbit-setup-3.99.0.exe").read_bytes() == PAYLOAD
    rig.u.poll_once()                       # the next check, six hours on
    assert rig.ready == ["3.99.0"], "one notice per version, not per check"
    assert len(rig.downloads) == 1, "a verified download is reused, not fetched again"


def test_check_now_downloads_only_with_the_switch_on(tmp_path):
    rig = Rig(tmp_path, auto=False)
    assert rig.u.check_now()["state"] == "available" and rig.downloads == []
    rig.settings["auto_update"] = True
    assert rig.u.check_now()["state"] == "ready"      # spawn runs inline
    assert rig.ready == ["3.99.0"], "with the switch on it behaves as the schedule"


def test_a_download_already_on_disk_from_last_time_is_reused(tmp_path):
    (tmp_path / "orbit-update").mkdir()
    (tmp_path / "orbit-update" / "orbit-setup-3.99.0.exe").write_bytes(PAYLOAD)
    rig = Rig(tmp_path)
    rig.u.poll_once()
    assert rig.u.status()["state"] == "ready" and rig.downloads == []


def test_a_copy_the_installer_did_not_put_there_is_only_told(tmp_path):
    """A source checkout or a zipped folder can't run the installer over
    itself: it hears about the new version and gets the download page."""
    rig = Rig(tmp_path, mode=None)
    rig.u.poll_once()
    st = rig.u.status()
    assert st["state"] == "available" and st["can_install"] is False
    assert rig.downloads == [] and rig.ready == []
    with pytest.raises(UpdateError, match="installer"):
        rig.u.request_install()


# ---- the download is checked ----------------------------------------------------

@pytest.mark.parametrize("body", [PAYLOAD[:-1] + b"!", PAYLOAD[:100]])
def test_a_download_that_does_not_match_githubs_checksum_is_thrown_away(tmp_path, body):
    rig = Rig(tmp_path, body=body)
    rig.u.poll_once()
    st = rig.u.status()
    assert st["state"] == "error" and "check" in st["message"].lower()
    assert list(rig.folder.iterdir()) == [], "nothing unverified is kept"
    assert rig.ready == []
    with pytest.raises(UpdateError):
        rig.u.install()
    assert rig.launches == []


def test_old_installers_are_cleared_away(tmp_path):
    rig = Rig(tmp_path)
    rig.folder.mkdir()
    (rig.folder / "orbit-setup-3.50.0.exe").write_bytes(b"old")
    (rig.folder / "orbit-setup-3.99.0.exe.part").write_bytes(b"half")
    rig.u.poll_once()
    assert sorted(p.name for p in rig.folder.iterdir()) == ["orbit-setup-3.99.0.exe"]
    rig.u.current = "3.99.0"                # ...and once it is installed
    rig.u.check()
    assert list(rig.folder.iterdir()) == []


# ---- installing -------------------------------------------------------------------

def _ready(tmp_path, **kw):
    rig = Rig(tmp_path, **kw)
    rig.u.poll_once()
    assert rig.u.status()["state"] == "ready"
    return rig


def test_restart_now_runs_the_checked_installer_quietly_and_reopens_orbit(tmp_path):
    rig = _ready(tmp_path)
    assert rig.u.install()["state"] == "installing"
    [(path, args)] = rig.launches
    assert path == rig.folder / "orbit-setup-3.99.0.exe"
    for arg in ("/SILENT", "/SUPPRESSMSGBOXES", "/NORESTART", "/NOCANCEL",
                "/CURRENTUSER", f"/DIR={EXE_DIR}", "/relaunch=1"):
        assert arg in args, arg
    assert "/afterquit=1" not in args
    assert any(a.startswith("/LOG=") for a in args)


def test_an_all_users_install_stays_an_all_users_install(tmp_path):
    rig = _ready(tmp_path, mode="all")
    rig.u.install()
    assert "/ALLUSERS" in rig.launches[0][1]
    assert "/CURRENTUSER" not in rig.launches[0][1]


def test_restart_now_is_refused_while_a_game_is_running(tmp_path):
    """Restarting orbit mid-game would end the session it is timing."""
    rig = _ready(tmp_path, game=True)
    with pytest.raises(UpdateError, match="game"):
        rig.u.install()
    assert rig.launches == [] and rig.u.status()["state"] == "ready"
    with pytest.raises(UpdateError, match="game"):
        rig.u.request_install()


def test_an_installer_changed_on_disk_after_the_check_never_runs(tmp_path):
    rig = _ready(tmp_path)
    (rig.folder / "orbit-setup-3.99.0.exe").write_bytes(b"MZ something else")
    with pytest.raises(UpdateError):
        rig.u.install()
    assert rig.launches == []
    assert rig.u.status()["state"] == "available"


def test_update_now_downloads_then_installs(tmp_path):
    rig = Rig(tmp_path, auto=False)
    rig.u.check()
    rig.u.request_install()                 # spawn runs inline in the rig
    assert len(rig.downloads) == 1 and len(rig.launches) == 1
    assert "/relaunch=1" in rig.launches[0][1]
    assert rig.ready == [], "the user is looking at it — no notice for their own click"


def test_closing_orbit_installs_a_ready_update_without_reopening_it(tmp_path):
    rig = _ready(tmp_path, game=True)       # a game left running doesn't matter now
    assert rig.u.install_on_exit() is True
    [(_, args)] = rig.launches
    assert "/afterquit=1" in args and "/relaunch=1" not in args


@pytest.mark.parametrize("why, setup", [
    ("the switch is off", lambda rig: rig.settings.update(auto_update=False)),
    ("Windows is shutting down", lambda rig: setattr(rig, "down", True)),
    ("Restart now already started it", lambda rig: rig.u.install()),
])
def test_closing_orbit_installs_nothing_when(tmp_path, why, setup):
    rig = _ready(tmp_path)
    setup(rig)
    before = len(rig.launches)
    assert rig.u.install_on_exit() is False, why
    assert len(rig.launches) == before


def test_a_setup_or_uninstall_closing_orbit_never_starts_the_downloaded_update(tmp_path):
    """The installer and the uninstaller close orbit through /api/app/quit.
    Starting the OLDER downloaded update then would run two setups into one
    folder — or put orbit back while it is being uninstalled."""
    rig = _ready(tmp_path)
    rig.u.closed_from_outside()
    assert rig.u.install_on_exit() is False
    assert rig.launches == []


def test_a_download_for_a_click_waits_for_a_check_in_flight(tmp_path):
    """The click's worker used to give up when a scheduled
    check held the lock that instant, and the screen said "Downloading… 0%"
    for the rest of the session."""
    import threading
    rig = Rig(tmp_path, auto=False)
    rig.u.check()
    workers = []

    def spawn(fn):
        workers.append(threading.Thread(target=fn))
        workers[-1].start()
    rig.u._spawn = spawn
    rig.u._busy.acquire()                    # a check is mid-flight
    rig.u.request_install()
    threading.Timer(0.2, rig.u._busy.release).start()
    workers[0].join(timeout=5)
    assert len(rig.launches) == 1, rig.u.status()


def test_once_orbit_is_closing_only_the_close_itself_may_install(tmp_path):
    """"Update now", then orbit is quit during the download — a download
    finishing mid-shutdown must not reopen orbit behind the user."""
    rig = Rig(tmp_path)
    rig.u.check()
    later = []
    rig.u._spawn = later.append
    rig.u.request_install()
    rig.u.stop()                             # orbit is closing
    later[0]()                               # the download finishes now
    assert rig.launches == [], "a click's install ran after orbit began closing"
    assert rig.u.status()["state"] == "ready"
    assert rig.u.install_on_exit() is True   # closing with the switch on: yes
    assert "/afterquit=1" in rig.launches[0][1]


def test_an_installer_that_never_takes_over_does_not_leave_orbit_stuck(tmp_path):
    """The user said no to a permission prompt, or the installer died: orbit is
    still open, and "Installing…" with a dead button would be a lie forever."""
    rig = _ready(tmp_path)
    now = [1000.0]
    rig.u._clock = lambda: now[0]
    rig.u.install()
    assert rig.u.status()["state"] == "installing"
    now[0] += updater.INSTALL_GIVE_UP_SECS + 1
    st = rig.u.status()
    assert st["state"] == "ready" and "didn't finish" in st["message"]
    rig.u.install()                          # and the button works again
    assert len(rig.launches) == 2


def test_a_launch_windows_refuses_leaves_the_update_ready(tmp_path):
    rig = _ready(tmp_path)

    def refuse(path, args):
        raise OSError("blocked")
    rig.u._launch = refuse
    with pytest.raises(UpdateError):
        rig.u.install()
    assert rig.u.status()["state"] == "ready"


# ---- which copy is this -------------------------------------------------------------

@pytest.mark.parametrize("user, all_, expected", [
    (r"C:\Tools\orbit_with_setup", None, "user"),
    ("c:\\tools\\ORBIT_WITH_SETUP\\", None, "user"),
    (None, r"C:\Tools\orbit_with_setup", "all"),
    (r"C:\Users\x\AppData\Local\Programs\orbit", None, None),
    (None, None, None),
])
def test_only_the_folder_the_installer_recorded_counts_as_installed(user, all_, expected):
    paths = {"user": user, "all": all_}
    assert updater.install_mode(EXE_DIR / "orbit.exe",
                                read_app_path=paths.get) == expected


def test_a_source_run_is_never_an_installed_copy():
    assert updater.install_mode(None, read_app_path=lambda m: "C:\\x") is None


# ---- the routes -----------------------------------------------------------------------

@pytest.fixture
def api(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path / "data")
    real = app.config["UPDATER"]
    rig = Rig(tmp_path, auto=False)
    app.config["UPDATER"] = rig.u
    return app.test_client(), rig, real


def test_the_real_wiring_knows_its_version_and_that_a_source_run_cannot_install(api):
    _, _, real = api
    st = real.status()
    assert st["current"] == updater.current_version()
    assert st["auto"] is False and st["state"] == "idle"
    assert st["can_install"] is False, "pytest runs from source, never an installed exe"


def test_the_routes_report_check_and_install(api):
    client, rig, _ = api
    st = client.get("/api/update").get_json()
    assert st["state"] == "idle" and rig.fetches == 0, "reading the status never goes online"
    assert client.post("/api/update/check").get_json()["state"] == "available"
    rig.game = True
    r = client.post("/api/update/install")
    assert r.status_code == 409 and "game" in r.get_json()["error"]
    rig.game = False
    assert client.post("/api/update/install").get_json()["state"] == "installing"
    assert "/relaunch=1" in rig.launches[0][1]


def test_the_quit_door_tells_the_updater_it_was_closed_from_outside(api):
    client, rig, _ = api
    rig.u.poll_once()                        # auto off: nothing; make it ready
    rig.settings["auto_update"] = True
    rig.u.poll_once()
    assert rig.u.status()["state"] == "ready"
    client.application.config["QUIT_APP"] = lambda: None
    assert client.post("/api/app/quit").status_code == 200
    assert rig.u.install_on_exit() is False, (
        "a setup closed orbit, and orbit started its own setup beside it")


# ---- the thread -----------------------------------------------------------------------

def test_the_background_thread_stops_at_once_and_stays_offline_when_off(tmp_path):
    rig = Rig(tmp_path, auto=False)
    rig.u.start()
    rig.u.stop()
    rig.u.join(timeout=2)
    assert not rig.u.is_alive()
    assert rig.fetches == 0
