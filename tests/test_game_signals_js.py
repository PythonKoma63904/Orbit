"""Runs the JavaScript game-signals unit suite (tests/js/game-signals.test.mjs).

game-signals.js is the single source of "played?" / effective playtime /
last-played across the frontend (mirrors test_filters_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "game-signals.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_game_signals_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS game-signals tests failed:\n" + result.stdout + result.stderr
