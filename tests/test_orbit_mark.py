"""One orbit mark, everywhere.

The request: make the orbit logo the same everywhere, and let the user choose
static or animated in Settings. Before this
there were FOUR drawings of the mark — the start-up screen and the spinner as
SVG + SMIL `animateMotion` (each with its own timings), the sidebar as HTML
planets on CSS transforms, and the app icon a different picture altogether
(one ring and a teal planet). The chosen drawing was "Two Rings" (concept 1):
`app/web/js/orbit-mark.js` is now the only drawing, and the app icon is drawn
from its `ICON` numbers by `tools/make_app_icon.py`.

  * test_one_drawing_of_the_mark — nothing in app/web draws a mark of its own,
    and index.html's two first-paint copies are exactly `orbitMark()`;
  * test_the_app_icon_is_the_mark — favicon.svg/.png/.ico are what the tool
    draws from orbit-mark.js, every size the tray and taskbar ask for;
  * test_a_still_logo_is_still — Settings → "orbit logo: Still" parks the
    logos and never a loading mark; Reduce motion stops everything (CDP).
"""
import importlib.util
import io
import json
import re
import subprocess
import threading
import time
from pathlib import Path

import pytest

from tests import node_suites
from tests.cdp_driver import Browser, find_edge

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "app" / "web"
EDGE = find_edge()

# The only files allowed to hold a drawing of the mark.
_MARK_FILES = {"js/orbit-mark.js", "favicon.svg"}

# A file may draw an SVG <ellipse> only if it is listed here with the reason.
_ELLIPSE_EXEMPT = {
    "js/shelf/styles/orbit.js":
        "the Orbit Shelf style's floor ring is a decoration, not the mark",
}


def _tool():
    spec = importlib.util.spec_from_file_location("make_app_icon", ROOT / "tools" / "make_app_icon.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _render_marks():
    """index.html's two marks, as orbit-mark.js builds them (node)."""
    url = (WEB / "js" / "orbit-mark.js").as_uri()
    script = (f'import("{url}").then(({{ orbitMark }}) => console.log(JSON.stringify({{'
              'boot: orbitMark({ id: "boot-mark", cls: "boot-mark", busy: true }),'
              'brand: orbitMark({ id: "brand-logo", cls: "brand-mark" }) })))')
    out = subprocess.run([node_suites.NODE, "--input-type=module", "-e", script],
                         capture_output=True, text=True, timeout=60, check=True)
    return json.loads(out.stdout)


def _tight(html: str) -> str:
    return re.sub(r">\s+<", "><", html)


def test_one_drawing_of_the_mark():
    """No second drawing: no SMIL, no `<ellipse>`, no old `ol-*` mark classes
    anywhere in app/web but the mark's own files — and index.html's
    first-paint copies (the start-up screen, the sidebar) are byte-for-byte
    `orbitMark()`, apart from the whitespace between tags."""
    strays = []
    for p in WEB.rglob("*"):
        if p.suffix not in {".js", ".html", ".css", ".svg"}:
            continue
        rel = p.relative_to(WEB).as_posix()
        if rel in _MARK_FILES:
            continue
        text = p.read_text(encoding="utf-8")
        # comments may tell the story of the SMIL marks; code may not use them
        code = re.sub(r"<!--.*?-->|/\*.*?\*/", "", text, flags=re.S)
        code = re.sub(r"(?<![:\"'])//.*$", "", code, flags=re.M)
        needles = ("<animateMotion", "<ellipse", 'class="ol-', ".ol-")
        if rel in _ELLIPSE_EXEMPT:
            # the exempt file may draw its floor ring, but never the mark itself
            needles = ("<animateMotion", 'class="ol-', ".ol-")
            assert not re.search(r"orbit-mark|orbitMark|brand-mark|boot-mark", code), (
                f"{rel} is exempt from the ellipse rule only; it may not "
                "import or draw the orbit mark")
        for needle in needles:
            if needle in code:
                strays.append(f"{rel}: {needle}")
    stale = [rel for rel in _ELLIPSE_EXEMPT if not (WEB / rel).exists()]
    assert not stale, f"ellipse exemption for a file that is gone: {stale}"
    assert not strays, (
        "a second drawing of the orbit mark — use orbitMark() (js/orbit-mark.js), "
        f"the one drawing: {strays}")

    if node_suites.NODE is None:
        pytest.skip(node_suites.SKIP_REASON)
    html = _tight((WEB / "index.html").read_text(encoding="utf-8"))
    marks = _render_marks()
    for name, mark in marks.items():
        assert mark in html, (
            f"index.html's {name} mark is not orbitMark()'s — it was hand-edited, "
            "or orbit-mark.js changed without regenerating it. Write the function's "
            "output into index.html again (whitespace between tags is free).")
    assert html.count('class="orbit-mark') == 2, "index.html has a third mark"


def test_the_app_icon_is_the_mark():
    """favicon.svg/.png/.ico are exactly what tools/make_app_icon.py draws from
    orbit-mark.js' ICON — the same drawing as the mark, on the purple tile —
    and the .ico carries every size Windows asks for, so the tray (16/24) and
    the taskbar get the simplified drawing instead of a blurred big one."""
    from PIL import Image, ImageChops

    tool = _tool()
    built = tool.build()
    assert (WEB / "favicon.svg").read_text(encoding="utf-8") == built["favicon.svg"].decode("utf-8"), (
        "favicon.svg is not what tools/make_app_icon.py writes — run it")
    assert "<ellipse" not in built["favicon.svg"].decode("utf-8")   # halves, like the mark

    ico = Image.open(WEB / "favicon.ico")
    assert sorted(ico.info["sizes"]) == [(s, s) for s in tool.ICO_SIZES]
    fresh = Image.open(io.BytesIO(built["favicon.ico"]))
    for s in tool.ICO_SIZES:
        ico.size = fresh.size = (s, s)
        a, b = ico.copy().convert("RGBA"), fresh.copy().convert("RGBA")
        assert ImageChops.difference(a, b).getbbox() is None, (
            f"favicon.ico's {s}px frame is not the mark — run tools/make_app_icon.py")
    png = Image.open(WEB / "favicon.png").convert("RGBA")
    assert png.size == (256, 256)
    assert ImageChops.difference(png, Image.open(io.BytesIO(built["favicon.png"])).convert("RGBA")).getbbox() is None

    # the tray's 16 px is the simplified drawing, not the full one shrunk
    icon = tool.load_icon()
    assert tool.level(16) == tool.level(24) == "tiny" and len(icon["tiny"]["rings"]) == 1
    assert tool.level(32) == "mid" and tool.level(48) == "full"


# ------------------------------------------------------------- painted ----

def _seed(data_dir, display):
    from app import config, db
    config.save_settings(data_dir, {**config.DEFAULT_SETTINGS, "onboarded": True,
                                    "display": {**config.DEFAULT_SETTINGS["display"], **display}})
    conn = db.connect(data_dir / "library.db")
    for i in range(12):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id, owned,"
            " added_at, updated_at) VALUES (?, ?, 'steam', ?, 1, '2026-01-01', '2026-01-01')",
            (f"Game {i:02d}", f"game {i:02d}", f"s{i}"))
    conn.commit()
    conn.close()


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    if EDGE is None:
        pytest.skip("headless Edge not found — the STILL-LOGO net DID NOT RUN. Check by "
                    "hand: Settings → Appearance → orbit logo → Still: the sidebar logo "
                    "stops, a loading spinner still turns; Moving brings it back.")
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("logodata")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    _seed(data_dir, {"logo_motion": "still"})
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


def _until(b, expr, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if b.eval(f"!!({expr})"):
            return
        time.sleep(0.1)
    raise AssertionError(f"timed out waiting for {expr}")


_RUNNING = ("(sel) => [...document.querySelectorAll(sel)].flatMap(el => "
            "el.getAnimations({ subtree: true })).filter(a => a.playState === 'running').length")


def test_a_still_logo_is_still(app_url):
    """The user's choice: "Still" parks every mark that is only a LOGO; the
    loading marks — the spinner, the start-up screen — keep moving, because a
    still spinner reads as "stuck". Reduce motion still stops everything."""
    b = Browser(EDGE)
    try:
        b.resize(1280, 800)
        b.goto(f"{app_url}/#/settings/appearance")
        _until(b, "document.getElementById('logo-motion')")
        time.sleep(0.5)
        running = lambda sel: b.eval(f"({_RUNNING})({json.dumps(sel)})")
        assert b.eval("document.documentElement.dataset.logo") == "still"
        assert b.eval("document.getElementById('logo-motion').value") == "still"
        assert running("#brand-logo") == 0, "Still is on and the sidebar logo still turns"

        # a loading mark made while Still is on keeps turning
        b.eval("import('/js/loading.js').then(m => document.getElementById('view')"
               ".insertAdjacentHTML('beforeend', `<div id='probe-spin'>${m.orbitSpinner(48)}</div>`))",
               await_promise=True)
        time.sleep(0.3)
        assert running("#probe-spin .orbit-mark") == 12, "Still stopped a loading spinner too"
        # the start-up screen is a loading mark as well (it is hidden by now; its
        # computed animation says what it would do)
        assert b.eval("getComputedStyle(document.querySelector('#boot-mark .om-turn'))"
                      ".animationName") == "om-ccw"

        # Moving, from the Settings row, saved and live at once
        b.eval("(() => { const s = document.getElementById('logo-motion'); s.value = 'moving';"
               " s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        _until(b, "document.documentElement.dataset.logo === 'moving'")
        time.sleep(0.3)
        assert running("#brand-logo") == 12, "Moving, and the sidebar logo is still"
        saved = b.eval("fetch('/api/settings').then(r => r.json()).then(s => s.display.logo_motion)",
                       await_promise=True)
        assert saved == "moving"

        # Reduce motion stops the logos AND the loading marks
        b.eval("(() => { const s = document.getElementById('reduce-motion'); s.value = 'on';"
               " s.dispatchEvent(new Event('change', { bubbles: true })); })()")
        time.sleep(0.4)
        assert running("#brand-logo") == 0 and running("#probe-spin .orbit-mark") == 0, (
            "Reduce motion is on and an orbit mark still turns")
    finally:
        b.close()
