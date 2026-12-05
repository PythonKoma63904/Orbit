"""Record the README showcase media from the demo library — one command.

    python tools/record_readme_media.py                  # everything
    python tools/record_readme_media.py home couch       # just these
    python tools/record_readme_media.py stills social    # the JPGs, the card
    python tools/record_readme_media.py --list           # what there is

Writes into docs/screenshots/ (`--out` to change):
  home / library / game / couch / stats / wishlist / wallpaper / store /
  home-free / collections / folders.webp — every clip 1600x900, ONE feature
  each (home.webp is the README's hero; folders ends on the folder's own
  page) — the 1920x1080 JPG
  stills the README already names, and social-preview.png (1280x640,
  GitHub's "social preview"). hero.webp, the round-33 page-to-page tour, is
  no longer recorded: a clip shows one thing.

  store and home-free show the LIVE store (Steam's sale, Epic's and GOG's free
  games) as it is on the day they are recorded: the games in them change
  every week, and an empty week shows an empty band. The Store's purple
  key-price lines come from the demo's IsThereAnyDeal stand-in (CheapShark's
  public prices, asked slowly: the scene warms them first). folders links the demo's
  own `drive/EA Games` through a temporary `subst` drive letter (E: if it is
  free), so the path on screen is short and names nothing on this PC; the
  letter is removed when the scene ends.

What it does:
  1. builds the made-up library with tools/demo_library.py into
     %TEMP%/orbit-readme-demo (Steam downloads are cached beside it, so a
     rebuild is offline) and serves it on 127.0.0.1:8891 with every seam that
     reaches this PC swapped out (`--serve`). orbit's real data is never read.
  2. opens a HEADED Edge — so the GPU paints glows, blur and View Transitions
     for real — parked off-screen at x=-2400, with occlusion tracking off so a
     window nobody can see keeps painting. Headless paints none of that well.
  3. drives each scene with REAL input over CDP (eased mouse paths, wheel,
     keys, an emulated gamepad) while `Page.startScreencast` streams PNG
     frames, with the compositor's timestamps, on a second CDP connection
     (40-60 fps here).
  4. rebuilds a constant frame rate (30 fps) from those timestamps and draws
     the mouse pointer and a click ripple (a screencast has no cursor). There
     is NO crossfade: a scene ends where it began (or on a calm held frame)
     and the clip hard-loops — a blended loop seam read as "a weird colour
     fade" in review. Every frame is a real one.
  5. encodes an animated WebP at quality 95, method 6, with libwebp's SHARP
     RGB->YUV conversion through `img2webp -sharp_yuv` (libwebp's own tool:
     put it on PATH, set IMG2WEBP, or pass --img2webp). Plain RGB->YUV
     smears saturated accents (the purple UI, a cover's glow) and bands dark
     gradients; without img2webp it falls back to Pillow's encoder and says
     so. Quality beats file size: ~25 MB a clip, ~30 MB the home hero
     (GitHub warns at 50); spend the room on quality, then 30 fps, then
     length (8-10 s).
  6. with `--check`, writes the first/10/30/50/70/90%/last frames of every
     clip to %TEMP%/orbit-readme-media/check — the frame fed in AND the frame
     decoded back out of the finished .webp (`-webp.png`), with the PSNR
     between them. LOOK at them, and compare a 100% crop of a dark gradient
     and of a coloured accent, before committing.

A full run takes about fifteen minutes. The demo library's Steam downloads
are cached in %TEMP%/orbit-readme-demo-cache; the first run fetches ~330 MB.

Options: --port (8891), --demo-dir, --no-build (reuse the demo dir as built),
--quality (overrides each scene's own, 95), --method (libwebp effort, 6),
--img2webp PATH, --keep-frames + --reencode (redo the WebPs without
recording), --check.
"""
from __future__ import annotations

import argparse
import base64
import io
import json
import math
import os
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from tests.cdp_driver import WS, Browser  # noqa: E402

FPS = 30
TMP = Path(tempfile.gettempdir())
# Steam trailers open on an ESRB slate; with them blocked, the art is what shows
NO_VIDEO = ["*.webm*", "*.mp4*", "*.m3u8*", "*.mpd*", "*store_trailers*", "*youtube*"]
READY_HOOK = ("window.__viewReady=0;"
              "document.addEventListener('orbit:view-ready',()=>window.__viewReady++);")
IMGS = """(() => { const v=[...document.images].filter(i=>{const r=i.getBoundingClientRect();
  return r.width>4&&r.bottom>0&&r.top<innerHeight&&r.right>0&&r.left<innerWidth});
  return v.length>0 && v.every(i=>i.complete) })()"""


def seeded_random(seed: int) -> str:
    """A deterministic Math.random: the Home hero is a shuffle."""
    return (f"(()=>{{let s={seed};Math.random=()=>{{s=(s*16807)%2147483647;"
            f"return (s-1)/2147483646}}}})();")


# ------------------------------------------------------------------ server

class DemoServer:
    """tools/demo_library.py --serve, as a child process we own."""

    def __init__(self, demo_dir: Path, port: int, build: bool):
        self.dir = demo_dir
        args = [sys.executable, str(ROOT / "tools" / "demo_library.py"),
                str(demo_dir), "--serve", str(port)]
        if not build:
            args.append("--no-build")
        self.base = f"http://127.0.0.1:{port}"
        self.log = open(demo_dir.with_name(demo_dir.name + "-server.log"), "w")
        self.proc = subprocess.Popen(args, cwd=ROOT, stdout=self.log,
                                     stderr=subprocess.STDOUT)
        for _ in range(600):                       # a cold build fetches art
            if self.proc.poll() is not None:
                raise RuntimeError("the demo server exited — see " + self.log.name)
            try:
                urllib.request.urlopen(self.base + "/api/games", timeout=2).read()
                break
            except Exception:
                time.sleep(0.5)
        else:
            raise TimeoutError("the demo server never answered")
        self.api("PUT", "/api/settings", {"display": {"hero_trailer": False}})

    def api(self, method: str, path: str, body=None):
        req = urllib.request.Request(
            self.base + path, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={"Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.loads(r.read() or b"null")

    def game_id(self, title: str) -> int:
        return next(g["id"] for g in self.api("GET", "/api/games") if g["title"] == title)

    def close(self):
        self.proc.terminate()
        try:
            self.proc.wait(10)
        except subprocess.TimeoutExpired:
            self.proc.kill()
        self.log.close()


# ------------------------------------------------------------- screencast

class Screencast:
    """Page.startScreencast on its OWN CDP connection, so the driver's
    request/reply calls never swallow a frame (WS.wait drops events)."""

    def __init__(self, ws_url: str, folder: Path):
        self.ws, self.folder = WS(ws_url), folder
        self.frames: list[tuple[float, Path]] = []
        self.stop_flag = threading.Event()
        self.thread = threading.Thread(target=self._loop, daemon=True)

    def start(self):
        self.folder.mkdir(parents=True, exist_ok=True)
        self.thread.start()

    def _loop(self):
        self.ws.send("Page.startScreencast", {"format": "png", "everyNthFrame": 1})
        while not self.stop_flag.is_set():
            m = self.ws._read_frame()
            if not m or m.get("method") != "Page.screencastFrame":
                continue
            p = m["params"]
            # ack first: the next frame waits for it
            self.ws.send("Page.screencastFrameAck", {"sessionId": p["sessionId"]})
            path = self.folder / f"{len(self.frames):05d}.png"
            path.write_bytes(base64.b64decode(p["data"]))
            self.frames.append((p["metadata"]["timestamp"], path))

    def stop(self) -> list[tuple[float, Path]]:
        self.stop_flag.set()
        self.ws.send("Page.stopScreencast")
        self.ws.send("Runtime.evaluate", {"expression": "1"})   # wakes the reader
        self.thread.join(10)
        self.ws.sock.close()
        return self.frames


@dataclass
class Clip:
    size: tuple[int, int]
    frames: list = field(default_factory=list)   # [(t, png path)]
    pointer: list = field(default_factory=list)  # [(t, x, y)] — x None = hidden
    clicks: list = field(default_factory=list)   # [(t, x, y)]
    t0: float = 0.0
    t1: float = 0.0


# ------------------------------------------------------------------ driver

def ease(f: float) -> float:
    return 4 * f ** 3 if f < .5 else 1 - (-2 * f + 2) ** 3 / 2      # in-out cubic


class Rec:
    """One headed Edge, the scene helpers, and the capture around them."""

    def __init__(self, server: DemoServer, work: Path):
        self.server, self.work = server, work
        self.b = Browser(headless=False, extra_args=[
            "--window-position=-2400,0", "--window-size=1960,1240",
            "--force-device-scale-factor=1", "--hide-scrollbars",
            "--disable-features=CalculateNativeWinOcclusion",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding"])
        port = int((Path(self.b.profile) / "DevToolsActivePort").read_text().split()[0])
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=5) as r:
            self.ws_url = next(p for p in json.load(r)
                               if p["type"] == "page")["webSocketDebuggerUrl"]
        self.call = self.b.ws.call
        self.call("Network.enable")
        self.call("Network.setBlockedURLs", {"urls": NO_VIDEO})
        # the window is off-screen and never focused: let the page believe it is
        self.call("Emulation.setFocusEmulationEnabled", {"enabled": True})
        self.call("Page.addScriptToEvaluateOnNewDocument", {"source": READY_HOOK})
        self.pos, self.shown = (0.0, 0.0), False   # shown: draw the pointer
        self.clip: Clip | None = None
        self.cast: Screencast | None = None

    # -- page
    def size(self, w: int, h: int):
        self.b.resize(w, h)

    def js(self, expr: str):
        return self.b.eval(expr)

    def go(self, route: str, seed: int | None = None, until: str | None = None,
           settle: float = 2.0, images: bool = True):
        """`images=False` for a page with no pictures on screen (Settings):
        the default wait is for at least one visible image to load."""
        sid = None
        if seed is not None:
            sid = self.call("Page.addScriptToEvaluateOnNewDocument",
                            {"source": seeded_random(seed)})["result"]["identifier"]
        self.shown = False                         # a scene places its own
        self.b.goto(f"{self.server.base}/?t={time.time()}#{route}")
        self.wait_for(f"window.__viewReady && ({until or 'true'})"
                      + (f" && {IMGS}" if images else ""), 30)
        if sid:
            self.call("Page.removeScriptToEvaluateOnNewDocument", {"identifier": sid})
        time.sleep(settle)

    def wait_for(self, expr: str, timeout: float = 15) -> bool:
        end = time.time() + timeout
        while time.time() < end:
            try:
                if self.js(f"!!({expr})"):
                    return True
            except Exception:
                pass
            time.sleep(0.1)
        print(f"  (gave up waiting for {expr[:70]})")
        return False

    def box(self, sel: str, i: int = 0, text: str | None = None) -> dict:
        """Centre and edges of the i-th match (or the first whose text has `text`)."""
        pick = (f"[...document.querySelectorAll({json.dumps(sel)})]"
                + (f".filter(e=>e.textContent.includes({json.dumps(text)}))" if text else "")
                + f"[{i}]")
        r = self.js(f"(()=>{{const e={pick}; if(!e) return null;"
                    " const r=e.getBoundingClientRect(); return {x:r.x+r.width/2,"
                    " y:r.y+r.height/2, l:r.left, t:r.top, r:r.right, b:r.bottom}})()")
        if r is None:
            raise LookupError(f"nothing matches {sel} {text or ''}".strip())
        return r

    # -- pointer (every position is logged: the encoder draws the cursor)
    def _mouse(self, kind: str, x: float, y: float, held=False, **extra):
        self.call("Input.dispatchMouseEvent", {
            "type": kind, "x": x, "y": y,
            "button": "left" if held or kind in ("mousePressed", "mouseReleased") else "none",
            "buttons": 1 if held else 0, **extra})
        self.pos = (x, y)
        if self.clip is not None and self.shown:
            self.clip.pointer.append((time.time(), x, y))

    def place(self, x: float, y: float, shown: bool = True):
        """Put the mouse somewhere; `shown=False` keeps it out of the picture
        (a scene driven by wheel or keys only)."""
        self.shown = shown
        self._mouse("mouseMoved", x, y)

    def hide_pointer(self):
        self.shown = False
        if self.clip is not None:
            self.clip.pointer.append((time.time(), None, None))

    def glide(self, x: float, y: float, dur: float = 0.6, held: bool = False):
        """An eased, gently curved path — a hand, not a teleport."""
        (x0, y0), t0 = self.pos, time.time()
        dx, dy = x - x0, y - y0
        bend = min(60.0, math.hypot(dx, dy) * 0.08)
        nx, ny = (-dy, dx) if (dx or dy) else (0, 0)
        norm = math.hypot(nx, ny) or 1
        steps = max(2, int(dur * 60))
        for i in range(1, steps + 1):
            f = ease(i / steps)
            arc = math.sin(math.pi * f) * bend
            self._mouse("mouseMoved", x0 + dx * f + nx / norm * arc,
                        y0 + dy * f + ny / norm * arc, held=held)
            lag = t0 + dur * i / steps - time.time()
            if lag > 0:
                time.sleep(lag)

    def to(self, sel: str, i: int = 0, dur: float = 0.6, text: str | None = None,
           dx: float = 0, dy: float = 0) -> dict:
        r = self.box(sel, i, text)
        self.glide(r["x"] + dx, r["y"] + dy, dur)
        return r

    def click(self):
        x, y = self.pos
        self._mouse("mousePressed", x, y, held=True, clickCount=1)
        if self.clip is not None:
            self.clip.clicks.append((time.time(), x, y))
        time.sleep(0.07)
        self._mouse("mouseReleased", x, y, clickCount=1)

    def drag(self, x: float, y: float, dur: float = 1.0):
        x0, y0 = self.pos
        self._mouse("mousePressed", x0, y0, held=True, clickCount=1)
        if self.clip is not None:
            self.clip.clicks.append((time.time(), x0, y0))
        time.sleep(0.12)
        self.glide(x, y, dur, held=True)
        time.sleep(0.12)
        self._mouse("mouseReleased", x, y, clickCount=1)

    def wheel(self, dy: float, dur: float = 1.0):
        """Wheel notches spread over `dur` with an eased rhythm — Chromium
        animates each notch, so the scroll is smooth, as with a real wheel.

        Sent without waiting for the reply: the browser acks a wheel only
        after the scroll it starts, so awaiting each one stretched a 2.7 s
        beat to 7.3 s. `wait` skips the stale replies later."""
        notches = max(2, int(abs(dy) / 90))
        t0, done = time.time(), 0.0
        for i in range(1, notches + 1):
            want = dy * ease(i / notches)
            lag = t0 + dur * (i - 1) / notches - time.time()
            if lag > 0:
                time.sleep(lag)
            x, y = self.pos
            self.b.ws.send("Input.dispatchMouseEvent", {
                "type": "mouseWheel", "x": x, "y": y, "deltaX": 0, "deltaY": want - done})
            done = want
        time.sleep(max(0.0, t0 + dur - time.time()))

    def scroll_to(self, sel: str, top: float, dur: float = 1.0):
        """Scroll `sel` to `top` on an eased curve run in the page (rAF), for
        a scene whose pointer rests OFF the scroller: a wheel event is sent
        from under the pointer, and on Home every shelf bleeds to the window
        edge, so a resting pointer anywhere on the page hovers what scrolls by."""
        self.js(f"""(() => {{ const el = document.querySelector({json.dumps(sel)});
          const y0 = el.scrollTop, dy = {top} - y0, t0 = performance.now(), d = {dur * 1000};
          const ease = f => f < .5 ? 4 * f * f * f : 1 - Math.pow(-2 * f + 2, 3) / 2;
          const step = now => {{ const f = Math.min(1, (now - t0) / d);
            el.scrollTo({{top: y0 + dy * ease(f), behavior: 'instant'}});
            if (f < 1) requestAnimationFrame(step); }};
          requestAnimationFrame(step); }})()""")
        time.sleep(dur + 0.05)

    def flick(self, dy: float = 120):
        """One wheel gesture (the Stats deck turns one slide per gesture)."""
        x, y = self.pos
        self.call("Input.dispatchMouseEvent", {"type": "mouseWheel", "x": x, "y": y,
                                               "deltaX": 0, "deltaY": dy})

    # -- keys and the pad
    KEYS = {"ArrowRight": 39, "ArrowLeft": 37, "ArrowDown": 40, "ArrowUp": 38,
            "Enter": 13, "Escape": 27, "Tab": 9, "PageDown": 34}

    def type(self, text: str, gap: float = 0.07):
        """Type into the focused field one character at a time, as a hand does."""
        for ch in text:
            self.call("Input.insertText", {"text": ch})
            time.sleep(gap)

    def sidebar(self, *open_groups: str):
        """Leave exactly these sidebar groups open (`launchers`, `folders`,
        `collections`, `tags`, ...). Their state is remembered between pages,
        and a series page opens its own group, so a clip would otherwise
        inherit whatever the scene before it left open."""
        self.js(f"""(() => {{ const want = {json.dumps(list(open_groups))};
          for (const g of document.querySelectorAll('#nav .nav-folder[data-folder]'))
            if (g.classList.contains('open') !== want.includes(g.dataset.folder))
              g.querySelector('.nav-folder-cap')?.click(); }})()""")
        time.sleep(0.4)

    def dead_spot(self, x: float, y: float) -> bool:
        """True when nothing under (x, y) reacts to a pointer."""
        return not self.js(f"!!document.elementFromPoint({x}, {y})"
                           "?.closest('a, button, input, [data-tip], .nav-item, article')")

    def mark_row(self, heading: str, name: str):
        """Tag the Home shelf whose heading starts with `heading` as
        [data-rec=name], so a scene can aim at it whatever its position."""
        self.js(f"[...document.querySelectorAll('#home-rows .home-row')].find(s => "
                f"s.querySelector('h2')?.textContent.trim().startsWith({json.dumps(heading)}))"
                f"?.setAttribute('data-rec', {json.dumps(name)})")

    def key(self, k: str):
        vk = self.KEYS.get(k) or ord(k.upper()[0])
        code = k if k in self.KEYS else ("Digit" + k if k.isdigit() else "Key" + k.upper())
        for kind in ("keyDown", "keyUp"):
            p = {"type": kind, "key": k, "code": code, "windowsVirtualKeyCode": vk}
            if kind == "keyDown" and len(k) == 1:
                p["text"] = k
            self.call("Input.dispatchKeyEvent", p)

    def pad_connect(self):
        """navigator.getGamepads, overridden: an Xbox pad couch mode polls on rAF."""
        self.js("""(() => { const pad = {id: 'Xbox Wireless Controller', index: 0,
          connected: true, mapping: 'standard', axes: [0, 0, 0, 0], timestamp: 0,
          buttons: Array.from({length: 17}, () => ({pressed: false, value: 0}))};
          window.__pad = pad; navigator.getGamepads = () => [pad, null, null, null];
          window.dispatchEvent(new Event('gamepadconnected')); })()""")

    PAD = {"A": 0, "B": 1, "X": 2, "Y": 3, "LB": 4, "RB": 5, "LT": 6, "RT": 7,
           "start": 9, "up": 12, "down": 13, "left": 14, "right": 15}

    def pad(self, button: str, hold: float = 0.1):
        n = self.PAD[button]
        self.js(f"__pad.buttons[{n}] = {{pressed: true, value: 1}}; __pad.timestamp++")
        time.sleep(hold)
        self.js(f"__pad.buttons[{n}] = {{pressed: false, value: 0}}; __pad.timestamp++")

    # -- capture
    def record_start(self, name: str, size: tuple[int, int]):
        folder = self.work / name / "raw"
        shutil.rmtree(folder, ignore_errors=True)
        self.clip = Clip(size=size)
        self.clip.pointer.append((time.time(), *self.pos) if self.shown
                                 else (time.time(), None, None))
        self.cast = Screencast(self.ws_url, folder)
        self.cast.start()
        time.sleep(0.4)                      # let the first frames land
        self.clip.t0 = time.time()

    def record_stop(self) -> Clip:
        self.clip.t1 = time.time()
        time.sleep(0.15)
        self.clip.frames = sorted(self.cast.stop())
        clip, self.clip, self.cast = self.clip, None, None
        span = clip.frames[-1][0] - clip.frames[0][0] if len(clip.frames) > 1 else 0
        print(f"  captured {len(clip.frames)} frames over {span:.1f}s "
              f"({len(clip.frames) / max(span, 1e-6):.0f} fps delivered)")
        return clip

    def still(self, path: Path, quality: int = 92):
        data = self.call("Page.captureScreenshot", {"format": "png"})["result"]["data"]
        im = Image.open(io.BytesIO(base64.b64decode(data))).convert("RGB")
        im.save(path, "JPEG", quality=quality, optimize=True, progressive=True)
        print(f"  {path.name}: {im.size[0]}x{im.size[1]}, {path.stat().st_size // 1024} KB")

    def close(self):
        self.b.close()


# --------------------------------------------------------------- encoding

def _cursor_sprite(scale: float = 1.0) -> tuple[Image.Image, tuple[int, int]]:
    """A white arrow with a dark edge and a soft shadow; hotspot returned."""
    ss = 4
    pts = [(0, 0), (0, 17.5), (4.2, 13.6), (7.2, 20.4), (9.9, 19.3),
           (6.9, 12.6), (12.4, 12.6)]
    pad = 6
    w, h = int((13 + 2 * pad) * scale * ss), int((22 + 2 * pad) * scale * ss)
    shape = [((px + pad) * scale * ss, (py + pad) * scale * ss) for px, py in pts]
    shadow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    ImageDraw.Draw(shadow).polygon([(x + 1.2 * ss, y + 1.8 * ss) for x, y in shape],
                                   fill=(0, 0, 0, 130))
    shadow = shadow.filter(ImageFilter.GaussianBlur(2.2 * ss))
    arrow = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    d = ImageDraw.Draw(arrow)
    d.polygon(shape, fill=(255, 255, 255, 255), outline=(18, 18, 24, 255),
              width=int(1.25 * ss))
    sprite = Image.alpha_composite(shadow, arrow).resize(
        (w // ss, h // ss), Image.Resampling.LANCZOS)
    return sprite, (int(pad * scale), int(pad * scale))


def _ripple(p: float, scale: float = 1.0) -> Image.Image:
    """The click mark at progress p (0..1): a ring that widens and fades."""
    ss, r_max = 4, 26 * scale
    size = int(2 * (r_max + 3) * ss)
    im = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    r = (7 + (r_max - 7) * (1 - (1 - p) ** 2)) * ss
    c = size / 2
    a = int(200 * (1 - p))
    d.ellipse((c - r, c - r, c + r, c + r), fill=(255, 255, 255, a // 5),
              outline=(255, 255, 255, a), width=int(2 * ss))
    return im.resize((size // ss, size // ss), Image.Resampling.LANCZOS)


def _pointer_at(pointer: list, t: float):
    """Interpolated pointer position at time t (None while hidden)."""
    prev = None
    for p in pointer:
        if p[0] > t:
            break
        prev = p
    if prev is None or prev[1] is None:
        return None
    i = pointer.index(prev)
    nxt = pointer[i + 1] if i + 1 < len(pointer) else None
    if nxt and nxt[1] is not None and nxt[0] > prev[0]:
        f = (t - prev[0]) / (nxt[0] - prev[0])
        if 0 < f < 1 and nxt[0] - prev[0] < 0.1:     # only inside one glide
            return prev[1] + (nxt[1] - prev[1]) * f, prev[2] + (nxt[2] - prev[2]) * f
    return prev[1], prev[2]


def timeline(clip: Clip, fps: int = FPS):
    """Yield the clip as constant-fps RGB frames with the cursor drawn.

    No crossfade, no blend of any kind: every frame is one the browser
    painted. A scene that should loop seamlessly ends where it began."""
    w, h = clip.size
    n = max(1, int(round((clip.t1 - clip.t0) * fps)))
    sprite, hot = _cursor_sprite(1.0 if w <= 1280 else 1.15)
    times = [ts for ts, _ in clip.frames]
    cache: dict = {}

    def source(t):
        j = max(0, next((k for k in range(len(times) - 1, -1, -1) if times[k] <= t), 0))
        if j not in cache:
            cache.clear()
            im = Image.open(clip.frames[j][1]).convert("RGB")
            cache[j] = im if im.size == (w, h) else im.resize((w, h), Image.Resampling.LANCZOS)
        return cache[j]

    for k in range(n):
        t = clip.t0 + k / fps
        im = source(t).copy()
        for tc, cx, cy in clip.clicks:
            if tc <= t < tc + 0.45:
                rp = _ripple((t - tc) / 0.45, 1.0 if w <= 1280 else 1.15)
                im.paste(rp, (int(cx - rp.width / 2), int(cy - rp.height / 2)), rp)
        at = _pointer_at(clip.pointer, t)
        if at is not None:
            im.paste(sprite, (int(round(at[0])) - hot[0], int(round(at[1])) - hot[1]), sprite)
        yield im


def settle_blocks(frames, quality: int):
    """Hand the encoder 8x8 blocks that either did not change at all or
    changed by more than it will ignore.

    libwebp's lossy animation encoder treats a block whose pixels all moved by
    at most QualityToMaxDiff(quality) (~4 levels at q84, ~3 at q93) as
    unchanged, and it compares each frame with the previous INPUT — so a slow
    fade (an in-page transition, a hover glow easing in) never crosses the
    line, the decoder keeps the old picture, and it lingers as a blocky ghost
    (the library's search box once stayed visible on the game page). Tracking
    what the decoder actually shows and moving a block only once it is off by
    more than that keeps the error bounded instead of accumulating."""
    import numpy as np
    q = quality / 100
    tol = int(31 * (1 - q ** .5) + q ** .5 + .5) + 1        # libwebp's limit + 1
    shown = None
    for im in frames:
        a = np.asarray(im, dtype=np.int16)
        if shown is None:
            shown = a.copy()
        else:
            h, w = a.shape[:2]
            hb, wb = -(-h // 8), -(-w // 8)
            d = np.zeros((hb * 8, wb * 8), np.int16)
            d[:h, :w] = np.abs(a - shown).max(axis=2)
            moved = d.reshape(hb, 8, wb, 8).max(axis=(1, 3)) > tol
            mask = np.repeat(np.repeat(moved, 8, 0), 8, 1)[:h, :w]
            shown[mask] = a[mask]
        yield Image.fromarray(shown.astype(np.uint8))


def find_img2webp() -> str | None:
    """libwebp's img2webp, the one encoder here with sharp RGB->YUV."""
    exe = (os.environ.get("IMG2WEBP") or shutil.which("img2webp")
           or str(Path(sys.executable).with_name("img2webp.exe")))  # beside the venv python
    return exe if exe and Path(exe).is_file() else None


def encode_webp(frames, path: Path, size, quality: int, method: int = 6,
                fps: int = FPS) -> int:
    """Encode an endlessly looping lossy animated WebP.

    With img2webp: each distinct frame goes to a PNG (a run of identical
    frames becomes one frame with the summed duration) and img2webp encodes
    them with `-sharp_yuv`. Without it: Pillow's binding of the same libwebp
    animation encoder, which has no sharp-YUV switch. Either way `kmax 0`:
    no forced key frames — kmax=5 (gif2webp's default) re-sends the whole
    screen every fifth frame and measured 2.9x the bytes."""
    import numpy as np
    exe = find_img2webp()
    settled = settle_blocks(frames, quality)
    if not exe:
        print("  ! img2webp not found: encoding WITHOUT sharp YUV (accents will "
              "smear). Get libwebp's binaries and set IMG2WEBP.")
        from PIL import _webp
        enc = _webp.WebPAnimEncoder(size, 0, 0, False, 0, 0, False, False)
        n = 0
        for n, im in enumerate(settled, 1):
            enc.add(im.getim(), round((n - 1) * 1000 / fps), False, quality, 100, method)
        enc.add(None, round(n * 1000 / fps), False, quality, 100, 0)
        path.write_bytes(enc.assemble("", "", ""))
        return n
    work = TMP / "orbit-readme-media" / f"_enc-{path.stem}"
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    runs, prev, n = [], None, 0          # [[png name, duration ms]]
    for n, im in enumerate(settled, 1):
        a = np.asarray(im)
        dur = round(n * 1000 / fps) - round((n - 1) * 1000 / fps)
        if prev is not None and np.array_equal(a, prev):
            runs[-1][1] += dur
            continue
        name = f"{len(runs):05d}.png"
        im.save(work / name, compress_level=1)
        runs.append([name, dur])
        prev = a
    # -exact: keep the real colour under the pixels a frame leaves
    # transparent ("unchanged since the last frame"). By default libwebp
    # flattens them to grey, and the deblocking filter then smears that grey
    # into the neighbouring blocks — thin grey seams along 8px block edges
    # over every saturated area that changed (measured: PSNR 41.5 -> 43.3).
    args = ["-loop", "0", "-kmax", "0", "-sharp_yuv", "-exact",
            "-lossy", "-q", str(quality), "-m", str(method)]
    for name, dur in runs:
        args += ["-d", str(dur), name]
    args += ["-o", "out.webp"]          # short relative names: ~16 chars a frame
    subprocess.run([exe, *args], cwd=work, check=True, stdout=subprocess.DEVNULL)
    shutil.move(str(work / "out.webp"), path)
    shutil.rmtree(work, ignore_errors=True)
    return n


def save_clip(clip: Clip, folder: Path):
    """clip.json beside the raw frames, so `--reencode` can redo the WebP."""
    (folder / "clip.json").write_text(json.dumps({
        "size": clip.size, "t0": clip.t0, "t1": clip.t1, "pointer": clip.pointer,
        "clicks": clip.clicks, "frames": [(t, str(p)) for t, p in clip.frames]}))


def load_clip(folder: Path) -> Clip:
    d = json.loads((folder / "clip.json").read_text())
    return Clip(size=tuple(d["size"]), t0=d["t0"], t1=d["t1"],
                pointer=[tuple(p) for p in d["pointer"]],
                clicks=[tuple(c) for c in d["clicks"]],
                frames=[(t, Path(p)) for t, p in d["frames"]])


def decoded_frames(path: Path, fps: int, n: int):
    """The finished WebP decoded back, resampled to the clip's own frame
    clock: [k] is what a viewer sees at k/fps."""
    out, im, t = [], Image.open(path), 0
    for i in range(getattr(im, "n_frames", 1)):
        im.seek(i)
        frame = im.convert("RGB")          # load() is what sets info["duration"]
        end = t + im.info["duration"]
        while len(out) < n and len(out) * 1000 / fps < end - 0.5:
            out.append(frame)
        t = end
    return out


def write_clip(clip: Clip, path: Path, quality: int, check_dir: Path | None,
               method: int = 6, fps: int = FPS):
    n = int(round((clip.t1 - clip.t0) * fps))
    marks = {}
    if check_dir:
        check_dir.mkdir(parents=True, exist_ok=True)
        marks = {0: "first", n - 1: "last"}
        marks.update({int(n * p / 100): f"{p}pct" for p in (10, 30, 50, 70, 90)})

        def tee(gen):
            for k, im in enumerate(gen):
                if k in marks:
                    im.save(check_dir / f"{path.stem}-{marks[k]}.png")
                yield im
        frames = tee(timeline(clip, fps))
    else:
        frames = timeline(clip, fps)
    started = time.time()
    count = encode_webp(frames, path, clip.size, quality, method, fps)
    mb = path.stat().st_size / 1e6
    print(f"  {path.name}: {clip.size[0]}x{clip.size[1]}, {count} frames at {fps} fps "
          f"({count / fps:.1f}s), q{quality} m{method}, {mb:.2f} MB "
          f"(encoded in {time.time() - started:.0f}s)")
    if marks:
        import numpy as np
        dec = decoded_frames(path, fps, n)
        for k, label in sorted(marks.items()):
            src = check_dir / f"{path.stem}-{label}.png"
            got = dec[min(k, len(dec) - 1)]
            got.save(check_dir / f"{path.stem}-{label}-webp.png")
            err = np.mean((np.asarray(Image.open(src).convert("RGB"), np.float64)
                           - np.asarray(got, np.float64)) ** 2)
            psnr = 99.0 if err == 0 else 10 * math.log10(255 ** 2 / err)
            print(f"    {label:>6}: PSNR {psnr:.1f} dB (decoded vs fed in)")
    budget = 30 if path.stem == "home" else 25
    if mb > budget:
        print(f"  ! {path.name} is over {budget} MB (GitHub warns at 50)")


# ----------------------------------------------------------------- scenes

SCENES = {}


def scene(size=(1600, 900), quality=95, fps=FPS, name=None):
    """Register a clip (its file is `<name>.webp`, the function's name unless
    given). Every clip is 1600x900, q95, 30 fps, and shows ONE feature on ONE
    page (no route change, so no page-to-page fade). Quality beats file size
    (round 34): ~25 MB a clip, ~30 MB the hero."""
    def reg(f):
        SCENES[name or f.__name__] = (size, f, quality, fps)
        return f
    return reg


@scene()
def home(r: Rec):
    """Home alone: the banner changes, a slow hover along the first shelf,
    then back to the first banner with the pointer where it started.

    Seed 9 opens on Mass Effect, then Final Fantasy VII Rebirth. Every shelf
    must be in AND revealed before recording: the row peeking in at the
    bottom edge sits under reveal.js's -7% margin, so only its 10 s safety
    timer shows it, and mid-clip that pops in at the loop seam. Slide 1 is
    re-picked just before, which restarts the banner's 12 s auto-advance.

    The approved clip (round 34) has "Jump back in" under the banner; since
    the demo has series, Home leads with a Collections shelf, so this scene
    switches that shelf off (Settings -> Home does the same) while it records."""
    r.server.api("PUT", "/api/settings", {"display": {"home_rows": {"collections": False}}})
    try:
        return _home(r)
    finally:
        r.server.api("PUT", "/api/settings", {"display": {"home_rows": {"collections": True}}})


def _home(r: Rec):
    r.go("/", seed=9, settle=0.5, until="document.querySelector('.home-hero-bg')"
         " && document.querySelector('#home-rows').textContent.includes('touched these yet')"
         " && !document.querySelector('#home-rows .reveal-armed:not(.reveal-in)')")
    r.mark_row("Jump back in", "jump")
    r.js("document.querySelectorAll('.hero-dot')[0].click()")
    time.sleep(2.0)
    row = r.box(".home-search-row")
    rest = (row["r"] - 150, row["y"])
    r.place(*rest)
    r.record_start("home", (1600, 900))
    time.sleep(0.4)
    r.to(".hero-dot", 1, dur=0.8)
    time.sleep(0.1)
    r.click()
    time.sleep(1.3)
    for i, glide, dwell in ((0, 0.8, 0.7), (1, 0.55, 0.65), (2, 0.55, 0.7)):
        r.to("[data-rec=jump] .home-strip > *", i, dur=glide)
        time.sleep(dwell)
    r.to(".hero-dot", 0, dur=0.85)
    time.sleep(0.1)
    r.click()
    time.sleep(1.0)
    r.glide(*rest, 0.7)
    time.sleep(0.3)
    return r.record_stop()


@scene()
def library(r: Rec):
    """The cover wall alone: rest on a few covers (each brings its card),
    a gentle scroll down and back up, ending where it began."""
    r.go("/library", settle=2)
    rest = (r.box(".poster", 0)["l"] - 14, 470)       # the gutter: no hover
    r.place(*rest)
    r.record_start("library", (1600, 900))
    time.sleep(0.4)
    r.to(".poster", 1, dur=0.6)
    time.sleep(0.9)
    r.to(".poster", 2, dur=0.4)
    time.sleep(0.9)
    second_row = r.js("(() => { const p = [...document.querySelectorAll('.poster')];"
                      " const y = p[0].getBoundingClientRect().top;"
                      " return p.findIndex(e => e.getBoundingClientRect().top > y + 20) })()")
    r.to(".poster", second_row + 3, dur=0.5)
    time.sleep(0.9)
    r.glide(*rest, 0.5)
    r.wheel(420, 0.9)
    time.sleep(0.35)
    r.wheel(-420, 0.8)
    time.sleep(0.4)
    return r.record_stop()


@scene()
def game(r: Rec):
    """One game's page: the key art, down through the details, back to the top."""
    gid = r.server.game_id("Baldur's Gate 3")
    r.go(f"/game/{gid}", settle=3)
    r.place(1582, 450, shown=False)                  # wheel only: no pointer, no tips
    r.record_start("game", (1600, 900))
    time.sleep(1.0)
    r.wheel(650, 1.6)
    time.sleep(0.9)
    r.wheel(650, 1.6)
    time.sleep(0.9)
    r.wheel(-1300, 1.6)
    time.sleep(0.6)
    return r.record_stop()


@scene()
def couch(r: Rec):
    """Couch mode on an (emulated) Xbox pad, never leaving it: along the Home
    shelf, down a row and back, then Start opens the Quick menu, down to
    "Browse all genres…", A opens the genre grid, a few tiles across and
    down, B back to Home and left to the first card again.

    The menu opens on Stardew Valley: the accent follows the focused game's
    art, and Diablo IV's red read as an error on every highlighted line."""
    r.go("/fullscreen", until="document.querySelector('.fs2 .fs-card')", settle=2.5)
    r.js("document.querySelector('.fs2')?.focus()")
    r.pad_connect()
    time.sleep(0.6)
    r.record_start("couch", (1600, 900))
    time.sleep(0.6)
    for move, beat in (("right", 0.7), ("right", 0.7), ("down", 1.0), ("up", 0.9),
                       ("left", 0.8)):
        r.pad(move)
        time.sleep(beat)
    r.pad("start")
    r.wait_for("document.querySelector('.fs-list-item')", 5)
    time.sleep(0.9)
    # the menu's lines depend on the game in focus (a wallpaper line or not)
    at = r.js("[...document.querySelectorAll('.fs-list-item')]"
              ".findIndex(b => b.textContent.startsWith('Browse all genres'))")
    for _ in range(at):
        r.pad("down")
        time.sleep(0.32)
    time.sleep(0.5)
    r.pad("A")
    r.wait_for("document.querySelector('.fs-genre-tile')", 5)
    time.sleep(1.2)
    for move in ("right", "right", "down"):
        r.pad(move)
        time.sleep(0.55)
    time.sleep(0.8)
    r.pad("B")
    r.wait_for("document.querySelector('.fs2 .fs-card') && !document.querySelector('.fs-genre-tile')", 5)
    time.sleep(1.0)
    r.pad("left")
    time.sleep(1.0)
    return r.record_stop()


@scene()
def stats(r: Rec):
    """The Stats deck, one chapter per wheel gesture; ends held on the third."""
    r.go("/stats", until="document.querySelector('.chapter.active')", settle=2.0)
    r.place(760, 420, shown=False)
    r.record_start("stats", (1600, 900))
    time.sleep(1.2)                                  # flick before it auto-plays
    for hold in (2.4, 2.7):
        r.flick(120)
        time.sleep(hold)
    return r.record_stop()


@scene()
def wishlist(r: Rec):
    """The wishlist: prices and tiers, and a year of prices on hover. The
    Demo chips arrive after the cards; wait for them, or they pop in at the
    loop seam."""
    r.go("/wishlist", settle=2, until="document.querySelectorAll('.wl-demo').length >= 2")
    rest = (1500, 860)
    r.place(*rest)
    r.record_start("wishlist", (1600, 900))
    time.sleep(0.5)
    ids = {w["title"]: w["id"] for w in r.server.api("GET", "/api/wishlist")}
    for title, dwell in (("Clair Obscur: Expedition 33", 1.7),  # a price alert line
                         ("Split Fiction", 1.7),                # on sale today
                         ("DOOM: The Dark Ages", 1.5)):
        r.to(f'.wl-card[data-wlid="{ids[title]}"]', dur=0.65, dy=70)  # not on "Open"
        time.sleep(dwell)
    r.glide(*rest, 0.7)
    time.sleep(0.4)
    return r.record_stop()


@scene()
def wallpaper(r: Rec):
    """The Wallpaper room: drag a picture onto a screen, then hold. Ends on
    the toasts it really shows (they last ~10 s, longer than any clip)."""
    s = r.server
    s.api("POST", "/api/wallpaper", {"game_id": s.game_id("Hades II"), "target": "DEMO-1"})
    s.api("POST", "/api/wallpaper", {"game_id": s.game_id("Ghost of Tsushima Director's Cut"),
                                     "target": "DEMO-2"})
    r.go("/wallpaper", until="document.querySelectorAll('.wpr-tile').length", settle=2)
    r.wait_for("(() => { const t = document.querySelector('.wpr-tile'); const b = t.getBoundingClientRect();"
               " return document.elementFromPoint(b.left + b.width/2, b.top + b.height/2)"
               "?.closest('.wpr-tile') === t })()")
    d2 = r.box(".wpr-screen", 1)
    rest = (d2["r"] + 90, d2["y"])                    # beside the screens: no hover
    r.place(*rest)
    r.record_start("wallpaper", (1600, 900))
    time.sleep(0.6)
    r.to(f'.wpr-tile[data-id="{s.game_id("Elden Ring")}"]', dur=0.8)
    time.sleep(0.25)
    scr = r.box(".wpr-screen", 0)
    r.drag(scr["x"], scr["y"], dur=1.1)
    time.sleep(0.7)
    r.glide(*rest, 0.7)
    time.sleep(1.6)
    return r.record_stop()


@scene()
def store(r: Rec):
    """The Store page: rest on two deals that carry the purple key-icon line
    - the cheapest price across shops, which a free IsThereAnyDeal key adds
    (the demo stands in for it: DemoDeals) - scrolling down to them first
    when they sit below the fold, and back up; open "Free to grab" (the
    week's free games from Epic, Steam and GOG), rest on one, and back to
    "On sale". Only a deal some other shop sells for less gets the line, so
    which two it is changes with the day's prices.

    Both tabs are opened before recording, so their answers and art are warm
    and "On sale" comes back exactly as the clip began. The key lines patch in
    after the cards, and the stand-in resolves a page over a few visits (it
    asks CheapShark slowly), so "On sale" is re-opened until every deal on the
    page has been looked up (its answers are kept in the demo's cache)."""
    full = "document.querySelectorAll('#store-body .deal-card').length >= 16"
    cards = "[...document.querySelectorAll('#store-body .deal-card')].slice(0, 16)"
    r.go("/store", until=full, settle=1.0)
    ids_file = r.server.dir.with_name(r.server.dir.name + "-cache") / "cheapshark-ids.json"
    # every deal on the page: orbit prices them all at once, and one still to
    # look up makes the whole answer wait for it (the lines pop in late)
    want = r.js("[...document.querySelectorAll('#store-body .deal-card')]"
                ".map(c => c.dataset.appid).filter(Boolean)")

    def reopen():
        r.js("document.querySelector('.store-tab[data-tab=free]').click()")
        r.wait_for("document.querySelector('#store-body .free-card')", 20)
        time.sleep(1.5)
        r.js("document.querySelector('.store-tab[data-tab=onsale]').click()")
        r.wait_for(f"{full} && {IMGS}", 20)
    for _ in range(8):
        time.sleep(13)                               # orbit's 12 s lookup budget
        known = json.loads(ids_file.read_text()) if ids_file.exists() else {}
        missing = [a for a in want if a not in known]
        print(f"  of {len(want)} deals, not looked up yet: {len(missing)}")
        reopen()                                     # asks again, and prices them all
        if not missing:
            break
    keyed_js = f"{cards}.map((c, i) => c.querySelector('.deal-key') ? i : -1).filter(i => i >= 0)"
    r.wait_for(f"{keyed_js}.length >= 2", 20)
    keyed = r.js(keyed_js)
    print(f"  deals with a key-price line: {keyed}")
    if len(keyed) < 2:
        print("  ! fewer than two key-price lines in the first 16 deals")
    picks = (keyed + [1, 2])[:2]
    all_keyed = " && ".join(f"{cards}[{i}]?.querySelector('.deal-key')" for i in keyed) or "true"
    # scroll just far enough that both picks sit whole above the bottom edge
    low = max(r.box("#store-body .deal-card", i)["b"] for i in picks)
    depth = max(0, round(low - 900 + 36))
    r.sidebar()
    first = r.box("#store-body .deal-card", 3)
    rest = (first["r"] + (1600 - first["r"]) / 2, 520)   # the margin: no hover
    r.place(*rest)
    if depth:                                        # load the art down there once
        r.js(f"document.querySelector('#view').scrollTo(0, {depth})")
        r.wait_for(IMGS, 15)
        time.sleep(1.0)
        r.js("document.querySelector('#view').scrollTo(0, 0)")
    time.sleep(2.0)                                  # the cards' reveal
    r.record_start("store", (1600, 900))
    time.sleep(0.5)
    if depth:
        r.wheel(depth, 0.9)
        time.sleep(0.3)
    for k, (i, glide, dwell) in enumerate(zip(picks, (0.8, 0.6), (1.7, 1.7))):
        if len(keyed) >= 2:
            # the tip under the end of the purple line (it brightens on
            # hover) - pointing at it, covering none of it
            line = r.box("#store-body .deal-card .deal-key", k)
            r.glide(line["r"] - 1, line["b"] - 1, glide)
        else:
            r.to("#store-body .deal-card", i, dur=glide, dy=-30)   # over the art
        time.sleep(dwell)
    if depth:
        r.glide(*rest, 0.6)
        r.wheel(-depth, 0.9)
        time.sleep(0.2)
    r.to(".store-tab[data-tab=free]", dur=0.7)
    time.sleep(0.12)
    r.click()
    r.wait_for("document.querySelector('#store-body .free-card')", 10)
    time.sleep(0.5)
    r.to("#store-body .free-card", dur=0.7, dy=-45)     # over the art
    time.sleep(1.7)
    r.to(".store-tab[data-tab=onsale]", dur=0.8)
    time.sleep(0.12)
    r.click()
    r.wait_for(f"{full} && {IMGS} && {all_keyed}", 10)
    time.sleep(1.3)
    r.glide(*rest, 0.7)
    time.sleep(0.4)
    return r.record_stop()


@scene(name="home-free")
def home_free(r: Rec):
    """Home, just under the banner (the hero clip already shows it): from the
    series shelf down past "Jump back in" and the favourites to "Free to
    grab" - this week's free games, found without opening a launcher - with
    the Steam sale under it, a rest on the free game, and back up.

    The free band and the sale load lazily as they near the screen and every
    shelf fades in the first time it is seen, so the page is walked down once
    before recording. Starting below the banner also keeps its 12 s
    auto-advance out of the picture."""
    r.go("/", seed=9, settle=0.5, until="document.querySelector('.home-hero-bg')"
         " && document.querySelector('#home-rows').textContent.includes('touched these yet')")
    view = "document.querySelector('#view')"
    for y in (400, 800, 1200, 1500, 1900):
        r.js(f"{view}.scrollTo(0, {y})")
        time.sleep(0.8)
    r.wait_for("document.querySelector('.free-row .free-card')"
               " && document.querySelector('.deal-row .deal-card')", 20)
    free = r.js(f"(() => {{ const h = [...document.querySelectorAll('#home-rows h2')]"
                f".find(e => e.textContent.includes('Free to grab'));"
                f" return Math.round(h.getBoundingClientRect().top + {view}.scrollTop) }})()")
    top = r.js(f"(() => {{ const b = document.querySelector('.home-search-row') ||"
               f" document.querySelector('.home-hero-wrap');"
               f" return Math.round(b.getBoundingClientRect().top + {view}.scrollTop) - 24 }})()")
    down = free - 60                       # "Free to grab" just under the top
    r.js(f"{view}.scrollTo(0, {down})")
    r.wait_for(IMGS, 15)
    time.sleep(1.5)
    r.js(f"{view}.scrollTo(0, {top})")
    r.wait_for("!document.querySelector('#home-rows .reveal-armed:not(.reveal-in)')", 12)
    r.sidebar()
    # The pointer rests in the sidebar's empty stretch under the groups: on the
    # page it would hover one of the shelves, which run to the window's edge,
    # as they scroll by.
    rest = (118, 586)
    if not r.dead_spot(*rest):
        print("  ! the pointer's resting place is on something")
    r.place(*rest)
    time.sleep(1.0)
    r.record_start("home-free", (1600, 900))
    time.sleep(0.7)
    r.scroll_to("#view", down, 2.2)
    time.sleep(0.4)
    r.to(".free-row .free-card", dur=0.9, dy=-50)
    time.sleep(1.9)
    r.glide(*rest, 0.8)
    time.sleep(0.2)
    r.scroll_to("#view", top, 1.8)
    time.sleep(0.7)
    return r.record_stop()


@scene()
def collections(r: Rec):
    """A series orbit made by itself - Tomb Raider, the three this player
    owns - then down to the whole series: owned games ticked, the rest dimmed
    with a + to wishlist them (the 1996 original among them: owning the 2013
    reboot no longer hides it). The full list lands after the page; wait."""
    s = r.server
    keyspec = next(f"franchise:{c['id']}" for c in s.api("GET", "/api/collections")
                   if c["name"] == "Tomb Raider")
    r.go(f"/collection/{keyspec}", settle=1.5,
         until="document.querySelectorAll('.sw-cell').length >= 16")
    r.sidebar()
    view = "document.querySelector('#view')"
    r.js(f"{view}.scrollTo(0, 9999)")               # reveal the wall once
    r.wait_for(f"{IMGS} && !document.querySelector('.reveal-armed:not(.reveal-in)')", 15)
    time.sleep(1.0)
    depth = r.js(f"{view}.scrollTop")
    r.js(f"{view}.scrollTo(0, 0)")
    time.sleep(1.2)
    rest = (1588, 600)            # right of the cards and the wall, under the banner
    r.place(*rest)
    r.record_start("collections", (1600, 900))
    time.sleep(0.6)
    r.to(".coll-feature", 1, dur=0.8)
    time.sleep(1.1)
    r.glide(*rest, 0.55)
    r.wheel(depth, 1.0)
    time.sleep(0.25)
    r.to(".sw-cell", 0, dur=0.8)                     # Tomb Raider (1996): missing
    time.sleep(1.4)
    r.to(".sw-cell.own", 0, dur=0.6)                 # Tomb Raider (2013): owned
    time.sleep(1.0)
    r.to(".sw-cell", 15, dur=0.7)                    # I-III Remastered: missing
    time.sleep(1.3)
    r.glide(*rest, 0.6)
    r.wheel(-depth, 1.0)
    time.sleep(0.7)
    return r.record_stop()


@scene()
def folders(r: Rec):
    """Settings -> Game folders: link a folder no launcher reports (an EA app
    library), orbit lists the games it found there to confirm, the folder
    lands in the sidebar - and a click on it opens its games on the wall.
    Ends held there; the folder is removed again afterwards.

    The folder is the demo's own `drive/EA Games`, reached through a `subst`
    drive letter for the length of the scene. Outside the app window there is
    no Windows folder picker, so "Add folder" asks for the path in orbit's own
    dialog - which is what this records. The games' covers are what a
    metadata key fetches for them (the demo stands in: DemoFolderMeta)."""
    s = r.server
    letter = next(c for c in "EFGHIJKLMNOPQRSTUVWXYZ" if not Path(f"{c}:\\").exists())
    path = f"{letter}:\\EA Games"

    def unlink():
        for f in s.api("GET", "/api/folders"):
            if f["name"] == "EA Games":
                s.api("DELETE", f"/api/folders/{f['id']}")
    subprocess.run(["subst", f"{letter}:", str(s.dir / "drive")], check=True)
    try:
        unlink()
        r.go("/settings/folders", settle=1.5, images=False,
             until="document.querySelector('#fld-list .folder-row')")
        r.sidebar("folders")                         # where the new one lands
        panel = r.box("#fld-list")
        rest = (panel["x"], panel["b"] + 260)         # under the panel: empty
        r.place(*rest)
        r.record_start("folders", (1600, 900))
        time.sleep(0.6)
        r.to("#fld-add", dur=0.8)
        time.sleep(0.12)
        r.click()
        r.wait_for("document.querySelector('.dlg-input')", 10)
        time.sleep(0.6)
        r.type(path)
        time.sleep(0.4)
        r.to('[data-v="__ok"]', dur=0.6)
        time.sleep(0.12)
        r.click()
        r.wait_for("document.querySelector('.folder-review')", 15)
        time.sleep(0.4)
        r.to(".review-list li", 2, dur=0.7)
        time.sleep(1.4)
        r.to(".review-add", dur=0.6)
        time.sleep(0.12)
        r.click()
        fid = next(f["id"] for f in s.api("GET", "/api/folders") if f["name"] == "EA Games")
        nav = f'#nav .nav-item[data-provider="{fid}"]'
        r.wait_for("document.querySelectorAll('#fld-list .folder-row').length >= 2"
                   f" && document.querySelector('{nav}')", 15)
        time.sleep(0.9)
        r.to(nav, dur=0.9)
        time.sleep(0.15)
        r.click()
        r.wait_for(f"location.hash.startsWith('#/library') && {IMGS}"
                   " && document.querySelectorAll('.poster img').length >= 5", 15)
        time.sleep(0.9)
        r.to(".poster", 1, dur=0.8)                  # Dead Space, and its card
        time.sleep(1.6)
        r.glide(*rest, 0.8)
        time.sleep(1.4)
        return r.record_stop()
    finally:
        unlink()
        subprocess.run(["subst", f"{letter}:", "/d"], check=False)


# ----------------------------------------------------------------- stills

def stills(r: Rec, out: Path):
    s = r.server
    r.size(1920, 1080)
    shots = [
        ("home", lambda: r.go("/", seed=1, settle=3)),
        ("library", lambda: r.go("/library", settle=2.5)),
        ("library-hover", lambda: (r.go("/library", settle=2), r.to(".poster", 4, dur=0.3),
                                   time.sleep(1.6))),
        ("game", lambda: r.go(f"/game/{s.game_id('Hades II')}", settle=3)),
        ("stats", lambda: r.go("/stats", until="document.querySelector('.chapter.active')",
                               settle=3.2)),
        ("stats-year", lambda: _chapter(r, "Every day you showed up")),
        ("stats-finale", lambda: _chapter(r, None)),
        ("backlog", lambda: r.go("/backlog", settle=3)),
        ("wishlist", lambda: r.go("/wishlist", settle=2.5)),
        ("achievements", lambda: r.go("/achievements", settle=3)),
        ("wallpaper", lambda: (
            s.api("POST", "/api/wallpaper", {"game_id": s.game_id("Elden Ring"), "target": "DEMO-1"}),
            s.api("POST", "/api/wallpaper", {"game_id": s.game_id("Ghost of Tsushima Director's Cut"),
                                             "target": "DEMO-2"}),
            r.go("/wallpaper", settle=3))),
        ("couch", lambda: r.go("/fullscreen", until="document.querySelector('.fs2 .fs-card')",
                               settle=3)),
        ("couch-game", lambda: _couch_open(r, 3)),
    ]
    for name, setup in shots:
        r.place(-5, -5, shown=False)                 # off the page: no stray hover
        setup()
        r.still(out / f"{name}.jpg")


def _chapter(r: Rec, heading: str | None):
    """Jump the Stats deck to the chapter whose text has `heading` (None = last)."""
    r.go("/stats", until="document.querySelector('.chapter.active')", settle=1)
    i = r.js("(() => { const c = [...document.querySelectorAll('.chapter')];"
             + (f" return c.findIndex(e => e.textContent.includes({json.dumps(heading)})) }})()"
                if heading else " return c.length - 1 })()"))
    r.key(str((i + 1) % 10))
    time.sleep(3.5)


def _couch_open(r: Rec, rights: int):
    r.go("/fullscreen", until="document.querySelector('.fs2 .fs-card')", settle=2)
    r.js("document.querySelector('.fs2')?.focus()")
    for _ in range(rights):
        r.key("ArrowRight")
        time.sleep(0.5)
    r.key("Enter")
    time.sleep(3.5)


# ----------------------------------------------------------- social card

def social(r: Rec, out: Path):
    """1280x640 for GitHub's social preview: the wordmark over a wall of real
    demo covers, painted by the browser with orbit's own fonts and CSS."""
    games = r.server.api("GET", "/api/games")
    order = ["Elden Ring", "Hades II", "Baldur's Gate 3", "Hollow Knight", "Cyberpunk 2077",
             "Celeste", "Outer Wilds", "Balatro", "Persona 5 Royal", "Sekiro: Shadows Die Twice",
             "Red Dead Redemption 2", "Stardew Valley", "Disco Elysium - The Final Cut",
             "Ori and the Will of the Wisps", "Lies of P", "Forza Horizon 5", "Inscryption",
             "God of War", "Hi-Fi Rush", "Black Myth: Wukong", "The Witcher 3: Wild Hunt",
             "Satisfactory", "Dave the Diver", "Death Stranding Director's Cut"]
    by = {g["title"]: g for g in games}
    covers = [f"/media/{by[t]['cover_path']}" for t in order if by.get(t, {}).get("cover_path")]
    cols = "".join(
        "<div class='col' style='margin-top:%dpx'>%s</div>" % (
            [-90, -10, -150, -50, -120, -30][c % 6],
            "".join(f"<img src='{covers[(c * 4 + k) % len(covers)]}'>" for k in range(4)))
        for c in range(6))
    html = f"""<!DOCTYPE html><html><head><meta charset="utf-8">
<link rel="stylesheet" href="/css/app.css"><style>
html,body{{margin:0;width:1280px;height:640px;overflow:hidden;background:#07060c}}
.wall{{position:absolute;left:640px;top:-70px;display:flex;gap:18px;transform:rotate(-8deg);
  transform-origin:0 0}}
.col{{display:flex;flex-direction:column;gap:18px}}
.col img{{width:170px;height:255px;border-radius:14px;object-fit:cover;display:block;
  box-shadow:0 0 0 1px rgba(255,255,255,.08),0 14px 40px rgba(124,58,237,.28)}}
.fade{{position:absolute;inset:0;background:
  linear-gradient(90deg,#07060c 0%,#07060c 46%,rgba(7,6,12,.8) 58%,rgba(7,6,12,.12) 78%,rgba(7,6,12,.3) 100%),
  radial-gradient(900px 500px at 18% 60%,rgba(124,58,237,.30),transparent 70%)}}
.lock{{position:absolute;left:84px;top:186px;color:#f4f2ff}}
.mark{{display:flex;align-items:center;gap:22px}}
.mark svg{{width:104px;height:104px;filter:drop-shadow(0 0 22px rgba(167,139,250,.55))}}
.mark .ol-ring{{fill:none;stroke:#a78bfa;stroke-width:3.2}}
.mark .ol-ring-in{{stroke:#c4b5fd;opacity:.7}}
.mark .ol-planet{{fill:#5eead4}} .mark .ol-planet-in{{fill:#f0abfc}}
.mark .ol-core{{fill:#fff}}
h1{{font:700 112px/1 "Space Grotesk",sans-serif;letter-spacing:-.035em;margin:0}}
p{{font:500 30px/1.35 Inter,sans-serif;color:#cfc8ea;margin:30px 0 0;white-space:nowrap}}
.stores{{font:500 19px/1 Inter,sans-serif;color:#8f87b3;margin-top:26px;letter-spacing:.02em}}
</style></head><body>
<div class="wall">{cols}</div><div class="fade"></div>
<div class="lock"><div class="mark">
<svg viewBox="0 0 80 80" fill="none"><g transform="rotate(18 40 40)">
<ellipse class="ol-ring" cx="40" cy="40" rx="32" ry="11"/>
<ellipse class="ol-ring ol-ring-in" cx="40" cy="40" rx="19" ry="7"/>
<circle class="ol-planet" cx="72" cy="40" r="5.5"/>
<circle class="ol-planet ol-planet-in" cx="40" cy="33" r="4.3"/></g>
<circle class="ol-core" cx="40" cy="40" r="5"/></svg><h1>orbit</h1></div>
<p>An art-first game library for Windows.</p>
<div class="stores">Steam · Epic · GOG · Xbox · Ubisoft · Battle.net · your folders</div>
</div></body></html>"""
    r.size(1280, 640)
    # any same-origin HTML page, so /fonts and /media load: a plain 404 page has
    # no scripts (an image document hangs Page.setDocumentContent)
    r.b.goto(f"{r.server.base}/social-preview-card")
    time.sleep(0.8)
    tree = r.call("Page.getFrameTree")["result"]["frameTree"]["frame"]["id"]
    r.call("Page.setDocumentContent", {"frameId": tree, "html": html})
    r.wait_for("document.fonts.status === 'loaded' && [...document.images].every(i => i.complete)", 15)
    time.sleep(1.0)
    data = r.call("Page.captureScreenshot", {"format": "png"})["result"]["data"]
    path = out / "social-preview.png"
    path.write_bytes(base64.b64decode(data))
    im = Image.open(path)
    if path.stat().st_size > 1_000_000:              # GitHub asks for under 1 MB
        im.convert("RGB").quantize(256, method=Image.Quantize.MEDIANCUT,
                                   dither=Image.Dither.FLOYDSTEINBERG).save(path, optimize=True)
    print(f"  {path.name}: {im.size[0]}x{im.size[1]}, {path.stat().st_size // 1024} KB")


# -------------------------------------------------------------------- main

def main() -> None:
    sys.stdout.reconfigure(line_buffering=True)
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("what", nargs="*", help="scenes (hero, library, …), 'stills', 'social'")
    ap.add_argument("--list", action="store_true")
    ap.add_argument("--out", type=Path, default=ROOT / "docs" / "screenshots")
    ap.add_argument("--demo-dir", type=Path, default=TMP / "orbit-readme-demo")
    ap.add_argument("--port", type=int, default=8891)
    ap.add_argument("--no-build", action="store_true")
    ap.add_argument("--quality", type=int,
                    help="lossy WebP quality for every clip (default: each scene's own, 95)")
    ap.add_argument("--method", type=int, default=6,
                    help="libwebp effort 0-6 (6: slowest, best)")
    ap.add_argument("--img2webp", help="libwebp's img2webp.exe (else IMG2WEBP, else PATH)")
    ap.add_argument("--keep-frames", action="store_true")
    ap.add_argument("--reencode", action="store_true",
                    help="encode the clips again from frames kept by --keep-frames")
    ap.add_argument("--check", action="store_true",
                    help="write first/10/30/50/70/90%%/last frames of each clip")
    a = ap.parse_args()
    if a.img2webp:
        os.environ["IMG2WEBP"] = a.img2webp
    every = [*SCENES, "stills", "social"]
    if a.list:
        print("\n".join(every))
        return
    todo = a.what or every
    unknown = set(todo) - set(every)
    if unknown:
        sys.exit(f"unknown: {', '.join(sorted(unknown))} (try --list)")
    a.out.mkdir(parents=True, exist_ok=True)
    work = TMP / "orbit-readme-media"
    if a.reencode:
        for name in todo:
            if name in SCENES:
                print(name)
                _, _, quality, fps = SCENES[name]
                write_clip(load_clip(work / name), a.out / f"{name}.webp",
                           a.quality or quality,
                           work / "check" if a.check else None, a.method, fps)
        return
    server = DemoServer(a.demo_dir.resolve(), a.port, build=not a.no_build)
    r = None
    try:
        r = Rec(server, work)
        for name in todo:
            print(name)
            if name == "stills":
                stills(r, a.out)
            elif name == "social":
                social(r, a.out)
            else:
                size, fn, quality, fps = SCENES[name]
                r.size(*size)
                clip = fn(r)
                save_clip(clip, work / name)
                write_clip(clip, a.out / f"{name}.webp", a.quality or quality,
                           work / "check" if a.check else None, a.method, fps)
                if not a.keep_frames:
                    shutil.rmtree(work / name, ignore_errors=True)
    finally:
        if r:
            r.close()
        server.close()


if __name__ == "__main__":
    main()
