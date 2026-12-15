"""Runs the JS dialog-host suite (tests/js/dialog-host.test.mjs): while couch is
up, every dialogs.js question is asked inside couch."""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "dialog-host.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_dialog_host_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, (
        "JS dialog-host tests failed:\n" + result.stdout + result.stderr)
