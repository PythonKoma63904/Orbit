"""Where the app's UI source lives — ONE walker for every machine-enforced ban.

The bans in test_js_hygiene.py (native dialogs, aspect-ratio, tooltips, emoji,
grid tracks) each used to open their own handful of files, and every one of
them had a different blind spot: `*.css` only, `app/web/js` only, `index.html`
but not the HTML that Python serves into popup windows. A guard narrower than
its rule reads as coverage. These helpers give every guard the same, widest
view:

  * `web_files()`        every .js/.css/.html/.json under app/web
  * `served_markup()`    every string constant in app/**/*.py that looks like
                         markup (hotkey_pages.py, splash.py, ...). f-string
                         placeholders become `X` so a `<script>` split by an
                         `{expression}` stays one piece
  * `js_chunks(html)`    the executable JS inside an HTML string: <script>
                         bodies and inline on*="..." handlers
  * `strip_js_comments`  comment removal that understands strings, template
                         literals and regex literals (a naive `//[^\\n]*` ate
                         the rest of `const u = "http://x"; alert("x");`)
"""
from __future__ import annotations

import ast
import pathlib
import re

ROOT = pathlib.Path(__file__).resolve().parents[1]
APP = ROOT / "app"
WEB_ROOT = APP / "web"


def web_files(*suffixes):
    out = []
    for p in sorted(WEB_ROOT.rglob("*")):
        if p.is_file() and p.suffix in suffixes:
            out.append(p)
    return out


def read(path):
    return path.read_text(encoding="utf-8")


def _joined(node):
    parts = []
    for v in node.values:
        if isinstance(v, ast.Constant) and isinstance(v.value, str):
            parts.append(v.value)
        else:
            parts.append("X")
    return "".join(parts)


_MARKUP = re.compile(r"<[a-zA-Z!/]")


def served_markup():
    """[(label, lineno, text)] for markup-looking strings in app/**/*.py."""
    out = []
    for p in sorted(APP.rglob("*.py")):
        if "__pycache__" in p.parts:
            continue
        try:
            tree = ast.parse(read(p))
        except SyntaxError:
            continue
        inside_joined = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.JoinedStr):
                for v in node.values:
                    inside_joined.add(id(v))
        for node in ast.walk(tree):
            text = None
            if isinstance(node, ast.JoinedStr):
                text = _joined(node)
            elif (isinstance(node, ast.Constant) and isinstance(node.value, str)
                  and id(node) not in inside_joined):
                text = node.value
            if text and _MARKUP.search(text):
                out.append((str(p.relative_to(ROOT)).replace("\\", "/"),
                            node.lineno, text))
    return out


_SCRIPT = re.compile(r"<script\b[^>]*>(.*?)</script\s*>", re.S | re.I)
_HANDLER = re.compile(r"""\bon[a-z]+\s*=\s*(?:"([^"]*)"|'([^']*)')""", re.I)


def js_chunks(html):
    """The JS inside an HTML string: <script> bodies + inline handlers."""
    chunks = [m.group(1) for m in _SCRIPT.finditer(html)]
    for m in _HANDLER.finditer(_SCRIPT.sub("", html)):
        chunks.append(m.group(1) or m.group(2) or "")
    return chunks


_REGEX_PREV = set("(,=:[!&|?{};+-*%<>~^")


def strip_js_comments(src: str) -> str:
    """Blank `//` and `/* */` comments, honouring strings/templates/regexes.

    Comments become spaces (newlines kept) so line numbers survive."""
    out = []
    i, n = 0, len(src)
    last_sig = ""            # last significant (non-space) char emitted
    while i < n:
        c = src[i]
        nxt = src[i + 1] if i + 1 < n else ""
        if c == "/" and nxt == "/":
            while i < n and src[i] != "\n":
                i += 1
            continue
        if c == "/" and nxt == "*":
            j = src.find("*/", i + 2)
            j = n if j < 0 else j + 2
            out.append("".join("\n" if ch == "\n" else " " for ch in src[i:j]))
            i = j
            continue
        if c in "\"'`":
            j = i + 1
            while j < n and src[j] != c:
                if src[j] == "\\":
                    j += 1
                elif c != "`" and src[j] == "\n":
                    break
                j += 1
            out.append(src[i:j + 1])
            last_sig = c
            i = j + 1
            continue
        if c == "/" and (last_sig == "" or last_sig in _REGEX_PREV):
            # a regex literal: skip to the closing slash (classes may hold /)
            j, in_cls = i + 1, False
            while j < n and src[j] != "\n":
                if src[j] == "\\":
                    j += 1
                elif src[j] == "[":
                    in_cls = True
                elif src[j] == "]":
                    in_cls = False
                elif src[j] == "/" and not in_cls:
                    break
                j += 1
            out.append(src[i:j + 1])
            last_sig = "/"
            i = j + 1
            continue
        out.append(c)
        if not c.isspace():
            last_sig = c
        i += 1
    return "".join(out)


def strip_css_comments(src: str) -> str:
    return re.sub(r"/\*.*?\*/",
                  lambda m: re.sub(r"[^\n]", " ", m.group(0)), src, flags=re.S)


def strip_html_comments(src: str) -> str:
    return re.sub(r"<!--.*?-->",
                  lambda m: re.sub(r"[^\n]", " ", m.group(0)), src, flags=re.S)


def ui_code_views():
    """[(label, text)] — every place UI code can hide, comments removed.

    JS files, the JS in html, the css in web, and every Python-served markup
    string (with its own <script>/<style> comments removed)."""
    views = []
    for p in web_files(".js"):
        views.append((f"{p.relative_to(WEB_ROOT)}",
                      strip_js_comments(read(p))))
    for p in web_files(".css"):
        views.append((f"{p.relative_to(WEB_ROOT)}",
                      strip_css_comments(read(p))))
    for p in web_files(".html"):
        html = strip_html_comments(read(p))
        views.append((f"{p.relative_to(WEB_ROOT)}", html))
    for label, lineno, text in served_markup():
        views.append((f"{label}:{lineno}", strip_html_comments(text)))
    return views
