"""Couch's Settings model (app/web/js/settings-model.js) writes only real
settings, and only values the server takes.

Couch draws Settings from that model and PATCHes `patchFor(path, value)`; a
path that isn't in DEFAULT_SETTINGS is refused (an unknown top-level key) or,
nested, silently kept as junk that nothing reads — a switch that moves and
does nothing. Each choice and each end of a number's range goes through
`config.apply_patch`, the one door PUT /api/settings uses.
"""
import copy
import json
import pathlib
import subprocess

import pytest

from app import config
from tests import node_suites

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODEL = ROOT / "app" / "web" / "js" / "settings-model.js"

_DUMP = """
import { readFileSync } from "node:fs";
const src = readFileSync(process.argv[1], "utf8");
const M = await import("data:text/javascript," + encodeURIComponent(src));
process.stdout.write(JSON.stringify(M.allRows()));
"""


@pytest.fixture(scope="module")
def rows():
    if node_suites.NODE is None:
        pytest.skip(node_suites.SKIP_REASON)
    out = subprocess.run([node_suites.NODE, "--input-type=module", "-e", _DUMP,
                          str(MODEL)], capture_output=True, text=True,
                         encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def _default_at(path: str):
    node = config.DEFAULT_SETTINGS
    for key in path.split("."):
        assert isinstance(node, dict) and key in node, (
            f"'{path}' is not a key of DEFAULT_SETTINGS")
        node = node[key]
    return node


def _patch(path: str, value) -> dict:
    for key in reversed(path.split(".")):
        value = {key: value}
    return value


def _accepts(path: str, value) -> bool:
    settings = copy.deepcopy(config.DEFAULT_SETTINGS)
    try:
        config.apply_patch(settings, _patch(path, value))
    except config.SettingsError:
        return False
    node = settings
    for key in path.split("."):
        node = node[key]
    return node == value


def test_settings_model_paths_are_real_settings(rows):
    paths = [p for r in rows for p in (r.get("path"), r.get("writes")) if p]
    assert len(paths) > 40, "the model lost most of its rows"
    for path in paths:
        _default_at(path)


def test_every_choice_is_one_the_server_accepts(rows):
    for r in rows:
        if r["kind"] == "choice" and r.get("path") and r.get("options"):
            for opt in r["options"]:
                assert _accepts(r["path"], opt["value"]), (
                    f"PATCH refuses {r['path']} = {opt['value']!r}")
        if r["kind"] == "toggle" and r.get("path"):
            assert isinstance(_default_at(r["path"]), bool), f"{r['path']} is no switch"
            assert _accepts(r["path"], True) and _accepts(r["path"], False)


def test_a_number_row_has_the_servers_range(rows):
    numbers = [r for r in rows if r["kind"] == "number"]
    assert numbers
    for r in numbers:
        assert _accepts(r["path"], r["min"]) and _accepts(r["path"], r["max"])
        assert not _accepts(r["path"], r["min"] - 1), f"{r['path']}: min is not the server's"
        assert not _accepts(r["path"], r["max"] + 1), f"{r['path']}: max is not the server's"
