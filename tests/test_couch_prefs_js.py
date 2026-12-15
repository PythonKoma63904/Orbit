"""Runs the JavaScript couch-preferences suite (tests/js/couch-prefs.test.mjs).

Couch settings moved out of the app window's localStorage and into
settings.json. The first version put them in localStorage as
"client-only toggles, no backend churn" — but that meant **none of them were in
the backup zip**, none came back on a new PC, and clearing the WebView2 profile
lost the lot. Carrying all app data over to a new PC is a stated priority,
so this was a defect rather than a preference.

The risky part of a move like this is not the move, it is the people already
using the old home: `mergePrefs` carries existing localStorage values across
once, and settings.json wins forever after, so a stale key on one machine can
never re-overwrite a later choice.
"""
import pathlib
import re

import pytest

from tests import node_suites

NODE = node_suites.NODE
ROOT = pathlib.Path(__file__).resolve().parents[1]
SUITE = ROOT / "tests" / "js" / "couch-prefs.test.mjs"
JS = ROOT / "app" / "web" / "js"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_couch_prefs_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, (
        "JS couch-prefs tests failed:\n" + result.stdout + result.stderr)


def test_couch_settings_are_in_the_schema_and_therefore_the_backup():
    from app import config

    couch = config.DEFAULT_SETTINGS["display"].get("couch")
    assert isinstance(couch, dict), "display.couch must be declared"
    for key in ("autoEnter", "openOn", "hideNoController", "sounds",
                "attractIdleMins", "attractPool", "look", "cardSize"):
        assert key in couch, f"display.couch is missing {key}"
    assert couch["cardSize"] == "m", (
        "Medium is what couch has always drawn — any other default resizes "
        "the TV of everyone who never asked for this setting")
    assert couch["sounds"] is False, "navigation sounds are off by default"
    assert couch["look"] == "", (
        "couch follows the desktop's look until the user says otherwise — a default "
        "of anything else would repaint the TV for someone who never asked")


def _code(rel):
    """Source with comments stripped — prose about the old keys is not a use.

    Couch mode is no longer one file: `views/fullscreen.js`
    is the route, and the couch itself is every module under `couch/`. A guard
    that opened only the route would pass forever, so that name opens them all.
    """
    paths = [JS / rel]
    if rel == "views/fullscreen.js":
        paths += sorted((JS / "couch").rglob("*.js"))
    text = "\n".join(p.read_text(encoding="utf-8") for p in paths)
    text = re.sub(r"/\*(?:.|\n)*?\*/", "", text)
    return re.sub(r"(?<!:)//.*$", "", text, flags=re.M)


@pytest.mark.parametrize("rel", ["views/fullscreen.js", "views/settings.js",
                                 "app.js"])
def test_no_couch_preference_still_reads_localStorage(rel):
    """The old home must be gone, or the two would drift apart silently.

    `couch.lastTab` is the deliberate exception: it records WHERE YOU WERE, not
    a choice you made, so it has no business in a settings file or a backup.
    """
    code = _code(rel)
    stale = re.findall(r'localStorage\.\w+\(\s*"(couch\.[A-Za-z]+)"', code)
    assert set(stale) <= {"couch.lastTab"}, (
        f"{rel} still reads couch preferences from localStorage: {sorted(set(stale))}")


def test_the_idle_slideshow_is_reachable_at_last():
    """It fired after 4 minutes with no control anywhere in the app.

    The only way to stop it was turning all animation down, which is a
    different setting with different consequences.
    """
    code = _code("views/fullscreen.js")
    assert 'setPref("attractIdleMins"' in code, (
        "the couch menu cannot change the idle slideshow delay")
    assert 'setPref("attractPool"' in code, (
        "the couch menu cannot change what the slideshow shows")
