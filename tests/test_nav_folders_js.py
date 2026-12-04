"""Runs the JavaScript sidebar-folders suite (tests/js/nav-folders.test.mjs).

The pure folder logic lives in app/web/js/nav-folders.js (browser ESM). Node is
present, so we exercise it directly — no build tools, no test framework
(mirrors test_home_order_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "nav-folders.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_nav_folders_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS nav-folders tests failed:\n" + result.stdout + result.stderr
