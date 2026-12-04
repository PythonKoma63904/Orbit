from app import gog_store

WITH = ('<div class="giveaway-banner">'
        '<a class="giveaway-banner__button" href="https://www.gog.com/game/freebie">'
        '<span class="giveaway-banner__title">Claim Freebie Deluxe</span></a></div>')
WITHOUT = '<div class="hero">Big winter sale, up to -90%</div>'


def test_parse_present_returns_one_card():
    out = gog_store.parse_gog_giveaway(WITH)
    assert len(out) == 1
    assert out[0]["title"] == "Claim Freebie Deluxe"
    assert out[0]["store_url"] == "https://www.gog.com/game/freebie"
    assert out[0]["source"] == "gog"


def test_parse_absent_returns_empty():
    assert gog_store.parse_gog_giveaway(WITHOUT) == []
    assert gog_store.parse_gog_giveaway("") == []


def test_fetch_failsoft():
    gog_store.reset_cache()
    assert gog_store.fetch_gog_giveaway(
        getter=lambda u: (_ for _ in ()).throw(OSError), now=lambda: 0) == []


def test_a_giveaway_whose_banner_title_is_missed_is_named_from_its_url():
    """The title regex misses any banner built differently, and the fallback
    was the literal "Free on GOG" - the same name for every such giveaway."""
    html = ('<div class="giveaway-banner">'
            '<a class="giveaway-banner__button" '
            'href="https://www.gog.com/en/game/some_cool_game_deluxe?x=1">Get it</a>'
            '</div>')
    (offer,) = gog_store.parse_gog_giveaway(html)
    assert offer["title"] == "Some Cool Game Deluxe"
    assert offer["store_url"].startswith("https://www.gog.com/en/game/some_cool_game_deluxe")
    # a URL with nothing usable in it still yields a (generic) offer, never a crash
    (bare,) = gog_store.parse_gog_giveaway(
        '<a class="giveaway-banner__button" href="https://www.gog.com/en/">x</a> giveaway')
    assert bare["title"] == "Free on GOG"


def test_a_banner_title_is_read_as_text_not_as_html():
    """The banner is HTML: `Mice &amp; Magic` is the name "Mice & Magic", and
    the card escapes it again, so the entity used to reach the screen."""
    page = WITH.replace("Claim Freebie Deluxe", "Hela: of Mice &amp; Magic")
    assert gog_store.parse_gog_giveaway(page)[0]["title"] == "Hela: of Mice & Magic"
