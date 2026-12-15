"""The couch engine's own nets.

`views/fullscreen.js` was one 2,900-line closure; it is now couch/engine.js, a
shell per layout and one module per screen, dispatched through a registry
(`PAGES[stack.top().kind]`). Two things can go wrong with that, and each has a
net here:

  · a screen the stack can show with no page to answer for it — B, A and the
    hint row would fall through to Home's (`test_every_stage_kind_has_a_page_module`);
  · today's screens, walked through the registry, no longer whole
    (`test_guide_net_1920_1280` — tests/couch_shell_net.py `walk()` on Guide,
    the approved TV couch, at the TV's and a handheld's size, by pad and by touch).

The pinned behaviour of each screen is still tests/test_ui_couch*.py, unchanged.
"""
import re
import threading
from pathlib import Path

import pytest

from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import walk
from tests.test_ui_couch import _seed, _seed_couch_extras

COUCH = Path(__file__).resolve().parent.parent / "app" / "web" / "js" / "couch"
EDGE = find_edge()


def _code(path):
    text = path.read_text(encoding="utf-8")
    text = re.sub(r"/\*[\s\S]*?\*/", "", text)
    return re.sub(r"(?<![:\"'])//.*$", "", text, flags=re.M)


def test_every_stage_kind_has_a_page_module():
    """Every kind anything puts on the stage stack is answered by a page.

    Read from the source, every module under couch/: each `{ kind: "x" … }`
    handed to push/open/browse/tab (or a destination's `enterTab`), against
    each page a module under couch/ declares (`kind: "x"` in its returned page
    list). A kind with no page would silently borrow Home's B, A and hints."""
    pushed, declared = set(), set()
    for f in sorted(COUCH.rglob("*.js")):
        code = _code(f)
        for m in re.finditer(r"\.(?:push|open|browse|tab)\(\{\s*kind:\s*\"([a-z]+)\"", code):
            pushed.add(m.group(1))
        for m in re.finditer(r"(?:openScreen|tabScreen)\(\{\s*kind:\s*\"([a-z]+)\"", code):
            pushed.add(m.group(1))
        for m in re.finditer(r"^\s*kind:\s*\"([a-z]+)\",\s*$", code, flags=re.M):
            declared.add(m.group(1))
    # a destination's own screen is chosen by the shell (Guide's tabMode)
    for f in sorted((COUCH / "shells").glob("*.js")):
        pushed |= set(re.findall(r"return\s+\"(home|wall|store)\"", _code(f)))
        for pair in re.findall(r"\?\s*\"(\w+)\"\s*:\s*\"(\w+)\"", _code(f)):
            pushed |= set(pair)
    assert {"home", "detail", "overlay", "list", "exit", "shot", "search", "genres",
            "ach", "achgame", "wall", "store"} <= pushed, (
        f"the source scan lost track of what goes on the stack: {sorted(pushed)}")
    missing = sorted(pushed - declared)
    assert not missing, (f"these stage kinds have no page module answering for "
                         f"them: {missing} (pages: {sorted(declared)})")


def test_a_shell_imports_no_api():
    """Shells stay thin: a shell decides where the way
    around lives — the data and the page logic are the engine's and the pages'."""
    for f in sorted((COUCH / "shells").glob("*.js")):
        assert "api.js" not in _code(f), f"{f.name} imports api.js — a shell must stay thin"


pytest_edge = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the couch NET DID NOT RUN. Check by hand: enter "
    "couch mode, visit every tab, ☰ → Achievements, ☰ → Browse all genres, Y "
    "(search), a game's overlay and its page; press B on each and land where you were."))


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchnet")
    app = create_app(data_dir)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    app.config["HANDHELD_DETECT"] = lambda: None
    _seed(data_dir)
    _seed_couch_extras(data_dir)
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def browser(app_url):
    b = Browser(EDGE)
    yield b
    b.close()


@pytest_edge
@pytest.mark.parametrize("size", ["1920x1080", "1280x720"])
@pytest.mark.parametrize("touch", [False, True], ids=["pad", "touch"])
def test_guide_net_1920_1280(browser, app_url, size, touch):
    """Today's TV couch, every destination, through the registry: whole, and
    B lands on the screen under it — by pad, and by a finger on the screen."""
    walked = walk(browser, app_url, "guide", size, touch)
    for dest in ("home", "library", "store", "achievements", "genres", "search",
                 "menu", "overlay", "game"):
        assert dest in walked, f"the walk never reached {dest}: {walked}"
