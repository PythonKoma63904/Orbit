"""Runs the JavaScript similar-shelf suite (tests/js/similar.test.mjs).

"More like this — from your shelf" (wave 5) lives in app/web/js/similar.js
(pure, browser ESM). Mirrors test_pick_js.py.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "similar.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_similar_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, \
        "JS similar tests failed:\n" + result.stdout + result.stderr
