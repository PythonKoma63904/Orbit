"""Runs the JS fullscreen focus-model suite (tests/js/fs-input.test.mjs).

The couch-mode navigation logic lives in app/web/js/fs-input.js (pure, browser
ESM). Node is present, so we exercise it directly (mirrors test_search_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "fs-input.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_fs_input_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS fs-input tests failed:\n" + result.stdout + result.stderr
