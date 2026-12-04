"""Runs the JavaScript Riot-exe-hint suite (tests/js/riot-hint.test.mjs).

isRiotExe (app/web/js/riot-hint.js) is the pure check the Add-game modal uses to
nudge that a Riot game launches through the Riot Client. Node runs it directly —
no build tools, no framework (mirrors test_labels_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "riot-hint.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_riot_hint_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS riot-hint tests failed:\n" + result.stdout + result.stderr
