"""The settings schema and the code must agree, in BOTH directions.

`PUT /api/settings` only validates TOP-LEVEL keys, so a `display.*` key can ship
without ever being added to `DEFAULT_SETTINGS` — four of them did exactly that
(`reduce_motion`, `home_order`, `sidebar_w`, `wishlist_sort`), and the
add-a-setting checklist in docs/data.md was skipped every
time with nothing failing.

The other direction rots too: `display.cover_achievements` sat in the defaults
for rounds after the feature was deleted, read by no line of JS or Python, while
the docs still described it as a live switch. A real user's settings.json
carried `true` for a thing that could not happen.

So: every key a view READS must exist in the defaults, and every key in the
defaults must be READ by something. A setting that fails either half is a lie.
"""
import re
from pathlib import Path

import pytest

from app import config

ROOT = Path(__file__).resolve().parent.parent
JS_DIR = ROOT / "app" / "web" / "js"
# config.py DECLARES the schema; it is never a consumer of it. Counting it as a
# reader is how a dead key hides — `cover_achievements` is mentioned there and
# nowhere else, which made the "is anything reading this?" half pass on the
# strength of the declaration it was supposed to be checking.
PY_FILES = [p for p in (ROOT / "app").rglob("*.py")
            if "__pycache__" not in p.parts and p.name != "config.py"]


def _strip_comments(text):
    """Code only — prose ABOUT a setting is not a use of it.

    This guard's own docstrings name `display.cover_achievements` as the
    cautionary example, and so does the `/settings/defaults` route: scanning
    raw text made the test report a deleted key as live, purely because the
    comment explaining its deletion mentioned it. A guard that trips on
    English is one the next session learns to weaken, so strip comments and
    docstrings first.
    """
    text = re.sub(r'"""(?:.|\n)*?"""', "", text)      # python docstrings
    text = re.sub(r"'''(?:.|\n)*?'''", "", text)
    text = re.sub(r"/\*(?:.|\n)*?\*/", "", text)      # js/css block comments
    text = re.sub(r"^\s*#.*$", "", text, flags=re.M)  # python line comments
    text = re.sub(r"(?<!:)//.*$", "", text, flags=re.M)  # js line comments
    return text


def _sources():
    """Every file that could plausibly read a setting, as code."""
    out = []
    for p in JS_DIR.rglob("*.js"):
        out.append((p, _strip_comments(p.read_text(encoding="utf-8"))))
    for p in PY_FILES:
        out.append((p, _strip_comments(p.read_text(encoding="utf-8"))))
    return out


SOURCES = _sources()
DISPLAY_DEFAULTS = config.DEFAULT_SETTINGS["display"]


def _display_keys_read():
    """`display.foo`, `d.foo`, `display?.foo`, `"foo"` inside a display context.

    Deliberately over-collects from the JS and then intersects with the defaults
    plus a known-suspicious list, because the goal is finding keys that are USED
    and undeclared — a regex that misses one is the failure mode this test
    exists to prevent, so it is written wide and filtered narrow.
    """
    found = set()
    pat = re.compile(r"\bdisplay\??\.([a-z_][a-z0-9_]*)", re.I)
    for _path, text in SOURCES:
        for match in pat.finditer(text):
            found.add(match.group(1))
    # the settings view destructures into `d` — pick those up too
    settings_js = (JS_DIR / "views" / "settings.js").read_text(encoding="utf-8")
    for match in re.finditer(r"\bd\.([a-z_][a-z0-9_]*)", settings_js):
        found.add(match.group(1))
    # JS object/Map methods that the regex above also catches
    return found - {"get", "set", "has", "map", "filter", "length", "push",
                    "querySelector", "value", "checked", "forEach", "slice"}


def test_every_display_key_the_ui_reads_exists_in_defaults():
    """A view reading `display.x` where the schema has no `x`."""
    read = _display_keys_read()
    declared = set(DISPLAY_DEFAULTS)
    undeclared = sorted(read - declared)
    assert not undeclared, (
        "these display settings are read by the app but are not in "
        "DEFAULT_SETTINGS['display'], so a fresh install has no default for "
        f"them and docs/data.md cannot describe them: {undeclared}"
    )


def test_every_display_key_in_defaults_is_read_by_something():
    """A schema key nothing consumes — a switch that cannot do anything."""
    declared = set(DISPLAY_DEFAULTS)
    read = _display_keys_read()
    # a key may also be reached as a plain string (e.g. settings["display"]["x"])
    for key in list(declared - read):
        needle = f'"{key}"'
        alt = f"'{key}'"
        for _path, text in SOURCES:
            if needle in text or alt in text:
                read.add(key)
                break
    dead = sorted(declared - read)
    assert not dead, (
        "these display settings are in DEFAULT_SETTINGS but nothing in the app "
        f"reads them — they are dead switches: {dead}"
    )


def test_sidebar_toggles_offered_match_the_sections_honoured():
    """Settings must offer every sidebar section the sidebar actually honours.

    `nav` honoured seven sections and Settings offered three, and they were not
    the same three — so 'hide the sections you don't use' hid three of seven and
    the two a user could actually see (Favorites, Backlog) were unreachable.
    """
    nav_folders = (JS_DIR / "nav-folders.js").read_text(encoding="utf-8")
    nav = (JS_DIR / "nav.js").read_text(encoding="utf-8")
    honoured = set(re.findall(r"navPrefs\.([a-z_]+)\s*!==\s*false", nav_folders))
    honoured |= set(re.findall(r"navPrefs\.([a-z_]+)\s*!==\s*false", nav))
    declared = set(DISPLAY_DEFAULTS.get("nav", {}))
    missing = sorted(honoured - declared)
    assert not missing, (
        "the sidebar honours these section toggles but the schema does not "
        f"declare them, so Settings cannot offer them: {missing}"
    )


@pytest.mark.parametrize("key", ["poster_size", "show_titles", "library_view",
                                 "default_sort"])
def test_the_four_view_controls_all_persist(key):
    """All four library-toolbar controls write their setting.

    Two of them (poster_size, show_titles) saved and two (library_view via the
    grid/list buttons, default_sort via the sort select) silently did not, while
    sitting in the same popover. Four adjacent buttons, two with memory, and
    nothing on screen saying which.
    """
    library = (JS_DIR / "views" / "library.js").read_text(encoding="utf-8")
    assert f"{key}:" in library or f'"{key}"' in library, (
        f"library.js never writes display.{key}, so that control forgets"
    )
    assert re.search(rf"saveDisplay\(\{{[^}}]*\b{key}\b", library, re.S), (
        f"the library toolbar's {key} control does not go through saveDisplay(), "
        "so the choice is lost on restart"
    )
