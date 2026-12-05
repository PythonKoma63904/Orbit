"""Runs tests/js/update-derive.test.mjs under pytest (node, no build tools).

What Settings → Automation → Updates says for each state of orbit's own
updater (app/updater.py) lives in app/web/js/update-derive.js.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1] / "tests" / "js"
         / "update-derive.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_update_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, ("JS update-derive tests failed:\n"
                                    + result.stdout + result.stderr)
