"""Runs the JavaScript orbit-mark suite (tests/js/orbit-mark.test.mjs).

The one orbit mark (app/web/js/orbit-mark.js) is a pure HTML
builder, so its drawing, ids, order and icon numbers are checked without a
browser; tests/test_orbit_mark.py has the static and painted halves.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "orbit-mark.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_orbit_mark_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, ("JS orbit-mark tests failed:\n"
                                    + result.stdout + result.stderr)
