"""Runs the JavaScript backup-diff suite (tests/js/backup-diff-derive.test.mjs).

The Backup screen's "what has changed since your last backup" line is derived
in app/web/js/backup-diff-derive.js — every count can legitimately be missing,
and each missing half has a different honest answer. Node is present, so we
exercise it directly (mirrors test_collection_derive_js.py).
"""
import pathlib

import pytest

from tests import node_suites

NODE = node_suites.NODE
SUITE = (pathlib.Path(__file__).resolve().parents[1]
         / "tests" / "js" / "backup-diff-derive.test.mjs")


@pytest.mark.skipif(NODE is None, reason=node_suites.SKIP_REASON)
def test_js_backup_diff_derive_suite():
    result = node_suites.run(NODE, SUITE)
    assert result.returncode == 0, ("JS backup-diff tests failed:\n"
                                    + result.stdout + result.stderr)
