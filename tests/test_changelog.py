"""The changelog (wave 9) — guards the single source of truth:
app/web/changelog.json must parse, carry valid strictly-descending semantic
versions with dates and plain-text notes, and never leak dev-speak."""
import json
import pathlib
import re

CHANGELOG = (pathlib.Path(__file__).resolve().parents[1]
             / "app" / "web" / "changelog.json")
SEMVER = re.compile(r"^\d+\.\d+\.\d+$")
# words that mean a note was written for developers, not the user
DEV_SPEAK = re.compile(
    r"\b(migration|endpoint|refactor|\.py|\.js|\.css|sql|regression"
    r"|pytest|fixture)\b", re.IGNORECASE)


def _load():
    return json.loads(CHANGELOG.read_text(encoding="utf-8"))


def test_changelog_parses_and_shapes():
    log = _load()
    assert isinstance(log, list) and log
    for v in log:
        assert SEMVER.match(v["version"]), v["version"]
        assert re.match(r"^\d{4}-\d{2}-\d{2}$", v["date"])
        assert v["notes"] and all(isinstance(n, str) and n.strip()
                                  for n in v["notes"])


def test_versions_strictly_descending():
    nums = [tuple(map(int, v["version"].split("."))) for v in _load()]
    assert nums == sorted(nums, reverse=True)
    assert len(set(nums)) == len(nums)


def test_history_reaches_day_one():
    log = _load()
    assert log[-1]["version"] == "0.1.0"
    assert log[-1]["date"] == "2026-06-12"        # the first ever prompt


def test_notes_are_user_language():
    for v in _load():
        for n in v["notes"]:
            assert not DEV_SPEAK.search(n), f"dev-speak in v{v['version']}: {n}"


def test_no_merge_conflict_markers_survive_in_the_changelog():
    """A merge resolved everywhere except here, then `git add -A`.

    changelog.json takes a new entry at the TOP on every branch, so it conflicts
    on essentially every merge — and unlike a .py or .js file, nothing refuses
    to load it at import time. It shipped once (2026-09-04) with the markers
    still in, which broke the What's-new window and four tests at once.
    """
    raw = CHANGELOG.read_text(encoding="utf-8")
    for marker in ("<<<<<<<", "=======", ">>>>>>>"):
        assert marker not in raw, (
            f"changelog.json still contains a {marker!r} merge marker")
