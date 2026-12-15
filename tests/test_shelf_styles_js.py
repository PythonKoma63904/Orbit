"""Runs the JavaScript Shelf style suite (tests/js/shelf-styles.test.mjs).

The three Shelf styles (Glide, Orbit, Spines) are the design's numbers;
their dims() and layout() are pure, so Node exercises them directly. Mirrors
test_backlog_derive_js.py.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "shelf-styles.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_shelf_styles_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS shelf style tests failed:\n" + result.stdout + result.stderr
