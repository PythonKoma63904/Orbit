"""Runs the JavaScript "What should I play?" picker suite (tests/js/pick.test.mjs).

The explainable pick-for-me logic lives in app/web/js/pick.js (pure, browser ESM).
Node is present, so we exercise it directly — no build tools, no test framework,
just `node` running plain assertions (mirrors test_smart_collections_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "pick.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_pick_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS pick tests failed:\n" + result.stdout + result.stderr
