"""Guard: `app.css` is a manifest, and everything that reads the CSS reads it.

The stylesheet was one 5,755-line file filed by archaeology — section headers
reading "Wave 1/1a", "Round 11", "D86" — so nothing could be found without
grepping. It is now `css/surfaces/*.css`, one file per surface, with `app.css`
as the ordered `@import` list. The browser inlines those imports where they
sit, so **the manifest order is the cascade**.

That split hands the suite a new way to be wrong, and a known one: a guard
that opens `app.css` used to see every rule in the app and now sees
forty-five import lines. It would pass, silently, forever. So the guards go
through `tests/css_sources.resolve()`, and this file guards the resolver:

  * a surface that nothing imports raises rather than being skipped — dead CSS
    to the browser, invisible CSS to every grep-based guard,
  * an import naming a file that isn't there raises,
  * `app.css` itself carries no rules, so the import list really is the order,
  * and the resolved text is the whole app: landmarks from the first surface
    and the last must both be in it, or a resolver that quietly returned little
    would let the hover-clearance tripwire pass on an empty string.
"""
import pathlib
import re

import pytest

from tests import css_sources

CSS_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "web" / "css"


def test_every_surface_file_is_imported_by_the_manifest():
    """A file in surfaces/ that app.css never imports ships to nobody."""
    css_sources.resolve(CSS_DIR)          # raises if one is orphaned


def test_the_resolver_refuses_an_orphaned_surface(tmp_path):
    (tmp_path / "surfaces").mkdir()
    (tmp_path / "app.css").write_text('@import "surfaces/a.css";', encoding="utf-8")
    (tmp_path / "motion.css").write_text("", encoding="utf-8")
    (tmp_path / "surfaces" / "a.css").write_text(".a{color:red}", encoding="utf-8")
    (tmp_path / "surfaces" / "b.css").write_text(".b{color:blue}", encoding="utf-8")
    with pytest.raises(AssertionError, match="b.css"):
        css_sources.resolve(tmp_path)


def test_the_resolver_refuses_an_import_with_no_file(tmp_path):
    (tmp_path / "surfaces").mkdir()
    (tmp_path / "app.css").write_text('@import "surfaces/gone.css";', encoding="utf-8")
    (tmp_path / "motion.css").write_text("", encoding="utf-8")
    with pytest.raises(FileNotFoundError, match="gone.css"):
        css_sources.resolve(tmp_path)


def test_app_css_is_only_a_manifest():
    """No rule may live beside the imports, or the cascade has two homes.

    `@import` is also only legal at the top of a stylesheet: a rule written
    above one would make the browser drop that import entirely.
    """
    body = (CSS_DIR / "app.css").read_text(encoding="utf-8")
    body = re.sub(r"/\*.*?\*/", "", body, flags=re.S)          # comments
    body = re.sub(r"""^@import\s+["'][^"']+["']\s*;""", "", body, flags=re.M)
    stripped = "\n".join(ln for ln in body.split("\n") if ln.strip())
    assert not stripped.strip(), (
        "app.css must be the import list and nothing else — a rule here would "
        f"be a second place the cascade is decided:\n{stripped[:400]}")


def test_the_resolved_cascade_is_the_whole_app():
    """Landmarks from the first surface, the last, and motion.css.

    Without this, a resolver that returned an empty string would make every
    grep-based guard in the suite pass by finding nothing to complain about.
    """
    css = css_sources.resolve(CSS_DIR)
    for landmark in (
            "--card-lift",        # tokens-and-base.css, the first import
            ".fs-row",            # couch.css, in the middle
            ".tb-pill",           # library-toolbar.css, the last import
            "prefers-reduced",    # motion.css, linked after app.css
    ):
        assert landmark in css, (
            f"{landmark!r} is missing from the resolved cascade — the CSS "
            "guards are reading less than the browser does")
    assert len(css.splitlines()) > 5000, (
        f"the resolved cascade is only {len(css.splitlines())} lines")
