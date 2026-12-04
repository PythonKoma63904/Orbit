"""Runs the JS loading-primitives suite (tests/js/loading.test.mjs).

The shared spinner + skeleton HTML builders live in app/web/js/loading.js
(no imports, browser ESM). Node runs the plain-assertion suite directly —
no build tools (mirrors test_store_format_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "loading.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_loading_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS loading tests failed:\n" + result.stdout + result.stderr
