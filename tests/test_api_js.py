"""Runs the JavaScript api.js unit suite (tests/js/api.test.mjs).

Not the Flask API (that is tests/test_api.py): this is the browser-side wrapper
and the error TEXT it hands every `appAlert(err.message)` in the app.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "api.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_api_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS api tests failed:\n" + result.stdout + result.stderr
