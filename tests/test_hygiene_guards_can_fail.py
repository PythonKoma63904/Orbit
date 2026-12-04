"""The static bans in test_js_hygiene.py, shown to FAIL on a planted violation.

Round 23 found seven guards in this suite that could not fail; the audit after
it found more, each blind in a specific way. This file keeps the blind spots
closed permanently: every case below is a spelling an earlier version of the
guard let through. (The two-way proof on a whole scratch copy of the repo was
done when the guards were tightened; these are the cheap regression half.)
"""
import re

from tests import test_js_hygiene as h
from tests import ui_sources as u


def _dialogs(js):
    return h._native_dialog_hits([("t", u.strip_js_comments(js))])


# --- native dialogs ---------------------------------------------------------

def test_a_url_in_a_string_does_not_hide_the_call_after_it():
    # the old `//[^\n]*` strip deleted everything after the `//` in the URL
    assert _dialogs('const u = "http://x"; alert("x");')


def test_a_real_comment_is_still_a_comment():
    assert not _dialogs('foo(); // alert("x")\n/* confirm("y") */ bar();')


def test_a_regex_literal_with_a_slash_is_not_a_comment():
    assert _dialogs("const r = /a\\/\\/b/; prompt('x');")


def test_global_aliases_are_the_same_dialog():
    for call in ("globalThis.alert('x')", "self.confirm('x')",
                 "top.prompt('x')", "parent.alert('x')", "window.alert('x')"):
        assert _dialogs(call), call


def test_the_app_dialog_helpers_are_not_flagged():
    assert not _dialogs("appAlert('x'); appConfirm('y'); dlg.alert('z');")


def test_inline_html_script_and_handlers_are_read():
    html = '<button onclick="confirm(1)">x</button><script>alert(2)</script>'
    chunks = u.js_chunks(html)
    assert len(chunks) == 2
    assert h._native_dialog_hits([("t", c) for c in chunks])


# --- emoji ------------------------------------------------------------------

def test_default_emoji_in_the_bmp_are_caught():
    for ch in ("⏺", "⏹", "⌛", "☕", "⚡", "⏸"):
        assert h._emoji_hits(f'x = "{ch}"', "t"), hex(ord(ch))


def test_the_sanctioned_typographic_glyphs_are_allowed():
    for ch in "★☆✓✕→↑↓○□△" \
              "☰▶◀":
        assert not h._emoji_hits(f'x = "{ch}"', "t"), hex(ord(ch))


def test_escape_spelled_emoji_are_decoded():
    for text in (r'"\u{1F3B2}"', r'"🎲"', r'"\U0001F3B2"',
                 '"&#x1F3B2;"', '"&#127922;"', r'"⚡"',
                 r'"\N{HIGH VOLTAGE SIGN}"'):
        assert h._emoji_hits(text, "t"), text
    assert h._emoji_hits('content: "\\1F3B2"', "t", ".css")


def test_an_escaped_ordinary_character_is_fine():
    assert not h._emoji_hits(r'"é → &#65; \n \t"', "t")


# --- grid tracks ------------------------------------------------------------

def test_a_wrapped_auto_fill_track_is_still_a_stretching_track():
    css = ".a { grid-template-columns: repeat(auto-fill,\n  minmax(240px, 1fr)); }"
    assert h._auto_fill_offenders([("t", css)])
    assert not h._auto_fill_offenders(
        [("t", ".a { grid-template-columns: repeat(auto-fill, 180px); }")])


def test_fr_and_fit_content_rows_are_intrinsic():
    for decl in ("grid-auto-rows: 1fr", "grid-auto-rows: fit-content(60px)",
                 "grid-auto-rows: 66px auto", "grid-auto-rows: minmax(60px, 66px)"):
        assert h._intrinsic_row_offenders([("t", f".a {{ {decl}; }}")]), decl
    assert not h._intrinsic_row_offenders([("t", ".a { grid-auto-rows: 66px; }")])


# --- aspect-ratio -----------------------------------------------------------

def test_aspect_ratio_is_caught_in_js_html_and_as_a_padding_hack():
    for text in ('el.style.aspectRatio = "1"', '"aspect-ratio: 1 / 1"',
                 "<style>.b{aspect-ratio:1}</style>",
                 ".box { padding-bottom: 56.25%; }"):
        assert h._aspect_offenders([("t", text)]), text
    assert not h._aspect_offenders([("t", ".box { padding: 10px; }")])


# --- tooltips ---------------------------------------------------------------

def test_the_tooltip_pattern_sees_escaped_quotes_and_template_strings():
    for text in ('<b title="x">', "'<b title=\\\"hi\\\">'", "`<b title='x'>`",
                 'el.setAttribute("title", t)'):
        assert h.NATIVE_TIP_ATTR.search(text), text
    assert not h.NATIVE_TIP_ATTR.search("const title = x; data-tip=\"y\"")


def test_served_markup_includes_the_popup_pages():
    labels = {label for label, _, _ in u.served_markup()}
    assert "app/hotkey_pages.py" in labels and "app/splash.py" in labels
    assert re.search(r"<", " ".join(t for _, _, t in u.served_markup()))
