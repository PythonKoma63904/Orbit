"""Draw orbit's app icon from the one logo drawing.

The numbers are NOT here: they are `ICON` in app/web/js/orbit-mark.js (strict
JSON, read straight out of the file), so the sidebar's mark and the icon have
one source. Writes, into app/web/:

    favicon.svg   the full drawing, for the browser tab
    favicon.png   256 px, the full drawing
    favicon.ico   16 24 32 48 64 128 256 — the tray, the taskbar, the exe
                  (orbit.spec) and the installer (orbit.iss SetupIconFile).
                  16 and 24 px are the simplified drawing (one ring, one
                  planet, the core), 32 px the heavier-lined one.

Run:  .\\.venv\\Scripts\\python tools\\make_app_icon.py
tests/test_orbit_mark.py fails if the files on disk are not what this writes.
"""
from __future__ import annotations

import io
import json
import math
import re
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web"
ICO_SIZES = (16, 24, 32, 48, 64, 128, 256)
MASTER = 1024                                 # drawn this big, then shrunk


def load_icon() -> dict:
    """`ICON` out of orbit-mark.js — the one copy of the numbers."""
    text = (WEB / "js" / "orbit-mark.js").read_text(encoding="utf-8")
    m = re.search(r"export const ICON = /\* json \*/ (\{.*?\n\});", text, re.S)
    if not m:
        raise SystemExit("orbit-mark.js has no `export const ICON = /* json */ {…};`")
    return json.loads(m.group(1))


def level(px: int) -> str:
    """The same rule as orbit-mark.js `iconLevel`."""
    return "tiny" if px <= 24 else "mid" if px <= 32 else "full"


def _f(v: float) -> str:
    return f"{round(v, 2):g}"


def _on_orbit(ring: dict, tilt: float, deg: float) -> tuple[float, float]:
    x, y = ring["rx"] * math.cos(math.radians(deg)), ring["ry"] * math.sin(math.radians(deg))
    t = math.radians(tilt)
    return 32 + x * math.cos(t) - y * math.sin(t), 32 + x * math.sin(t) + y * math.cos(t)


def _far(deg: float) -> bool:
    """The upper half of a ring is the far side (the drawing's `front`)."""
    return math.sin(math.radians(deg)) <= 0


# ---------------------------------------------------------------- svg ----

def svg(icon: dict, lv: str = "full") -> str:
    tile, d = icon["tile"], icon[lv]
    x, y, s, r = tile["x"], tile["y"], tile["size"], tile["radius"]
    sh = tile["shine"]
    stops = "".join(f'<stop offset="{o:g}" stop-color="{c}"/>' for o, c in tile["stops"])
    out = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 64 64">',
           "  <!-- tools/make_app_icon.py writes this from orbit-mark.js ICON; never hand-edit -->",
           "  <defs>",
           f'    <linearGradient id="oTile" x1="0" y1="0" x2="1" y2="1">{stops}</linearGradient>',
           f'    <radialGradient id="oShine" cx="{sh["cx"]:g}" cy="{sh["cy"]:g}" r="{sh["r"]:g}">'
           f'<stop offset="0" stop-color="#ffffff" stop-opacity="{sh["opacity"]:g}"/>'
           f'<stop offset="{sh["fade"]:g}" stop-color="#ffffff" stop-opacity="0"/></radialGradient>',
           "  </defs>",
           f'  <rect x="{x}" y="{y}" width="{s}" height="{s}" rx="{r}" fill="url(#oTile)"/>',
           f'  <rect x="{x}" y="{y}" width="{s}" height="{s}" rx="{r}" fill="url(#oShine)"/>']

    def halves(side: str) -> str:
        paths = []
        for ring in d["rings"]:
            a, b = (32 - ring["rx"], 32 + ring["rx"]) if side == "far" else (32 + ring["rx"], 32 - ring["rx"])
            paths.append(f'<path d="M{_f(a)} 32A{ring["rx"]:g} {ring["ry"]:g} 0 0 1 {_f(b)} 32" fill="none" '
                         f'stroke="#ffffff" stroke-width="{ring["w"]:g}" stroke-opacity="{ring[side]:g}"/>')
        return f'  <g transform="rotate({d["tilt"]:g} 32 32)">{"".join(paths)}</g>'

    def planets(far: bool) -> list[str]:
        res = []
        for p in d["planets"]:
            if _far(p["a0"]) != far:
                continue
            px, py = _on_orbit(d["rings"][p["ring"]], d["tilt"], p["a0"])
            res.append(f'  <circle cx="{_f(px)}" cy="{_f(py)}" r="{p["r"]:g}" fill="{p["fill"]}"/>')
        return res

    out.append(halves("far"))
    out += planets(True)
    out.append(f'  <circle cx="32" cy="32" r="{d["core"]:g}" fill="#ffffff"/>')
    out.append(halves("near"))
    out += planets(False)
    out.append("</svg>")
    return "\n".join(out) + "\n"


# ---------------------------------------------------------------- png ----

def _hex(c: str) -> np.ndarray:
    return np.array([int(c[i:i + 2], 16) for i in (1, 3, 5)], dtype=np.float64)


def _over(canvas: np.ndarray, rgb, alpha: np.ndarray) -> None:
    """Paint `rgb` at `alpha` (0..1 per pixel) over a premultiplied-free RGBA float canvas."""
    a = alpha[..., None]
    src = np.broadcast_to(np.asarray(rgb, dtype=np.float64), canvas[..., :3].shape)
    out_a = a + canvas[..., 3:] * (1 - a)
    safe = np.where(out_a > 0, out_a, 1)
    canvas[..., :3] = (src * a + canvas[..., :3] * canvas[..., 3:] * (1 - a)) / safe
    canvas[..., 3:] = out_a


def _mask(draw_fn) -> np.ndarray:
    m = Image.new("L", (MASTER, MASTER), 0)
    draw_fn(ImageDraw.Draw(m))
    return np.asarray(m, dtype=np.float64) / 255


def master(icon: dict, lv: str) -> Image.Image:
    """The icon at MASTER px, drawn with the same paint order as the svg."""
    k = MASTER / 64
    tile, d = icon["tile"], icon[lv]
    canvas = np.zeros((MASTER, MASTER, 4))
    yy, xx = (np.mgrid[0:MASTER, 0:MASTER] + 0.5) / k          # in icon units
    x0, s = tile["x"], tile["size"]
    # the tile: a diagonal gradient across its own box, then the shine
    t = np.clip(((xx - x0) + (yy - x0)) / (2 * s), 0, 1)
    rgb = np.zeros((MASTER, MASTER, 3))
    stops = tile["stops"]
    for (o1, c1), (o2, c2) in zip(stops, stops[1:]):
        seg = (t >= o1) & (t <= o2)
        f = ((t - o1) / (o2 - o1))[..., None]
        rgb = np.where(seg[..., None], _hex(c1) * (1 - f) + _hex(c2) * f, rgb)
    box = _mask(lambda g: g.rounded_rectangle(
        [x0 * k, x0 * k, (x0 + s) * k - 1, (x0 + s) * k - 1], radius=tile["radius"] * k, fill=255))
    _over(canvas, rgb, box)
    sh = tile["shine"]
    dist = np.hypot(xx - (x0 + sh["cx"] * s), yy - (x0 + sh["cy"] * s)) / (sh["r"] * s)
    _over(canvas, (255, 255, 255), box * sh["opacity"] * np.clip(1 - dist / sh["fade"], 0, 1))

    def half(ring: dict, side: str) -> np.ndarray:
        """One ring half as a filled band (the curve offset by ± half the
        stroke along its normal) — a wide polyline leaves ticks at every joint."""
        lo, hi = (179, 361) if side == "far" else (-1, 181)        # 1° of overlap
        tt, hw = math.radians(d["tilt"]), ring["w"] / 2
        inner, outer = [], []
        for i in range(721):
            a = math.radians(lo + (hi - lo) * i / 720)
            x, y = ring["rx"] * math.cos(a), ring["ry"] * math.sin(a)
            nx, ny = ring["ry"] * math.cos(a), ring["rx"] * math.sin(a)   # the ellipse's normal
            nl = math.hypot(nx, ny)
            for sign, out in ((1, outer), (-1, inner)):
                px, py = x + sign * hw * nx / nl, y + sign * hw * ny / nl
                out.append(((32 + px * math.cos(tt) - py * math.sin(tt)) * k,
                            (32 + px * math.sin(tt) + py * math.cos(tt)) * k))
        return _mask(lambda g: g.polygon(outer + inner[::-1], fill=255))

    def dot(cx: float, cy: float, r: float) -> np.ndarray:
        return _mask(lambda g: g.ellipse([(cx - r) * k, (cy - r) * k, (cx + r) * k, (cy + r) * k], fill=255))

    def planets(far: bool) -> None:
        for p in d["planets"]:
            if _far(p["a0"]) == far:
                px, py = _on_orbit(d["rings"][p["ring"]], d["tilt"], p["a0"])
                _over(canvas, _hex(p["fill"]), dot(px, py, p["r"]))

    for ring in d["rings"]:
        _over(canvas, (255, 255, 255), half(ring, "far") * ring["far"])
    planets(True)
    _over(canvas, (255, 255, 255), dot(32, 32, d["core"]))
    for ring in d["rings"]:
        _over(canvas, (255, 255, 255), half(ring, "near") * ring["near"])
    planets(False)
    return Image.fromarray(np.clip(canvas * [1, 1, 1, 255], 0, 255).round().astype(np.uint8), "RGBA")


def render(icon: dict, px: int, masters: dict | None = None) -> Image.Image:
    masters = masters if masters is not None else {}
    lv = level(px)
    if lv not in masters:
        masters[lv] = master(icon, lv)
    return masters[lv].resize((px, px), Image.LANCZOS)


def build(icon: dict | None = None) -> dict[str, bytes]:
    """Every icon file's bytes, by name — written by main(), compared by the test."""
    icon = icon or load_icon()
    masters: dict = {}
    frames = [render(icon, px, masters) for px in ICO_SIZES]
    png, ico = io.BytesIO(), io.BytesIO()
    frames[-1].save(png, "PNG", optimize=True)
    frames[-1].save(ico, "ICO", sizes=[(p, p) for p in ICO_SIZES], append_images=frames[:-1])
    return {"favicon.svg": svg(icon).encode("utf-8"),
            "favicon.png": png.getvalue(), "favicon.ico": ico.getvalue()}


def main() -> int:
    for name, data in build().items():
        (WEB / name).write_bytes(data)
        print(f"wrote app/web/{name} ({len(data):,} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
