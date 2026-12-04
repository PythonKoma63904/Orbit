"""Runs the JavaScript collection-page data-layer suite
(tests/js/collection-derive.test.mjs).

The collection page's pure derivations live in app/web/js/collection-derive.js
(adaptive layout selection, dominant genres, lead game, "more like this"). Node
is present, so we exercise it directly — no build tools (mirrors
test_stats_derive_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "collection-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_collection_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS collection-derive tests failed:\n" + result.stdout + result.stderr
