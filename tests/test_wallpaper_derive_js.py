"""Runs tests/js/wallpaper-derive.test.mjs under pytest (node, no build tools).

The wallpaper picker's map and wording live in app/web/js/wallpaper-derive.js
(pure browser ESM), exercised directly with node.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1] / "tests" / "js"
         / "wallpaper-derive.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_wallpaper_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, ("JS wallpaper-derive tests failed:\n"
                                    + result.stdout + result.stderr)
