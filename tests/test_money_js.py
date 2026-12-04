"""Runs the JS money suite (tests/js/money.test.mjs).

The pure store/deals formatting helpers live in app/web/js/money.js
(no imports, browser ESM). Node runs the plain-assertion suite directly —
no build tools ().
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "money.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_money_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS money tests failed:\n" + result.stdout + result.stderr
