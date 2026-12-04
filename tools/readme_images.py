"""Render the README's own pictures (docs/readme/*.png) in orbit's look.

Each picture is a small HTML page built from orbit's real tokens
(`app/web/css/surfaces/tokens-and-base.css`), its bundled fonts
(`app/web/fonts/`), its Lucide icons (`app/web/js/icons.js`) and its launcher
marks (`app/web/js/brands.js`), photographed by headless Edge through
`tests/cdp_driver.py` at 2x so they stay sharp on a high-DPI screen.

    .\\.venv\\Scripts\\python tools\\readme_images.py            # all of them
    .\\.venv\\Scripts\\python tools\\readme_images.py stores     # one of them

PNG on purpose: an SVG's text is drawn in whatever font the viewer has.
"""
from __future__ import annotations

import base64
import pathlib
import re
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web"
OUT = ROOT / "docs" / "readme"
sys.path.insert(0, str(ROOT / "tests"))

from cdp_driver import Browser  # noqa: E402
from PIL import Image  # noqa: E402


# ---- orbit's own parts ------------------------------------------------------

def _font(name: str) -> str:
    data = (WEB / "fonts" / name).read_bytes()
    return "data:font/woff2;base64," + base64.b64encode(data).decode()


FONTS = "".join(
    f'@font-face{{font-family:"{fam}";font-weight:{w};'
    f'src:url("{_font(f)}") format("woff2");}}'
    for fam, w, f in [
        ("Inter", 400, "Inter-Regular.woff2"),
        ("Inter", 500, "Inter-Medium.woff2"),
        ("Inter", 600, "Inter-SemiBold.woff2"),
        ("Space Grotesk", 500, "SpaceGrotesk-Medium.woff2"),
        ("Space Grotesk", 700, "SpaceGrotesk-Bold.woff2"),
    ])


def _paths(js: str) -> dict[str, str]:
    """`name: '<svg body>'` / `name: "path data"` pairs from a PATHS table."""
    src = (WEB / "js" / js).read_text(encoding="utf-8")
    table = src[src.index("const PATHS = {"):]
    table = table[:table.index("\n};")]
    return {m[0]: m[2] for m in
            re.findall(r"^\s+(\w+):\s*(['\"])(.*?)\2,?\s*$", table, re.M)}


ICONS = _paths("icons.js")
BRANDS = _paths("brands.js")
BRAND_BG = {"steam": "#1b2838", "epic": "#2a2a2a", "gog": "#7d3cff",
            "xbox": "#107c10", "battlenet": "#0e6fc4", "ubisoft": "#1b1d22"}
STORES = [("steam", "Steam"), ("epic", "Epic Games"), ("gog", "GOG"),
          ("xbox", "Xbox / Microsoft Store"), ("ubisoft", "Ubisoft Connect"),
          ("battlenet", "Battle.net")]


def icon(name: str, size: int = 24, color: str = "currentColor",
         stroke: float = 2) -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" '
            f'fill="none" stroke="{color}" stroke-width="{stroke}" '
            f'stroke-linecap="round" stroke-linejoin="round">'
            f'{ICONS[name]}</svg>')


def brand(name: str, size: int = 26, color: str = "#fff") -> str:
    return (f'<svg width="{size}" height="{size}" viewBox="0 0 24 24" '
            f'fill="{color}"><path d="{BRANDS[name]}"/></svg>')


def mark(size: int, ring: str = "#9d7ff0", planet: str = "#c5b5ef",
         planet_in: str = "#b09bec", core: str = "#8c6bdf") -> str:
    """The sidebar's orbit mark (index.html #brand-logo), planets stopped."""
    return f'''<svg width="{size}" height="{size}" viewBox="0 0 80 80" fill="none">
  <g transform="rotate(18 40 40)">
    <ellipse cx="40" cy="40" rx="32" ry="11" stroke="{ring}" stroke-width="3" opacity=".55"/>
    <ellipse cx="40" cy="40" rx="19" ry="7" stroke="{ring}" stroke-width="3" opacity=".8"/>
    <circle cx="67.7" cy="45.5" r="5.5" fill="{planet}"/>
    <circle cx="22.1" cy="37.6" r="4.3" fill="{planet_in}"/>
  </g>
  <circle cx="40" cy="40" r="5" fill="{core}"/>
</svg>'''


APP_ICON = (WEB / "favicon.svg").read_text(encoding="utf-8")

BASE_CSS = FONTS + """
:root{--bg:#131417;--panel:#17181c;--inset:#0e0f12;--s1:#1b1d24;
  --text:#ececed;--dim:#9a9da6;--faint:#6d7079;--accent:#8c6bdf;
  --accent-hover:#9d7ff0;--gold:#e7b04b;--teal:#5eead4;
  --line:rgba(255,255,255,.08);--line-strong:rgba(255,255,255,.16)}
*{box-sizing:border-box;margin:0}
html,body{background:transparent}
body{font-family:"Inter","Segoe UI",sans-serif;color:var(--text);
  -webkit-font-smoothing:antialiased;padding:24px;display:inline-block}
.shot{position:relative}
.card{border-radius:22px;overflow:hidden;position:relative;
  background:
    radial-gradient(125% 80% at 82% -12%,#1f2030 0%,transparent 58%),
    radial-gradient(110% 75% at -5% 2%,#1c1d29 0%,transparent 52%),
    linear-gradient(180deg,#16171d 0%,#101117 100%);
  box-shadow:inset 0 0 0 1px rgba(255,255,255,.09),
             inset 0 1px 0 rgba(255,255,255,.10)}
.kicker{display:inline-flex;align-items:center;gap:12px;font:700 13px "Inter";
  letter-spacing:.26em;text-transform:uppercase;color:var(--accent-hover)}
.kicker .rule{width:44px;height:2px;border-radius:2px;
  background:linear-gradient(90deg,var(--accent-hover),transparent)}
.display{font-family:"Space Grotesk";font-weight:700;letter-spacing:-.03em;
  line-height:1;
  background:linear-gradient(96deg,#fff 0%,#d9ccff 32%,var(--accent-hover) 74%,var(--gold) 122%);
  -webkit-background-clip:text;background-clip:text;-webkit-text-fill-color:transparent}
"""


def page(body: str, css: str = "") -> str:
    return (f'<!doctype html><html><head><meta charset="utf-8">'
            f'<style>{BASE_CSS}{css}</style></head>'
            f'<body><div class="shot">{body}</div></body></html>')


# ---- the pictures -----------------------------------------------------------

def wordmark(light: bool) -> str:
    """The lockup for the top of the page; one copy per GitHub theme."""
    text = "#15161b" if light else None
    grad = ("linear-gradient(96deg,#15161b 0%,#2b2440 38%,#6d4fd0 78%,#b7801d 125%)"
            if light else None)
    css = """
.lock{display:flex;align-items:center;gap:30px;padding:10px 26px 10px 6px}
.lock .word{font-size:150px;padding-bottom:.08em}
.lock .tag{display:flex;margin-top:-14px;margin-left:8px}
"""
    if light:
        css += f""".lock .display{{background:{grad};-webkit-background-clip:text;
  background-clip:text}} .kicker{{color:#6d4fd0}}
  .kicker .rule{{background:linear-gradient(90deg,#6d4fd0,transparent)}}"""
    m = (mark(190, ring="#6d4fd0", planet="#8c6bdf", planet_in="#a58be8",
              core="#5b3fc0") if light else mark(190))
    glow = ("" if light else
            "filter:drop-shadow(0 6px 26px rgba(140,107,223,.45));")
    return page(f'''<div class="lock">
  <div style="{glow}">{m}</div>
  <div><div class="display word">orbit</div>
  <div class="kicker tag"><span class="rule"></span>Universal game launcher
  &nbsp;·&nbsp; Windows 10 / 11</div></div>
</div>''', css + (f"body{{color:{text}}}" if text else ""))


def stores() -> str:
    tiles = "".join(f'''<div class="st">
  <div class="tile" style="background:{BRAND_BG[k]}">{brand(k, 30)}</div>
  <div class="nm">{label}</div></div>''' for k, label in STORES)
    css = """
.card{width:960px;padding:28px 32px 30px}
.row{display:flex;align-items:flex-start;justify-content:space-between;margin-top:22px;padding:0 2px}
.st{display:flex;flex-direction:column;align-items:center;gap:12px;white-space:nowrap}
.tile{width:66px;height:66px;border-radius:18px;display:grid;place-items:center;
  box-shadow:inset 0 0 0 1px rgba(255,255,255,.12),0 10px 26px -12px rgba(0,0,0,.9)}
.nm{font:500 15px "Inter";color:var(--text);text-align:center;line-height:1.3}
.plus{align-self:flex-start;margin-top:13px;font:500 34px "Space Grotesk";color:var(--faint)}
.mine .tile{background:linear-gradient(140deg,#a78bfa,#7c3aed 55%,#5b21b6)}
.mine .sub{font:400 13.5px "Inter";color:var(--dim);margin-top:-6px;text-align:center}
"""
    folder = f'''<div class="st mine">
  <div class="tile">{icon("folder", 30, "#fff", 2)}</div>
  <div class="nm">Any game folder</div>
  <div class="sub">EA app, Riot, DRM-free</div></div>'''
    return page(f'''<div class="card">
  <div class="kicker"><span class="rule"></span>Finds your games on</div>
  <div class="row">{tiles}<div class="plus">+</div>{folder}</div>
</div>''', css)


def glance() -> str:
    facts = [   # plain facts only: "no telemetry" / "no admin" read as desperate
        ("layers", "Every launcher, one wall", "Six stores and your own folders"),
        ("key", "One free key is enough", "IGDB or SteamGridDB"),
        ("gamepad", "Pick up a controller", "Xbox and PlayStation pads"),
        ("heart", "Free and open source", "GPL-3.0"),
    ]
    cells = "".join(f'''<div class="f">
  <div class="ic">{icon(i, 24, "#c9b8ff", 2)}</div>
  <div><div class="t">{t}</div><div class="s">{s}</div></div></div>'''
                    for i, t, s in facts)
    css = """
.row{display:grid;grid-template-columns:473px 473px;gap:14px;width:960px}
.f{display:flex;align-items:center;gap:14px;padding:18px 18px;
  border-radius:18px;background:linear-gradient(180deg,#1b1c23,#141519);
  box-shadow:inset 0 0 0 1px rgba(255,255,255,.08),inset 0 1px 0 rgba(255,255,255,.08)}
.ic{width:46px;height:46px;flex:none;border-radius:14px;display:grid;place-items:center;
  background:rgba(140,107,223,.16);box-shadow:inset 0 0 0 1px rgba(157,127,240,.35)}
.t{font:600 18px "Inter";color:#fff}
.s{font:400 14.5px "Inter";color:var(--dim);margin-top:4px}
"""
    return page(f'<div class="row">{cells}</div>', css)


TAGS = [("monitor", "Windows 10 / 11"), ("gamepad", "Controller supported"),
        ("heart", "Free · GPL-3.0")]


def tags(light: bool) -> str:
    """The header's tags, the way a game box lists its facts (README D):
    neutral facts only. One copy per GitHub theme."""
    ink, icon_ink, fill, edge = (
        ("#1f2328", "#6d4fd0", "rgba(109,79,208,.07)", "rgba(109,79,208,.30)") if light else
        ("#ececed", "#d9ccff", "rgba(255,255,255,.05)", "rgba(255,255,255,.14)"))
    pills = "".join(f'<div class="b">{icon(i, 18, icon_ink, 2)}<span>{t}</span></div>'
                    for i, t in TAGS)
    css = f"""
.strip{{display:flex;gap:12px}}
.b{{display:flex;align-items:center;gap:10px;padding:10px 18px;border-radius:999px;
  font:600 13px "Inter";letter-spacing:.14em;text-transform:uppercase;color:{ink};
  background:{fill};box-shadow:inset 0 0 0 1px {edge};white-space:nowrap}}
"""
    return page(f'<div class="strip">{pills}</div>', css)


def divider() -> str:
    css = """
.d{width:1180px;height:34px;display:flex;align-items:center;gap:18px}
.l{flex:1;height:2px;border-radius:2px}
.l.a{background:linear-gradient(90deg,transparent,rgba(157,127,240,.75))}
.l.b{background:linear-gradient(270deg,transparent,rgba(157,127,240,.75))}
"""
    return page(f'''<div class="d"><div class="l a"></div>{mark(34)}
<div class="l b"></div></div>''', css)


def app_icon() -> str:
    svg = APP_ICON.replace('viewBox="0 0 64 64"',
                           'viewBox="0 0 64 64" width="256" height="256"')
    return page(f'<div style="line-height:0">{svg}</div>',
                "body{padding:0}")


def five_to_one() -> str:
    """The reason the app exists, as one picture (README B)."""
    tilts = [-9, 6, -4, 8, -7, 5]
    offs = [(0, 0), (6, 10), (-4, 4), (8, -6), (0, 8), (-6, -2)]
    tiles = "".join(
        f'''<div class="lt" style="background:{BRAND_BG[k]};
        transform:translate({dx}px,{dy}px) rotate({t}deg)">{brand(k, 34)}</div>'''
        for (k, _), t, (dx, dy) in zip(STORES, tilts, offs))
    css = """
.card{width:1180px;height:350px;display:flex;align-items:center;
  justify-content:space-between;padding:0 96px}
.side{display:flex;flex-direction:column;align-items:center;gap:30px}
.grid{display:grid;grid-template-columns:repeat(3,84px);grid-template-rows:84px 84px;gap:18px}
.lt{width:84px;height:84px;border-radius:22px;display:grid;place-items:center;
  opacity:.78;filter:saturate(.75);
  box-shadow:inset 0 0 0 1px rgba(255,255,255,.12),0 16px 30px -14px rgba(0,0,0,.95)}
.cap{font:700 13px "Inter";letter-spacing:.26em;text-transform:uppercase;color:var(--faint)}
.cap.on{color:var(--accent-hover)}
.mid{flex:1;display:flex;align-items:center;margin:-46px 34px 0 46px}
.mid svg:first-child{flex:1}.head{margin-left:-8px}
.app{width:186px;height:186px;filter:drop-shadow(0 18px 46px rgba(140,107,223,.55))}
.app svg{width:186px;height:186px}
"""
    path = '''<svg width="100%" height="40" viewBox="0 0 400 40"
  preserveAspectRatio="none" fill="none">
  <defs><linearGradient id="g" gradientUnits="userSpaceOnUse" x1="0" y1="0" x2="400" y2="0"><stop offset="0" stop-color="#6d7079" stop-opacity=".25"/>
  <stop offset="1" stop-color="#9d7ff0"/></linearGradient></defs>
  <path d="M6 20 H 380" stroke="url(#g)" stroke-width="3.5"
    stroke-dasharray="1 13" stroke-linecap="round"/>
</svg>
<svg class="head" width="22" height="34" viewBox="0 0 22 34" fill="none">
  <path d="M3 3 L 18 17 L 3 31" stroke="#9d7ff0" stroke-width="3.5"
    stroke-linecap="round" stroke-linejoin="round"/></svg>'''
    return page(f'''<div class="card">
  <div class="side"><div class="grid">{tiles}</div><div class="cap">Before</div></div>
  <div class="mid">{path}</div>
  <div class="side"><div class="app">{APP_ICON}</div><div class="cap on">After</div></div>
</div>''', css)


def booklet() -> str:
    """README C's cover: an old game manual's front, in orbit's colours."""
    badges = [("users", "1 player"), ("gamepad", "Controller supported"),
              ("heart", "Free · GPL-3.0")]
    strip = "".join(f'<div class="b">{icon(i, 18, "#d9ccff", 2)}<span>{t}</span></div>'
                    for i, t in badges)
    css = """
.card{width:1180px;height:600px;padding:26px}
.frame{position:absolute;inset:18px;border-radius:14px;
  box-shadow:inset 0 0 0 1.5px rgba(157,127,240,.45),inset 0 0 0 7px rgba(14,15,18,.0),
             inset 0 0 0 8.5px rgba(157,127,240,.18)}
.top{position:absolute;left:52px;right:52px;top:46px;display:flex;justify-content:space-between}
.plate{font:700 12.5px "Inter";letter-spacing:.3em;text-transform:uppercase;color:#d9ccff;
  padding:9px 14px;border-radius:8px;background:rgba(140,107,223,.14);
  box-shadow:inset 0 0 0 1px rgba(157,127,240,.4)}
.center{position:absolute;left:0;right:0;top:128px;display:flex;flex-direction:column;align-items:center}
.lock{display:flex;align-items:center;gap:22px}
.lock .display{font-size:168px;padding-bottom:.08em}
.sub{margin-top:8px;font:500 30px "Space Grotesk";color:var(--text);letter-spacing:-.01em}
.sub em{font-style:normal;color:var(--dim)}
.strip{position:absolute;left:52px;right:52px;bottom:48px;display:flex;justify-content:center;gap:12px}
.b{display:flex;align-items:center;gap:10px;padding:11px 18px;border-radius:999px;
  font:600 13px "Inter";letter-spacing:.14em;text-transform:uppercase;color:#ececed;
  background:rgba(255,255,255,.05);box-shadow:inset 0 0 0 1px rgba(255,255,255,.12)}
.glow{position:absolute;left:50%;top:44%;width:760px;height:380px;transform:translate(-50%,-50%);
  background:radial-gradient(closest-side,rgba(140,107,223,.30),transparent);pointer-events:none}
"""
    return page(f'''<div class="card">
  <div class="glow"></div><div class="frame"></div>
  <div class="top"><div class="plate">Instruction booklet</div>
  <div class="plate">For Windows 10 / 11</div></div>
  <div class="center"><div class="lock"><div style="filter:drop-shadow(0 6px 26px rgba(140,107,223,.5))">{mark(200)}</div>
  <div class="display">orbit</div></div>
  <div class="sub">For people with <em>too many launchers.</em></div></div>
  <div class="strip">{strip}</div>
</div>''', css)


PICTURES = {
    "wordmark-dark": lambda: wordmark(light=False),
    "wordmark-light": lambda: wordmark(light=True),
    "stores": stores,
    "glance": glance,
    "tags-dark": lambda: tags(light=False),
    "tags-light": lambda: tags(light=True),
    "divider": divider,
    "icon": app_icon,
    "five-to-one": five_to_one,
    "booklet-cover": booklet,
}


def render(names: list[str]) -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    b = Browser()
    try:
        b.ws.call("Emulation.setDefaultBackgroundColorOverride",
                  {"color": {"r": 0, "g": 0, "b": 0, "a": 0}})
        b.ws.call("Emulation.setDeviceMetricsOverride",
                  {"width": 1400, "height": 1000, "deviceScaleFactor": 2,
                   "mobile": False})
        with tempfile.TemporaryDirectory() as tmp:
            for name in names:
                html = pathlib.Path(tmp) / f"{name}.html"
                html.write_text(PICTURES[name](), encoding="utf-8")
                b.goto(html.as_uri())
                b.eval("new Promise(r => setTimeout(r, 300))", await_promise=True)
                b.eval("document.fonts.ready.then(() => true)", await_promise=True)
                r = b.eval("(() => { const r = document.querySelector('.shot')"
                           ".getBoundingClientRect(); return [r.x, r.y, r.width,"
                           " r.height]; })()")
                data = b.ws.call("Page.captureScreenshot", {
                    "format": "png", "captureBeyondViewport": True,
                    "clip": {"x": r[0], "y": r[1], "width": r[2],
                             "height": r[3], "scale": 1}})["result"]["data"]
                png = OUT / f"{name}.png"
                png.write_bytes(base64.b64decode(data))
                Image.open(png).save(png, optimize=True)   # lossless
                print(f"docs/readme/{name}.png  {int(r[2] * 2)}x{int(r[3] * 2)}")
    finally:
        b.close()


if __name__ == "__main__":
    render(sys.argv[1:] or list(PICTURES))
