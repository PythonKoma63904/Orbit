"""Sweep every couch destination in every shell at the planned sizes.

    python tools/couch_sweep.py --data-dir <COPY> --shells rail,bands,guide \
        --sizes 1280x720,1920x1080 --touch 0,1 --out <folder>

For each shell x size x (pad, touch) it opens couch on the server, walks every
destination (`window.__couch.dests()`), runs the same probe the walk net uses
(JS errors, the stage painted, no sideways scroll, the action bar whole, the
focus ring inside the window and its clipping box, the clock uncovered), and
writes one JPEG per destination, plus a forced-hover JPEG of the focused tile
on the pad pass. One JSON line per destination goes to stdout: `problems`
is the probe's list, empty when the probe found nothing. The pictures are for
a human (or a reviewer) to read: the probe cannot see an overlap of two
things that are each inside the window.

Safe by construction, or it refuses:
  * `--data-dir` must NOT be the live library; pass a copy. The script starts
    its own server on `--port` (default 8825) from that copy and stops it.
  * the copy's `wallpaper.rotate` and `wallpaper.follow_play` are set off and
    `port` is set to `--port`, so a sweep never changes the desktop.
  * the screensaver (attract) is switched off for the run, so a long sweep's
    touch shots are not covered by it; its own overlap is guarded by
    tests/test_ui_couch_rail.py::test_the_rail_clock_never_lands_on_a_full_layer.
  * the outbound fetchers are stubbed (no store or metadata network calls).

Needs headless Edge (tests/cdp_driver.py). Serial by design: one browser, one
server, no parallel runs on the PC (see docs/testing.md,
"Sweeping the couch shells").
"""
import argparse
import base64
import json
import os
import sys
import threading
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.couch_shell_net import COUCH_SIZES, _frames, open_couch, probe  # noqa: E402
from tests.cdp_driver import Browser, find_edge  # noqa: E402

LIVE_DIR_NAMES = ("Universal Library",)
FOCUS = ['.fs-list-item.focus', '.fs-ov-play', '.fs-dp-foc', '.fs-key.focus', '.fs-card.focus',
         '.fs-genre-tile.focus', '.fs-orbit-tile.focus', '.fs-achg-item.focus']
EXTRA_SIZE = {"3840x2160": (3840, 2160, 1)}     # the 4K TV at 100% scale


def refuse_live(data_dir: Path) -> None:
    appdata = os.environ.get("APPDATA")
    if appdata and data_dir.resolve() == (Path(appdata) / LIVE_DIR_NAMES[0]).resolve():
        sys.exit("refused: that is the LIVE library. Copy it and pass the copy.")


def prepare_copy(data_dir: Path, port: int) -> None:
    """Pin the copy's settings so a sweep never rotates the desktop wallpaper."""
    path = data_dir / "settings.json"
    settings = json.loads(path.read_text(encoding="utf-8"))
    settings.setdefault("wallpaper", {})
    settings["wallpaper"]["rotate"] = False
    settings["wallpaper"]["follow_play"] = False
    settings["port"] = port
    path.write_text(json.dumps(settings, indent=2), encoding="utf-8")


def serve(data_dir: Path, port: int):
    from waitress.server import create_server

    from app.server import create_app

    os.environ["UNILIB_DATA_DIR"] = str(data_dir)
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    server = create_server(app, host="127.0.0.1", port=port, threads=8)
    threading.Thread(target=server.run, daemon=True).start()
    return server


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--shells", default="rail,bands,guide")
    ap.add_argument("--sizes", default="1280x800,1280x720,1920x1080,1536x864,1707x1067,3840x2160")
    ap.add_argument("--touch", default="0,1")
    ap.add_argument("--port", type=int, default=8825)
    args = ap.parse_args()
    refuse_live(args.data_dir)
    COUCH_SIZES.update(EXTRA_SIZE)
    args.out.mkdir(parents=True, exist_ok=True)
    prepare_copy(args.data_dir, args.port)
    server = serve(args.data_dir, args.port)
    app_url = f"http://127.0.0.1:{args.port}"
    browser = Browser(find_edge())
    try:
        browser.goto(f"{app_url}/?t={time.time():.6f}#/")
        time.sleep(1.5)
        browser.eval("fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},"
                     " body: JSON.stringify({display: {couch: {attractIdleMins: 0}}})}).then(() => true)",
                     await_promise=True)
        for shell in args.shells.split(","):
            for size in args.sizes.split(","):
                for touch in [t == "1" for t in args.touch.split(",")]:
                    sweep_one(browser, app_url, args.out, shell, size, touch)
    finally:
        browser.close()
        server.close()


def sweep_one(browser, app_url, out: Path, shell, size, touch) -> None:
    open_couch(browser, app_url, shell, size, touch)
    dests = json.loads(browser.eval("JSON.stringify(window.__couch.dests())"))
    franchise_seen = 0
    for dest in dests:
        browser.eval("window.__couch.go('home')")
        _frames(browser)
        browser.eval("window.__couch.go(%s)" % json.dumps(dest))
        time.sleep(0.6)
        _frames(browser)
        got = probe(browser)
        tag = f"{shell}_{size}_{'touch' if touch else 'pad'}_{dest.replace(':', '-')}"
        # many franchise walls are the same screen: two of them are enough
        if dest.startswith("wall-collection-franchise-"):
            franchise_seen += 1
        if franchise_seen <= 2:
            save_jpeg(browser, out / f"{tag}.jpg")
            if not touch and force_hover(browser, True):
                time.sleep(0.4)
                _frames(browser)
                save_jpeg(browser, out / f"{tag}_hover.jpg")
                force_hover(browser, False)
        print(json.dumps({"tag": tag, "problems": got["problems"], "errs": got["errs"],
                          "kinds": got["kinds"]}), flush=True)


def save_jpeg(browser, path: Path, quality: int = 80) -> None:
    data = browser.ws.call("Page.captureScreenshot", {"format": "jpeg", "quality": quality})["result"]["data"]
    path.write_bytes(base64.b64decode(data))


def force_hover(browser, on: bool) -> bool:
    """Force the real :hover pseudo-class on the focused tile (docs: "Forcing :hover")."""
    browser.ws.call("DOM.enable")
    browser.ws.call("CSS.enable")
    doc = browser.ws.call("DOM.getDocument", {"depth": -1})["result"]["root"]["nodeId"]
    for sel in FOCUS:
        nid = browser.ws.call("DOM.querySelector", {"nodeId": doc, "selector": sel})["result"]["nodeId"]
        if nid:
            browser.ws.call("CSS.forcePseudoState", {"nodeId": nid,
                            "forcedPseudoClasses": ["hover"] if on else []})
            return True
    return False


if __name__ == "__main__":
    main()
