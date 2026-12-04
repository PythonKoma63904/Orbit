"""Runs the JavaScript search unit suite (tests/js/search.test.mjs) under pytest.

The library search logic lives in app/web/js/search.js (pure, browser ESM).
Node is present in this environment, so we exercise it directly — no build
tools, no test framework, just `node` running plain assertions.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "search.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_search_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS search tests failed:\n" + result.stdout + result.stderr
