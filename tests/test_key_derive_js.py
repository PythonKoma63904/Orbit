"""Runs the JavaScript "paste a key" suite (tests/js/key-derive.test.mjs).

key-derive.js reads which store a CD key belongs to from its shape, and where
each store redeems one.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "key-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_key_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS key-derive tests failed:\n" + result.stdout + result.stderr
