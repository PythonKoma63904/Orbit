"""Runs the JavaScript achievements-wall suite (tests/js/achievements-derive.test.mjs).

The "closest to done" ordering lives in app/web/js/achievements-derive.js (pure,
browser ESM) rather than inline in the view, so it can be exercised without a
browser — mirrors test_home_order_js.py / test_stats_derive_js.py.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "achievements-derive.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_achievements_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, ("JS achievements-derive tests failed:\n"
                                    + result.stdout + result.stderr)
