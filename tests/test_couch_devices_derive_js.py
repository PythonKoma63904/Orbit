"""Runs the Settings → Couch mode device-rows suite
(tests/js/couch-devices-derive.test.mjs)."""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1] / "tests" / "js"
         / "couch-devices-derive.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_couch_devices_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, ("JS couch-devices-derive tests failed:\n"
                                    + result.stdout + result.stderr)
