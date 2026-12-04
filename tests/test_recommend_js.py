"""Runs the JS recommender unit suite (tests/js/recommend.test.mjs) under pytest.

The local "because you played X" recommender lives in app/web/js/recommend.js
(pure, browser ESM). Node is present, so we exercise it directly — no build
tools, no test framework (mirrors test_search_js.py / test_filters_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "recommend.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_recommend_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS recommend tests failed:\n" + result.stdout + result.stderr
