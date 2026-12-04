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
    """The suite runs on a real, in-use PC. `WindowsDesktop.set` changes the
    wallpaper of whatever machine it runs on, so no test may reach it — a
    server built by `create_app()` defaults to the real desktop, and a UI test
    clicking through the game page must fail here, not repaint the user's desk.
    Wallpaper tests inject tests/wallpaper_fake.FakeDesktop instead."""
    from app import wallpaper

    def refuse(self, *a, **k):
        raise AssertionError("a test reached the REAL desktop wallpaper setter "
                             "— inject tests/wallpaper_fake.FakeDesktop")
    monkeypatch.setattr(wallpaper.WindowsDesktop, "set", refuse)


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
    not Germany on every machine. A test
    that wants another region injects one (`region.current(..., windows=...)`)
    or patches this again; every other test sees Germany, the fallback region."""
    from app import region
    monkeypatch.setattr(region, "windows_country", lambda: "DE")
