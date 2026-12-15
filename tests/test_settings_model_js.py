"""Runs the JS settings-model suite (tests/js/settings-model.test.mjs)."""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "settings-model.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_settings_model_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, (
        "JS settings-model tests failed:\n" + result.stdout + result.stderr)
