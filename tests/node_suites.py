"""One runner for every `tests/js/*.test.mjs` suite (the `test_*_js.py`
wrappers all go through here).

Two ways the old wrappers could pass while testing nothing:

  * **node missing** -> `skipif(reason="node is not installed")`. A quiet
    skip. The Edge nets say "DID NOT RUN. Check by hand ..." and print what to
    verify; the Node suites cover the pure logic behind every screen (filters,
    stats, couch focus, price alerts, ...) and deserved the same voice.
    `conftest.pytest_report_header` also prints it at the top of every run.
  * **a suite that ran zero tests** -> exit 0. Each suite is a hand-rolled
    harness (`t("name", fn)` prints `ok   - name`, then `all X tests passed`),
    so an import that quietly stops registering tests, or a harness whose
    `t()` calls were deleted, still exits 0 and prints its green summary.
    `run()` therefore insists on at least one `ok` line (or, for the five
    assert-style suites that print a single `<name> ok` line, exactly that).
"""
import shutil
import subprocess
from pathlib import Path

NODE = shutil.which("node")


def suite_count() -> int:
    """How many suites live in tests/js - counted, so no message goes stale."""
    return len(list((Path(__file__).parent / "js").glob("*.test.mjs")))

SKIP_REASON = (
    "node is not installed — the Node suites DID NOT RUN. These are the pure "
    "logic tests behind the screens (filters, stats, couch focus model, "
    "price alerts, play signals, ...). Install Node and re-run before "
    "trusting this build, or check by hand: filter + sort the library, open "
    "Stats to the finale, drive the couch UI with a controller, and set a "
    "price alert.")


def count_ok(stdout: str) -> int:
    return sum(1 for line in stdout.splitlines() if line.startswith("ok"))


def ran_something(stdout: str) -> bool:
    """True if the suite plainly executed assertions."""
    if count_ok(stdout) >= 1:
        return True
    lines = [l.strip() for l in stdout.splitlines() if l.strip()]
    # the assert-style suites: one line, "<suite>.test.mjs ok"
    return len(lines) == 1 and lines[0].lower().endswith(" ok")


def run(node, suite):
    """Run one suite; return the CompletedProcess. A pass that executed no
    tests is turned into a failing returncode with an explanation."""
    result = subprocess.run([node, str(suite)], capture_output=True,
                            text=True, encoding="utf-8", errors="replace")
    if result.returncode == 0 and not ran_something(result.stdout):
        result.returncode = 1
        result.stderr += (f"\n{suite}: exited 0 but ran ZERO tests (no 'ok' "
                          "lines) — the suite's tests are not registering.")
    return result
