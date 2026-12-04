"""`app.hotkey_pages` — the two Ctrl+Alt popup windows (quick note, summon).

These are the only user-facing surfaces built as one big Python string instead
of files under `app/web/`, which is exactly why they need their own guard: the
frontend hygiene nets in `tests/test_js_hygiene.py` walk *files*, so nothing
else in the suite ever looks at this markup.

Three things can go wrong here and only here:
  * a game TITLE is pasted into HTML — it must go through html.escape, or a
    game called `<script>` runs code in a frameless always-on-top window;
  * a game ID is pasted into JavaScript source, where escaping would not help
    — `int()` is what keeps it safe;
  * the journal page is an f-string and the other two pages are plain strings,
    so every CSS brace is doubled in one and single in the other. Get that
    backwards and the popup ships literal `{{` — unstyled, but still opening.
"""
import pytest

from app import hotkey_pages
from tests.test_js_hygiene import NATIVE_DIALOG

GAME = {"id": 42, "title": "Lantern Drift"}


def all_pages():
    return {
        "journal (no game)": hotkey_pages.journal_html(None),
        "journal": hotkey_pages.journal_html(GAME),
        "summon": hotkey_pages.summon_html(),
    }


# --- the empty case ----------------------------------------------------------

def test_with_no_game_the_popup_explains_itself_instead_of_erroring():
    """A user presses Ctrl+Alt+J on a fresh install, or after a reinstall wiped
    last_played_at. A blank window with no way out is the alternative."""
    page = hotkey_pages.journal_html(None)
    assert "No game is running" in page
    assert "Esc closes" in page
    assert "pywebview.api.close()" in page
    assert "/api/games/" not in page          # nothing to post a note to


def test_an_empty_game_dict_is_treated_as_no_game():
    """`{}` is what a lookup that found nothing hands over; it must take the
    same path as None rather than reaching `game["id"]` and raising."""
    assert "No game is running" in hotkey_pages.journal_html({})


def test_a_game_with_no_title_still_renders():
    """title is nullable in the games table (a folder scan can produce one)."""
    page = hotkey_pages.journal_html({"id": 7, "title": None})
    assert "/api/games/7/journal" in page


# --- the two injection seams -------------------------------------------------

def test_a_game_title_cannot_run_code_in_the_popup():
    """The title is the only untrusted string on this page, and it comes from
    a store's metadata — not something orbit chose. Unescaped, a title
    containing a tag would execute inside a frameless, always-on-top window
    that can reach the local API."""
    page = hotkey_pages.journal_html({
        "id": 1,
        "title": "<script>fetch('http://evil/')</script> \"Tom's\" & co"})
    assert "<script>fetch" not in page
    assert "&lt;script&gt;" in page
    assert "&amp;" in page
    assert "Tom&#x27;s" in page or "Tom&#39;s" in page


def test_a_game_id_is_forced_to_a_number_before_it_reaches_the_script():
    """The id is written straight into JavaScript source
    (`post("/api/games/{gid}/journal", …)`), where html.escape would be the
    wrong tool anyway — the browser un-escapes entities before the script
    parser sees them. `int()` is the entire defence, so it has to stay."""
    assert "/api/games/42/journal" in hotkey_pages.journal_html(GAME)
    assert "game_id: 42" in hotkey_pages.journal_html(GAME)
    # a numeric string is fine; anything that is not a number never lands
    assert "/api/games/5/journal" in hotkey_pages.journal_html(
        {"id": "5", "title": "x"})
    with pytest.raises(ValueError):
        hotkey_pages.journal_html(
            {"id": "1); fetch('http://evil/'); (", "title": "x"})


# --- the f-string / plain-string brace trap ----------------------------------

def test_no_popup_ships_doubled_css_braces():
    """`journal_html`'s game page is an f-string (every CSS brace doubled);
    the no-game page and the summon page are plain strings (single braces).
    Moving a rule between them without halving or doubling is a one-character
    mistake that pytest would otherwise never see — the window still opens,
    it just opens unstyled."""
    for name, page in all_pages().items():
        assert "{{" not in page, f"{name} shipped a literal {{{{ in its CSS"
        assert "}}" not in page, f"{name} shipped a literal }}}} in its CSS"
        assert "body {" in page, f"{name} lost its body rule"


def test_the_journal_page_interpolates_only_the_game():
    """Nothing else in that f-string should be a placeholder — a stray `{x}`
    would raise, a stray doubled brace would ship as text (above)."""
    page = hotkey_pages.journal_html(GAME)
    assert "→ Lantern Drift" in page
    assert "{gid}" not in page and "{name}" not in page


# --- the rules that cover every user-facing surface --------------------------

def test_the_popups_use_no_native_dialogs():
    """The rule since 2026-07-07, shipped twice: no `alert()`/`confirm()`/
    `prompt()` anywhere, "including popup windows". These pages cannot import
    `dialogs.js`, so the temptation to reach for a native one is highest here
    — and `test_js_hygiene`'s net only walks files under `app/web/js`, so this
    markup would sail past it."""
    offenders = []
    for name, page in all_pages().items():
        for m in NATIVE_DIALOG.finditer(page):
            offenders.append(f"{name}: {m.group(1)}(")
    assert not offenders, (
        "native dialog in a hotkey popup — status goes in the #st line "
        f"instead: {offenders}")


def test_every_popup_closes_on_escape():
    """Frameless, always-on-top, no title bar: Escape is the ONLY way out, and
    each page has to wire it itself."""
    for name, page in all_pages().items():
        assert 'e.key === "Escape"' in page or 'e.key==="Escape"' in page, \
            f"{name} has no Escape handler — the window cannot be closed"
        assert "pywebview.api.close()" in page, f"{name} never calls close()"


# --- what the buttons are wired to -------------------------------------------

def test_the_journal_buttons_hit_the_real_endpoints():
    """Save, Screenshot and Record clip are the three things the popup does;
    each is a real route and a renamed route would break it silently."""
    page = hotkey_pages.journal_html(GAME)
    assert '"/api/games/42/journal"' in page
    assert '"/api/captures/screenshot"' in page
    assert '"/api/captures/record"' in page
    assert '"note"' in page                      # journal kind


def test_the_popup_steps_out_of_frame_before_a_screenshot():
    """S15: the quick-note window must not appear in the shot it takes.
    It hides itself, waits, captures, then shows again — and the show must be
    in a `finally`, or a failed capture leaves an invisible window holding the
    hotkey."""
    page = hotkey_pages.journal_html(GAME)
    hide = page.index("pywebview.api.hide()")
    post = page.index('post("/api/captures/screenshot"')
    show = page.index("pywebview.api.show()")
    assert hide < post < show, "the popup is still in frame when it captures"
    assert "finally" in page[post:show], \
        "a failed capture would leave the popup hidden forever"


def test_the_summon_list_never_pastes_a_raw_title_into_markup():
    """The launcher builds its rows with innerHTML from `/api/games`. The
    title goes through `esc()` client-side; a plain `${g.title}` would put a
    store's metadata into the DOM as HTML.

    And `esc()` must ESCAPE. It used to delete the five markup characters
    (`replace(/[&<>"']/g, "")`), which is just as safe and turned "Baldur's
    Gate 3" into "Baldurs Gate 3" — twelve titles in a real library. The painted
    half of this is driven in `tests/test_ui_shell_infra.py`."""
    page = hotkey_pages.summon_html()
    assert "${g.title}" not in page
    assert "esc(g.title)" in page
    assert 'replace(/[&<>"\']/g, "")' not in page, (
        "esc() deletes the characters again instead of escaping them")
    for entity in ("&amp;", "&lt;", "&gt;", "&quot;", "&#39;"):
        assert entity in page, f"esc() has no {entity} — it cannot be escaping"


def test_the_summon_page_launches_the_selected_game():
    page = hotkey_pages.summon_html()
    assert "/api/games/${g.id}/launch" in page
    assert '"/api/games"' in page                 # the list it filters
    assert "ArrowDown" in page and "ArrowUp" in page


def test_the_summon_row_escapes_the_cover_path_too():
    """The title on that line was stripped and the `src` beside it was not.

    `cover_path` was interpolated raw into an attribute inside `innerHTML`.
    Not exploitable today — the value is app-generated — but it is exactly the
    class the repo's single-source `esc()` rule exists for, and the escaping
    was demonstrably considered one expression away.

    It is invisible to `test_js_hygiene.py`, which walks FILES under
    `app/web/js`: this markup is a Python string.
    """
    from app import hotkey_pages
    html = hotkey_pages.summon_html()
    assert "/media/${g.cover_path}" not in html, (
        "the summon popup interpolates cover_path raw into a src attribute")
    assert "esc(g.cover_path)" in html, "cover_path must go through esc()"


def test_the_summon_row_asks_for_a_thumbnail_not_the_full_cover():
    """A 40px row was being sent the full-size cover — ~600 KB of PNG for a
    picture drawn smaller than a postage stamp, the same defect the whole
    v3.30.0 artwork pass existed to remove. The SPA routes every image through
    `mediaUrl()`; this page is standalone markup and cannot import it, so it
    names the size directly.
    """
    from app import hotkey_pages
    html = hotkey_pages.summon_html()
    assert "/media/thumb/" in html, "the summon popup asks for a full-size cover"
