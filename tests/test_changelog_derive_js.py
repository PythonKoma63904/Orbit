"""Runs tests/js/changelog-derive.test.mjs under pytest (node, no build tools).

The version window's New / Changed / Fixed sorting lives in
app/web/js/changelog-derive.js (pure browser ESM), exercised directly with node.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "changelog-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_changelog_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS changelog-derive tests failed:\n" + result.stdout + result.stderr
