"""Runs the JavaScript Stats-page data-layer suite (tests/js/stats-derive.test.mjs).

The cinematic Stats page's pure derivations live in app/web/js/stats-derive.js
(genre hours, most-played, acclaimed, play-next, library composition). Node is
present, so we exercise it directly — no build tools, no framework, just `node`
running plain assertions (mirrors test_pick_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "stats-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_stats_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS stats-derive tests failed:\n" + result.stdout + result.stderr
