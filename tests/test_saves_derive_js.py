"""Runs the JavaScript save-caption suite (tests/js/saves-derive.test.mjs).

saves-derive.js decides what each tile of a game page's "Your saves" row says
(the save's name, or the level and life path, then the time played
and when it was saved.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "saves-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_saves_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS saves-derive tests failed:\n" + result.stdout + result.stderr
