"""Runs the JS store-derive suite (tests/js/store-derive.test.mjs)."""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "store-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_store_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS store-derive tests failed:\n" + result.stdout + result.stderr
