"""Write the couch feature-coverage page from the coverage data.

    python tools/couch_feature_coverage.py

The table is built by tests/couch_coverage.py `render_doc()`, the same module
tests/test_couch_coverage.py reads, so the doc and the guard cannot drift. Run
it after editing tests/fixtures/couch-coverage.json.
"""
import pathlib
import sys

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from tests import couch_coverage  # noqa: E402


def main():
    text = couch_coverage.render_doc()
    # LF endings whatever the platform: the test compares the file as read
    with open(couch_coverage.DOC, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    print(f"wrote {couch_coverage.DOC} ({text.count(chr(10))} lines)")


if __name__ == "__main__":
    main()
