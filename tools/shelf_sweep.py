"""Sweep the Shelf in the desktop Library and in the couch wall.

    python tools/shelf_sweep.py --data-dir <COPY> --out <folder> \
        --desktop 1920x1080,1280x800 --styles glide,orbit,spines \
        --couch 1920x1080:bands:glide,1920x1080:guide:orbit

Each desktop shot opens the Library, picks View → Shelf, sets the style, moves the
focus to the middle of the library (so the window has every neighbour) and writes a
JPEG plus one JSON line: the info block, scrubber and strip boxes against the stage,
and whether any cover is cut by the stage edge. A probe cannot see a visual overlap
between two boxes that are each inside the stage, so every JPEG still gets the three
questions by eye: overlaps? clipped? misaligned?

Safe by construction, or it refuses: `--data-dir` must NOT be the live library (pass
a copy). The copy's `wallpaper.rotate` / `wallpaper.follow_play` are switched off and
its `port` set to `--port`, and the outbound fetchers are stubbed. Serial: one
browser, one server.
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

from tests.cdp_driver import Browser, find_edge  # noqa: E402
from tests.couch_shell_net import open_couch  # noqa: E402

LIVE_NAME = "Universal Library"

PROBE = """(() => {
  const st = document.querySelector('.shelf-stage');
  if (!st) return null;
  const r = st.getBoundingClientRect();
  const box = (sel) => {
    const e = st.querySelector(sel);
    if (!e) return null;
    const b = e.getBoundingClientRect();
    return { l: Math.round(b.left - r.left), t: Math.round(b.top - r.top),
             w: Math.round(b.width), h: Math.round(b.height) };
  };
  const covers = [...st.querySelectorAll('.shelf-cover')].map(c => c.getBoundingClientRect());
  const cut = covers.filter(b => b.width > 0 && (b.left < r.left - 1 || b.right > r.right + 1)).length;
  return JSON.stringify({ stage: { w: Math.round(r.width), h: Math.round(r.height) },
    info: box('.shelf-info'), scrub: box('.shelf-scrub'), strip: box('.shelf-strip'),
    covers: covers.length, coversCutAtEdge: cut,
    tickSize: (() => { const t = st.querySelector('.shelf-tick'); if (!t) return null;
      const b = t.getBoundingClientRect(); return { w: Math.round(b.width), h: Math.round(b.height),
        color: getComputedStyle(t).backgroundColor }; })() });
})()"""


def refuse_live(data_dir: Path) -> None:
    appdata = os.environ.get("APPDATA")
    if appdata and data_dir.resolve() == (Path(appdata) / LIVE_NAME).resolve():
        sys.exit("refused: that is the LIVE library. Copy it and pass the copy.")


def prepare_copy(data_dir: Path, port: int) -> None:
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


def put_settings(browser, body: dict) -> None:
    browser.eval("fetch('/api/settings', {method: 'PUT', headers: {'Content-Type': 'application/json'},"
                 " body: JSON.stringify(%s)}).then(() => true)" % json.dumps(body), await_promise=True)


def save_jpeg(browser, path: Path, quality: int = 85) -> None:
    data = browser.ws.call("Page.captureScreenshot", {"format": "jpeg", "quality": quality})["result"]["data"]
    path.write_bytes(base64.b64decode(data))


def wait_for(browser, expr: str, seconds: float = 12) -> bool:
    end = time.time() + seconds
    while time.time() < end:
        if browser.eval(f"!!({expr})"):
            return True
        time.sleep(0.2)
    return False


def desktop_shot(browser, app_url, out: Path, size: str, style: str) -> None:
    w, h = (int(v) for v in size.split("x"))
    browser.resize(w, h)
    put_settings(browser, {"display": {"shelf_style": style}})
    browser.goto(f"{app_url}/?t={time.time():.6f}#/library")
    wait_for(browser, "document.querySelector('#grid .poster')")
    browser.eval("document.getElementById('view-btn').click()")
    wait_for(browser, "document.getElementById('view-shelf')")
    browser.eval("document.getElementById('view-shelf').click()")
    wait_for(browser, "document.querySelector('#shelf-host .shelf-stage')")
    time.sleep(0.4)
    # close the popover, then put the focus mid-library (every neighbour is drawn)
    browser.eval("(() => { const p = document.getElementById('view-pop'); if (p && getComputedStyle(p).display !== 'none') document.getElementById('view-btn').click(); })()")
    browser.eval("document.querySelector('.shelf-stage').focus()")
    browser.eval("document.querySelector('.shelf-stage').dispatchEvent(new KeyboardEvent('keydown', {key: 'Home', bubbles: true, cancelable: true}))")
    for _ in range(9):
        browser.eval("document.querySelector('.shelf-stage').dispatchEvent(new KeyboardEvent('keydown', {key: 'PageDown', bubbles: true, cancelable: true}))")
    time.sleep(0.8)
    probe = browser.eval(PROBE)
    tag = f"desk_{size}_{style}"
    save_jpeg(browser, out / f"{tag}.jpg")
    print(json.dumps({"tag": tag, "probe": json.loads(probe) if probe else None}), flush=True)


def couch_shot(browser, app_url, out: Path, spec: str) -> None:
    size, layout, style = spec.split(":")
    w, h = (int(v) for v in size.split("x"))
    put_settings(browser, {"display": {"couch": {"wall_view": "shelf", "shelf_style": style}}})
    open_couch(browser, app_url, layout, (w, h, 1), False)
    browser.eval("window.__couch.go('wall:all')")
    wait_for(browser, "document.querySelector('#fs-stage .shelf-stage')")
    time.sleep(0.8)
    probe = browser.eval(PROBE)
    tag = f"couch_{size}_{layout}_{style}"
    save_jpeg(browser, out / f"{tag}.jpg")
    print(json.dumps({"tag": tag, "probe": json.loads(probe) if probe else None}), flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--data-dir", required=True, type=Path)
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--desktop", default="")
    ap.add_argument("--styles", default="glide,orbit,spines")
    ap.add_argument("--couch", default="")
    ap.add_argument("--port", type=int, default=8861)
    args = ap.parse_args()
    refuse_live(args.data_dir)
    args.out.mkdir(parents=True, exist_ok=True)
    prepare_copy(args.data_dir, args.port)
    server = serve(args.data_dir, args.port)
    app_url = f"http://127.0.0.1:{args.port}"
    browser = Browser(find_edge())
    try:
        browser.goto(f"{app_url}/?t={time.time():.6f}#/")
        time.sleep(1.5)
        put_settings(browser, {"display": {"couch": {"attractIdleMins": 0}}})
        for size in filter(None, args.desktop.split(",")):
            for style in args.styles.split(","):
                desktop_shot(browser, app_url, args.out, size, style)
        for spec in filter(None, args.couch.split(",")):
            couch_shot(browser, app_url, args.out, spec)
    finally:
        browser.close()
        server.close()


if __name__ == "__main__":
    main()
