"""Measure what an idle Shelf page costs.

    python tools/shelf_idle.py --data-dir <COPY> --seconds 60

Three windows of `--seconds` each, on a COPY of the library (never the live one):

  blank   about:blank, nothing running: the Edge floor on this machine;
  awake   the Library's Shelf on screen and focused (Emulation.setFocusEmulationEnabled
          holds the focus, so idle.js never sleeps it);
  asleep  the same page after a blur and a minute away (idle.js `away`); reported
          only if the page really answered data-asleep, else the row says so.

Each row reads the renderer's own clocks from CDP Performance.getMetrics over the
window: TaskDuration (all main-thread work, seconds), ScriptDuration, LayoutCount,
RecalcStyleCount. The main-thread share is TaskDuration / seconds. Numbers are
PRINTED, never asserted: the real window (Task Manager, on a real PC) is the
check to make by hand, not a guard.

Serial by design: one browser, one server.
"""
import argparse
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tools.shelf_sweep import prepare_copy, put_settings, refuse_live, serve, wait_for  # noqa: E402
from tests.cdp_driver import Browser, find_edge  # noqa: E402

METRICS = ("TaskDuration", "ScriptDuration", "LayoutCount", "RecalcStyleCount")


def metrics(browser) -> dict:
    rows = browser.ws.call("Performance.getMetrics")["result"]["metrics"]
    return {m["name"]: m["value"] for m in rows}


def window(browser, seconds: float) -> dict:
    t0 = metrics(browser)
    start = time.time()
    time.sleep(seconds)
    wall = time.time() - start
    t1 = metrics(browser)
    out = {m: round(t1.get(m, 0) - t0.get(m, 0), 3) for m in METRICS}
    out["wall_s"] = round(wall, 1)
    out["main_thread_pct"] = round(100 * out["TaskDuration"] / max(wall, 0.01), 2)
    return out


def open_shelf(browser, app_url, style: str) -> None:
    browser.goto(f"{app_url}/#/")          # the settings call needs the app's origin
    time.sleep(1.5)
    put_settings(browser, {"display": {"shelf_style": style}})
    browser.resize(1920, 1080)
    browser.goto(f"{app_url}/?t={time.time():.6f}#/library")
    wait_for(browser, "document.querySelector('#grid .poster')")
    browser.eval("document.getElementById('view-btn').click()")
    wait_for(browser, "document.getElementById('view-shelf')")
    browser.eval("document.getElementById('view-shelf').click()")
    wait_for(browser, "document.querySelector('#shelf-host .shelf-stage')")
    time.sleep(3)   # the first render, the hero and the library's own first polls settle


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--seconds", type=float, default=60)
    ap.add_argument("--style", default="glide")
    ap.add_argument("--port", type=int, default=8862)
    args = ap.parse_args()
    refuse_live(args.data_dir)
    prepare_copy(args.data_dir, args.port)
    server = serve(args.data_dir, args.port)
    app_url = f"http://127.0.0.1:{args.port}"
    browser = Browser(find_edge())
    rows = {}
    try:
        browser.ws.call("Performance.enable", {})   # the counters read zero until this is on
        browser.ws.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        browser.goto("about:blank")
        time.sleep(1)
        rows["blank"] = window(browser, args.seconds)
        open_shelf(browser, app_url, args.style)
        rows["awake"] = window(browser, args.seconds)
        # asleep: focus leaves the window and idle.js's away minute runs out
        browser.ws.call("Emulation.setFocusEmulationEnabled", {"enabled": False})
        browser.eval("window.dispatchEvent(new Event('blur'))")
        time.sleep(61)
        asleep = browser.eval("document.documentElement.hasAttribute('data-asleep')")
        rows["asleep"] = window(browser, args.seconds)
        rows["asleep"]["data_asleep"] = bool(asleep)
        rows["asleep"]["errors"] = browser.eval("(window.__errs || []).length")
    finally:
        browser.close()
        server.close()
    print(json.dumps(rows, indent=2))


if __name__ == "__main__":
    main()
