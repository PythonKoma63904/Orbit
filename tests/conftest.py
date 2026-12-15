import sys
import threading

import pytest


@pytest.fixture(autouse=True)
def _keep_the_exception_hooks(monkeypatch):
    """`app.log.setup_logging` installs process-wide exception hooks (the
    frozen build has no console, so a dying thread must reach app.log). A test
    that calls it — directly, or through `__main__.main()` — must not take
    pytest's own thread-exception hook, installed once per session, away from
    every test that runs after it."""
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)


@pytest.fixture(autouse=True)
def _never_the_real_wallpaper(monkeypatch):
    """The suite runs on the user's own PC. `WindowsDesktop.set` changes the
    wallpaper of whatever machine it runs on, so no test may reach it — a
    server built by `create_app()` defaults to the real desktop, and a UI test
    clicking through the game page must fail here, not repaint the user's desk.
    Wallpaper tests inject tests/wallpaper_fake.FakeDesktop instead."""
    from app import wallpaper

    def refuse(self, *a, **k):
        raise AssertionError("a test reached the REAL desktop wallpaper setter "
                             "— inject tests/wallpaper_fake.FakeDesktop")
    monkeypatch.setattr(wallpaper.WindowsDesktop, "set", refuse)


@pytest.fixture(autouse=True)
def _never_the_real_power_sound_or_window(monkeypatch):
    """The couch power menu sleeps, restarts and shuts down the PC it runs on,
    and couch mode's screen + sound switch the real default audio device and
    moves a real window. `create_app()` wires the real ones, so every
    test and screenshot server must inject fakes (`POWER`, `COUCH_AUDIO`,
    `COUCH_PLACER`); a test that reaches a real one fails HERE instead of
    putting the user's PC to sleep. Listing devices (read-only) stays allowed.
    """
    from app import couch_devices, power

    def refuse(what):
        def _raise(*a, **k):
            raise AssertionError(f"a test reached the REAL {what} — inject a fake")
        return _raise
    monkeypatch.setattr(power, "_sleep_real", refuse("sleep call"))
    monkeypatch.setattr(power, "_shutdown_real", refuse("shutdown.exe call"))
    monkeypatch.setattr(couch_devices.WindowsAudio, "set_default",
                        refuse("default audio device setter"))
    monkeypatch.setattr(couch_devices.WindowsPlacer, "place",
                        refuse("window mover"))
    monkeypatch.setattr(couch_devices.WindowsPlacer, "restore",
                        refuse("window mover"))


@pytest.fixture(autouse=True)
def _never_end_a_real_launcher(monkeypatch):
    """`launcher_close` ends real processes once armed (__main__ does that).
    create_app builds it unarmed, and a test that arms one must fail here
    instead of closing a launcher on the user's PC. Inject fakes."""
    from app import launcher_close

    def refuse(*a, **k):
        raise AssertionError("a test reached the REAL launcher closer — "
                             "inject end_process / ask_to_quit fakes")
    monkeypatch.setattr(launcher_close, "_end_process_real", refuse)
    monkeypatch.setattr(launcher_close, "_ask_to_quit_real", refuse)


@pytest.fixture(autouse=True)
def _never_raise_a_real_window(monkeypatch):
    """`app/foreground.py` puts a window in front of everything on the PC it
    runs on (couch coming back after a game). create_app builds it unarmed;
    a test that arms one must fail here instead of stealing the user's
    screen. Inject a fake `FOREGROUND` (tests/test_couch_return.py)."""
    from app import foreground

    def refuse(*a, **k):
        raise AssertionError("a test reached the REAL SetForegroundWindow — "
                             "inject a fake FOREGROUND")
    monkeypatch.setattr(foreground, "_force_real", refuse)


@pytest.fixture(autouse=True)
def _never_the_real_clipboard(monkeypatch):
    """The suite runs on the user's PC, whose clipboard holds whatever the user
    last copied. POST /api/clipboard/key reads it when an app has no
    `CLIPBOARD` injected, so every app a test builds gets an inert one instead:
    the counter never moves, so nothing is ever read. Tests that need a
    clipboard inject a fake (tests/test_clipboard_key.py)."""
    from types import SimpleNamespace
    monkeypatch.setattr("app.api.routes.clipboard", SimpleNamespace(
        sequence=lambda: 0, read_text=lambda: None))


@pytest.fixture(autouse=True)
def _never_the_real_steam_log(monkeypatch):
    """"Update waiting" reads Steam's content log on whatever PC it runs on.
    On the user's PC a real queued update would paint a chip beside Play in every UI
    test that opens a Steam game — so no test reads it: the real finder
    answers "no Steam". Tests inject a `SteamUpdates(lambda: their_root)`."""
    from app.providers import steam_updates
    monkeypatch.setattr(steam_updates, "steam_root", lambda: None)
    # nor whether the Steam account is signed in (the launch-outcome detector)
    from app import launch_outcome
    monkeypatch.setattr(launch_outcome, "steam_signed_in_real", lambda: None)


def pytest_report_header(config):
    """Say, at the TOP of every run, what the green number will not cover.

    A missing Node or Edge turns ~40 Node suites or the whole UI net into
    quiet skips; the skip reasons only print with -rs, and a skip count nobody
    reads is how a "green" run covers nothing."""
    from tests import node_suites
    from tests.cdp_driver import find_edge
    lines = []
    if node_suites.NODE is None:
        lines.append(f"WARNING: node not found - the {node_suites.suite_count()} Node suites DID NOT RUN")
    if find_edge() is None:
        lines.append("WARNING: headless Edge not found - the UI nets DID NOT RUN")
    return lines or None


@pytest.fixture(autouse=True)
def _windows_region_is_germany(monkeypatch):
    """"Follow Windows" reads the REGION OF THE PC the suite runs on - which is
    not Germany on every machine (the developer's says United States). A test
    that wants another region injects one (`region.current(..., windows=...)`)
    or patches this again; every other test sees the default Germany."""
    from app import region
    monkeypatch.setattr(region, "windows_country", lambda: "DE")


@pytest.fixture(autouse=True)
def _never_real_save_folders(monkeypatch):
    """A game's page reads the saves of two invented games from this
    PC's own save folders (app/save_pictures.py). The suite runs on the
    user's PC, where those folders are real — and the save names are private
    (some are friends' names), so they must never surface in a test's output.
    Every app a test builds finds no folder on this PC; a test that wants
    saves injects `SAVE_PICTURE_FOLDERS` (tests/test_save_pictures.py)."""
    from app import save_pictures
    monkeypatch.setattr(save_pictures, "folders_on_this_pc",
                        lambda game, reader: [])


@pytest.fixture(autouse=True)
def _never_start_a_real_steam(monkeypatch):
    """A Steam game's Play starts `steam.exe -silent` first when Steam is not
    running (app/launch_quiet.py). On the user's PC that would launch the
    real Steam. create_app wires the real start, so a test that reaches it
    fails here; the link-only and fake-start cases inject their own spawner.
    Nor does a test read the real Steam: whether Steam happens to be running
    on this PC must not decide a result (test_launch_opens_uri_and_tracks
    passed only while Steam was open), so the real lookups answer "not
    running" and "no steam.exe" — the spawn refusal stays as the second net."""
    from app import launch_quiet
    monkeypatch.setattr(launch_quiet, "_steam_running_real", lambda: False)
    monkeypatch.setattr(launch_quiet, "_steam_exe_real", lambda: None)

    def refuse(*a, **k):
        raise AssertionError("a test reached the REAL steam.exe start — "
                             "inject a fake spawn into QuietLaunch")
    monkeypatch.setattr(launch_quiet, "_spawn_real", refuse)
