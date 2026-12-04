"""The test harness has to clean up after itself, or it fails the code.

Twice now a green codebase went red because of leftovers from this driver:
214 stale `edge-cdp-*` profiles failed 8 perfectly good UI tests and doubled the
suite's runtime (2026-08-14 review), and after the profile half was fixed, 18
`msedge` processes were still resident at the end of a full run (2026-08-16
review) — `proc.kill()` takes the launcher, not the renderer/GPU/crashpad
children it spawned, and those children are what hold the profile open.

`headless-ui-verification.md` documented "clean between runs: always" as a
habit. A habit that nothing checks is how you get 214 of them.
"""
import os
import subprocess
import time

import pytest

from tests.cdp_driver import Browser, find_edge

EDGE = find_edge()

pytestmark = pytest.mark.skipif(
    EDGE is None or os.name != "nt",
    reason=("headless Edge not found (or not Windows) — the driver-hygiene net "
            "DID NOT RUN. Check by hand: run the UI suite, then look for "
            "leftover msedge.exe processes and edge-cdp-* folders in %TEMP%."))


def _procs_on(profile: str) -> list[str]:
    """Every live process whose command line names THIS profile directory.

    Counting `msedge.exe` outright would count the user's own browser; the
    profile path is unique per Browser(), so it names only our children. The
    name filter matters as much: without it this probe matches the PowerShell
    process running the probe, whose own command line contains the profile —
    a false survivor that made a working fix look broken.
    """
    out = subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command",
         "Get-CimInstance Win32_Process | Where-Object { $_.Name -like "
         "'msedge*' -and $_.CommandLine -like "
         f"'*{os.path.basename(profile)}*' }} | "
         "ForEach-Object { $_.ProcessId }"],
        capture_output=True, text=True, timeout=60)
    return [ln.strip() for ln in out.stdout.splitlines() if ln.strip()]


def test_closing_a_browser_kills_every_process_it_started():
    b = Browser(EDGE)
    try:
        b.eval("1 + 1")                       # a real page, real children
        profile = b.profile
        assert _procs_on(profile), (
            "the probe itself is broken — it found no Edge process for a "
            "browser that is currently running")
    finally:
        b.close()
    for _ in range(10):                       # dying is not instantaneous
        survivors = _procs_on(profile)
        if not survivors:
            break
        time.sleep(0.5)
    assert not survivors, (
        f"{len(survivors)} process(es) outlived close(): {survivors}. A full "
        "suite run opens dozens of browsers; leaking children from each is "
        "what exhausts the machine and reds a healthy build")
    assert not os.path.exists(profile), "close() left its profile directory behind"
