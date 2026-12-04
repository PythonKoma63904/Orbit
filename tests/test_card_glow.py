"""The hover glow fades in where it sits; it never grows out of another shadow.

Stop 82 (round 25): as the border grows from little to big, the thin first
line is clearly drawn first and the second, thicker line only after it.
Measured frame by frame: the card's resting `--shadow-1` was being MORPHED
into `--card-glow`, and the glow's -12px spread swallowed its blur for the
first half of the transition — the hairline lit at once, the glow arrived late.

The fix is structural: every card that hovers to `var(--card-glow)` rests with
`var(--card-glow-rest)` — the same geometry, transparent — in the SAME layer
position, so only the colour animates. This walks the resolved cascade (every
surface plus motion.css) and pairs each hover rule with its resting rule.
"""
from __future__ import annotations

import pathlib
import re

from tests.css_sources import resolve

CSS = pathlib.Path(__file__).resolve().parent.parent / "app" / "web" / "css"
_RULE = re.compile(r"([^{}]+)\{([^{}]*)\}")
_STATE = re.compile(r":(hover|focus-visible|focus-within|focus)\b")


def _layers(value: str) -> list[str]:
    out, depth, cur = [], 0, ""
    for ch in value:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    return out + [cur.strip()]


def _shadow(body: str) -> str | None:
    m = re.findall(r"(?<![-\w])box-shadow\s*:\s*([^;]+)", body)
    return m[-1].replace("!important", "").strip() if m else None


def _norm(sel: str) -> str:
    return " ".join(sel.replace(">", " > ").split())


def _rules():
    css = re.sub(r"/\*.*?\*/", "", resolve(CSS), flags=re.S)
    for sels, body in _RULE.findall(css):
        shadow = _shadow(body)
        if shadow:
            for sel in sels.split(","):
                yield _norm(sel), shadow


def test_every_card_glow_fades_in_place():
    rules = list(_rules())
    rest_of = {}
    for sel, shadow in rules:                  # cascade order: the last one wins
        if not _STATE.search(sel):
            rest_of[sel] = shadow
    checked, bad = 0, []
    for sel, shadow in rules:
        if "var(--card-glow)" not in shadow or not _STATE.search(sel):
            continue
        base = _norm(_STATE.sub("", sel))
        rest = rest_of.get(base)
        if rest is None:
            bad.append(f"{sel}: no resting box-shadow on {base!r} to fade from")
            continue
        lit, calm = _layers(shadow), _layers(rest)
        at = lit.index("var(--card-glow)")
        if at >= len(calm) or calm[at] != "var(--card-glow-rest)":
            bad.append(f"{base}: rests as {rest!r} — layer {at + 1} must be "
                       "var(--card-glow-rest), where the hover puts the glow")
        checked += 1
    assert checked >= 8, f"only {checked} glowing cards found — is the parse blind?"
    assert not bad, "\n".join(bad)


def test_the_unlit_glow_is_the_glow_with_no_colour():
    css = resolve(CSS)
    glow = re.search(r"--card-glow:\s*([^;]+);", css).group(1)
    rest = re.search(r"--card-glow-rest:\s*([^;]+);", css).group(1)
    geometry = lambda v: re.findall(r"-?\d+px|\b0\b", v)[:4]  # noqa: E731
    assert geometry(glow) == geometry(rest), (glow, rest)
    assert "transparent" in rest and "var(" not in rest
