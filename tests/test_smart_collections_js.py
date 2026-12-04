"""Runs the JavaScript smart-collections unit suite (tests/js/smart-collections.test.mjs).

The built-in rule-driven collections live in app/web/js/smart-collections.js (pure,
browser ESM). Node is present, so we exercise it directly — no build tools, no test
framework, just `node` running plain assertions (mirrors test_filters_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "smart-collections.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_smart_collections_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS smart-collections tests failed:\n" + result.stdout + result.stderr
