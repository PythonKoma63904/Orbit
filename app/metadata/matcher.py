"""Fuzzy title matching: normalization + Jaro-Winkler similarity."""
from __future__ import annotations

import re

_EDITION_SUFFIXES = re.compile(
    r"\s*[-:]?\s*\b(game of the year( edition)?|goty( edition)?|"
    r"(definitive|deluxe|ultimate|gold|complete|enhanced|anniversary|"
    r"premium|standard|digital|collectors?|legendary)\s+edition|"
    r"remastered|directors? cut)\b\s*$", re.IGNORECASE)

# How far below the winner the runner-up is reported when the two score the same
# and only the winner's edition words match. Far under the margin that separates
# two games (0.03): it exists so the pair is not read as a tie, nothing more.
EDITION_TIE_BREAK = 0.001

# The cost of being an add-on (DLC, bundle, pack, season...) when a base game of
# the same name is on offer. Big enough that an add-on never wins a tie or a
# near-tie against its own game; small enough that an add-on whose OWN exact
# name is the query still beats the base game it merely resembles.
DEMOTE_PENALTY = 0.05


def _squash(title: str) -> str:
    t = title.lower()
    t = t.replace("™", "").replace("®", "").replace("©", "")
    t = re.sub(r"[:\-–—_]", " ", t)
    t = re.sub(r"[^\w\s]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def normalize_title(title: str, *, keep_editions: bool = False) -> str:
    """The comparison form of a title. `keep_editions` leaves the edition words
    in (the tie-break reads them); the default strips them, stacked or not."""
    t = _squash(title)
    if keep_editions:
        return t
    previous = None
    while previous != t:                    # strip stacked suffixes
        previous = t
        t = _EDITION_SUFFIXES.sub("", t).strip()
    return t


def spaced_title(title: str) -> str:
    """A SPACE-LESS title read as the words it spells: "MYTHTheDarkAges" ->
    "MYTH The Dark Ages", "Voyager33" -> "Voyager 33", "RallyH6" ->
    "Rally H 6", "Elden.Ring" -> "Elden Ring".

    Folder games are named by whoever packed them, and with no spaces they
    scored as one long unbroken word. A title that already has a space is
    returned untouched — that is a title somebody typed, and a catalogue name
    like "BioShock" must not be split against its own plain spelling. So this
    is only ever offered as an ADDITIONAL reading of the query (`similarity`
    takes the better of the two), never as a replacement for it.
    """
    t = (title or "").strip()
    if not t or re.search(r"\s", t):
        return t
    t = t.replace(".", " ")
    t = re.sub(r"([a-z])([A-Z])", r"\1 \2", t)          # LanternDr -> Lantern Dr
    t = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1 \2", t)    # MYTHThe   -> MYTH The
    t = re.sub(r"([A-Za-z])(\d)", r"\1 \2", t)          # Voyager33 -> Voyager 33
    t = re.sub(r"(\d)([A-Za-z])", r"\1 \2", t)          # 7Days -> 7 Days
    return re.sub(r"\s+", " ", t).strip()


_VARIANT_SUFFIXES = re.compile(
    r"\s*[-:]?\s*\b("
    r"(public )?test server|playtest|open beta|closed beta|"
    r"free trial|beta|demo|redmod|legacy|soundtrack"
    r")\b\s*$", re.IGNORECASE)


def search_title(title: str) -> str:
    """A readable title cleaned for the IGDB search QUERY: drop ™/®/© and trailing
    edition/variant suffixes (Game of the Year Edition, - Test Server, Playtest, …)
    that stop a store-decorated name from ever returning the right catalogue hit.
    Unlike normalize_title (which strips ALL punctuation for SCORING), this keeps the
    title readable so IGDB's full-text search still returns sensible candidates.
    e.g. 'Pocket Comet®' -> 'Pocket Comet',
    'Skyward Realms Online Public Test Server' -> 'Skyward Realms Online',
    'Starfall Legion™: Iron Vanguard™ Game of the Year Edition' -> 'Starfall Legion: Iron Vanguard'.

    Brackets are unwrapped first and typographic dashes become hyphens, because
    the suffix patterns are anchored to the end of the string and to a plain
    `-`: "Clockwork Captain (Ultimate Edition)" kept its edition word (the `)`
    stopped the anchor) and "Lantern Drift – Definitive Edition" left a dangling
    "Lantern Drift –". Measured on a few hundred real multi-word titles, decorated
    each way: not one query came back to the bare title for either."""
    t = title.replace("™", "").replace("®", "").replace("©", "")
    t = re.sub(r"[‒–—―]", "-", t)
    t = re.sub(r"[()\[\]]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    previous = None
    while previous != t:                    # strip stacked edition + variant suffixes
        previous = t
        t = _EDITION_SUFFIXES.sub("", t).strip()
        t = _VARIANT_SUFFIXES.sub("", t).strip()
    return t or title                       # never return empty


def jaro_winkler(s1: str, s2: str) -> float:
    if s1 == s2:
        return 1.0
    if not s1 or not s2:
        return 0.0
    window = max(len(s1), len(s2)) // 2 - 1
    window = max(window, 0)
    flags1 = [False] * len(s1)
    flags2 = [False] * len(s2)
    matches = 0
    for i, c in enumerate(s1):
        lo, hi = max(0, i - window), min(len(s2), i + window + 1)
        for j in range(lo, hi):
            if not flags2[j] and s2[j] == c:
                flags1[i] = flags2[j] = True
                matches += 1
                break
    if matches == 0:
        return 0.0
    m1 = [c for c, f in zip(s1, flags1) if f]
    m2 = [c for c, f in zip(s2, flags2) if f]
    transpositions = sum(a != b for a, b in zip(m1, m2)) / 2
    jaro = (matches / len(s1) + matches / len(s2)
            + (matches - transpositions) / matches) / 3
    # Winkler's prefix boost is for strings that were ALREADY alike: the
    # standard definition applies it only above a Jaro of 0.7. Unconditionally,
    # two unrelated titles that merely open with the same word were lifted over
    # the 0.72 floor — over a hundred pairs in one real library of a few hundred
    # titles ("Dead as Driftwood" vs "Dead by Lanternlight": Jaro 0.6127, boosted
    # to 0.7676).
    if jaro <= 0.7:
        return jaro
    prefix = 0
    for a, b in zip(s1[:4], s2[:4]):
        if a != b:
            break
        prefix += 1
    return jaro + prefix * 0.1 * (1 - jaro)


def similarity(title: str, name: str) -> float:
    """How alike a library title and one catalogue name are, 0..1.

    The better of two readings of the query — as written, and (only for a
    space-less title) pulled apart into words — against the name, both with
    their edition words stripped."""
    cand = normalize_title(name)
    return max(jaro_winkler(normalize_title(form), cand)
               for form in {title, spaced_title(title)})


def edition_fit(title: str, name: str) -> float:
    """How well the EDITION WORDS agree: similarity with them left in. 1.0 only
    when the two names are the same including any "Definitive Edition". It never
    changes a score — it separates names that score identically (see
    `best_match`)."""
    return jaro_winkler(normalize_title(title, keep_editions=True),
                        normalize_title(name, keep_editions=True))


def best_match(title: str, candidates: list[tuple[int, str]], *,
               demote=frozenset()) -> tuple[int | None, float, float]:
    """candidates: [(id, name)]. Returns (best_id, best score, RUNNER-UP score).

    The runner-up is returned because a high score on its own does not mean the
    right game: Jaro-Winkler is a string-similarity measure, and within a
    numbered series every entry is a near-anagram of every other. Measured in
    round 23, scoring "final fantasy 7" against IGDB's own results:

        Final Fantasy VI     0.9617   <- won, and was auto-accepted
        Final Fantasy XV     0.9617
        Final Fantasy VII    0.9514   <- the right game, third
        Final Fantasy VIII   0.9422

    Every same-family pair clears a 0.90 bar comfortably on its own — Dark Souls
    II vs III 0.9857, Starfall Legion II vs III 0.9895, Street Fighter V vs
    VI 0.9882, The Sims 3 vs 4 0.9600. So the caller cannot judge confidence
    from `best` alone; what separates "certainly this one" from "one of these
    four" is the MARGIN over the next candidate. Ranking also discards IGDB's
    own relevance order, which is why third place could win at all.

    Two DIFFERENT ids with the same name ("Doom" 1993 / "Doom" 2016) come back
    with runner-up == best: the tie is visible, so the caller can refuse to call
    the first one listed `auto`.

    `demote` is a set of candidate ids that are add-ons (DLC, bundle, pack,
    season — IGDB's `game_type`). Each loses `DEMOTE_PENALTY`, so an add-on never
    beats its own base game on a tie or a near-tie, yet an add-on whose exact
    name IS the query ("Lantern Drift: Ember Isles") still wins.
    """
    ranked = []
    for order, (cand_id, name) in enumerate(candidates):
        score = similarity(title, name)
        if cand_id in demote:
            score = max(0.0, score - DEMOTE_PENALTY)
        # Rank on the score; between equal scores, on the edition; between
        # those, on the order IGDB listed them.
        ranked.append((score, edition_fit(title, name), -order, cand_id))
    if not ranked:
        return None, 0.0, 0.0
    ranked.sort(reverse=True)
    best, runner = ranked[0], (ranked[1] if len(ranked) > 1 else None)
    runner_up = runner[0] if runner else 0.0
    # `normalize_title` strips edition words from BOTH sides, so "Mafia" and
    # "Mafia: Definitive Edition" score identically and the first one listed
    # won as `auto`. When the best name is the one whose edition words match
    # exactly and the runner-up's do not, that is a real difference between the
    # two — tiny, because it must never outweigh a different game, but enough
    # that this is not reported as a tie.
    if (runner and runner[0] == best[0] and best[1] >= 1.0 > runner[1]):
        runner_up = best[0] - EDITION_TIE_BREAK
    return best[3], best[0], runner_up
