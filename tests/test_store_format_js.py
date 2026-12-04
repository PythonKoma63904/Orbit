"""Runs the JS store-format suite (tests/js/store-format.test.mjs).

The pure store/deals formatting helpers live in app/web/js/store-format.js
(no imports, browser ESM). Node runs the plain-assertion suite directly —
no build tools (mirrors test_home_order_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "store-format.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_store_format_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS store-format tests failed:\n" + result.stdout + result.stderr
