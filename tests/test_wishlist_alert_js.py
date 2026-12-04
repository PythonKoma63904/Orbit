"""Runs the price-alert suite (tests/js/wishlist-alert.test.mjs) and pins that
the two places that ask for an alert price share it (audit V2-01).

The card's bell and the detail page's button were two hand-written prompts that
told the user two different things about the same feature and validated differently.
The pure parts are Node-tested; these guards keep the second copy from growing
back.
"""
import pathlib
import re

import pytest

from tests import node_suites

ROOT = pathlib.Path(__file__).resolve().parents[1]
JS = ROOT / "app" / "web" / "js"
NODE = node_suites.NODE
SUITE = ROOT / "tests" / "js" / "wishlist-alert.test.mjs"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_wishlist_alert_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, (
        "JS wishlist-alert tests failed:\n" + result.stdout + result.stderr)


def test_both_alert_editors_use_the_one_shared_prompt():
    for name in ("views/wishlist.js", "views/wishlist-game.js"):
        src = (JS / name).read_text(encoding="utf-8")
        assert "askAlertPrice" in src, f"{name} must ask through wishlist-alert.js"
        assert "appPrompt" not in src or "Price alert" not in src, (
            f"{name} still builds its own 'Price alert' prompt")


def test_the_old_alert_sentences_are_gone_everywhere():
    """'Leave empty to stop alerting' / 'to alert on any price drop' / 'no price
    alert set' were each false: an empty price leaves the default rules ON."""
    offenders = []
    for path in JS.rglob("*.js"):
        if path.name == "wishlist-alert.js":
            continue
        text = path.read_text(encoding="utf-8")
        for pat in (r"Leave empty to (alert|stop)", r"no price alert set",
                    r"stop alerting"):
            if re.search(pat, text, re.I):
                offenders.append(f"{path.relative_to(JS)}: {pat}")
    assert not offenders, (
        "the price-alert wording lives in wishlist-alert.js only: " + str(offenders))
