"""Runs the JS library-sort suite (tests/js/library-sort.test.mjs)."""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "library-sort.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_library_sort_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, (
        "JS library-sort tests failed:\n" + result.stdout + result.stderr)
