"""Static guard: every HTTP call in an account-sync connector must carry a
timeout. `requests` waits FOREVER by default, and the connectors run on the
ScanScheduler thread — one hung platform endpoint would silently stall every
future auto-scan until the app restarts (found by the 2026-07-02 fetch audit).
Mirrors the static-guard pattern of test_card_hover_clearance.py.
"""
import ast
from pathlib import Path

SYNC_DIR = Path(__file__).resolve().parents[1] / "app" / "sync"


def _http_calls(tree):
    """Yield (lineno, call) for every self._get(...) / self._post(...) call."""
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        f = node.func
        if (isinstance(f, ast.Attribute) and f.attr in ("_get", "_post")
                and isinstance(f.value, ast.Name) and f.value.id == "self"):
            yield node.lineno, node


def test_every_sync_http_call_has_a_timeout():
    missing = []
    for py in sorted(SYNC_DIR.glob("*_sync.py")):
        tree = ast.parse(py.read_text(encoding="utf-8"))
        for lineno, call in _http_calls(tree):
            kwargs = {k.arg for k in call.keywords}
            if "timeout" not in kwargs:
                missing.append(f"{py.name}:{lineno}")
    assert not missing, (
        "sync HTTP calls without a timeout (a hung endpoint would stall the "
        f"scan scheduler forever): {missing}")
