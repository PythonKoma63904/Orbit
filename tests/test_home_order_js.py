"""Runs the JavaScript Home shelf-order suite (tests/js/home-order.test.mjs).

The declarative Home row order lives in app/web/js/home-order.js (pure, browser
ESM). Node is present, so we exercise it directly — no build tools, no test
framework, just `node` running plain assertions (mirrors test_pick_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "home-order.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_home_order_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS home-order tests failed:\n" + result.stdout + result.stderr


DEDUPE = (pathlib.Path(__file__).resolve().parents[1]
          / "tests" / "js" / "home-order.dedupe.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_home_shelf_dedupe_suite():
    """Round 7: no game twice on Home. A real "Make a dent" held 12 games and all
    12 were also in "Top rated" right below it."""
    result = node_suites.run(NODE, DEDUPE)
    assert result.returncode == 0, ("JS shelf-dedupe tests failed:\n"
                                    + result.stdout + result.stderr)
