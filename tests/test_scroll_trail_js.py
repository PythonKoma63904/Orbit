"""Runs the JavaScript scroll-trail unit suite (tests/js/scroll-trail.test.mjs).

`app/web/js/scroll-trail.js` is the router's pure "where was I?" memory — no
DOM, no timers — so plain `node` exercises it directly, like the search suite.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "scroll-trail.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_scroll_trail_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, (
        "JS scroll-trail tests failed:\n" + result.stdout + result.stderr)
