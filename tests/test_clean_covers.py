"""“Clean covers” must keep covering things, including ones added later.

The switch takes every permanent overlay off the artwork in one rule. The
failure mode named on the proposal card when it was approved was exact:
*"it makes the next badge someone adds a decision about whether it obeys the
switch — a question that will be answered wrong at least once."* So the
question gets asked mechanically instead of remembered.

Any `*-badge` / `*-chip` class that JS renders is either
  * listed in the clean-covers rule, or
  * in EXEMPT below **with the reason it is not a cover overlay**.

Exempting is fine and most of them are exempt — chips live all over this app
(filters, tags, wishlist rows). What must never happen silently is a new mark
landing on the ARTWORK and ignoring the one switch that is supposed to remove
it. That is how the achievement count got onto covers with a switch nobody
could find, twice.
"""
import pathlib
import re

JS_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "web" / "js"
CSS = (pathlib.Path(__file__).resolve().parents[1] / "app" / "web" / "css"
       / "surfaces" / "poster-grid.css")

# class -> why it is not a permanent overlay sitting on cover art
EXEMPT = {
    "chip": "generic chip base class, not a cover overlay",
    "fs-nav-badge": "couch Rail: the count on a rail icon or panel row (a price drop, new achievements), never on cover art",
    "fs-chip": "couch status line: the running-task and now-playing chips beside the clock, never on cover art",
    "chip-clear": "the filter bar's clear button",
    "chip-x": "the remove affordance inside a filter chip",
    "filter-chip": "library filter bar",
    "fchips": "filter chip container",
    "tag-chip": "tag pills on the game page",
    "fsb-badge": "Bands' group-bar count and dot — on the bar, never on a cover",
    "update-chip": "'Update waiting' beside Play on the game page's button row — never on a cover",
    "wl-chip": "wishlist row price chip — a list row, not a cover",
    "ac-chip": "the accent swatch inside the Settings colour button",
    "ap-chip": "art-picker chrome",
    "hchip": "hover-card detail chip (only visible while hovering)",
    "hchips": "hover-card chip container",
    "jr-chip": "journal entry chip on the game page",
    "mod-chip": "one of the user's mods in the game page's Your mods section, not on a cover",
    "jr-chips": "journal chip container",
    "pcgw-chips": "PCGamingWiki row on the game page",
    "fq-chip-n": "fetch-queue counter in Settings",
    "pbadge": "provider badge on the game PAGE header, not on a cover",
    "fs-card-badge": "couch mode — the TV has its own look and its own menu",
    "fs-fav-badge": "couch mode",
    "fs-fav-chip": "couch mode",
    "fs-dp-chips": "couch mode",
    "owned-chip": "store cards — covered by the rule anyway, listed for clarity",
    "cl-badge": "the changelog window's category marks (app.js)",
    "conn-badge": "account status on the Connections tab",
    "ctrl-chip": "controller support on the game PAGE — a labelled row, not a "
                 "mark on artwork; its cover-art twin is .ctrl-badge, hidden",
    "fq-badge": "fetch-queue row status in Settings",
}


def _rendered_badge_classes():
    """Every badge/chip class name any JS module puts in a class attribute."""
    found = set()
    pat = re.compile(r'class="([^"]*)"')
    for path in JS_DIR.rglob("*.js"):
        for match in pat.finditer(path.read_text(encoding="utf-8")):
            for cls in match.group(1).split():
                cls = cls.strip()
                # template holes like ctrl-${state} are not literal names
                if "$" in cls or "{" in cls:
                    continue
                if cls.endswith("-badge") or cls.endswith("-chip") or cls == "chip":
                    found.add(cls)
    return found


def _live_css():
    """The stylesheet with its COMMENTS removed.

    Every rule in this file is a paragraph of prose over one declaration, and a
    commented-out rule is not a rule. The tag-ring guard below was written
    against the raw text and passed its own red check — the `/* … */` wrapper
    put round the block being tested still matched the regex looking for it.
    A guard that reads prose as code cannot fail (test_settings_schema learned
    the same thing from the other direction: it strips comments so English
    about a dead setting does not count as a use of it).
    """
    return re.sub(r"/\*.*?\*/", "", CSS.read_text(encoding="utf-8"), flags=re.S)


def _classes_the_switch_hides():
    css = CSS.read_text(encoding="utf-8")
    block = re.search(r'html\[data-clean-covers="on"\](.*?)\{', css, re.S)
    assert block, "the clean-covers rule is gone from poster-grid.css"
    rule = css[block.start():css.index("}", block.start())]
    return set(re.findall(r"\.([a-z][a-z0-9-]*)", rule))


def test_the_switch_still_exists():
    assert _classes_the_switch_hides(), "clean covers hides nothing"


def test_every_badge_is_either_hidden_or_exempt_with_a_reason():
    hidden = _classes_the_switch_hides()
    undecided = sorted(_rendered_badge_classes() - hidden - set(EXEMPT))
    assert not undecided, (
        "these badge/chip classes are rendered by JS but the 'clean covers' "
        "switch neither hides them nor exempts them. If one sits on cover art, "
        "add it to the rule in poster-grid.css; if it doesn't, add it to EXEMPT "
        f"in this file with the reason: {undecided}")


def test_exemptions_all_carry_a_reason():
    blank = sorted(k for k, v in EXEMPT.items() if not v.strip())
    assert not blank, f"exempted with no reason given: {blank}"


def test_the_known_cover_overlays_are_hidden():
    """The three that actually sit on a library cover today."""
    hidden = _classes_the_switch_hides()
    for cls in ("src-badge", "hltb-chip", "ctrl-badge"):
        assert cls in hidden, f"{cls} sits on cover art but survives clean covers"


def test_controls_are_never_display_none():
    """Clean is about what rests on the art, not about disabling the card.

    `display: none` on Play, the heart or the select tick would make "clean
    covers" mean "a wall you cannot use" — a different, worse feature.
    """
    hidden = _classes_the_switch_hides()
    for cls in ("poster-play", "poster-fav", "poster-check"):
        assert cls not in hidden, (
            f"clean covers must not `display:none` {cls} — it is a control")


def test_the_tag_ring_comes_off_the_artwork_under_clean_covers():
    """The third SHAPE this switch has had to cover, and the one the class
    scanner above cannot see.

    `_rendered_badge_classes` looks for `*-badge` / `*-chip` and the rule it
    reads is a `display: none` list — both of which describe an ELEMENT sitting
    on a cover. The tag ring (idea-tag-rings) is neither: it is a colour on the
    card's own edge, applied by swapping the first layer of `.poster`'s
    box-shadow. It is still a permanent mark on the artwork, so "Nothing on the
    artwork" has to take it off, and nothing in this file would have noticed if
    it didn't.

    "Off" here means the DEFAULT HAIRLINE BACK, not `box-shadow: none` — the
    second layer of that shadow is the card's resting depth, and dropping it
    would flatten every tagged cover instead of un-colouring it. So the
    assertion is that the clean rule restates `var(--line)` and keeps a shadow
    token, at rest and on hover.
    """
    css = _live_css()
    assert re.search(r"\.poster\.tagged[^{]*\{[^}]*var\(--tag-ring\)", css), (
        "nothing rings a tagged cover any more — if the feature was removed, "
        "remove this guard with it")
    for state, shadow in ((r"", "--shadow-1"), (r":hover", "--card-glow")):
        rule = re.search(
            rf'html\[data-clean-covers="on"\] \.poster\.tagged{state}\s*\{{'
            rf"([^}}]*)\}}", css)
        assert rule, (
            f"clean covers does not put the plain hairline back on a tagged "
            f"poster{state or ' at rest'} — the tag colour survives a switch "
            f"whose label says nothing is on the artwork")
        body = rule.group(1)
        assert "--tag-ring" not in body, (
            f"the clean-covers override for .poster.tagged{state} still paints "
            f"the tag colour")
        assert "var(--line" in body, (
            f".poster.tagged{state} under clean covers must restore the "
            f"default hairline, not drop the ring entirely")
        assert shadow in body, (
            f"the clean-covers override for .poster.tagged{state} dropped "
            f"{shadow} — that flattens the card instead of un-colouring it")


def test_the_favourite_heart_rests_invisible_under_clean_covers():
    """The heart is a mark AND a control, and it does not rest hidden.

    `.poster-fav` rests at opacity .82, so it is permanently on every cover —
    a fact the badge-counting probe missed entirely and the SCREENSHOT caught.
    Left alone, "Nothing on the artwork" would leave a heart on all 294 covers
    and its own label would be false. So it goes hover-only rather than away:
    nothing at rest, reachable the moment you point at the card.
    """
    css = CSS.read_text(encoding="utf-8")
    rest = re.search(
        r'html\[data-clean-covers="on"\] \.poster-fav[^{]*\{[^}]*opacity:\s*0',
        css, re.S)
    assert rest, "the heart still rests visible when clean covers is on"
    back = re.search(
        r'html\[data-clean-covers="on"\] \.poster:hover \.poster-fav[^{]*\{'
        r'[^}]*opacity:\s*1', css, re.S)
    assert back, "the heart never comes back on hover — the control is lost"
    on_state = re.search(
        r'html\[data-clean-covers="on"\][^{]*\.poster-fav\.on[^{]*\{[^}]*opacity:\s*0',
        css, re.S)
    assert on_state, (
        "a FAVOURITED game's filled heart still rests on the cover — a filled "
        "heart is information on the artwork too, so it follows the same rule")
