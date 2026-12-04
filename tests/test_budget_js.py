"""Runs the JavaScript budget-picker suite (tests/js/budget.test.mjs).

pickHaul ("what can I get for €X") lives in app/web/js/budget.js (pure,
browser ESM). Node runs plain assertions — no build tools; mirrors
test_pick_js.py.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "budget.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_budget_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS budget tests failed:\n" + result.stdout + result.stderr
