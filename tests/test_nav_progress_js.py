"""Runs the JS nav-progress suite (tests/js/nav-progress.test.mjs).

The top progress-bar controller lives in app/web/js/nav-progress.js (no imports,
browser ESM) and is driven through a fake bar element. Node runs the
plain-assertion suite directly — no build tools (mirrors test_store_format_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "nav-progress.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_nav_progress_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS nav-progress tests failed:\n" + result.stdout + result.stderr
