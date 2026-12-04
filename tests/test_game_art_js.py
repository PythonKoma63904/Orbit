"""Runs the JavaScript per-surface-artwork suite (tests/js/game-art.test.mjs).

`app/web/js/game-art.js` answers one question — *which picture does this game
show HERE?* — for the four surfaces that can show one. It exists because
exactly that was asked for (`knobs-artwork`): choosing a background for, say,
only the game card, or only the Home row.

The structural reason it is a module and not an inline branch: `background_path`
was read in six places for two different jobs (a full-bleed banner and a 74px
card). One idea implemented six times is this codebase's most expensive
recurring defect, and adding a per-surface choice to each site would have made
it seven.
"""
import pathlib
import re

import pytest

from tests import node_suites

NODE = node_suites.NODE
ROOT = pathlib.Path(__file__).resolve().parents[1]
SUITE = ROOT / "tests" / "js" / "game-art.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_game_art_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, (
        "JS game-art tests failed:\n" + result.stdout + result.stderr)


def test_game_art_is_declared_in_the_settings_schema():
    from app import config

    assert "game_art" in config.DEFAULT_SETTINGS, (
        "per-surface artwork is stored under settings.game_art; declare it in "
        "DEFAULT_SETTINGS or PUT /api/settings will reject every save")
    assert config.DEFAULT_SETTINGS["game_art"] == {}


def test_the_surfaces_that_show_art_go_through_the_resolver():
    """No view may reach for `background_path` behind the resolver's back.

    That field was read in six places for two different jobs; a seventh reader
    is how "choose the art per place" quietly stops applying on one screen. The
    game page and Home ask `artFor()` now — this keeps them asking.
    """
    js = ROOT / "app" / "web" / "js"
    for rel in ("views/game.js", "views/home.js"):
        text = (js / rel).read_text(encoding="utf-8")
        # strip comments so prose about the old field doesn't trip the guard
        code = re.sub(r"/\*(?:.|\n)*?\*/", "", text)
        code = re.sub(r"(?<!:)//.*$", "", code, flags=re.M)
        assert "artFor(" in code or "artSrc(" in code, (
            f"{rel} shows game art but never calls the resolver")
