"""Runs the JavaScript API key assistant suite (tests/js/api-keys-derive.test.mjs).

api-keys-derive.js decides whose key a copied word is (IGDB via Twitch,
SteamGridDB, IsThereAnyDeal), which box it goes in, and the one status line
that says which step the user is on.
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "api-keys-derive.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_api_keys_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS api-keys-derive tests failed:\n" + result.stdout + result.stderr
