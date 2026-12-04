"""Runs the JavaScript filter-model unit suite (tests/js/filters.test.mjs).

The library's structured filter model lives in app/web/js/filters.js (pure,
browser ESM). Node is present, so we exercise it directly — no build tools,
no test framework, just `node` running plain assertions (mirrors
test_search_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "filters.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_filters_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS filter tests failed:\n" + result.stdout + result.stderr
