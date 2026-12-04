"""Runs the JavaScript "Where you left off" suite (tests/js/resume-derive.test.mjs).

`app/web/js/resume-derive.js` decides whether Home leads with the game the
user was in the middle of. The interesting half is when it says NOTHING: it is
absent unless the user has actually been away, which was the downside stated
on the approved design.
"""
import pathlib
import re

import pytest

from tests import node_suites

NODE = node_suites.NODE
ROOT = pathlib.Path(__file__).resolve().parents[1]
SUITE = ROOT / "tests" / "js" / "resume-derive.test.mjs"
JS = ROOT / "app" / "web" / "js"


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_resume_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, (
        "JS resume-derive tests failed:\n" + result.stdout + result.stderr)


def test_home_does_not_re_decide_when_to_show_it():
    """The rule lives in the derive module, not in the view.

    Home's job is to paint it; deciding *whether* there is something to paint
    belongs in one tested place. A second `daysAgo > N` in the view is how the
    band starts appearing on one screen and not another.
    """
    code = (JS / "views" / "home.js").read_text(encoding="utf-8")
    code = re.sub(r"/\*(?:.|\n)*?\*/", "", code)
    code = re.sub(r"(?<!:)//.*$", "", code, flags=re.M)
    assert "resumeCandidate(" in code, "Home never asks for the resume candidate"
    band = code[code.find("mountResumeBand"):]
    band = band[:band.find("\nfunction ")] if "\nfunction " in band else band
    for smell in ("AWAY_DAYS", "86400000", "* 24 * 60"):
        assert smell not in band, (
            f"home.js re-derives the away rule ({smell}) instead of asking "
            "resume-derive.js — one concept, one implementation")


def test_the_band_is_not_a_home_row_toggle():
    """It is not in `home_rows`, and that is deliberate.

    It is not a shelf the user arranges — it is an answer that is absent most of
    the time. Putting it in the row list would offer a checkbox for something
    that usually is not there, which reads as broken.
    """
    from app import config

    rows = config.DEFAULT_SETTINGS["display"]["home_rows"]
    assert "resume" not in rows and "where_you_left_off" not in rows
