"""Runs the JavaScript Looks suite (tests/js/looks.test.mjs).

The five named Looks live in app/web/js/looks.js (pure, browser ESM). Node is
present, so we exercise it directly — no build tools, no test framework, just
`node` running plain assertions (mirrors test_home_order_js.py).

A Look is a shortcut over `display` settings that already exist, which is the
whole reason it is safe: nothing new enters the cascade, so none of the iron
rules has to be re-proved. The tests hold that line — a Look may only write
keys in LOOK_KEYS, and it must write ALL of them (a Look that left one out
would inherit whatever was there before, so picking it from two different
starting points would give two different screens).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = pathlib.Path(__file__).resolve().parents[1] / "tests" / "js" / "looks.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_looks_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, "JS looks tests failed:\n" + result.stdout + result.stderr


def test_every_look_key_is_a_real_display_setting():
    """A Look may only write settings the schema declares.

    Everything a Look touches must already exist, or picking a Look would
    create undeclared keys — the exact rot tests/test_settings_schema.py was
    written for. (`display.look`, the Look's NAME, was written and read by
    nothing and is gone — config.DEAD_KEYS prunes it from old files.)
    """
    from app import config

    src = (pathlib.Path(__file__).resolve().parents[1]
           / "app" / "web" / "js" / "looks.js").read_text(encoding="utf-8")
    import re
    keys = re.search(r"export const LOOK_KEYS = \[(.*?)\]", src, re.S).group(1)
    declared = set(config.DEFAULT_SETTINGS["display"])
    for key in re.findall(r'"([a-z_]+)"', keys):
        assert key in declared, (
            f"a Look writes display.{key}, which is not in DEFAULT_SETTINGS")
    assert "look" not in declared, "display.look is dead — nothing reads it"


def _js_list(name):
    import re
    src = (pathlib.Path(__file__).resolve().parents[1]
           / "app" / "web" / "js" / "looks.js").read_text(encoding="utf-8")
    body = re.search(rf"export const {name} = \[(.*?)\];", src, re.S).group(1)
    return set(re.findall(r'"([a-z_]+)"', body))


def test_the_reset_has_decided_about_every_display_setting():
    """Reset-to-shipped must classify EVERY `display` key, deliberately.

    The button sits next to the user's library and has no undo, so "what does it not
    touch?" is the whole feature. A key in neither list is a key nobody decided
    about — and the failure mode is silent and one-directional: add a setting,
    forget to classify it, and a reset either wipes something personal or
    leaves a stale value behind that makes the reset look broken.
    """
    from app import config

    declared = set(config.DEFAULT_SETTINGS["display"])
    reset, keep = _js_list("RESET_KEYS"), _js_list("KEEP_KEYS")

    unclassified = sorted(declared - reset - keep)
    assert not unclassified, (
        "these display settings are in neither RESET_KEYS nor KEEP_KEYS in "
        "app/web/js/looks.js, so 'put everything back' has no opinion about "
        f"them: {unclassified}")

    both = sorted(reset & keep)
    assert not both, f"classified as both reset and keep: {both}"

    stale = sorted((reset | keep) - declared)
    assert not stale, (
        f"these are classified but no longer exist in the schema: {stale}")

