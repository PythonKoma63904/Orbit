"""Source guards for the game / wishlist / store / calendar audit (V2-xx).

Each one pins a rule the audit found broken in more than one place, name-blind:
it asks the question ("does anything do X?"), never "is this file called Y?".
Each was written to fail against the code it replaced.
"""
import pathlib
import re

from tests import css_sources

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "web" / "js"
CSS = ROOT / "app" / "web" / "css"


def _js_files():
    return sorted(JS.rglob("*.js"))


def test_no_view_changes_the_address_bar_behind_the_routers_back():
    """V2-19. The Store changed its hash with a bare `history.replaceState`, so the
    router's idea of the page on screen (`currentHash`, which the scroll trail
    keys on) stayed on the tab it was OPENED on and Back from another page found
    no scroll spot for the tab the user had left. `router.replaceHash` is the one
    way to change the address in place; nothing else may call history.*State."""
    offenders = []
    for path in _js_files():
        if path.name == "router.js":
            continue
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"history\.(replace|push)State", line):
                offenders.append(f"{path.relative_to(JS)}:{i}")
    assert not offenders, (
        "use router.replaceHash(...) to change the address without navigating: "
        + str(offenders))


def test_todays_date_is_never_taken_from_the_utc_clock():
    """V2-06 / derive F7. `new Date().toISOString().slice(0, 10)` is the UTC date,
    which for the first hour or two after local midnight is YESTERDAY: the calendar
    opened on last month on the 1st and Home's "Coming up" kept yesterday's
    release. `localIso()` (text.js) is the machine's day."""
    offenders = []
    for path in _js_files():
        for i, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            code = line.split("//")[0].lstrip()
            if code.startswith(("*", "/*")):
                continue                        # prose about the bug is allowed
            if re.search(r"new Date\(\)\.toISOString\(\)\.slice\(", code):
                offenders.append(f"{path.relative_to(JS)}:{i}")
    assert not offenders, (
        "ask localIso() from text.js for today's date, not the UTC slice: "
        + str(offenders))


def test_the_calendar_grid_has_measured_columns_not_stretching_ones():
    """V2-07. `repeat(7, 1fr)` over fixed 96px rows is the
    WebView2 shape: a stretching track above a fixed row. The columns are a
    calc() of the wrapper's own width."""
    css = re.sub(r"/\*.*?\*/", "", css_sources.resolve(CSS), flags=re.S)
    rule = re.search(r"\.cal-grid\s*\{([^}]*)\}", css)
    assert rule, "no .cal-grid rule"
    cols = re.search(r"grid-template-columns\s*:\s*([^;]+);", rule.group(1))
    assert cols, ".cal-grid names no columns"
    assert not re.search(r"\bfr\b|\d\s*fr\b|\bauto\b|minmax", cols.group(1)), (
        f"the calendar's columns must be a length, got: {cols.group(1)}")
    assert "cqw" in cols.group(1) and re.search(
        r"\.cal-wrap\s*\{[^}]*container\s*:", css), (
        "the columns are measured against a size container — which is .cal-wrap")


def test_a_days_releases_share_the_calendar_cell():
    """V2-07. Each release was `position: absolute; inset: 0`: two on one day sat
    exactly on top of each other. Tiles are flex children of one `.cal-evs`
    column; only that container is absolutely positioned."""
    css = re.sub(r"/\*.*?\*/", "", css_sources.resolve(CSS), flags=re.S)
    ev = re.search(r"\.cal-ev\s*\{([^}]*)\}", css).group(1)
    assert "inset" not in ev and "absolute" not in ev, (
        f".cal-ev must lay out in the flex column, not cover the cell: {ev}")
    col = re.search(r"\.cal-evs\s*\{([^}]*)\}", css).group(1)
    assert "flex" in col and "column" in col


def test_the_store_never_words_an_unreachable_store_as_an_empty_one():
    """V2-10. EMPTY[tab] is what a store that ANSWERED with nothing says. It may
    only be printed from `emptyState(tab, false)`; the unreachable line is its own
    constant — the two were once one sentence."""
    src = (JS / "views" / "store.js").read_text(encoding="utf-8")
    assert "Couldn't reach the store" in src
    uses = re.findall(r"EMPTY\[[^\]]+\]|EMPTY\.\w+", src)
    # one lookup in emptyState, and the dlc label which only draws once the DLC
    # endpoint ANSWERED with no deals
    assert len(uses) <= 2, uses
    assert "if (!unavailable)" in src and "UNREACHABLE" in src


def test_a_stored_remote_art_choice_is_never_written_by_the_page():
    """V2-02. The game page used to `putSettings({game_art: setArt(.., opt.url)})`
    with the artwork site's URL. Only the SERVER downloads a per-place choice and
    records the local path; the page may still CLEAR one with setArt(…, "")."""
    src = (JS / "views" / "game.js").read_text(encoding="utf-8")
    assert "applyArtSurface" in src
    assert not re.search(r"setArt\([^)]*opt\.url", src), (
        "a per-place pick must go through applyArtSurface, not be saved as a URL")
