"""Runs the JavaScript refund-window suite (tests/js/refund-derive.test.mjs).

refund-derive.js decides the "Still refundable on Steam" line on a new game's
page: when it shows, when it turns amber, what it says.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "refund-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_refund_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS refund-derive tests failed:\n" + result.stdout + result.stderr
