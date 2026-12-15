"""The Shelf's two style keys and the library view it adds.

`display.shelf_style` (desktop) and `display.couch.shelf_style` (couch) are
Glide by default; anything the reader does not know reads as Glide. The
reader is JavaScript (app/web/js/shelf-derive.js), so these tests ask Node.
The server keeps no per-value validator for nested choices (couch.layout and
library_view have none either), so the reader is the one place an unknown
style is turned into Glide.
"""
import json
import pathlib
import subprocess

import pytest

from app import config
from tests import node_suites

ROOT = pathlib.Path(__file__).resolve().parents[1]
DERIVE = ROOT / "app" / "web" / "js" / "shelf-derive.js"
LOOKS = ROOT / "app" / "web" / "js" / "looks.js"

_HARNESS = """
import { readFileSync } from "node:fs";
const src = readFileSync(process.argv[1], "utf8");
const M = await import("data:text/javascript," + encodeURIComponent(src));
process.stdout.write(JSON.stringify(%s));
"""


def _js(module: pathlib.Path, expr: str):
    if node_suites.NODE is None:
        pytest.skip(node_suites.SKIP_REASON)
    out = subprocess.run([node_suites.NODE, "--input-type=module", "-e",
                          _HARNESS % expr, str(module)],
                         capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert out.returncode == 0, out.stderr
    return json.loads(out.stdout)


def test_shelf_style_defaults_to_glide_on_desktop_and_couch():
    display = config.DEFAULT_SETTINGS["display"]
    assert display["shelf_style"] == "glide"
    assert display["couch"]["shelf_style"] == "glide"


@pytest.mark.parametrize("value", ["bogus", "", "ORBIT", None, 3, ["orbit"]])
def test_an_unknown_shelf_style_reads_as_glide(value):
    assert _js(DERIVE, f"M.shelfStyleOf({json.dumps(value)})") == "glide"


@pytest.mark.parametrize("style", ["glide", "orbit", "spines"])
def test_a_known_shelf_style_reads_as_itself(style):
    assert _js(DERIVE, f"M.shelfStyleOf({json.dumps(style)})") == style


def test_shelf_is_a_library_view_value():
    assert _js(DERIVE, "M.LIBRARY_VIEWS") == ["grid", "list", "shelf"]
    assert _js(DERIVE, 'M.libraryViewOf("shelf")') == "shelf"
    assert _js(DERIVE, 'M.libraryViewOf("bogus")') == "grid"
    # the Shelf never becomes the default library view (A4)
    assert config.DEFAULT_SETTINGS["display"]["library_view"] == "grid"


def test_shelf_style_is_in_the_reset_and_not_in_a_look():
    reset = _js(LOOKS, "M.RESET_KEYS")
    assert "shelf_style" in reset
    named = [k for _, keys in _js(LOOKS, "M.RESET_GROUPS") for k in keys]
    assert named.count("shelf_style") == 1
    # Not a Look key: every Look must set every LOOK_KEYS entry, so a Look
    # would switch the user's Shelf to Glide and unlight its chip for Orbit/Spines.
    assert "shelf_style" not in _js(LOOKS, "M.LOOK_KEYS")
    # the couch style is the TV's own, never reset by the desktop button
    assert "couch" in _js(LOOKS, "M.KEEP_KEYS")


def test_settings_offers_the_three_styles_the_reader_knows():
    # settings-model.js cannot import shelf-derive.js (its loader reads it off
    # disk), so the two lists are kept equal here instead.
    model = ROOT / "app" / "web" / "js" / "settings-model.js"
    offered = [v for v, _ in _js(model, "M.SHELF_STYLE_OPTIONS")]
    assert offered == _js(DERIVE, "M.SHELF_STYLES") == ["glide", "orbit", "spines"]
    # No Settings row yet: settings-model.test.mjs requires each row's label to
    # be a desktop word, and "Shelf style" reaches the desktop only once the desktop pick exists.
    # The couch row and the desktop pick add it together.


def test_the_shelf_icon_exists():
    icons = (ROOT / "app" / "web" / "js" / "icons.js").read_text(encoding="utf-8")
    assert "\n  shelf: '" in icons
