"""Guard: reduced motion flows ONLY through html[data-reduce-motion].

The bug this prevents shipped twice. A bare ``@media (prefers-reduced-motion:
reduce)`` block (or a JS ``matchMedia`` check) overrides the user's explicit
"full motion" choice in Settings -> Appearance: on a Windows machine with
animations off, the OS pref alone kills the animations even though the user
picked full motion in-app. theme.js's ``applyReduceMotion`` already folds the
system pref in when the user chooses "Follow Windows setting" and writes the
result to ``html[data-reduce-motion]`` — that attribute is the single source
of truth, and every reduction rule must key off it.

Pure text scan — no browser. If this fails: replace the media query with
``html[data-reduce-motion="on"] …`` rules (CSS) or read
``document.documentElement.dataset.reduceMotion`` / theme.js ``motionReduced()``
(JS) instead.
"""
import pathlib
import re

WEB = pathlib.Path(__file__).resolve().parents[1] / "app" / "web"

# theme.js implements the "Follow Windows" fold itself — the ONE allowed reader.
JS_ALLOWED = {"theme.js"}


def _strip_css_comments(text: str) -> str:
    return re.sub(r"/\*.*?\*/", "", text, flags=re.S)


def _strip_js_comments(text: str) -> str:
    text = re.sub(r"/\*.*?\*/", "", text, flags=re.S)
    return re.sub(r"^\s*//.*$", "", text, flags=re.M)


def test_no_bare_prefers_reduced_motion_media_queries_in_css():
    offenders = []
    for css in WEB.rglob("*.css"):
        body = _strip_css_comments(css.read_text(encoding="utf-8"))
        if "prefers-reduced-motion" in body:
            offenders.append(css.name)
    assert not offenders, (
        f"{offenders} contain @media (prefers-reduced-motion) rules — "
        "reduction must flow only through html[data-reduce-motion], or the OS "
        "pref silently overrides the user's in-app 'full motion' choice."
    )


def test_only_theme_js_reads_the_system_reduced_motion_pref():
    offenders = []
    for js in WEB.rglob("*.js"):
        if js.name in JS_ALLOWED:
            continue
        body = _strip_js_comments(js.read_text(encoding="utf-8"))
        if "prefers-reduced-motion" in body:
            offenders.append(js.name)
    assert not offenders, (
        f"{offenders} read matchMedia('prefers-reduced-motion') directly — "
        "use theme.js motionReduced() (or the data-reduce-motion attribute), "
        "which already folds the OS pref in for the 'Follow Windows' choice."
    )
