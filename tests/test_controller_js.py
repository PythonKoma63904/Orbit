"""Runs the JS controller suite (tests/js/controller.test.mjs).

The controller-support helpers live in app/web/js/controller.js (pure browser
ESM). Node is present, so we exercise it directly (mirrors test_fs_input_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "controller.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_controller_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS controller tests failed:\n" + result.stdout + result.stderr
