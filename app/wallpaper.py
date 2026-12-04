"""Game art on the Windows desktop — one screen at a time, or across all of them.

The requirement: the downloaded game art usable as a desktop background, set
on any number of detected monitors. Four concepts were approved (`r25-wp-*`):
a button on the game page, a Wallpaper room, a rotation, and the game being
played spread across the whole desk (that last one a switch, OFF by default).
This module is the floor all four stand on; the button is the first thing
built on it.

Three layers, each replaceable on its own:

1. **Geometry (pure).** `cover_crop` cuts a picture to one screen's shape,
   `desk_layout` turns Windows' monitor rectangles into the desk as the user
   SEES it, and `span_crops` cuts one picture across several screens by that
   layout.
   No Windows, no Pillow — tested with plain numbers.
2. **The picture.** `render` cuts and resizes with Pillow and writes a finished
   JPEG into `<data>/wallpapers/`. Windows is never pointed at a file inside
   `media/`: that folder belongs to the metadata worker, which re-downloads and
   deletes art whenever it likes, and a wallpaper whose file vanished turns
   black on the next sign-in.
3. **Windows.** `WindowsDesktop` talks to `IDesktopWallpaper`, the shell's own
   per-monitor wallpaper interface (Windows 8+). It is reached only through
   whatever `desktop` object the caller hands in — the server's
   `app.config["WALLPAPER_DESKTOP"]` — so tests and screenshot servers use a
   fake and never touch the desktop of the PC they run on.

**Why orbit cuts the picture itself.** Windows' own "Span" lays one bitmap
over the virtual desktop in raw PIXELS. Take a 4K screen at 150% beside a
1440p screen at 100% — two panels of the same physical size — so Windows'
Span shows the left half at two thirds the size of the right and the horizon
breaks at the bezel. orbit lays the screens out by their SCALED size instead
(pixels / Windows scaling), which is what the scaling setting exists to
describe, cuts one piece per screen and sets each with the "fill" position.

Alpha is load-bearing here as everywhere: art is opened RGBA when
it has transparency and pasted onto the backdrop with its OWN alpha as the
mask, so a transparent PNG becomes art on orbit's dark backdrop — never a
picture with a black box in it.

IDesktopWallpaper, for whoever has to touch the COM layer — vtable order from
`shobjidl_core.idl` (IUnknown's three first), checked against the mingw-w64
header; Microsoft's reference pages list the methods alphabetically, which is
NOT the vtable order:
  IID   {B92B56A9-8B55-4E14-9A89-0199BBB6F93B}
  CLSID {C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD}  (coclass DesktopWallpaper)
  3 SetWallpaper(LPCWSTR monitorID, LPCWSTR path)
  4 GetWallpaper(LPCWSTR monitorID, LPWSTR *path)     — CoTaskMemFree the out
  5 GetMonitorDevicePathAt(UINT index, LPWSTR *monitorID)
  6 GetMonitorDevicePathCount(UINT *count)
  7 GetMonitorRECT(LPCWSTR monitorID, RECT *rect)
 10 SetPosition(DESKTOP_WALLPAPER_POSITION)            — DWPOS_FILL = 4
Details: docs/web-ui.md (Wallpaper section).
"""
from __future__ import annotations

import hashlib
import logging
import re
import threading
from pathlib import Path

logger = logging.getLogger(__name__)

FOLDER = "wallpapers"     # <data>/wallpapers — finished files Windows points at
KEEP = 24                 # how many old finished files survive a prune
SOFT_AT = 1.3             # enlarged more than this, the UI says "a little soft"
# Enlarged more than this, a picture is a BLUR, and nothing automatic (the
# rotation) ever puts it up. Not SOFT_AT: sharp 3840-wide banners are 1.74x
# on a 4K main screen — "a little soft" to the picker, "sharp" to the approved
# concept — and a bar at 1.3 would leave such a screen with nothing to show.
# The 1920-wide half (3.5x there, 2.3x on a 1440p screen) stays out.
BLURRY_AT = 2.0
# Where a game's logo sits on the main screen when it is spread across the desk
# (r25-wp-nowplaying, as the approved mockup drew it): from the left and bottom
# edges, and the largest share of the screen it may take, as fractions.
LOGO_LEFT, LOGO_BOTTOM, LOGO_MAX_W, LOGO_MAX_H = 0.05, 0.13, 0.38, 0.26
LOGO_MAX_ENLARGE = 2.0    # a small logo is not blown up into a blur either
BACKDROP = (19, 20, 23)   # orbit's --bg, behind any transparency in the art
DWPOS_FILL = 4

_LOCK = threading.Lock()  # one wallpaper change at a time


class WallpaperError(Exception):
    """Something the user can be told as-is. The message is a plain sentence."""


# ---------------------------------------------------------------- geometry --

def cover_crop(src_w: float, src_h: float, dst_w: float, dst_h: float
               ) -> tuple[float, float, float, float]:
    """The largest box of the source with the destination's shape, centred —
    what CSS calls `object-fit: cover`. (left, top, right, bottom) in source
    pixels, floats on purpose: Pillow's `resize(box=…)` takes fractions, so
    nothing is rounded twice."""
    if min(src_w, src_h, dst_w, dst_h) <= 0:
        raise ValueError("sizes must be positive")
    want = dst_w / dst_h
    if src_w / src_h > want:              # source is wider: trim the sides
        w = src_h * want
        left = (src_w - w) / 2
        return (left, 0.0, left + w, float(src_h))
    h = src_w / want                      # source is taller: trim top/bottom
    top = (src_h - h) / 2
    return (0.0, top, float(src_w), top + h)


def enlargement(box, dst_w: float) -> float:
    """How many screen pixels each source pixel becomes. Above 1 the picture
    is being blown up; above SOFT_AT it is worth a warning."""
    return dst_w / (box[2] - box[0])


def _align(a0, alen, la0, lalen, b0, blen, lblen, a_scale):
    """Where B sits along the edge it shares with A, in desk units.

    Windows stores the arrangement in raw pixels, so "the 1440p screen is
    bottom-aligned with the 4K one" reads as a 720px offset. Read as a FRACTION
    of the slack between the two (0 = first edges aligned, 1 = last edges
    aligned), the same alignment carries over to the scaled desk — where those
    two panels are the same height and the offset correctly becomes 0. A screen
    that overhangs (fraction outside 0..1) or two of equal pixel size keep the raw
    offset, converted with A's scaling."""
    slack = alen - blen
    if abs(slack) > 1:
        t = (b0 - a0) / slack
        if 0 <= t <= 1:
            return la0 + t * (lalen - lblen)
    return la0 + (b0 - a0) / a_scale


def desk_layout(screens: list[dict]) -> dict[str, tuple[float, float, float, float]]:
    """Each screen's rectangle on the desk as the user sees it: `{id: (x, y, w, h)}`.

    A screen's size is its pixels divided by its Windows scaling (a 4K panel
    at 150% is 2560 wide here, the same as a 1440p panel at 100%). Positions
    come from the edges Windows says the screens share, walked outward from the
    main screen, so the left/right/above/below order is the real arrangement.
    """
    if not screens:
        return {}
    by_id = {s["id"]: s for s in screens}
    size = {s["id"]: (s["w"] / s["scale"], s["h"] / s["scale"]) for s in screens}
    first = next((s for s in screens if s.get("primary")), screens[0])
    out = {first["id"]: (0.0, 0.0) + size[first["id"]]}
    todo = [s for s in screens if s["id"] != first["id"]]
    tol = 2                               # Windows' edges meet exactly; be kind
    while todo:
        for b in todo:
            lbw, lbh = size[b["id"]]
            spot = None
            for aid, (lax, lay, law, lah) in out.items():
                a = by_id[aid]
                over_y = b["y"] < a["y"] + a["h"] and a["y"] < b["y"] + b["h"]
                over_x = b["x"] < a["x"] + a["w"] and a["x"] < b["x"] + b["w"]
                ly = lambda: _align(a["y"], a["h"], lay, lah, b["y"], b["h"],
                                    lbh, a["scale"])
                lx = lambda: _align(a["x"], a["w"], lax, law, b["x"], b["w"],
                                    lbw, a["scale"])
                if over_y and abs(b["x"] - (a["x"] + a["w"])) <= tol:
                    spot = (lax + law, ly())          # B is right of A
                elif over_y and abs(b["x"] + b["w"] - a["x"]) <= tol:
                    spot = (lax - lbw, ly())          # left of A
                elif over_x and abs(b["y"] - (a["y"] + a["h"])) <= tol:
                    spot = (lx(), lay + lah)          # below A
                elif over_x and abs(b["y"] + b["h"] - a["y"]) <= tol:
                    spot = (lx(), lay - lbh)          # above A
                if spot:
                    break
            if spot:
                out[b["id"]] = spot + (lbw, lbh)
                todo.remove(b)
                break
        else:
            # Nothing left touches the placed screens (Windows never lays a
            # desk out like that, but a fake or a half-read one might): place
            # the rest by their raw position at the main screen's scaling.
            for b in todo:
                k = first["scale"]
                out[b["id"]] = (b["x"] / k, b["y"] / k) + size[b["id"]]
            todo = []
    return out


def span_crops(screens: list[dict], src_w: float, src_h: float
               ) -> dict[str, tuple[float, float, float, float]]:
    """One picture across several screens as one scene: `{id: source box}`.

    The picture covers the bounding box of the screens on the desk (cover-fit,
    centred), and each screen gets the piece of it that lies under it — so a
    horizon crosses the bezel at the same height on both sides. Where the
    screens leave a corner of the bounding box empty, that part of the picture
    is simply never shown."""
    layout = desk_layout(screens)
    x0 = min(r[0] for r in layout.values())
    y0 = min(r[1] for r in layout.values())
    bw = max(r[0] + r[2] for r in layout.values()) - x0
    bh = max(r[1] + r[3] for r in layout.values()) - y0
    k = max(bw / src_w, bh / src_h)              # desk units per source pixel
    ox = (bw - src_w * k) / 2
    oy = (bh - src_h * k) / 2
    return {sid: ((x - x0 - ox) / k, (y - y0 - oy) / k,
                  (x + w - x0 - ox) / k, (y + h - y0 - oy) / k)
            for sid, (x, y, w, h) in layout.items()}


def plan(screens: list[dict], art_w: int, art_h: int, target: str) -> list[dict]:
    """What would be set where: `[{screen, box, upscale, soft}]`.

    `target` is a screen id, or "span" for one picture across every screen."""
    if target == "span":
        boxes = span_crops(screens, art_w, art_h)
        picked = screens
    else:
        picked = [s for s in screens if s["id"] == target]
        if not picked:
            raise WallpaperError("That screen isn't connected any more — "
                                 "open the picker again to see your screens.")
        boxes = {target: cover_crop(art_w, art_h, picked[0]["w"], picked[0]["h"])}
    out = []
    for s in picked:
        box = boxes[s["id"]]
        up = enlargement(box, s["w"])
        out.append({"screen": s, "box": box, "upscale": round(up, 2),
                    "soft": up > SOFT_AT})
    return out


# ------------------------------------------------------------- the picture --

def art_for(game: dict, settings: dict, media_dir: Path) -> Path | None:
    """The picture a game's wallpaper is made from, or None.

    The same order the game page's banner uses (`game-art.js`, surface `hero`):
    the picture the user chose for that page, then the wide background, then the
    cover. A remote (https) choice is skipped — the wallpaper is made from what
    is on disk — and nothing outside `media/` is ever read."""
    root = Path(media_dir).resolve()
    chosen = ((settings.get("game_art") or {}).get(str(game.get("id"))) or {})
    for rel in (chosen.get("hero") if isinstance(chosen, dict) else None,
                game.get("background_path"), game.get("cover_path")):
        rel = str(rel or "").strip()
        if not rel or rel.lower().startswith(("http://", "https://")):
            continue
        try:
            p = (root / rel.replace("\\", "/").lstrip("/")).resolve()
            p.relative_to(root)
        except (OSError, ValueError):
            continue
        if p.is_file():
            return p
    return None


def art_size(path: Path) -> tuple[int, int]:
    from PIL import Image
    try:
        with Image.open(path) as im:
            return im.size
    except (OSError, Image.DecompressionBombError) as exc:
        raise WallpaperError("orbit couldn't read this game's picture. Try "
                             "Refresh metadata from the ⋯ menu.") from exc


def render(src: Path, box, size: tuple[int, int], dest: Path,
           logo: Path | None = None) -> Path:
    """Cut `box` out of `src`, resize it to `size` and write a finished JPEG.
    With `logo`, the game's logo is laid on it (`_lay_logo`).

    One high-quality resample straight from the source box (Lanczos; Pillow
    premultiplies alpha while it resamples). Transparency is pasted onto the
    backdrop with the picture's own alpha as the mask — never flattened to
    black. Written beside `dest` and moved into place, so Windows can never be
    handed half a file."""
    from PIL import Image

    from app import atomic
    import io
    try:
        with Image.open(src) as im:
            alpha = (im.mode in ("RGBA", "LA")
                     or (im.mode == "P" and "transparency" in im.info))
            im = im.convert("RGBA" if alpha else "RGB")
            piece = im.resize(size, Image.LANCZOS, box=tuple(box))
    except (OSError, Image.DecompressionBombError) as exc:
        raise WallpaperError("orbit couldn't read this game's picture. Try "
                             "Refresh metadata from the ⋯ menu.") from exc
    if piece.mode == "RGBA":
        canvas = Image.new("RGB", size, BACKDROP)
        canvas.paste(piece, (0, 0), piece)       # its own alpha as the mask
        piece = canvas
    if logo is not None:
        _lay_logo(piece, logo)
    buf = io.BytesIO()
    # 95 with full-resolution colour: Windows re-encodes a wallpaper once
    # more on its side, so start from as little loss as is sensible.
    piece.save(buf, "JPEG", quality=95, subsampling=0)
    dest.parent.mkdir(parents=True, exist_ok=True)
    atomic.write_bytes(dest, buf.getvalue())
    return dest


def _lay_logo(canvas, logo: Path) -> None:
    """Paste a game's logo onto a finished screen, bottom left, as the approved
    mockup placed it. Opened RGBA and pasted with ITS OWN alpha as the mask
    (every logo is a transparent PNG, and flattening one paints a
    black box over the banner). A logo that can't be read is left off — the
    wallpaper is still worth having without it."""
    from PIL import Image
    try:
        with Image.open(logo) as im:
            mark = im.convert("RGBA")
    except (OSError, Image.DecompressionBombError):
        logger.warning("wallpaper: the logo %s couldn't be read", logo)
        return
    W, H = canvas.size
    k = min(W * LOGO_MAX_W / mark.width, H * LOGO_MAX_H / mark.height,
            LOGO_MAX_ENLARGE)
    mark = mark.resize((max(1, round(mark.width * k)),
                        max(1, round(mark.height * k))), Image.LANCZOS)
    x = round(W * LOGO_LEFT)
    y = round(H * (1 - LOGO_BOTTOM)) - mark.height
    canvas.paste(mark, (x, y), mark)             # its own alpha as the mask


def _file_for(folder: Path, game_id: int, src: Path, box, size,
              logo: Path | None = None) -> Path:
    """One name per (picture, cut, size, logo): setting the same thing twice
    reuses the file, and a changed picture gets a NEW path — Windows ignores a
    SetWallpaper to the path it already shows, even if the file changed."""
    st = src.stat()
    key = f"{src}|{st.st_mtime_ns}|{st.st_size}|{[round(v, 3) for v in box]}|{size}"
    if logo is not None:
        try:
            ls = logo.stat()
            key += f"|{logo}|{ls.st_mtime_ns}|{ls.st_size}"
        except OSError:
            key += f"|{logo}"
    return folder / f"{game_id}-{hashlib.sha1(key.encode()).hexdigest()[:12]}.jpg"


FILE_NAME = re.compile(r"^(\d+)-[0-9a-f]{12}\.jpg$")


def made_by_orbit(data_dir: Path, path: str) -> tuple[int, str] | None:
    """`(game id, file name)` when `path` — what Windows says a screen shows —
    is one of orbit's own finished files, else None (the user's own picture, a
    colour, a slideshow). The id is the one `_file_for` wrote into the name;
    the room uses it to say what is on each screen right now."""
    if not path:
        return None
    try:
        p = Path(path).resolve()
        if p.parent != (Path(data_dir) / FOLDER).resolve():
            return None
    except (OSError, ValueError):
        return None
    m = FILE_NAME.match(p.name)
    return (int(m.group(1)), p.name) if m and p.is_file() else None


def _prune(folder: Path, keep: set[Path]) -> None:
    """Old finished files go, newest KEEP stay — and anything a screen is
    showing right now stays whatever its age, because Windows reads the file
    again at the next sign-in or display change."""
    try:
        files = sorted(folder.glob("*.jpg"), key=lambda p: p.stat().st_mtime,
                       reverse=True)
    except OSError:
        return
    keep = {p.resolve() for p in keep}
    for p in files[KEEP:]:
        if p.resolve() not in keep:
            try:
                p.unlink()
            except OSError:
                logger.debug("wallpaper prune: %s is in use", p)


def apply(desktop, data_dir: Path, game_id: int, src: Path, target: str,
          logo: Path | None = None) -> dict:
    """Make the finished picture(s) and put them on the desktop. With `logo`,
    the game's logo is laid on the MAIN screen's picture (r25-wp-nowplaying).

    Returns `{"set": [{id, name, upscale, soft}], "previous": {id: path}}` —
    `previous` is what each touched screen showed before, for Undo (and for a
    rotation that has to put the user's own wallpaper back when it is switched
    off). All files are made BEFORE anything is set, and if Windows refuses a
    screen halfway, the screens already changed are put back: the user gets the
    old desk or the new one, not a mix and an error."""
    with _LOCK:
        screens = desktop.screens()
        if not screens:
            raise WallpaperError("orbit can't see any screens right now.")
        aw, ah = art_size(src)
        steps = plan(screens, aw, ah, target)
        folder = Path(data_dir) / FOLDER
        main = next((s for s in screens if s.get("primary")), screens[0])["id"]
        for st in steps:
            s = st["screen"]
            badge = logo if s["id"] == main else None
            dest = _file_for(folder, game_id, src, st["box"], (s["w"], s["h"]),
                             badge)
            if not dest.is_file():
                render(src, st["box"], (s["w"], s["h"]), dest, logo=badge)
            st["file"] = dest
        previous = {st["screen"]["id"]: desktop.current(st["screen"]["id"])
                    for st in steps}
        done = []
        try:
            for st in steps:
                desktop.set(st["screen"]["id"], str(st["file"]))
                done.append(st["screen"]["id"])
        except Exception as exc:
            for sid in done:
                try:
                    if previous.get(sid):
                        desktop.set(sid, previous[sid])
                except Exception:
                    logger.exception("could not put the old wallpaper back")
            logger.exception("setting the wallpaper failed")
            raise WallpaperError("Windows didn't accept the new wallpaper, so "
                                 "your desktop was left as it was.") from exc
        in_use = {st["file"] for st in steps}
        for s in screens:
            try:
                cur = desktop.current(s["id"])
            except Exception:
                cur = ""
            if cur:
                in_use.add(Path(cur))
        _prune(folder, in_use)
        return {"set": [{"id": st["screen"]["id"], "name": st["screen"]["name"],
                         "upscale": st["upscale"], "soft": st["soft"]}
                        for st in steps],
                "previous": previous}


def restore(desktop, previous: dict) -> list[str]:
    """Put back what `apply` recorded. A screen that showed no picture before
    (a solid colour, or Windows' own slideshow) is left as it is now — there
    is no file to put back, and guessing would be worse. Returns the ids put
    back."""
    with _LOCK:
        live = {s["id"] for s in desktop.screens()}
        back = []
        for sid, path in (previous or {}).items():
            if sid in live and path and Path(path).is_file():
                desktop.set(sid, path)
                back.append(sid)
        return back


# ---------------------------------------------------------------- Windows ---

class WindowsDesktop:
    """The real desktop, through IDesktopWallpaper. Every call is short-lived:
    COM is initialised on the calling thread, used, and released, because the
    server answers each request on whichever waitress thread is free."""

    def screens(self) -> list[dict]:
        """Every active screen: `{id, name, x, y, w, h, scale, primary}`, the
        rectangle in real pixels of the virtual desktop. Read with this thread
        made per-monitor DPI aware, or Windows would hand back the 4K screen
        shrunk to whatever DPI the process was started at."""
        try:
            with _Com() as wp, _PerMonitorDpi():
                names = _friendly_names()
                out = []
                for i in range(wp.count()):
                    mid = wp.path_at(i)
                    rect = wp.rect(mid)
                    if rect is None:
                        continue                      # attached but not on
                    x, y, r, b = rect
                    out.append({"id": mid, "x": x, "y": y, "w": r - x, "h": b - y,
                                "scale": _scale_at(rect),
                                "primary": x == 0 and y == 0,
                                "name": names.get(mid.lower()) or ""})
        except OSError as exc:
            logger.exception("reading the screens failed")
            raise WallpaperError("orbit couldn't ask Windows about your "
                                 "screens.") from exc
        out.sort(key=lambda s: (s["x"], s["y"]))         # left to right
        for n, s in enumerate(out, 1):
            s["name"] = s["name"] or f"Screen {n}"
        return out

    def current(self, monitor_id: str) -> str:
        with _Com() as wp:
            return wp.get(monitor_id)

    def set(self, monitor_id: str, path: str) -> None:
        with _Com() as wp:
            wp.set_position(DWPOS_FILL)
            wp.set(monitor_id, path)


class _Com:
    """IDesktopWallpaper over plain ctypes (comtypes is not a dependency)."""

    def __enter__(self):
        import ctypes
        from ctypes import wintypes
        self.ct, self.wt = ctypes, wintypes
        ole = ctypes.OleDLL("ole32")
        self._ole = ole
        hr = ctypes.windll.ole32.CoInitializeEx(None, 2)   # apartment-threaded
        self._uninit = hr in (0, 1)       # S_OK / S_FALSE; else another mode
        clsid = _guid("{C2CF3110-460E-4FC1-B9D0-8A1C0C9CC4BD}")
        iid = _guid("{B92B56A9-8B55-4E14-9A89-0199BBB6F93B}")
        self.p = ctypes.c_void_p()
        try:
            ole.CoCreateInstance(ctypes.byref(clsid), None, 0x17,  # CLSCTX_ALL
                                 ctypes.byref(iid), ctypes.byref(self.p))
        except OSError:
            if self._uninit:
                ctypes.windll.ole32.CoUninitialize()
            raise
        return self

    def __exit__(self, *exc):
        self._fn(2, self.ct.c_ulong)()                    # Release
        if self._uninit:
            self.ct.windll.ole32.CoUninitialize()

    def _fn(self, index, restype, *argtypes):
        ct = self.ct
        vtbl = ct.cast(self.p, ct.POINTER(ct.POINTER(ct.c_void_p))).contents
        proto = ct.WINFUNCTYPE(restype, ct.c_void_p, *argtypes)
        f = proto(vtbl[index])
        return lambda *a: f(self.p, *a)

    def _out_str(self, index, *args, argtypes=()):
        ct = self.ct
        out = ct.c_wchar_p()
        self._fn(index, ct.HRESULT, *argtypes, ct.POINTER(ct.c_wchar_p))(
            *args, ct.byref(out))
        try:
            return out.value or ""
        finally:
            ct.windll.ole32.CoTaskMemFree(out)

    def set(self, mid, path):
        ct = self.ct
        self._fn(3, ct.HRESULT, ct.c_wchar_p, ct.c_wchar_p)(mid, path)

    def get(self, mid):
        try:
            return self._out_str(4, mid, argtypes=(self.ct.c_wchar_p,))
        except OSError:
            return ""                     # no picture (colour or slideshow)

    def path_at(self, i):
        return self._out_str(5, i, argtypes=(self.ct.c_uint,))

    def count(self):
        ct = self.ct
        n = ct.c_uint()
        self._fn(6, ct.HRESULT, ct.POINTER(ct.c_uint))(ct.byref(n))
        return n.value

    def rect(self, mid):
        ct = self.ct
        r = self.wt.RECT()
        try:
            hr = self._fn(7, ct.c_long, ct.c_wchar_p, ct.POINTER(self.wt.RECT))(
                mid, ct.byref(r))
        except OSError:
            return None
        if hr != 0 or r.right <= r.left or r.bottom <= r.top:
            return None                   # S_FALSE = known but not active
        return (r.left, r.top, r.right, r.bottom)

    def set_position(self, pos):
        ct = self.ct
        self._fn(10, ct.HRESULT, ct.c_int)(pos)


def _guid(text: str):
    import ctypes

    class GUID(ctypes.Structure):
        _fields_ = [("a", ctypes.c_ulong), ("b", ctypes.c_ushort),
                    ("c", ctypes.c_ushort), ("d", ctypes.c_ubyte * 8)]
    g = GUID()
    ctypes.OleDLL("ole32").CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
    return g


class _PerMonitorDpi:
    """Make THIS thread per-monitor DPI aware (v2) for the duration, then put
    it back — the window's own awareness is pywebview's business."""

    def __enter__(self):
        import ctypes
        self._old = None
        try:
            u = ctypes.windll.user32
            u.SetThreadDpiAwarenessContext.restype = ctypes.c_void_p
            u.SetThreadDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        except AttributeError:            # before Windows 10 1607: carry on
            return self
        self._u = u
        self._old = u.SetThreadDpiAwarenessContext(ctypes.c_void_p(-4))
        return self

    def __exit__(self, *exc):
        if self._old:
            self._u.SetThreadDpiAwarenessContext(self._old)


def _scale_at(rect) -> float:
    """Windows' scaling for the screen under `rect` (1.5 for 150%)."""
    import ctypes
    from ctypes import wintypes
    try:
        r = wintypes.RECT(*rect)
        user32 = ctypes.windll.user32
        user32.MonitorFromRect.restype = ctypes.c_void_p
        hmon = user32.MonitorFromRect(ctypes.byref(r), 2)   # nearest
        dx, dy = ctypes.c_uint(), ctypes.c_uint()
        ctypes.windll.shcore.GetDpiForMonitor(ctypes.c_void_p(hmon), 0,
                                              ctypes.byref(dx), ctypes.byref(dy))
        return round(dx.value / 96, 2) if dx.value else 1.0
    except (OSError, AttributeError):
        return 1.0


def _friendly_names() -> dict[str, str]:
    """`{monitor device path (lower): "ACME 27Q OLED"}` from the display
    configuration — the device path is the same string IDesktopWallpaper uses
    as a monitor id. Empty on any failure: a name is a nicety, "Screen 1" is
    an honest fallback."""
    import ctypes
    from ctypes import wintypes

    class LUID(ctypes.Structure):
        _fields_ = [("lo", wintypes.DWORD), ("hi", wintypes.LONG)]

    class PATH(ctypes.Structure):        # DISPLAYCONFIG_PATH_INFO, 72 bytes
        _fields_ = [("src", ctypes.c_byte * 20), ("adapter", LUID),
                    ("target", ctypes.c_uint32), ("rest", ctypes.c_byte * 36),
                    ("flags", ctypes.c_uint32)]

    class NAME(ctypes.Structure):        # DISPLAYCONFIG_TARGET_DEVICE_NAME
        _fields_ = [("type", ctypes.c_uint32), ("size", ctypes.c_uint32),
                    ("adapter", LUID), ("id", ctypes.c_uint32),
                    ("flags", ctypes.c_uint32), ("tech", ctypes.c_uint32),
                    ("mfg", ctypes.c_uint16), ("product", ctypes.c_uint16),
                    ("connector", ctypes.c_uint32),
                    ("friendly", ctypes.c_wchar * 64), ("path", ctypes.c_wchar * 128)]
    try:
        user32 = ctypes.windll.user32
        np_, nm = ctypes.c_uint32(), ctypes.c_uint32()
        QDC_ONLY_ACTIVE_PATHS = 2
        if user32.GetDisplayConfigBufferSizes(QDC_ONLY_ACTIVE_PATHS,
                                              ctypes.byref(np_), ctypes.byref(nm)):
            return {}
        paths = (PATH * np_.value)()
        modes = (ctypes.c_byte * (64 * max(1, nm.value)))()
        if user32.QueryDisplayConfig(QDC_ONLY_ACTIVE_PATHS, ctypes.byref(np_), paths,
                                     ctypes.byref(nm), modes, None):
            return {}
        out = {}
        for p in paths[:np_.value]:
            n = NAME(type=2, size=ctypes.sizeof(NAME), adapter=p.adapter, id=p.target)
            if user32.DisplayConfigGetDeviceInfo(ctypes.byref(n)) == 0 and n.friendly:
                out[n.path.lower()] = n.friendly
        return out
    except (OSError, AttributeError, ValueError):
        return {}
