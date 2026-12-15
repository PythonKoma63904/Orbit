"""Runs the JavaScript players suite (tests/js/players-derive.test.mjs).

"How many of you tonight?" is answered once, in app/web/js/players-derive.js
(pure, browser ESM), for the Backlog chips, the Library filter, the game page
and couch mode's two rows.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "players-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_players_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS players tests failed:\n" + result.stdout + result.stderr
