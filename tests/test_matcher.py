from app.metadata.matcher import (
    jaro_winkler, normalize_title, best_match, search_title)


def test_search_title_cleans_store_decorations_for_the_query():
    # the real reason 'certain items aren't found': the IGDB SEARCH used the raw
    # decorated name. search_title cleans it while keeping it readable.
    assert search_title("Pocket Comet®") == "Pocket Comet"
    assert search_title("Hover Derby®") == "Hover Derby"
    assert search_title("Starfall Legion™: Iron Vanguard™ Game of the Year Edition") \
        == "Starfall Legion: Iron Vanguard"
    assert search_title("Skyward Realms Online Public Test Server") == "Skyward Realms Online"
    assert search_title("Admiral Vane's Harbor Watch - Test Server") \
        == "Admiral Vane's Harbor Watch"
    assert search_title("Lantern Drift REDmod") == "Lantern Drift"
    assert search_title("Clockwork Captain GOTY") == "Clockwork Captain"
    assert search_title("Harbor Kings V Legacy") == "Harbor Kings V"
    assert search_title("EMBER SAGA XIV Online Free Trial") == "EMBER SAGA XIV Online"
    # a clean title is returned unchanged (case + inner punctuation kept)
    assert search_title("Hades") == "Hades"
    assert search_title("Half-Life: Alyx") == "Half-Life: Alyx"


def test_normalize_strips_marks_and_editions():
    assert normalize_title("HELLDIVERS™ 2") == "helldivers 2"
    assert normalize_title("Pocket Comet®") == "pocket comet"
    assert normalize_title("The Witcher 3: Wild Hunt - Game of the Year Edition") \
        == "the witcher 3 wild hunt"
    assert normalize_title("DAVE THE DIVER Deluxe Edition") == "dave the diver"
    assert normalize_title("Robots vs. Pirates™ Harbor Warfare 2: Deluxe Edition") \
        == "robots vs pirates harbor warfare 2"


def test_jaro_winkler_basics():
    assert jaro_winkler("portal 2", "portal 2") == 1.0
    assert jaro_winkler("abc", "xyz") < 0.1
    assert jaro_winkler("factorio", "factorio demo") > 0.9
    assert jaro_winkler("", "") == 1.0
    assert jaro_winkler("a", "") == 0.0


def test_a_near_tie_is_not_confidence():
    """A high Jaro-Winkler score does not mean the right game.

    Within a numbered series every entry is a near-anagram of every other, and
    the numeral FORM is what breaks it: normalization leaves "7" and "vii"
    unrelated, so a query written one way scores no better against its own
    game than against its siblings. Measured in round 23 against IGDB's real
    result list, the wrong game WINS in all three of these — and by a margin
    small enough to be noise:

        "Final Fantasy 7"            -> Final Fantasy VI   (right game 3rd, margin 0.0000)
        "Dark Souls 3"               -> Dark Souls II      (margin 0.0121)
        "Starfall Legion Warfront 3" -> Starfall Legion: Warfront II (margin 0.0066)

    So `best_match` reports the runner-up and the caller demands a MARGIN
    before stamping a match `auto`. This test does not assert that ranking
    picks the right game — it does not, and fixing string similarity is not
    the point. It asserts that the ambiguity is VISIBLE, so the caller can
    refuse to call it automatic.
    """
    ambiguous = [
        ("Final Fantasy 7", [(1, "Final Fantasy VI"), (2, "Final Fantasy XV"),
                             (3, "Final Fantasy VII"), (4, "Final Fantasy VIII")]),
        ("Dark Souls 3", [(1, "Dark Souls II"), (2, "Dark Souls III")]),
        ("Starfall Legion Warfront 3", [(1, "Starfall Legion: Warfront II"),
                                        (2, "Starfall Legion: Warfront III")]),
    ]
    for query, candidates in ambiguous:
        _id, score, runner_up = best_match(query, candidates)
        assert score >= 0.90, (
            f"{query!r} scored {score:.4f} — the whole problem is that these "
            f"clear the auto bar")
        assert score - runner_up < 0.03, (
            f"{query!r}: best {score:.4f} beat runner-up {runner_up:.4f} by "
            f"{score - runner_up:.4f}; a same-series near-tie must not read as "
            f"confident")


def test_a_clear_hit_keeps_its_margin():
    """The margin must not punish an unambiguous match.

    Every one of these is a real single hit and has to stay `auto`, or the fix
    for wrong covers becomes a library with no covers.
    """
    for query, candidates in [
            ("Hollow Knight", [(1, "Salt and Sanctuary"), (2, "Hollow Knight")]),
            ("A Short Hike", [(1, "A Short Tale"), (2, "A Short Hike")]),
            ("Dark Souls III", [(1, "Dark Souls II"), (2, "Dark Souls III")]),
            ("The Sims 4", [(1, "The Sims 3"), (2, "The Sims 4")])]:
        _id, score, runner_up = best_match(query, candidates)
        assert _id == 2, f"{query!r} picked the wrong candidate"
        # Note what this does NOT require: a wide margin. "Dark Souls III"
        # matches its own entry at 1.0 while sitting 0.0143 from "Dark Souls
        # II", so demanding a margin here would demote a perfect hit. An exact
        # match is an identity; the caller exempts score >= 1.0 for that reason.
        assert score == 1.0 or score - runner_up >= 0.03, (
            f"{query!r} is a clean hit and must still qualify as auto: "
            f"best {score:.4f}, runner-up {runner_up:.4f}")


def test_best_match_picks_highest_and_scores():
    candidates = [(10, "Portal"), (20, "Portal 2"), (30, "Portal with RTX")]
    cand_id, score, _runner_up = best_match("Portal 2", candidates)
    assert cand_id == 20
    assert score == 1.0


def test_best_match_empty():
    assert best_match("Portal 2", []) == (None, 0.0, 0.0)


# ---------------------------------------------------------------------------
# The metadata audit (2026-11): the matcher's blind spots, each pinned with
# strings shaped like the real ones that exposed it.
# ---------------------------------------------------------------------------

def test_the_winkler_boost_only_rewards_strings_that_were_already_alike():
    """Standard Jaro-Winkler boosts a shared prefix ONLY when the plain Jaro
    score is above 0.7. The boost was unconditional, so two unrelated titles
    that merely start alike were lifted over the 0.72 floor: measured on one
    real library of a few hundred titles, over a hundred pairs cleared the
    floor on the boost alone, e.g. "Dead as Driftwood" (Jaro 0.6127) against
    "Dead by Lanternlight" scored 0.7676."""
    unrelated = [("Dead as Driftwood", "Dead by Lanternlight"),
                 ("Rock Hollow", "Rocket Brigade"),
                 ("Super Pocket Pals", "Supermarine Tycoon"),
                 ("The Lanterns 2", "The Hollow Tide"),
                 ("Mudfrog", "Mundaun")]
    for a, b in unrelated:
        score = jaro_winkler(normalize_title(a), normalize_title(b))
        assert score < 0.72, (f"{a!r} vs {b!r} scored {score:.4f}: a shared "
                              f"first word must not carry two different games "
                              f"over the floor")
    # ...and a pair that IS alike keeps the textbook boost (Winkler's own
    # example: Jaro 0.9444 -> 0.9611).
    assert round(jaro_winkler("martha", "marhta"), 4) == 0.9611


def test_a_space_less_folder_name_is_scored_as_the_words_it_is():
    """Folder games are named by whoever packed them: "MYTHTheDarkAges",
    "RentMustBePaid", "RallyH6", "Voyager33". With no spaces they scored as
    one long unbroken word. Splitting at CamelCase and letter/digit boundaries
    turns them into the title they spell — for scoring only, and only ever as
    an ADDITIONAL reading of the query, so a catalogue name that is itself
    CamelCase ("BioShock") is not marched off its own exact match."""
    for folder, name in [("MYTHTheDarkAges", "MYTH: The Dark Ages"),
                         ("RentMustBePaid", "Rent Must Be Paid"),
                         ("Hades2", "Hades 2"),
                         ("Lane4Racers2", "Lane 4 Racers 2"),
                         ("Elden.Ring", "Elden Ring")]:
        _id, score, _ru = best_match(folder, [(1, name)])
        assert score == 1.0, f"{folder!r} should spell {name!r}, scored {score:.4f}"
    # not an identity, but a real candidate rather than a structural zero
    _id, score, _ru = best_match("RallyH6", [(1, "Rally Horizon 6")])
    assert score >= 0.90, score
    # CamelCase on EITHER side still matches its plain spelling exactly
    assert best_match("Bioshock", [(1, "BioShock")])[1] == 1.0
    assert best_match("BioShock", [(1, "Bioshock")])[1] == 1.0
    # a title that already has spaces is never reinterpreted
    assert best_match("Portal 2", [(1, "Portal 2")])[1] == 1.0


def test_spaced_title_only_touches_a_title_with_no_spaces():
    from app.metadata.matcher import spaced_title
    assert spaced_title("MYTHTheDarkAges") == "MYTH The Dark Ages"
    assert spaced_title("Voyager33") == "Voyager 33"
    assert spaced_title("RallyH6") == "Rally H 6"
    assert spaced_title("Elden.Ring") == "Elden Ring"
    assert spaced_title("Half-Life 2") == "Half-Life 2"          # has a space
    assert spaced_title("Portal") == "Portal"                    # nothing to split
    assert spaced_title("") == ""


def test_search_title_unwraps_brackets_and_typographic_dashes():
    """"Title (Deluxe Edition)" kept its edition word because the `)` stopped
    the `$` anchor, and "Title – Definitive Edition" (en dash) left a dangling
    "Title –". On a few hundred real multi-word titles, decorated each way,
    NONE of the bracketed and NONE of the en-dashed queries came back to the
    bare title."""
    assert search_title("Control (Ultimate Edition)") == "Control"
    assert search_title("Echoes of War \u2013 Definitive Edition") == "Echoes of War"
    assert search_title("Echoes of War \u2014 Game of the Year Edition") == "Echoes of War"
    assert search_title("Doom [Deluxe Edition]") == "Doom"
    assert search_title("Foo \u2013 Bar") == "Foo - Bar"          # kept, as a hyphen
    # a year in brackets is not an edition: the words stay for IGDB to weigh
    assert search_title("Prey (2017)") == "Prey 2017"
    # still never empty
    assert search_title("(Deluxe Edition)") == "(Deluxe Edition)"


def test_an_edition_word_breaks_a_tie_but_never_decides_a_match():
    """`normalize_title` strips edition words from BOTH sides, so "Mafia" and
    "Mafia: Definitive Edition" tie at 1.0 and whichever IGDB listed first won
    as `auto`. The edition words are now a tie-break: the candidate whose
    edition matches wins, by far less than the margin that separates games."""
    cands = [(11, "Mafia: Definitive Edition"), (10, "Mafia")]
    assert best_match("Mafia", cands)[0] == 10
    assert best_match("Mafia: Definitive Edition", cands)[0] == 11
    assert best_match("Mafia: Definitive Edition", cands[::-1])[0] == 11
    for query in ("Mafia", "Mafia: Definitive Edition"):
        _id, score, runner_up = best_match(query, cands)
        assert score == 1.0 and runner_up < 1.0, "the exact one is NOT a tie"
        assert score - runner_up < 0.03, "an edition word is not a different game"
    # with only the decorated edition on offer, the base title still matches it
    _id, score, _ru = best_match("Mafia", [(11, "Mafia: Definitive Edition")])
    assert _id == 11 and score >= 0.99


def test_two_different_games_with_the_same_name_are_visibly_tied():
    """"Doom" (1993) and "Doom" (2016), "Prey" and "Prey": the same name, two
    ids. `best_match` has to say so — runner-up equal to best — so the caller
    can refuse to call the first one listed `auto`."""
    _id, score, runner_up = best_match("Prey", [(1, "Prey"), (2, "Prey")])
    assert score == runner_up == 1.0


def test_a_dlc_or_bundle_loses_to_the_game_it_belongs_to_but_a_real_dlc_still_matches():
    """IGDB's search returns add-ons next to the game, and the add-on whose
    name normalises the same wins on list order: a "Harbor Kings V" became a
    bundle, a "Starfall Legion II" a bundle, an "Anno 1800" a season-pass DLC.
    `demote` marks the ids whose game_type is an add-on; they lose ties and
    near-ties but are NOT removed — "Lantern Drift: Ember Isles" is itself a
    product, and its exact name has to beat the base game it scores 0.90 against."""
    tied = [(10, "Harbor Kings V"), (11, "Harbor Kings V")]
    assert best_match("Harbor Kings V", tied, demote={10})[0] == 11
    assert best_match("Harbor Kings V", tied[::-1], demote={10})[0] == 11
    _id, score, runner_up = best_match("Harbor Kings V", tied, demote={10})
    assert score == 1.0 and runner_up < 1.0, "the bundle must not make it a tie"

    dlc_first = [(2, "Lantern Drift: Ember Isles"), (1, "Lantern Drift")]
    _id, score, runner_up = best_match("Lantern Drift: Ember Isles",
                                       dlc_first, demote={2})
    assert _id == 2, "the add-on IS what the user owns"
    assert score >= 0.90 and score - runner_up >= 0.03, (score, runner_up)
    # and with nothing else on offer a demoted candidate is still returned
    assert best_match("Foo Bonus Pack", [(5, "Foo Bonus Pack")], demote={5})[0] == 5
