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
        for n in [v.get("title", ""), v.get("intro", ""), *v["notes"]]:
            assert not DEV_SPEAK.search(n), f"dev-speak in v{v['version']}: {n}"


PREFIXES = ("New: ", "Changed: ", "Fixed: ", "Note: ")


def test_every_version_is_a_headline_an_intro_and_labelled_notes():
    """r37, the announcement style: a headline, ONE intro line, then notes
    that each say their card and read as a sentence once the window strips
    the label.

    The first character is judged with the `**` markup stripped — "New:
    **What fits** on the wishlist…" paints as a capital W. A quote mark is
    not a capital: a note that opens with one reads as a fragment in the card.
    """
    bad = []
    for v in _load():
        for k in ("title", "intro"):
            if not (isinstance(v.get(k), str) and v[k].strip()):
                bad.append(f"v{v['version']} has no {k}")
        for n in v["notes"]:
            p = next((p for p in PREFIXES if n.startswith(p)), None)
            if p is None:
                bad.append(f"v{v['version']} note has no New:/Changed:/"
                           f"Fixed:/Note: label: {n[:60]}")
                continue
            first = n[len(p):].replace("**", "")[:1]
            if not (first.isupper() or first.isdigit()):
                bad.append(f"v{v['version']} note starts with {first!r} "
                           f"after its label: {n[:60]}")
    assert not bad, "\n".join(bad[:20])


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
