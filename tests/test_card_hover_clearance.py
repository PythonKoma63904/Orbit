"""Guard: a hover/focus-lifted card must never be clipped under its section header.

The bug this prevents (Session 25): card rows on the desktop Home (``.home-strip``)
and in couch shelves (``.fs-row``) are horizontal scrollers (``overflow-x:auto``).
Per the CSS spec that forces ``overflow-y`` to compute to ``auto`` — i.e. the row
*clips* vertically. So when a card grows on :hover (desktop) / .focus (couch) its
TOP edge rises and gets sliced off right under the genre/section heading.

The fix is a single source of truth: ``:root`` declares a *lift budget*
(``--card-lift`` desktop, ``--fs-card-lift`` couch); every card scroller RESERVES
that much top room (``padding-top: var(--…-lift)``) and every card's hover/focus
transform must stay WITHIN the budget.

This test reads the RESOLVED cascade (every surface plus motion.css — app.css is
only a manifest) and keeps the two halves in sync, so a
future change (a new card type, a bigger pop, a removed reservation) can't quietly
reintroduce the clipping. It is pure text parsing — no browser, no build step.

If it fails because you added a new card that lifts on hover/focus:
  * put it inside a scroller that reserves the lift, and
  * register it in ``CARDS`` below (or, if it isn't in a clipping strip, in
    ``EXEMPT`` with a one-line reason), and
  * if its lift exceeds the budget, raise the matching ``--…-lift`` token (the
    scrollers reserve it automatically) — don't just silence the test.
"""
import pathlib
import re

from tests import css_sources

_CSS_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "web" / "css"
# EVERY stylesheet the page loads, in cascade order — app.css's `@import`s
# inlined where they sit, then motion.css, which loads after app.css and wins
# every tie. A lift declared in any of them is every bit as real
# as one declared here, and a guard that opens one file is only as wide as that
# file (the `title=` ban walked just `app/web/js` for two rounds and let
# index.html keep a Windows tooltip through two "finished" sweeps). css_sources
# raises rather than skipping if a surface file is not imported.
CSS = css_sources.resolve(_CSS_DIR)

# --- card scrollers and the lift-budget token each must reserve as top room ----
# A WALL reserves its lift too (added twice, once per surface). Nothing
# clips there — the heading above simply has to keep its clearance, and on the
# couch achievements wall the top-left card is FOCUSED the moment the screen
# opens, so that lift is the page's resting state rather than a passing hover.
SCROLLERS = {
    ".home-strip": "--card-lift",
    ".fs-row": "--fs-card-lift",
    ".fs-ach-wall": "--fs-card-lift",
    # A wall does not have to CLIP to lose the lift: the Backlog's sticky filter
    # block paints an opaque floor over it at z-index 5, so a tile rising into
    # that bar is covered rather than sliced. Same defect, different mechanism.
    ".bl-wall": "--bl-tile-lift",
    # The Library grouped (Group by): every group's covers sit under a
    # sticky heading painted at z 3 over the wall — the Backlog's bar again.
    "#grid.grouped .lib-group-grid": "--card-lift",
}

# --- cards that lift on hover/focus: selector -> (card_height_px, lift token) ---
# upward lift = max(0, -translateY) + (scale - 1) * height / 2  must be <= budget.
CARDS = {
    ".mini-poster:hover": (210, "--card-lift"),      # Home poster shelves
    ".wide-card:hover":   (180, "--card-lift"),      # Home cinematic / collection cards
    ".deal-card:hover":   (178, "--card-lift"),      # Home "On sale" shelf
    ".fs-card.focus":     (384, "--fs-card-lift"),   # couch shelf/wall cards
    # 270 is the TALLEST the Backlog's JS ever sizes a tile (a pile of 8 or
    # fewer, at 180×270) — the scale part of a lift grows with the tile, so the
    # budget has to be checked against the biggest one, not the usual 114.
    ".bl-tile:hover":     (270, "--bl-tile-lift"),
    # …and the other two ways that same tile lifts. `:focus-visible` is the
    # keyboard's copy of :hover, and `.lit` is the featured tile's RESTING lift
    # (translateY(-4px)) — neither was watched, because the tripwire below asked
    # only for `:hover` / `.focus` on `transform`.
    ".bl-tile:focus-visible": (270, "--bl-tile-lift"),
    ".bl-tile.lit":       (270, "--bl-tile-lift"),
    ".fs-orbit-tile.focus": (112, "--fs-card-lift"),  # orbit's own nine — a .fs-row
    # The library cover. Ungrouped it lifts into the row gap; grouped
    # its first row lifts toward a sticky heading, so it is held to the group
    # grid's reserve — at the LARGE cover (330px), the tallest it is drawn.
    ".poster:hover":      (330, "--card-lift"),
}

# Selectors that lift on hover/focus but are NOT inside a clipping horizontal
# strip, so they have room and need no reserved budget. Every one states WHERE
# it has the room — "it's only a button" is not a reason, it is the assumption
# that has to be checked.
EXEMPT = {
    # --- cards on page-scrolled grids: the lift goes into the row gap --------
    ".fs-genre-tile.focus": ("couch genre grid — 2px lift + a 3px outline into "
                             "its scroller's own 30px of top padding; the "
                             "scrolled case is covered by FOCUS_SCROLLERS below"),
    ".disc-card:hover": "discover-grid — vertical page-scroll grid, lifts into the grid gap",
    ".coll-feature:hover": "collection feature grid — vertical page grid, lifts into the grid gap",
    ".sw-cell:hover": ("franchise cover wall (.series-wall) — a page-scrolled "
                       "grid, not a scroller: 3px of lift into 4px of the "
                       "wall's own top padding, and the glow spills onto the "
                       "page. Named like neither a card nor a tile, which is "
                       "exactly how it walked past the old suffix test"),

    # --- controls that sit ON a card: they lift INSIDE their card's box ------
    # Each is inset 8px from the card's top edge and grows at most 1.8px upward
    # (scale 1.12 on a 30-32px box, half of it up), so the card's own reserve
    # already covers them and nothing reaches the strip's edge.
    ".card-fav:hover": "favourite heart, inset 8px on its card, grows ~1.8px up",
    ".poster-fav:hover": "library poster's heart, inset 8px, grows ~1.9px up",
    ".deal-wish:hover": "deal card's wishlist button, inset 8px, lifts 1px",

    # --- standalone controls with the page around them ----------------------
    # --- something INSIDE a box that already clips or budgets it ---------------
    # The old tripwire skipped every selector containing a space or a combinator,
    # so these (and anything shaped like them) were never asked the question.
    ".poster:hover .poster-art": "art zoom inside the poster's own overflow:hidden box",
    "#brand:hover .brand-mark": "sidebar logo: 1px + 4% inside the brand row's 6px margins",
    ".nav-item:hover .icon": "a nav row's glyph, 14% of 18px inside a 38px row",
    ".nav-item:hover .brand-mark-svg": "a launcher mark in its nav row, same",
    ".nav-item:hover .nav-thumb img": "inside .nav-thumb's overflow:hidden box",
    ".feature-poster:hover .feature-playbtn": "the trailer play disc: 8% of 76px inside a 432px stage",
    ".resume-band .rb-play:hover": "Home's resume button — page flow, 1px",
    ".bl-acts button:hover": "a Backlog tile's action buttons — 1px, inside the tile's own box",
    ".sx2 .c1 .heroposter:hover": ("Stats deck slide: a free-standing poster with 100px+ "
                                   "around it inside a full-bleed slide, 6px lift"),
    ".sx2 .c2 .pcard:hover .pa": "Stats deck: art zoom inside its overflow:hidden card",
    ".sx2 .c3 .gcard:hover .pa": "Stats deck: art zoom inside its overflow:hidden card",
    ".sx2 .c5 .bigcard:hover .pa": "Stats deck: art zoom inside its overflow:hidden card",
    ".sx2 .c8 .bigcard:hover .pa": "Stats deck: art zoom inside its overflow:hidden card",
    ".sx2 .c7 .btn:hover": "Stats finale button — page flow, 2px",
    ".sx2-rail button:hover": "Stats deck chapter dots: 1.5x of 8px, 18px apart",
    ".fs-dp-btn.fs-dp-foc": "couch detail page action row — 1px and a 4px ring inside the row's padding",
    ".fs-dp-shots img.fs-dp-foc": ("couch detail page shots: `.fs-dp-shots` reserves 10px of "
                                   "padding for exactly this ring + 3% growth (a 240px tile "
                                   "needs 3.6px + 5px)"),

    # --- resting transforms the fail-closed reader cannot put a number on -----
    # `var()` in a translate is unmeasurable, so it must be named here. Both are
    # positions/entrances, not lifts, and both were read by hand:
    ".reveal-armed": ("scroll-reveal START state: reveal.js sets --reveal-gap "
                      "to a POSITIVE px (default 18) — the element waits 18px "
                      "BELOW its place and settles up into it, never above it"),
    ".sx2 .c7 .fw": ("Stats finale firework: positioned by --x/--y/--r on a "
                     "full-bleed slide (the confetti scatter), not a card"),

    "#scan:hover": "Settings scan button — page flow, nothing above it clips",
    "#save:hover": "Settings save button — page flow",
    "#wl-add:hover": "wishlist add button — page flow",
    ".welcome-card .row > button:not(.ghost):hover": ("welcome wizard's primary "
        "buttons — page flow inside a 36px-padded card, 1px"),
    ".play-big:hover": "game page's Play button — page flow, 1px",
    ".my-star:hover": "rating star in the game page's own row — page flow",
    ".accent-dot:hover": "Settings accent swatch — page flow, 28px dot",
}
# The Stats scrollytelling cards (.sx2 .c* .*card / .heroposter) only brighten or
# scale their inner art on hover — no card-level translateY/scale lift — so the
# tripwire below never flags them (and their selectors are compound anyway).


def _strip_at_rules(css: str) -> str:
    """Drop comments and the *openers* of @media/@keyframes/@supports/@container so the flat
    rule regex below still picks up the rules nested inside them."""
    css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    css = re.sub(r"@(?:media|keyframes|supports|container)[^{]*\{", "", css)
    return css


def _split_lists(rules):
    """One entry per SELECTOR, not per rule.

    `.bl-tile:hover, .bl-tile:focus-visible { … }` is one rule with two
    selectors. Left joined, the exact-match lookups below never found it and the
    tripwire's "skip anything with a combinator" test saw the comma and skipped
    it outright — so the Backlog's new lifting tile was invisible to all three
    checks in this file while it sat 9px under an opaque bar (2026-08-16).
    """
    out = []
    for sel, body in rules:
        for one in sel.split(","):
            if one.strip():
                out.append((one.strip(), body))
    return out


RULES = _split_lists(re.findall(r"([^{}]+)\{([^{}]*)\}", _strip_at_rules(CSS)))


def _decls(body: str) -> dict:
    out = {}
    for chunk in body.split(";"):
        if ":" in chunk:
            prop, _, val = chunk.partition(":")
            out[prop.strip()] = val.strip()
    return out


def _merged_decls(selector: str) -> dict:
    """All declarations across every rule whose selector is EXACTLY `selector`."""
    out = {}
    for sel, body in RULES:
        if sel.strip() == selector:
            out.update(_decls(body))
    return out


def _token_px(token: str) -> float:
    m = re.fullmatch(r"--[a-z-]+", token)
    assert m, f"lift budget {token!r} must be a CSS custom property"
    val = re.search(rf"{re.escape(token)}:\s*([\d.]+)px", CSS)
    assert val, f"{token} is not defined in :root with a px value"
    return float(val.group(1))


def _padding_top(body_padding: str) -> str:
    """First token of a `padding`/`padding-top` value (the top edge)."""
    return body_padding.split()[0]


_LEN = re.compile(r"(-?[\d.]+)(px|rem|em)$")


def _len_px(token: str) -> float:
    """A CSS length as px. Anything else (`var()`, `calc()`, `%`, `vh`) cannot
    be measured here, and a lift that cannot be measured must FAIL, not count
    as zero — the old reader's `re.search(r"translateY\\((-?[\\d.]+)px\\)")`
    returned nothing for `translateY(-0.5rem)` and `translateY(calc(...))`, so
    those lifted by 'nothing' and passed every budget."""
    m = _LEN.match(token.strip())
    assert m, (f"cannot measure the lift {token!r} (only px/rem/em are "
               f"understood) — write it in px, or extend _len_px")
    n = float(m.group(1))
    return n * 16 if m.group(2) in ("rem", "em") else n


def _split_top(args: str):
    """Split on commas that are not inside parentheses."""
    out, depth, cur = [], 0, ""
    for ch in args:
        depth += ch == "("
        depth -= ch == ")"
        if ch == "," and depth == 0:
            out.append(cur.strip())
            cur = ""
        else:
            cur += ch
    out.append(cur.strip())
    return out


def _call_args(value: str, names: str):
    """[(fn, [args])] for every transform function in `names` (a regex alt),
    with BALANCED parentheses — `translateY(calc(-1 * var(--g)))` nests two
    deep, and a regex that allows one level silently matched nothing."""
    out = []
    for m in re.finditer(rf"\b({names})\(", value):
        depth, i = 1, m.end()
        while i < len(value) and depth:
            depth += value[i] == "("
            depth -= value[i] == ")"
            i += 1
        out.append((m.group(1), _split_top(value[m.end():i - 1])))
    return out


def _lift_of(decls: dict, height: float) -> float:
    """How far UP a rule's declarations raise a card of `height` px: the
    translate part of `transform` (translateY / translate / translate3d) AND
    the individual `translate:` property, plus half the growth of every
    `scale()` / `scale:` — read from the cascade-merged declarations."""
    up = 0.0
    tf = decls.get("transform", "")
    for fn, a in _call_args(tf, "translateY|translate3d|translate"):
        y = a[0] if fn == "translateY" else (a[1] if len(a) > 1 else "0")
        if y.endswith("%"):
            continue                      # a centring translate, not a lift
        up += max(0.0, -_len_px(y) if y not in ("0", "0px") else 0.0)
    tr = decls.get("translate", "").split()
    if len(tr) > 1 and not tr[1].endswith("%"):
        up += max(0.0, -_len_px(tr[1]) if tr[1] != "0" else 0.0)
    scale = 1.0
    for fn, a in _call_args(tf, "scale3d|scaleY|scale"):
        scale = max(scale, float(a[1] if fn == "scale3d" and len(a) > 1
                                 else a[-1] if fn == "scaleY" else a[0]))
    sp = decls.get("scale", "").split()
    if sp:
        tok = sp[1] if len(sp) > 1 else sp[0]
        scale = max(scale, float(tok[:-1]) / 100 if tok.endswith("%")
                    else float(tok))
    if scale > 1:
        up += (scale - 1) * height / 2
    return up


def _lift_px(body: str, height: float) -> float:
    return _lift_of(_decls(body), height)


def _rules_for(selector: str):
    return [b for s, b in RULES if s.strip() == selector]


# --- the couch's card size is a SETTING, so its lift budget is a function -------
# `couch-prefs.js` CARD_SIZES is the source of truth for the three stops (S/M/L);
# `.fs2` in tokens-and-base.css derives `--fs-card-lift` from the live card height
# (`--fs-ch`). The static checks below used to read the :root 26px and a hard-coded
# 384px card, i.e. only the MEDIUM stop — and the Large stop (465px) had a focused
# card whose solid outline was a hairline at the top of every shelf.
_PREFS_JS = pathlib.Path(__file__).resolve().parents[1] / "app" / "web" / "js" / "couch-prefs.js"


def _couch_stops() -> dict:
    """{'s': 312, 'm': 384, 'l': 465} — the card HEIGHT of each size, from the source."""
    block = _PREFS_JS.read_text(encoding="utf-8").split("CARD_SIZES = {", 1)[1].split("};", 1)[0]
    stops = {k: int(h) for k, h in re.findall(r"(\w+)\s*:\s*\{\s*w:\s*\d+,\s*h:\s*(\d+)", block)}
    assert {"s", "m", "l"} <= set(stops), f"CARD_SIZES parse looks wrong: {stops}"
    return stops


def _fs_budget_px(height: float) -> float:
    """`--fs-card-lift` as `.fs2` resolves it for a card `height` px tall."""
    for sel, body in RULES:
        if sel.strip() == ".fs2" and "--fs-card-lift" in body:
            expr = _decls(body)["--fs-card-lift"]
            break
    else:
        return _token_px("--fs-card-lift")             # a flat token: same at every size
    expr = re.sub(r"var\(--fs-ch,\s*[\d.]+px\)", f"{height}px", expr)
    expr = expr.replace("calc", "").replace("px", "")
    assert re.fullmatch(r"[\d\s.+\-*/(),a-z]*", expr), f"cannot evaluate {expr!r}"
    return float(eval(expr, {"__builtins__": {}}, {"max": max, "min": min}))   # our own CSS


def _focus_outline_px() -> float:
    """The solid focus outline the couch card paints, scaled with the card."""
    base = _merged_decls(".fs-card").get("outline", "")
    width = float(re.match(r"([\d.]+)px", base).group(1))
    scale = float(re.search(r"scale\(([\d.]+)\)", _merged_decls(".fs-card.focus")["transform"]).group(1))
    return width * scale


def _solid_focus_px(height: float) -> float:
    """How far above its resting box a focused couch card's SOLID edge reaches."""
    return _lift_of(_merged_decls(".fs-card.focus"), height) \
        + _focus_outline_px()


def test_lift_tokens_are_defined():
    for token in set(SCROLLERS.values()):
        assert _token_px(token) > 0


def test_scrollers_reserve_the_lift_budget():
    """Each card scroller must reserve its budget as TOP padding (via the token)."""
    for selector, token in SCROLLERS.items():
        decls = _merged_decls(selector)
        assert decls, f"scroller {selector} not found in app.css"
        padding = decls.get("padding") or decls.get("padding-top")
        assert padding, f"{selector} sets no padding — it must reserve {token} on top"
        top = _padding_top(padding)
        assert top == f"var({token})", (
            f"{selector} top padding is {top!r}, expected var({token}) so the hover "
            f"lift can't be clipped. Reserve the budget, don't hard-code a number."
        )


def test_cards_lift_within_their_scroller_budget():
    """EVERY rule that sets a registered card's lift must fit the budget, and so
    must the cascade-merged result (later rules, `translate:`/`scale:` and
    media blocks included). The old check measured the FIRST rule it met for the
    selector, so a later `.mini-poster:hover { transform: translateY(-40px) }`
    (the cascade winner) was never read; and a lift in rem/var()/calc()
    measured as 0 instead of failing (see `_len_px`)."""
    for selector, (height, token) in CARDS.items():
        bodies = _rules_for(selector)
        assert bodies, f"card rule {selector} not found in app.css"
        budget = _token_px(token)
        lifts = [_lift_px(b, height) for b in bodies]
        lifts.append(_lift_of(_merged_decls(selector), height))
        lift = max(lifts)
        assert lift <= budget + 0.01, (
            f"{selector} lifts {lift:.1f}px but {token} only reserves {budget:.0f}px "
            f"— it will be clipped under the section header. Either ease the "
            f"transform or raise {token} (scrollers pick the new value up automatically)."
        )


# --- couch scrollers whose FOCUS is moved by scrollIntoView -------------------
# A reserve paid as `padding-top` covers the card that is focused when a screen
# opens. It does nothing once the pad scrolls: `scrollIntoView({block:'nearest'})`
# parks a card flush against the scroller's edge, and only `scroll-padding` keeps
# the lift on screen there. `.fs-ach-scroll` shipped without it and clipped
# 21.6px — the whole lift — off every upward move (measured 2026-08-16).
# selector -> px the scroller must reserve at its scrolling edge.
# "card" = a focused couch card, which depends on the card-size setting: the
# check runs at EVERY stop, with `var(--fs-card-lift)` resolved as `.fs2` does.
FOCUS_SCROLLERS = {
    ".fs-wall": "card",        # couch cover wall
    ".fs-ach-scroll": "card",  # couch achievements screen
    ".fs-genres": 5.0,         # couch genre grid (2px lift + a 3px outline)
}


def _scroll_pad_top_px(decls: dict, height: float = 384) -> float | None:
    val = decls.get("scroll-padding-top") or decls.get("scroll-padding")
    if not val:
        return None
    top = val.split()[0]
    tok = re.fullmatch(r"var\((--[a-z-]+)\)", top)
    if tok:
        return _fs_budget_px(height) if tok.group(1) == "--fs-card-lift" \
            else _token_px(tok.group(1))
    px = re.fullmatch(r"([\d.]+)px", top)
    return float(px.group(1)) if px else None


def test_focus_scrollers_reserve_their_lift_at_the_scrolling_edge():
    stops = _couch_stops()
    for selector, need in FOCUS_SCROLLERS.items():
        decls = _merged_decls(selector)
        assert decls, f"focus scroller {selector} not found in app.css"
        for name, height in (stops.items() if need == "card" else [("any", 384)]):
            want = _solid_focus_px(height) if need == "card" else need
            got = _scroll_pad_top_px(decls, height)
            assert got is not None, (
                f"{selector} declares no scroll-padding. The pad scrolls it with "
                f"scrollIntoView, so a focused card parks flush on its edge and "
                f"loses all {want:.0f}px of its lift — padding-top does not help "
                f"there.")
            assert got >= want - 0.01, (
                f"{selector} reserves {got:.1f}px at its scrolling edge but its "
                f"focused card takes {want:.1f}px at the {name.upper()} card size "
                f"({height}px tall)")


def test_a_focused_couch_card_clears_its_reserve_at_every_card_size():
    """The Large stop's focus outline was a hairline at the top of a shelf.

    A focused couch card rises `translateY(-4px)` and grows `scale(1.09)`, so its
    top edge climbs `4 + 0.045 × height` — 21.3px at Medium, **24.9px at Large**
    (465px tall) — and the 3px outline it draws scales with it (3.3px). The
    budget was a flat `--fs-card-lift: 26px`, sized for Medium: it left Large
    **1.07px** for that outline, so on couch Home at 1920×1080 the focus ring of
    the first card on a shelf was cut to a hairline (0.7px measured; Medium has
    4.4px). This test only ever looked at the 384px card.

    The contract is the SOLID outline: at every stop the card's lift plus its
    scaled outline fits the budget `.fs2` derives for that stop. (The 30% accent
    halo beyond the outline is trimmed by ~2px at the top of a shelf at EVERY
    size — it always was, at the stop it was built at — and is deliberately not the
    contract; the budget is anchored at Medium so nothing already on screen moves.)
    """
    stops = _couch_stops()
    assert stops["l"] > stops["m"] > stops["s"], stops
    for name, height in stops.items():
        need = _solid_focus_px(height)
        budget = _fs_budget_px(height)
        assert need <= budget + 0.01, (
            f"at the {name.upper()} couch card size ({height}px tall) a focused "
            f"card reaches {need:.1f}px above its resting box (lift + outline) but "
            f"`.fs2` reserves {budget:.1f}px — its focus ring is cut at the top of "
            f"every shelf. Scale the budget with the card (tokens-and-base.css).")
    # the anchor: Medium must keep the 26px it has always had (nothing moves)
    assert abs(_fs_budget_px(stops["m"]) - 26) < 0.01, (
        "the budget is anchored at Medium = 26px so the approved layout does not move")
    # and it has to GROW with the card, or the stop table above proves nothing
    assert _fs_budget_px(stops["l"]) > _fs_budget_px(stops["m"])


# What counts as a lift, spelled out. `translate(Y|3d)` is read per COMPONENT —
# `translate(-50%, -50%)` and `translate(-12px, 0)` are centring and a sideways
# nudge, not a card rising — and the individual `translate:` / `scale:`
# properties are read as well as `transform` (the old check read only the
# `transform` property, so a lift written the modern way was invisible).
_STATE = re.compile(r":hover|:focus|\.focus\b|\.[\w-]*foc\b")
_FRAME = re.compile(r"(?:from|to|\d+(?:\.\d+)?%)")


def _measure(decls: dict) -> tuple[bool, bool]:
    """(rises, grows) for one rule's declarations — FAILING CLOSED.

    A value this file cannot parse (`var()`, `calc()`, a unit it does not know)
    counts as BOTH: an unmeasurable lift must be registered or exempted, never
    pass as zero (the old reader's px-only regexes read `translateY(-0.5rem)`
    and `translateY(calc(-1 * var(--x)))` as no lift at all)."""
    try:
        rises = _lift_of(decls, 0) > 0
        grows = _lift_of(decls, 100) > _lift_of(decls, 0)
    except (AssertionError, ValueError, IndexError):
        return True, True
    return rises, grows


def test_no_unregistered_card_lifts():
    """Tripwire: ANY rule that lifts must be accounted for — as a clipping-strip
    CARD, or in EXEMPT with a reason that says where its room is.

    **This check is deliberately name-blind, and that is the whole point.**
    It used to ask whether a class ended in `card` or `poster`, which is a
    question about naming rather than about behaviour, and naming kept winning:

      * `.bl-tile` — a cover on a wall, a card by every meaning except its
        name — shipped a lift nothing here was looking for, and adding `tile`
        to the pattern immediately turned up `.fs-genre-tile` and
        `.fs-orbit-tile`, both lifting unwatched for rounds;
      * `.sw-cell`, the franchise wall's cover, then walked past `card|poster|
        tile` on the same technicality.

    Three rounds of widening a suffix list is three rounds of the guard's shape
    being the bug. So the question is no longer "is this named like a card" but
    "does this lift" — every lifting element is registered or exempted by name,
    a small control included. An exemption costs one line and states its reason;
    a missing one fails loudly. Nothing gets in on a technicality of spelling.

    **It was still too narrow in four ways, and the audit found them:**
      * it skipped every selector containing a space or a combinator, so
        `.poster:hover .poster-art` and anything shaped like it was never asked;
      * it asked for `:hover` / `.focus` and so missed `:focus-visible` (the
        keyboard's copy of hover — `.bl-tile:focus-visible` lifted unwatched) and
        the couch detail page's `.fs-dp-foc`;
      * it asked only about a STATE, so a RESTING lift — `.bl-tile.lit` sits at
        `translateY(-4px)` all the time — was never in scope;
      * it read only the `transform` property.
    Now: any rule in the cascade whose `transform`/`translate`/`scale` rises by
    a px amount or scales past 1, in a hover/focus state or — for an upward px
    translate — at rest. (A RESTING `scale()` is a full-bleed art layer scaled
    to bleed past its clipping parent — a Ken Burns backdrop — never a card, and
    keyframe frames animate rather than rest; both are skipped on purpose.)
    """
    known = set(CARDS) | set(EXEMPT)
    unregistered = []
    for sel, body in RULES:
        selector = " ".join(sel.split())
        if _FRAME.fullmatch(selector):
            continue                                   # a keyframe frame
        decls = _decls(body)
        value = " ".join(decls.get(p, "") for p in ("transform", "translate", "scale"))
        up, grows = _measure(decls)
        if not (up or grows):
            continue
        in_state = bool(_STATE.search(selector))
        if not in_state and not up:
            continue                                   # a resting scale = art layer
        if selector not in known:
            unregistered.append(f"{selector} -> {value.strip()}")
    # every one of them, not just the first: the point of going name-blind is
    # to see the whole set at once rather than discover it one pass at a time.
    assert not unregistered, (
        f"these lift on hover/focus (or at rest) but are not registered: "
        f"{unregistered}. If one lives in a clipping card strip, add it to CARDS "
        f"(with its height + lift token) so it stays inside the reserved room; if "
        f"it has room to grow where it is, add it to EXEMPT with the reason. "
        f"See {pathlib.Path(__file__).name}."
    )
