"""Guards the guard that runs the Node suites (tests/node_suites.py).

The `test_*_js.py` wrappers used to pass on exit code alone and skip
quietly without node. Red checks use throwaway .mjs files, never the real
suites."""
import pytest

from tests import node_suites

needs_node = pytest.mark.skipif(node_suites.NODE is None,
                                reason=node_suites.SKIP_REASON)


def test_the_skip_reason_is_loud():
    assert "DID NOT RUN" in node_suites.SKIP_REASON
    assert "by hand" in node_suites.SKIP_REASON


def test_ran_something_wants_ok_lines_or_a_single_ok_summary():
    assert node_suites.ran_something("ok   - a\nok   - b\n\nall x tests passed\n")
    assert node_suites.ran_something("budget.test.mjs ok\n")
    assert not node_suites.ran_something("\nall x tests passed\n")
    assert not node_suites.ran_something("")


@needs_node
def test_a_suite_that_registered_no_tests_fails_even_at_exit_zero(tmp_path):
    empty = tmp_path / "empty.test.mjs"
    empty.write_text('console.log("all empty tests passed");\n',
                     encoding="utf-8")
    result = node_suites.run(node_suites.NODE, empty)
    assert result.returncode != 0 and "ZERO tests" in result.stderr


@needs_node
def test_a_suite_with_ok_lines_passes(tmp_path):
    good = tmp_path / "good.test.mjs"
    good.write_text('console.log("ok   - one");\n', encoding="utf-8")
    assert node_suites.run(node_suites.NODE, good).returncode == 0


@needs_node
def test_a_failing_suite_still_fails(tmp_path):
    bad = tmp_path / "bad.test.mjs"
    bad.write_text('console.log("ok   - one"); process.exit(1);\n',
                   encoding="utf-8")
    assert node_suites.run(node_suites.NODE, bad).returncode == 1
