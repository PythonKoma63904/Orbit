"""Runs the JS getGames-cache suite (tests/js/games-cache.test.mjs).

The client-side de-dupe cache for getGames lives in app/web/js/games-cache.js
(pure, browser ESM). Node is present, so we exercise it directly.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "games-cache.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_games_cache_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS games-cache tests failed:\n" + result.stdout + result.stderr
