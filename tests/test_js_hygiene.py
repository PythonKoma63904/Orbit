"""Frontend hygiene guards — documented hard rules, machine-enforced.

Each of these bans was once shipped anyway; a doc rule
nobody's tooling checks WILL be broken again, so they live here:
  * esc() single-source (a drifted weaker copy = markup injection),
  * native alert()/confirm()/prompt() ban (raw "127.0.0.1 says…" chrome,
    shipped twice — use dialogs.js appAlert/appConfirm/appPrompt/appChoice),
  * CSS aspect-ratio ban (WebView2 mispaints intrinsic grid rows).
"""
import pathlib
import re

from tests import css_sources, ui_sources

WEB_ROOT = pathlib.Path(__file__).resolve().parents[1] / "app" / "web"
JS_ROOT = WEB_ROOT / "js"

# a local escaper definition: `function esc(` or `const esc = (`
ESC_DEF = re.compile(r"\b(?:function\s+esc\s*\(|(?:const|let|var)\s+esc\s*=)")

# a native dialog call: bare or qualified by any global alias, not
# appAlert/appConfirm/… (`obj.alert(` on some other object is not matched)
NATIVE_DIALOG = re.compile(
    r"(?:^|[^\w.$])"
    r"(?:(?:globalThis|window|self|top|parent|frames)\s*\.\s*)?"
    r"(alert|confirm|prompt)\s*\(")
# the dialog function REFERENCED through a global (`const a = window.alert`)
NATIVE_DIALOG_REF = re.compile(
    r"\b(?:globalThis|window|self|top|parent|frames)\s*"
    r"(?:\.\s*|\[\s*[\"'])(alert|confirm|prompt)\b")


def _strip_js_comments(text: str) -> str:
    return ui_sources.strip_js_comments(text)


def test_esc_is_defined_once_in_text_js():
    offenders = []
    for path in JS_ROOT.rglob("*.js"):
        if path.name == "text.js":
            continue
        if ESC_DEF.search(path.read_text(encoding="utf-8")):
            offenders.append(str(path.relative_to(JS_ROOT)))
    assert not offenders, (
        "esc() must be imported from text.js, not redefined locally: "
        f"{offenders}")
    assert "export function esc(" in (JS_ROOT / "text.js").read_text(
        encoding="utf-8")


def _js_views():
    """[(label, js)] — every executable JS the app ships, comments removed:
    app/web/js, the <script>/on*= code in app/web/*.html, and the same inside
    the markup that Python serves into popup windows."""
    views = [(f"js/{p.relative_to(JS_ROOT)}",
              ui_sources.strip_js_comments(ui_sources.read(p)))
             for p in JS_ROOT.rglob("*.js")]
    for p in ui_sources.web_files(".html"):
        for k, chunk in enumerate(ui_sources.js_chunks(ui_sources.read(p))):
            views.append((f"{p.name}#script{k}",
                          ui_sources.strip_js_comments(chunk)))
    for label, lineno, text in ui_sources.served_markup():
        for k, chunk in enumerate(ui_sources.js_chunks(text)):
            views.append((f"{label}:{lineno}#script{k}",
                          ui_sources.strip_js_comments(chunk)))
    return views


def _native_dialog_hits(views):
    offenders = []
    for label, code in views:
        for rx in (NATIVE_DIALOG, NATIVE_DIALOG_REF):
            for m in rx.finditer(code):
                line = code[:m.start()].count("\n") + 1
                offenders.append(f"{label}:~{line} {m.group(1)}(")
    return offenders


def test_no_native_alert_confirm_prompt():
    """Reads app/web/js, index.html's inline script AND the markup Python
    serves into popup windows (hotkey_pages.py, splash.py); comment stripping
    is tokenizer-aware (`tests/ui_sources.strip_js_comments`) because the old
    `//[^\\n]*` deleted `const u = "http://x"; alert("x");` from the `//` on,
    hiding the call. `globalThis.`/`self.`/`top.`/`parent.` count as `window.`.
    """
    offenders = _native_dialog_hits(_js_views())
    assert not offenders, (
        "Native alert()/confirm()/prompt() are BANNED (shipped twice) — use dialogs.js "
        f"appAlert/appConfirm/appPrompt/appChoice: {offenders}")


def test_style_url_interpolations_go_through_cssurl():
    """A template `url('…${expr}…')` must wrap expr in cssUrl() — esc() is the
    WRONG escaper in CSS context (the browser decodes &#39; back to a quote
    before CSS parses the value), and a raw quote breaks the attribute.
    The pattern allows a literal prefix (`url('/media/${p}')`) — the first
    guard only matched `${` right after the quote and two sites slid through
    (collection featureCard, the couch attract slideshow; found 2026-07-11)."""
    pat = re.compile(r"url\(\s*['\"]?[^'\")]*\$\{(?!cssUrl\()")
    offenders = []
    for path in JS_ROOT.rglob("*.js"):
        if path.name == "text.js":
            continue
        for i, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1):
            if pat.search(line):
                offenders.append(f"{path.relative_to(JS_ROOT)}:{i}")
    assert not offenders, (
        "wrap style-url values in cssUrl() from text.js: " + str(offenders))


# Files allowed to touch the raw playtime field. Everyone else must go through
# game-signals.js (effectiveSecs/playedAny/lastPlayedMax) — per-view copies of
# "played?" drifted account-blind FOUR times (smart-collections, collection-
# derive, recommend, search + three views), so the raw field is now fenced off:
#   game-signals.js   the single source itself
#   backlog-derive.js mergeCopies() merges the raw per-copy fields
#   game.js           "Your time here" deliberately shows LOCAL hours ("played here")
#   stats.js          offline fallback maps compute_stats' playtime_secs onto the field
# EVERY raw hours field is fenced, not just the
# local one: a view reading `imported_playtime_secs` itself would skip the
# per-game pick exactly the way the old copies skipped the account. The sum
# (migration 0040) includes the hours the user typed and the store's
# imported reading: both are terms of the sum, and a view adding up its own
# columns would count Steam twice or drop the typed hours.
PLAYTIME_ALLOWED = {"game-signals.js", "backlog-derive.js", "game.js", "stats.js"}
RAW_HOURS = re.compile(r"\b(total|account|imported|manual)_playtime_secs\b"
                       r"|\b(picked|store)_import_secs\b")


def test_playtime_reads_go_through_game_signals():
    offenders = []
    for path in JS_ROOT.rglob("*.js"):
        if path.name in PLAYTIME_ALLOWED:
            continue
        for i, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1):
            if RAW_HOURS.search(line):
                offenders.append(f"{path.relative_to(JS_ROOT)}:{i}")
    assert not offenders, (
        "read playtime through game-signals.js (effectiveSecs/playedAny/"
        "lastPlayedMax) — local copies keep going account-blind: "
        + str(offenders))


# Same fence for the DATE half of the same drift (found 2026-08-06: the
# free-up-space page called a game with 300 h on Steam "never played here",
# couch's Recent shelf and the stats streak anchor skipped account-only games).
#   game-signals.js   the single source itself
#   backlog-derive.js mergeCopies() merges the raw per-copy fields
# game.js used to be on this list "because the rail deliberately labels local vs
# account separately". It never did: it read `last_played_at ?? account_last_
# played_at`, so orbit's date won whenever it existed and a LATER Steam session was
# ignored (HELLDIVERS 2 showed 17 Aug while Steam said 4 Oct), and the 21-day
# journal reminder could fire on a game played yesterday. An exemption with a
# false reason is a hole in the fence, not a feature — game.js reads
# lastPlayedMax like everyone else .
LAST_PLAYED_ALLOWED = {"game-signals.js", "backlog-derive.js"}


def test_last_played_reads_go_through_game_signals():
    offenders = []
    for path in JS_ROOT.rglob("*.js"):
        if path.name in LAST_PLAYED_ALLOWED:
            continue
        for i, line in enumerate(
                path.read_text(encoding="utf-8").splitlines(), 1):
            if re.search(r"(?<!account_)last_played_at", line):
                offenders.append(f"{path.relative_to(JS_ROOT)}:{i}")
    assert not offenders, (
        "read last-played through game-signals.js (lastPlayedMax) — a game "
        "played only on Steam still counts as played: " + str(offenders))


def _style_views():
    """[(label, text)] for the bans that are about CSS WHEREVER it is written:
    the stylesheets, JS strings (`el.style.gridAutoRows = …`, cssText),
    index.html, and Python-served markup. Comments are removed."""
    return ui_sources.ui_code_views()


def _balanced(text, open_idx):
    """Text between the paren at open_idx and its match (across newlines)."""
    depth = 0
    for j in range(open_idx, len(text)):
        if text[j] == "(":
            depth += 1
        elif text[j] == ")":
            depth -= 1
            if depth == 0:
                return text[open_idx + 1:j]
    return text[open_idx + 1:]


_REPEAT_AUTO = re.compile(r"repeat\(\s*auto-(?:fill|fit)\s*,")
_STRETCHY_TRACK = re.compile(
    r"\bminmax\b|(?<![\w.-])\d*\.?\d*fr\b|\bauto\b|\bmin-content\b|"
    r"\bmax-content\b|\bfit-content\b")


def _auto_fill_offenders(views):
    offenders = []
    for label, text in views:
        for m in _REPEAT_AUTO.finditer(text):
            # the whole text, not a line: a track wrapped over two lines
            # (`repeat(auto-fill,\n minmax(240px, 1fr))`) used to pass
            track = _balanced(text, m.start() + len("repeat"))
            track = track.split(",", 1)[1] if "," in track else ""
            if _STRETCHY_TRACK.search(track):
                line = text[:m.start()].count("\n") + 1
                offenders.append(f"{label}:{line} repeat(auto-fill, "
                                 f"{' '.join(track.split())})")
    return offenders


def test_an_auto_fill_grid_uses_a_fixed_track():
    """Explicit pixel tracks, the other half — and the only rule from the WebView2
    post-mortem that had no guard for a long time.

    `aspect-ratio` (below) was banned and machine-checked; "every grid sets
    explicit pixel tracks" was written down and never enforced, and one
    violation had drifted in: the couch genre grid used
    `repeat(auto-fill, minmax(240px, 1fr))` over a fixed `grid-auto-rows: 66px`
    — a stretching track above a fixed row, which is the same rule's exact
    failure mode (`minmax(…, 1fr)` was tried twice on the library wall and
    pushed 180px covers to 206px).

    Scope is deliberately narrow: only the `repeat(auto-fill|auto-fit, …)`
    track list, which is always a JS-populated card grid here. A page shell
    using `grid-template-rows: auto minmax(0, 1fr) auto` is not the bug.

    The scan reads the WHOLE text with balanced parentheses (a track wrapped
    onto a second line used to pass), and every place CSS can be written —
    stylesheets, JS strings, index.html, Python-served markup.
    """
    offenders = _auto_fill_offenders(_style_views())
    assert not offenders, (
        "an auto-fill grid must name a FIXED track — a stretching column over "
        "a fixed row height squashes the art (see the grid rules; put the "
        f"slack in the gaps with justify-content): {offenders}")


# every value of a grid-auto-rows declaration must be a length: `1fr` and
# `fit-content()` are as intrinsic as `auto`
_AUTO_ROWS = re.compile(
    r"grid-auto-rows\s*:\s*([^;}\n]*(?:\([^)]*\)[^;}\n]*)*)|"
    r"gridAutoRows\s*=\s*[\"'`]([^\"'`]*)", re.I)
_INTRINSIC_ROW = re.compile(
    r"\bauto\b|\bmin-content\b|\bmax-content\b|\bminmax\(|\bfit-content\(|"
    r"(?<![\w.-])\d*\.?\d*fr\b", re.I)


def _intrinsic_row_offenders(views):
    offenders = []
    for label, text in views:
        for m in _AUTO_ROWS.finditer(text):
            value = m.group(1) if m.group(1) is not None else m.group(2)
            if _INTRINSIC_ROW.search(value):
                line = text[:m.start()].count("\n") + 1
                offenders.append(f"{label}:{line} {m.group(0).strip()[:70]}")
    return offenders


def test_no_intrinsic_grid_auto_rows():
    """The original WebView2 bug: an intrinsic row height on a JS-populated
    grid painted at the wrong size (
    webview2-grid-bug-postmortem.md, commit 80f5b13). `grid-auto-rows` must
    always resolve to a length — `auto`, `min-content`, `max-content`,
    `minmax()`, `fit-content()` and `Nfr` are all intrinsic."""
    offenders = _intrinsic_row_offenders(_style_views())
    assert not offenders, (
        "grid-auto-rows must be an explicit length, never intrinsic (D9 — "
        f"WebView2 mispaints intrinsic rows): {offenders}")


# `aspect-ratio` in a stylesheet, `el.style.aspectRatio = …`, a `"aspect-ratio"`
# in a JS string, a Python-served <style>; and the padding-percentage box hack
# (`padding-bottom: 56.25%`), which is the same intrinsic-ratio box spelled
# the old way. A percentage padding that is NOT a ratio box is rare here; the
# real tree is asserted to have none.
_ASPECT = re.compile(r"aspect-?ratio", re.I)
_PADDING_HACK = re.compile(
    r"padding-(?:top|bottom)\s*:\s*\d+(?:\.\d+)?%|"
    r"padding(?:Top|Bottom)\s*=\s*[\"'`]\d+(?:\.\d+)?%", re.I)


def _aspect_offenders(views):
    offenders = []
    for label, text in views:
        for rx in (_ASPECT, _PADDING_HACK):
            for m in rx.finditer(text):
                line = text[:m.start()].count("\n") + 1
                offenders.append(f"{label}:{line} {m.group(0)}")
    return offenders


def test_no_css_aspect_ratio():
    """Walks every CSS/JS/HTML file under app/web AND Python-served markup:
    the old guard opened `*.css` only, so `el.style.aspectRatio = …`, a JS
    string, or the splash/hotkey pages could all carry the banned property."""
    offenders = _aspect_offenders(_style_views())
    assert not offenders, (
        "aspect-ratio is BANNED (D9 — WebView2 mispaints intrinsic rows; "
        "use explicit pixel tracks / height): " + str(offenders))


# --------------------------------------------------------------- no emoji

# Colour pictographs. Deliberately NOT the typographic glyphs the UI already
# uses on purpose — ★ ☆ ✓ ✕ → ↑ ↓ ↕ ↔ ○ □ △ ☰ ⌫ are monochrome line marks that
# sit with the icon set, not Windows emoji.
EMOJI_RANGES = [
    (0x1F000, 0x1FAFF),   # the emoji planes — every 🎲 💡 🔔 🚀 lives here
    (0xFE0F, 0xFE0F),     # variation selector-16: forces emoji presentation
]
# The handful of colour emoji that sit in the old BMP symbol blocks. Listed one
# by one rather than by range, because those blocks also hold the monochrome
# glyphs the UI uses ON PURPOSE and which are NOT emoji: ★ ☆ star ratings,
# ✓ ✕ marks, → ↑ ↓ ↕ ↔ arrows, ○ □ △ pad faces, ☰ the couch menu, ⌫ backspace,
# ▶ ◀ (text-presentation play/back marks; only a trailing U+FE0F makes them
# emoji, and U+FE0F is banned below).
#
# Every BMP codepoint whose Unicode `Emoji_Presentation` property is Yes — the
# ones Windows paints as a colour picture with no variation selector — plus the
# media-control block U+23E9..U+23FA (⏺ ⏹ ⏸ ⏯ …: the very characters the
# docstring below names as the violation, which the first version of this
# table did not contain).
EMOJI_POINTS = {
    0x2728, 0x2705, 0x274C, 0x274E, 0x2764, 0x2757, 0x2753, 0x26A0, 0x26D4,
    0x2B50, 0x2B55, 0x203C, 0x2049,
    0x231A, 0x231B, 0x23F0, 0x23F3, 0x25FD, 0x25FE, 0x2614, 0x2615, 0x267F,
    0x2693, 0x26A1, 0x26AA, 0x26AB, 0x26BD, 0x26BE, 0x26C4, 0x26C5, 0x26CE,
    0x26EA, 0x26F2, 0x26F3, 0x26F5, 0x26FA, 0x26FD, 0x270A, 0x270B, 0x2754,
    0x2755, 0x2795, 0x2796, 0x2797, 0x27B0, 0x27BF, 0x2B1B, 0x2B1C,
}
EMOJI_RANGES += [
    (0x23E9, 0x23FA),     # ⏩ ⏪ ⏫ ⏬ ⏭ ⏮ ⏯ ⏰ ⏱ ⏲ ⏳ ⏸ ⏹ ⏺
    (0x2648, 0x2653),     # the zodiac signs
]
# the ways a source file can SPELL a character without containing it
_ESCAPES = re.compile(
    r"\\u\{([0-9a-fA-F]{1,6})\}"                       # JS \u{1F3B2}
    r"|\\u([dD][89abAB][0-9a-fA-F]{2})\\u([dD][c-fC-F][0-9a-fA-F]{2})"  # pair
    r"|\\U([0-9a-fA-F]{8})"                            # Python \U0001F3B2
    r"|\\u([0-9a-fA-F]{4})"                            # \u26a1 (JS/Py/JSON)
    r"|&#[xX]([0-9a-fA-F]{1,6});"                      # &#x1F3B2;
    r"|&#([0-9]{2,7});"                                # &#127922;
    r"|\\N\{([^}]+)\}")                                # Python \N{DICE}
_CSS_ESCAPE = re.compile(r"\\([0-9a-fA-F]{4,6})(?![0-9a-fA-F])")


def _escaped_codepoints(text, suffix=""):
    """Every codepoint a file spells with an ESCAPE instead of the character.

    A guard that looks only for the characters themselves is blind to
    `"\\u{1F3B2}"`, a surrogate pair, `\\U0001F3B2`, `&#x1F3B2;` and (in CSS)
    `content: "\\1F3B2"` — all of which paint the same emoji."""
    import unicodedata
    out = []
    for m in _ESCAPES.finditer(text):
        g = m.groups()
        try:
            if g[0]:
                cp = int(g[0], 16)
            elif g[1]:
                hi, lo = int(g[1], 16), int(g[2], 16)
                cp = 0x10000 + ((hi - 0xD800) << 10) + (lo - 0xDC00)
            elif g[3]:
                cp = int(g[3], 16)
            elif g[4]:
                cp = int(g[4], 16)
            elif g[5]:
                cp = int(g[5], 16)
            elif g[6]:
                cp = int(g[6])
            else:
                cp = ord(unicodedata.lookup(g[7]))
        except (ValueError, KeyError):
            continue
        out.append((m.start(), cp))
    if suffix == ".css":
        for m in _CSS_ESCAPE.finditer(text):
            out.append((m.start(), int(m.group(1), 16)))
    return out


def _is_emoji(ch):
    n = ord(ch) if isinstance(ch, str) else ch
    return n in EMOJI_POINTS or any(lo <= n <= hi for lo, hi in EMOJI_RANGES)


def _emoji_hits(text, label, suffix=""):
    hits = []
    for lineno, line in enumerate(text.splitlines(), 1):
        for ch in line:
            if _is_emoji(ch):
                hits.append(f"{label}:{lineno} U+{ord(ch):04X} — "
                            f"{line.strip()[:70]}")
    for off, cp in _escaped_codepoints(text, suffix):
        # an ESCAPED U+FE0F alone paints nothing: it is how notify-bell.js's
        # LEADING_EMOJI regex *strips* emoji. The emoji it rides on is caught
        # by its own escape/character; a LITERAL U+FE0F stays banned above.
        if _is_emoji(cp) and cp != 0xFE0F:
            lineno = text[:off].count("\n") + 1
            hits.append(f"{label}:{lineno} escaped U+{cp:04X}")
    return hits


def test_no_emoji_anywhere_in_the_app():
    """Icons come from js/icons.js — never a Windows emoji character.

    The rule was written down twice (the stats redesign spec and the
    polish-wave design doc: "Line icons only, no emojis") but lived only
    inside those documents, so a later wave plan specified 🚀 🎁 🕹️ 📦 for
    notice kinds and nobody noticed. Emoji turned up on the Backlog
    and ✨ in the command palette. A rule that only exists in prose
    gets broken again — so it is a test now.

    If you need a new pictogram, add a path to `icons.js` and use
    `icon("name")`.

    **Its scope is the rule.** For two rounds this walked only
    `app/web/**` with suffix `.js/.html/.css`, and every single violation named
    in the docstring above was somewhere else — so the guard was green while
    the exact set it was written to stop sat in the tree:

      * `app/notices.py` built notice TITLES as `f"🚀 {title} is out"`, painted
        by `notify-bell.js` — and the bell already derives a Lucide icon from
        the notice's `kind`, so the emoji was duplicate *and* banned;
      * `app/hotkey_pages.py` put 📷 and ⏺/⏹ on real `<button>`s in the
        global-hotkey popup window (the ban covers every
        user-facing surface, "including popup windows");
      * two `app/web/changelog.json` bullets carried 📷 and 🎲 into the
        changelog modal.

    A guard narrower than its rule is worse than no guard, because it reads as
    coverage. `.py` files serve UI strings here and `.json` is read straight
    into the DOM, so both are in scope now.
    """
    root = pathlib.Path(__file__).resolve().parents[1]
    hits = []
    for path in sorted(root.rglob("*")):
        if path.suffix not in (".js", ".html", ".css", ".py", ".json"):
            continue
        if not path.is_file() or "__pycache__" in path.parts:
            continue
        rel = path.relative_to(root)
        # the app and its served data only — not tests (which must be able to
        # NAME a banned character in order to test for it), not build output
        if rel.parts[0] not in ("app",):
            continue
        hits += _emoji_hits(path.read_text(encoding="utf-8"), str(rel),
                            path.suffix)
    assert hits == [], (
        "emoji in the app's own markup — use icon() from js/icons.js:\n  "
        + "\n  ".join(hits[:20]))


# `title="…"` in markup, `el.setAttribute("title", …)`, or `el.title = …` on a
# DOM node. Not: a variable or a parameter called `title`, an object literal
# key, or `document.title`.
NATIVE_TIP_ATTR = re.compile(
    r"""(?<![-\w])title\s*=\s*\\?["'`]|"""
    r"""setAttribute\(\s*\\?["'`]title\\?["'`]""")
NATIVE_TIP_PROP = re.compile(
    r"""(?<![\w.$])(?!document\b)(\w+)\s*\.\s*title\s*=\s*(?!=)""")


def test_no_native_windows_tooltip():
    """`title="…"` IS the Windows tooltip — the one that waits a second, gives
    up after five, and doesn't appear at all if you got there quickly. It is
    why hovering was reported as "takes too long and unreliable" and
    the now-playing pop-up as "looks bad and janky". Use
    `[data-tip]`, which orbit styles, holds, and can wrap a sentence.

    This guard exists because the sweep that removed ~50 of them was measured
    by grepping ONE spelling: six `title="` and thirteen `el.title =` survived
    a batch that reported itself complete. A later pass found the same failure a
    third time, one level up: the guard itself only walked `app/web/js`, so
    `index.html`'s `#version-pill` kept its `title="What's new…"` through two
    sweeps that both reported themselves finished. **It scans `.html` too now**
    — the sibling emoji guard always did.

    `<img title>` has no way out — a replaced element can't render `::after` —
    so an image gets NO tooltip rather than a Windows one.
    """
    # request/patch payloads are plain objects, never DOM nodes — `body.title`
    # is the game title being saved, not a tooltip
    payloads = ("body", "payload", "patch", "data", "opts", "item", "state")
    offenders = []
    views = [(f"js/{p.relative_to(JS_ROOT)}",
              ui_sources.strip_js_comments(ui_sources.read(p)))
             for p in JS_ROOT.rglob("*.js")]
    views += [(p.name, ui_sources.strip_html_comments(ui_sources.read(p)))
              for p in ui_sources.web_files(".html")]
    # markup that Python serves into popup windows (`<b title="x">` there is
    # the same Windows tooltip)
    views += [(f"{label}:{ln}", ui_sources.strip_html_comments(text))
              for label, ln, text in ui_sources.served_markup()]
    for label, code in views:
        for rx in (NATIVE_TIP_ATTR, NATIVE_TIP_PROP):
            for m in rx.finditer(code):
                # `const title = …` / `function f(title = "")` are not tooltips
                head = code[max(0, m.start() - 24):m.start()]
                if re.search(r"(const|let|var|function|,|\(|{)\s*$", head):
                    continue
                if rx is NATIVE_TIP_PROP and m.group(1) in payloads:
                    continue
                line = code[:m.start()].count("\n") + 1
                offenders.append(
                    f"{label}:{line} "
                    f"{code[m.start():m.start() + 46].splitlines()[0]}")
    assert not offenders, (
        "Native Windows tooltips are BANNED — use "
        f"data-tip=\"…\" / el.dataset.tip: {offenders}")


def test_the_rich_hover_card_is_built_in_one_place():
    """One implementation per concept, applied to the hover card.

    A later change deliberately added a SECOND hover surface — `[data-tip]` for one
    line, `js/hover-card.js` for anything with a title plus detail — because a
    CSS `::after` cannot carry four fields. The ruling is written up in
    the CSS rules, and the whole value of it depends on there
    never being a third. This project has already shipped six hover halos,
    three shelf scrollers and four playtime formatters by exactly this route:
    the second one is a decision, the third one is drift.

    So the card's markup may only be constructed where the component lives.
    Reading `.hcard` (a test, a measurement) is fine; building one is not.
    """
    offenders = []
    for path in JS_ROOT.rglob("*.js"):
        if path.name == "hover-card.js":
            continue
        code = _strip_js_comments(path.read_text(encoding="utf-8"))
        for m in re.finditer(r"""["'`]hcard(?:-[a-z]+)?["'` ]""", code):
            line = code[:m.start()].count("\n") + 1
            offenders.append(f"{path.relative_to(JS_ROOT)}:{line}")
    assert not offenders, (
        "the rich hover card is built in js/hover-card.js and imported from "
        "there (attachHoverCard / hoverCardHTML) — a second copy is how this "
        f"codebase ended up with six hover halos: {offenders}")


def test_the_undo_bar_is_built_in_one_place():
    """One implementation per concept, applied to the undo bar.

    It was written for the library's bulk edit — twenty games change
    at once and the only way back was finding each one again — and the
    Backlog's amnesty needs exactly the same affordance for exactly the same
    reason: one press, many rows, no undo. A second copy is how this codebase
    ended up with six hover halos, three shelf scrollers and four playtime
    formatters, so the bar lives in `js/undo-bar.js` and is imported.

    The id is the thing that must not be duplicated: two bars sharing
    `#bulk-undo` would each remove "the" bar and each hold their own timer.
    """
    offenders = []
    for path in JS_ROOT.rglob("*.js"):
        if path.name == "undo-bar.js":
            continue
        code = _strip_js_comments(path.read_text(encoding="utf-8"))
        for m in re.finditer(r"""["'`](?:bulk-undo|undo-bar)["'`]""", code):
            line = code[:m.start()].count("\n") + 1
            offenders.append(f"{path.relative_to(JS_ROOT)}:{line}")
    assert not offenders, (
        "the undo bar is built in js/undo-bar.js and imported from there "
        f"(offerUndo / dismissUndo): {offenders}")


def test_every_logo_image_is_contained_never_filled():
    """A logo is artwork with a fixed shape; a box is not.

    `object-fit` defaults to `fill`, which stretches the picture to whatever
    box it is given. On the Home rows that flattened a wide logo lockup (Hades II) from
    its own 8.41 width-to-height ratio to 3.47 — measured against the file on
    disk, so not a crop and not a different asset. It was reported twice
    before there was proof.

    Couch mode had the identical bug and fixed it from the start
    (a wide logo squashed into a square box); the desktop twin was never given the same treatment. That
    is the real lesson and the reason this is a guard rather than a one-line
    fix: **two surfaces sharing a component need the same fix at the same
    time.**
    """
    # the whole cascade, not one file: `app.css` is a manifest of @imports, and
    # a logo rule can be declared in any surface it inlines.
    css = css_sources.resolve(WEB_ROOT / "css")
    offenders = []
    for m in re.finditer(r"([^{}]*logo[^{}]*)\{([^}]*)\}", css, re.I):
        selector, body = m.group(1).strip(), m.group(2)
        if "position: absolute" not in body and "max-width" not in body:
            continue                      # not a picture placed in a box
        if "object-fit" in body or "background" in body:
            continue
        # only <img> rules can distort; a <span>/<div> logo has no object-fit
        if "img" not in selector:
            continue
        offenders.append(selector.splitlines()[-1].strip()[:60])
    assert not offenders, (
        "a logo <img> placed in a box must say `object-fit: contain`, or the "
        f"browser stretches it to fill: {offenders}")

_QUOTES = "\"'`"
_COMPARISON = ("===", "!==", "==", "!=")


def _expr_at(text: str, start: int) -> str:
    """The expression beginning at `start`, up to the `,` or bracket ending it.

    A hand-rolled scanner rather than a regex because an icon name can be a
    ternary holding a template literal, and `${…}`'s own closing brace ends a
    lookahead-based match early — which is exactly how the first version of
    this guard walked straight past the bug it was written for.
    """
    depth, i, n = 0, start, len(text)
    while i < n:
        ch = text[i]
        if ch in "([{":
            depth += 1
        elif ch in ")]}":
            if depth == 0:
                break
            depth -= 1
        elif ch in _QUOTES:
            quote, i = ch, i + 1
            while i < n and text[i] != quote:
                i += 2 if text[i] == "\\" else 1
        elif ch == "," and depth == 0:
            break
        i += 1
    return text[start:i]


def _icon_names_in(expr: str) -> list[str]:
    """Every string literal in an icon-name expression that is a NAME.

    A name may legitimately be picked at run time — `icon(on ? "check" : "plus")`,
    `icon: def.ico` — so this collects literals rather than demanding one. But a
    literal beside a comparison operator is a CONDITION, not a name
    (`cs === "none" ? "keyboard" : "gamepad"` names neither "none" nor anything
    else on the left), and counting those produced five false alarms on the
    first run of this guard.
    """
    names = []
    for m in re.finditer(r"""(['"`])(.*?)\1""", expr, re.S):
        before = expr[:m.start()].rstrip()
        after = expr[m.end():].lstrip()
        if before.endswith(_COMPARISON) or after.startswith(_COMPARISON):
            continue                      # an operand of a test, not a name
        names.append(m.group(2))
    return names


def test_every_icon_name_exists_in_icons_js():
    """An icon name that isn't in `PATHS` silently paints the WRONG pictogram.

    `icons.js` falls back to `PATHS.gamepad` for an unknown name — deliberately,
    so a typo can never blank a button. The cost is that a typo is invisible:
    you get a gamepad, and no error anywhere says so.

    It shipped as a precedence bug rather than a typo, which is why this reads
    whole expressions instead of tidy literals. `app.js`'s wishlist price-drop
    toast was written

        title: `${it.title} — ${price}`, icon: "bell"
          + (below ? ` (below your €${…})` : ""),

    so the "below the price you asked for" note was concatenated onto the ICON
    NAME rather than the title: `icon("bell (below your €20)")` → not in PATHS →
    a gamepad on a price alert, and the note never reached the screen at all.
    Exactly the alert the user had configured, wearing the wrong face.
    """
    icons_js = (JS_ROOT / "icons.js").read_text(encoding="utf-8")
    known = set(re.findall(r"^\s{2}([A-Za-z0-9_]+)\s*:",
                           icons_js.split("const PATHS = {", 1)[1], re.M))
    assert len(known) > 30, f"PATHS parse looks wrong — only found {known}"

    starts = re.compile(r"\bicon(?::\s*|\(\s*)")
    offenders = []
    for path in sorted(JS_ROOT.rglob("*.js")):
        if path.name == "icons.js":
            continue
        text = _strip_js_comments(path.read_text(encoding="utf-8"))
        for m in starts.finditer(text):
            for name in _icon_names_in(_expr_at(text, m.end())):
                if name not in known:
                    line = text[:m.start()].count("\n") + 1
                    offenders.append(
                        f"{path.relative_to(JS_ROOT)}:{line} → {name!r}")
    assert not offenders, (
        "these icon names are not in icons.js PATHS, so they paint the "
        f"fallback gamepad instead: {offenders}")


def test_media_urls_are_built_in_one_place():
    """`/media/...` is assembled by `game-art.js`, and nowhere else.

    This is the single-implementation rule applied to the thing it cost the
    most on: the resizing endpoint `/media/thumb/<w>/` shipped in v3.27.0 and
    was still wired to ONE screen months later, because sixty-odd hand-written
    template strings across twenty files each built their own full-size URL.
    Home was pulling ~114 MB of artwork per launch — 705 MB once decoded — to
    paint a screen whose largest picture slot is 320x180, with 124 of its 125
    images decoded at 2x or more the width they were drawn at (2026-08-26).

    One builder means one place to decide a width, and a new card type gets
    the right size for free instead of inheriting the full-size default.
    """
    import re
    offenders = []
    allowed = {"game-art.js"}          # the builder itself
    pattern = re.compile(r"""["'`]/media/""")
    for path in JS_ROOT.rglob("*.js"):
        if path.name in allowed:
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            if line.lstrip().startswith(("//", "*")):
                continue               # a comment describing the rule is fine
            if pattern.search(line):
                offenders.append(f"{path.relative_to(JS_ROOT)}:{n}: {line.strip()[:88]}")
    assert not offenders, (
        "these build a /media URL by hand instead of calling mediaUrl():\n  "
        + "\n  ".join(offenders)
        + "\n\nUse `mediaUrl(path, WIDTHS.<surface>)` from game-art.js so the "
          "picture arrives at the size it is painted. Pass no width only when "
          "the FULL picture is the point (the lightbox).")


def test_every_module_using_the_media_helper_imports_it():
    """A missing import is silent until the exact line runs.

    Eleven modules were switched to `mediaUrl()` in one pass and none of them
    got the import, because the sweep only added it to files that had no
    `game-art.js` import at all — the two that already imported `artSrc` were
    skipped, and their views then threw at render time. The route net caught
    it, but only for routes a test happens to open.
    """
    import re
    use = re.compile(r"\b(mediaUrl\(|WIDTHS\.)")
    offenders = []
    for path in JS_ROOT.rglob("*.js"):
        if path.name == "game-art.js":
            continue
        text = path.read_text(encoding="utf-8")
        if not use.search(text):
            continue
        imports = "\n".join(l for l in text.splitlines() if "game-art.js" in l)
        for name in ("mediaUrl", "WIDTHS"):
            if re.search(rf"\b{name}\b", text) and name not in imports:
                offenders.append(f"{path.relative_to(JS_ROOT)} uses {name}")
    assert not offenders, (
        "these use the media helper without importing it:\n  "
        + "\n  ".join(offenders))


# ===================================================================== CSS audit
# Guards for a static CSS audit. They read the
# CSS the way the browser does — every surface file plus motion.css — and each
# one was written to fail against the code it replaced.

_CSS_DIR = WEB_ROOT / "css"


def _css_files() -> list[pathlib.Path]:
    """Every stylesheet the page loads. Raises (via css_sources) on a stray one."""
    css_sources.resolve(_CSS_DIR)                       # refuses an unimported surface
    return sorted((_CSS_DIR / "surfaces").glob("*.css")) + [_CSS_DIR / "motion.css"]


def _rules(css: str):
    """(selector-list, body) for every rule, comments gone and at-rule openers
    (@media/@container/@supports/@keyframes) stripped so nested rules surface."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@(?:media|container|supports|keyframes|layer)[^{]*\{", "", css)
    return [(s.strip(), b) for s, b in re.findall(r"([^{}]+)\{([^{}]*)\}", css)]


def _decl(body: str, prop: str):
    m = re.search(rf"(?:^|;|\s){re.escape(prop)}\s*:\s*([^;]+)", body)
    return m.group(1).strip() if m else None


def _rule_body(selector: str) -> str:
    """The merged declarations of every rule whose selector list names `selector`."""
    out = []
    for path in _css_files():
        for sel, body in _rules(path.read_text(encoding="utf-8")):
            if selector in [s.strip() for s in sel.split(",")]:
                out.append(body)
    assert out, f"no CSS rule for {selector}"
    return ";".join(out)


# One `[hidden] { display: none !important }` lives in tokens-and-base.css and it
# is the ONLY one. Another builder owns these two rules and is deleting them; the
# entry is a shrinking allowlist — it never has to be touched when they go.
HIDDEN_RULE_ALLOWED = {
    ("couch.css", ".fs-list-ov[hidden], .fs-shotbox[hidden]"):
        "couch.css belongs to another builder; the global rule already covers it",
    ("calendar.css", ".size-toggle[hidden], #titles-toggle[hidden]"):
        "calendar.css belongs to another builder; the global rule already covers it",
}


def test_no_per_component_hidden_display_rule():
    """`hidden` means hidden — through ONE rule.

    `el.hidden = true` is beaten by any component rule that sets `display`, so
    six components each shipped visible-when-hidden and each patched it with a
    private `.thing[hidden] { display: none }`. tokens-and-base.css now states
    `[hidden] { display: none !important }` once, and the next patch is exactly
    the "seventh" that the rule forbids: fifteen of them had piled up beside the
    real one (the filter panel's alone carried three comments explaining
    itself). They are redundant at best and, written as `display: flex` for a
    visible state, a second source of truth for what `hidden` does at worst.

    Name-blind: ANY rule whose selector has `[hidden]` (outside a `:not(...)`,
    which is a way of asking, not of hiding) and whose body sets `display`.
    """
    offenders = []
    for path in _css_files():
        if path.name == "tokens-and-base.css":
            continue                                   # the one rule lives here
        for selector, body in _rules(path.read_text(encoding="utf-8")):
            bare = re.sub(r":not\([^)]*\)", "", selector)   # `:not([hidden])` asks
            if "[hidden]" not in bare or _decl(body, "display") is None:
                continue
            if (path.name, selector) in HIDDEN_RULE_ALLOWED:
                continue
            offenders.append(f"{path.name}: {selector} {{ display: "
                             f"{_decl(body, 'display')} }}")
    assert not offenders, (
        "a per-component `[hidden]` display rule duplicates the one global rule "
        "in tokens-and-base.css — delete it; `hidden` already "
        "hides, and `test_hidden_really_hides_on_every_route` proves it in a "
        "real engine:\n  " + "\n  ".join(offenders))


# ---------------------------------------------------------------- the z ladder

def _root_tokens() -> dict:
    css = (_CSS_DIR / "surfaces" / "tokens-and-base.css").read_text(encoding="utf-8")
    root = re.search(r":root\s*\{(.*?)\n\}", css, re.S).group(1)
    root = re.sub(r"/\*.*?\*/", "", root, flags=re.S)
    return {k: v.strip() for k, v in re.findall(r"(--[\w-]+)\s*:\s*([^;]+);", root)}


# Every `position: fixed` rule states its z-index through the ladder, or is
# listed here with the reason it is not on it. Name-blind on purpose: the
# audit's Z1 was a bar at 120 and a dialog at 31 — two numbers in two files
# that nothing compared.
FIXED_NOT_ON_THE_LADDER = {
    "#boot": "the start-up screen covers EVERYTHING, couch included — 9999",
    ".fs2": "couch mode is its own world above the page (500); it has its own overlays",
    ".couch-offer": "couch's 'enter couch mode?' prompt, above `.fs2` (9000)",
    ".hero": "decorative game-page backdrop with no z-index — behind `.game-content`",
    ".hero-shade": "the scrim over that backdrop, same layer",
    "#grain": "the film grain over the page (8), pointer-events none, under every rung",
    "#bell-panel": "body-level 60: above the dock, under every scrim (it moved out of "
                   "the sidebar's z-5 context so nothing local can paint over it)",
    ".bl-wash": "the Backlog's decorative colour wash (z 0) behind its own wall",
}


def test_every_fixed_layer_is_on_the_one_stacking_ladder():
    """Z1/Z2/Z4: the bulk bar and the dock painted ABOVE the dialog scrim.

    `.bulk-bar` was z120 and `#np-dock` z45 against `.overlay` z31 and
    `#lightbox` z30 — so with a "Delete these games?" confirm open, the bar and
    the dock stayed bright and CLICKABLE over the scrim. The toasts' own comment
    said "below modal scrims" at z800. Five numbers in five files; the ladder is
    now `--z-*` tokens in tokens-and-base.css and this asserts both halves: the
    ORDER the tokens must keep, and that every page-level layer actually reads
    one (so a sixth layer cannot be added at a number nobody compared).
    """
    tok = _root_tokens()
    z = {k[4:]: int(v) for k, v in tok.items()
         if k.startswith("--z-") and v.isdigit()}
    order = ["taskbar", "edge-tab", "dock", "bar", "lightbox", "modal", "palette",
             "popup", "tip", "toast", "progress"]
    assert set(order) <= set(z), f"ladder tokens missing: {set(order) - set(z)}"
    for lower, higher in zip(order, order[1:]):
        assert z[lower] < z[higher], (
            f"--z-{lower} ({z[lower]}) must sit BELOW --z-{higher} ({z[higher]}): "
            "page chrome < scrims < what a scrim opens < notices < progress")
    # the three that were wrong, stated as the rule they broke
    assert z["bar"] < z["modal"] and z["dock"] < z["modal"], (
        "the bulk/undo bar and the now-playing dock must be UNDER a dialog's scrim")
    assert z["tip"] > z["modal"] and z["popup"] > z["modal"], (
        "a tooltip and a <select> list live INSIDE dialogs — they must outrank one")

    # every `position: fixed` rule reads the ladder (or is exempted with a reason)
    offenders = []
    for path in _css_files():
        for selector, body in _rules(path.read_text(encoding="utf-8")):
            if (_decl(body, "position") or "") != "fixed":
                continue
            zi = _decl(body, "z-index")
            for sel in (s.strip() for s in selector.split(",")):
                key = sel.replace("#sidebar > ", "")
                if zi and zi.startswith("var(--z-"):
                    name = re.match(r"var\(--z-([\w-]+)\)", zi).group(1)
                    assert name in z, f"{sel} uses --z-{name}, which is not defined"
                    continue
                if key in FIXED_NOT_ON_THE_LADDER:
                    continue
                offenders.append(f"{path.name}: {sel} {{ position: fixed; z-index: {zi} }}")
    assert not offenders, (
        "a fixed layer states its z-index as a literal instead of a `--z-*` rung "
        "(tokens-and-base.css) — add it to the ladder, or to FIXED_NOT_ON_THE_LADDER "
        "above with the reason it is exempt:\n  " + "\n  ".join(offenders))
    # couch sits above every page rung but the notices — it covers the page
    fs2 = int(_decl(_rule_body(".fs2"), "z-index"))
    assert z["tip"] < fs2 < z["toast"], (
        f".fs2 ({fs2}) must outrank the page's ladder and sit under the toasts")


def test_the_bottom_edge_is_stacked_not_shared():
    """Z5/O13: the dock (18px), the bars (22px) and the toasts (18px) all lived on
    the bottom edge, the first two centred on the WINDOW — a bar painted over the
    dock completely. They are one stack now: the bar rides above the dock and the
    toasts above both, off tokens that state each one's tallest height.

    Static half (the real-engine half measures them: test_ui_css_audit.py): no
    floater may centre with `left: 50%`, because that is the shrink-to-fit trap —
    a box left at the centre can only be as wide as half the window, which is
    what squeezed the real library bar's buttons into wrapped two-line labels.
    """
    for sel in ("#np-dock", ".bulk-bar"):
        left = _decl(_rule_body(sel), "left") or ""
        assert left != "50%", (
            f"{sel} centres on the window with `left: 50%` — centre on the "
            "content area (`left: var(--sidebar-w); right: 0; margin-inline: auto`)")
        assert "var(--sidebar-w)" in left, (
            f"{sel} must be positioned from --sidebar-w, as the token table says")
    bottom = _decl(_rule_body("#toasts"), "bottom") or ""
    assert "--float-dock" in bottom and "--float-bar" in bottom, (
        "the toasts must ride above the dock and the bar (--float-dock/--float-bar)")


def test_reduced_motion_zeroes_delays_as_well_as_durations():
    """`animation-duration: .001ms` does not make a DELAYED animation instant,
    it makes it late. `.wlg2-art` is `animation: wlg-art-in 2.2s ease 3.2s
    forwards` over an `opacity: 0` base, so with only the durations cut the
    wishlist page's backdrop sat invisible for 3.2s and then popped in — the
    opposite of reduced motion. Zero both delays in the one switch."""
    css = (_CSS_DIR / "motion.css").read_text(encoding="utf-8")
    block = re.search(r'html\[data-reduce-motion="on"\] \*,.*?\{(.*?)\}', css, re.S).group(1)
    for prop in ("animation-delay", "transition-delay"):
        assert re.search(rf"{prop}\s*:\s*0s\s*!important", block), (
            f"the reduce-motion switch must set `{prop}: 0s !important`")


# (No exemptions: Discover's `.discover-grid` was the last auto-fill wall with implicit
# rows and now names `calc(var(--poster-h) + 76px)`.)


def test_a_js_filled_auto_fill_grid_sizes_its_rows():
    """`repeat(auto-fill|auto-fit, …)` columns are always a
    JS-filled wall, and a grid with no row sizing lays out on IMPLICIT AUTO ROWS
    — the WebView2 bug's exact shape. `test_an_auto_fill_grid_uses_a_fixed_track`
    checked the columns and `test_no_intrinsic_grid_auto_rows` rejected an
    intrinsic row that someone WROTE, so a grid that simply never named its rows
    passed both; the art picker's two walls did, for the life of the picker.
    Every rule that declares auto-fill/auto-fit columns names `grid-auto-rows`
    (or `grid-template-rows`) in the same rule."""
    offenders = []
    for path in _css_files():
        for selector, body in _rules(path.read_text(encoding="utf-8")):
            cols = _decl(body, "grid-template-columns") or ""
            if not re.search(r"repeat\(\s*auto-(?:fill|fit)", cols):
                continue
            if _decl(body, "grid-auto-rows") or _decl(body, "grid-template-rows") \
                    or _decl(body, "grid-auto-flow") == "column":
                continue
            offenders.append(f"{path.name}: {selector}")
    assert not offenders, (
        "an auto-fill grid with no `grid-auto-rows` sizes its rows from content "
        f"(explicit pixel tracks): {offenders}")


def test_couch_and_dialog_viewport_units_go_through_the_zoom_vars():
    """Couch mode grows by CSS `zoom` on <html> (couchScale), and Chromium does
    NOT zoom `vh`/`vw`: at 4K a bare `40vh` hero is twice as tall as the screen
    it is drawn on. Couch surfaces and the dialogs that open over them read
    `--zvh`/`--zvw` (set beside the zoom), falling back to the plain unit."""
    import pathlib
    import re
    css = pathlib.Path(__file__).resolve().parents[1] / "app" / "web" / "css" / "surfaces"
    bare = re.compile(r"(?<![\w.-])\d+(?:\.\d+)?v[hw]\b(?!, *1v)")
    for f in [*css.glob("couch*.css"), css / "dialogs.css"]:
        code = re.sub(r"/\*.*?\*/", "", f.read_text(encoding="utf-8"), flags=re.S)
        code = re.sub(r"var\(--zv[hw], 1v[hw]\)", "", code)
        hits = bare.findall(code)
        assert not hits, f"{f.name}: bare viewport unit {hits} - use calc(N * var(--zvh, 1vh))"


def test_favorite_is_spelled_one_way_on_screen():
    """The sidebar said FAVORITES while the Wallpaper page's tab
    beside it said "Favourites", and Settings offered "Your favourites" two
    rows from a "Favorites" switch. The UI uses the US spelling almost
    everywhere (the sidebar, Home, the library, couch mode), so every word on
    screen does. Code comments may spell it as they like; the setting and API
    keys were always `favorite(s)`."""
    import ast
    # the web files here; Python below, string by string, so a module's own
    # docstring (which served_markup() would hand over whole) is not "screen"
    hits = [label for label, text in ui_sources.ui_code_views()
            if not label.endswith((".css", ".py")) and ".py:" not in label
            and re.search(r"favourit", text, re.I)]
    app_root = WEB_ROOT.parent
    for p in app_root.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        docs = {id(n.body[0].value) for n in ast.walk(tree)
                if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef,
                                  ast.AsyncFunctionDef))
                and n.body and isinstance(n.body[0], ast.Expr)
                and isinstance(n.body[0].value, ast.Constant)}
        for n in ast.walk(tree):
            if (isinstance(n, ast.Constant) and isinstance(n.value, str)
                    and id(n) not in docs and re.search(r"favourit", n.value, re.I)):
                hits.append(f"{p.relative_to(app_root)}:{n.lineno}")
    # What's new is screen too: ui_code_views() has no .json, so the version
    # window kept ten "favourites" — one in the very note announcing this rule
    # (v3.53.0) — until a later changelog rewrote it.
    log = (WEB_ROOT / "changelog.json").read_text(encoding="utf-8")
    hits += [f"changelog.json: …{m.group(0)}…"
             for m in re.finditer(r"\w*favourit\w*", log, re.I)]
    assert not hits, f"'favourite' on screen — orbit says 'favorite': {hits}"
