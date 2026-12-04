"""Runs tests/js/labels.test.mjs under pytest (node, no build tools).

Mirrors tests/test_search_js.py — the label registry lives in
app/web/js/labels.js (pure browser ESM), exercised directly with node.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "labels.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_labels_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS labels tests failed:\n" + result.stdout + result.stderr
