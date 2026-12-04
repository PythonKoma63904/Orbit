"""Runs the JavaScript drawn-cover suite (tests/js/cover-fallback.test.mjs).

cover-fallback.js draws a cover for a game with no artwork (round 7): its own
colour per title, the name centred instead of tucked in the corner under a
wishlist tier chip. Pure browser ESM, so Node exercises it directly.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "cover-fallback.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_cover_fallback_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, ("JS cover-fallback tests failed:\n"
                                    + result.stdout + result.stderr)
