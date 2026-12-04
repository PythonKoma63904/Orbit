"""Runs the JavaScript banner-copy helper suite (tests/js/text.test.mjs).

firstSentence lives in app/web/js/text.js (pure, browser ESM). Node is present,
so we exercise it directly — no build tools, just `node` running plain
assertions (mirrors test_pick_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "text.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_text_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS text tests failed:\n" + result.stdout + result.stderr
