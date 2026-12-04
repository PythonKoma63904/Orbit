"""Runs the JavaScript calendar-derive suite (tests/js/calendar-derive.test.mjs).

Month-grid date math for the release calendar (wave 4) lives in
app/web/js/calendar-derive.js (pure, browser ESM). Mirrors test_pick_js.py.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "calendar-derive.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_calendar_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, \
        "JS calendar tests failed:\n" + result.stdout + result.stderr
