"""Every feature the desktop app has is reachable from every couch shell

The list is tests/fixtures/couch-features.json (80 ids). Each couch page
declares the ids it hosts in its own `features` list; the union must cover the
80, minus ONE named list — `pending_w4a` in tests/fixtures/couch-coverage.json —
of ids that only the later pages (Discover, Backlog, Calendar, Storage,
Wallpaper, studio walls, not yet built) will cover. That list is
removed at merge; until then the guard is strict about everything else.

The dynamic half opens each page in each shell with the real net
(tests/couch_shell_net.py `walk`): a shell that cannot reach a page the
features name fails here, and a page that opens broken fails in the walk.
"""
import threading

import pytest

from tests import couch_coverage as cc
from tests.cdp_driver import Browser, find_edge
from tests.couch_shell_net import walk
from tests.test_ui_couch import _seed, _seed_couch_extras

EDGE = find_edge()

# The place (Door `dests()` id) that opens each page kind (couch/pages/*.js).
# A page one step inside another is reached through its host: wishlist-game
# through the wishlist (A on a row), exit through Home's B.
PAGE_DEST = {
    "home": "home", "wall": "wall:all", "store": "store", "wishlist": "wishlist",
    "wishlist-game": "wishlist", "stats": "stats", "ach": "achievements",
    "collections": "collections", "settings": "settings", "notifications": "notifications",
    "whatsnew": "whatsnew", "search": "search", "detail": "game", "list": "menu",
    "nowplaying": "nowplaying", "exit": "home", "chrome": "home",
    "discover": "discover", "backlog": "backlog", "calendar": "calendar",
    "storage": "storage", "wallpaper": "wallpaper",
}


def _ids():
    return [fid for _, fid, _ in cc.feature_rows()]


def test_every_feature_has_a_home_in_every_shell(request):
    """Static: the pages' features cover all 80 ids (less pending_w4a); the
    lists agree with each other. Dynamic (when Edge runs): every shell reaches
    every page those features name, and each opens whole and goes back."""
    ids = _ids()
    assert len(ids) == 80, f"the list has {len(ids)} ids, not 80"
    pend = cc.pending()
    declared = cc.declared()
    assert pend <= set(ids), f"pending_w4a names unknown ids: {sorted(pend - set(ids))}"
    covered = sorted(pend & set(declared))
    assert not covered, (f"these are pending_w4a but a page declares them now: {covered}. "
                         "Remove them from pending_w4a in tests/fixtures/couch-coverage.json.")
    missing = [i for i in ids if i not in pend and i not in declared]
    assert not missing, (f"no couch page declares these features: {missing}. "
                         "Add each id to the `features` list of the page that hosts it.")
    stray = sorted(set(declared) - set(ids))
    assert not stray, f"pages declare ids that are not in couch-features.json: {stray}"
    homes = cc.coverage()["homes"]
    assert set(homes) == set(ids), "couch-coverage.json homes do not match the 80 ids"
    thin = [i for i, h in homes.items() if not all(h.get(k) for k in ("desktop", *cc.SHELLS))]
    assert not thin, f"these homes rows leave a column empty: {thin}"
    unmapped = sorted({k for k in declared.values() if k not in PAGE_DEST})
    assert not unmapped, f"no PAGE_DEST place for these page kinds: {unmapped}"

    if EDGE is None:
        pytest.skip("headless Edge not found — the per-shell reach check DID NOT RUN. "
                    "Check by hand: in each of Rail, Bands and Guide, open every place "
                    "the panel or bar lists, then a game, Settings and Search.")
    browser = request.getfixturevalue("browser")
    url = request.getfixturevalue("app_url")
    need = {}
    for fid, kind in declared.items():
        if fid not in pend:
            need.setdefault(PAGE_DEST[kind], set()).add(fid)
    for shell in cc.SHELLS:
        walked = walk(browser, url, shell, "1920x1080", touch=False, places=True)
        gone = {dest: sorted(f) for dest, f in need.items() if dest not in walked}
        assert not gone, (f"{shell} cannot reach these pages, so their features have no home "
                          f"there: {gone}. Walked: {walked}")


def test_the_coverage_doc_is_generated_from_the_same_data():
    """The coverage doc is the output of tools/couch_feature_coverage.py, made from
    the data this file reads, so it cannot drift from it."""
    assert cc.DOC.exists(), "run tools/couch_feature_coverage.py to write the coverage doc"
    assert cc.DOC.read_text(encoding="utf-8") == cc.render_doc(), (
        "the coverage doc is stale: run tools/couch_feature_coverage.py")


@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    """Its own server and copy of the seeded data (the net's standard seed)."""
    from waitress.server import create_server

    from app.server import create_app

    data_dir = tmp_path_factory.mktemp("couchcoverage")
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
    if EDGE is None:
        pytest.skip("headless Edge not found")
    b = Browser(EDGE)
    yield b
    b.close()
