from app import steam_upcoming
from app.store_errors import StoreUnreachable

HTML = ('<a data-ds-appid="111"></a><a data-ds-appid="222"></a>'
        '<a data-ds-appid="111"></a><a data-ds-appid="333"></a>')

DETAILS = {
    "111": {"111": {"success": True, "data": {
        "type": "game", "name": "Alpha", "header_image": "https://img/111.jpg",
        "genres": [{"id": "1", "description": "Action"}],
        "release_date": {"coming_soon": True, "date": "Q3 2026"}}}},
    "222": {"222": {"success": True, "data": {
        "type": "dlc", "name": "Beta DLC"}}},           # not a game -> dropped
    "333": {"333": {"success": True, "data": {
        "type": "game", "name": "Gamma", "header_image": "https://img/333.jpg",
        "genres": [{"id": "2", "description": "RPG"}],
        "release_date": {"coming_soon": True, "date": "2027"}}}},
}


def test_parse_appids_unique_in_order_capped():
    assert steam_upcoming.parse_appids(HTML, limit=10) == ["111", "222", "333"]
    assert steam_upcoming.parse_appids(HTML, limit=2) == ["111", "222"]


def test_parse_card_game_only():
    card = steam_upcoming.parse_card(DETAILS["111"], "111")
    assert card == {
        "appid": 111, "name": "Alpha", "image": "https://img/111.jpg",
        "genres": ["Action"], "release_date": "Q3 2026",
        "store_url": "https://store.steampowered.com/app/111/"}
    assert steam_upcoming.parse_card(DETAILS["222"], "222") is None   # dlc dropped


def test_fetch_coming_soon_enriches_and_skips_nongames():
    steam_upcoming.reset_cache()
    cards = steam_upcoming.fetch_coming_soon(
        html_getter=lambda u: HTML,
        details_get=lambda a: DETAILS[a],
        now=lambda: 1)
    assert [c["name"] for c in cards] == ["Alpha", "Gamma"]   # Beta DLC skipped


def test_fetch_coming_soon_failsoft():
    """Unreachable with nothing older to show is SAID, not read as "no games"
    (audit V2-10): the route turns StoreUnreachable into `unavailable: true`."""
    import pytest
    steam_upcoming.reset_cache()
    with pytest.raises(StoreUnreachable):
        steam_upcoming.fetch_coming_soon(
            html_getter=lambda u: (_ for _ in ()).throw(OSError), now=lambda: 0)


def test_fetch_coming_soon_serves_the_last_good_list_when_the_store_goes_away():
    steam_upcoming.reset_cache()
    good = steam_upcoming.fetch_coming_soon(
        html_getter=lambda u: HTML, details_get=lambda a: DETAILS[a], now=lambda: 1)
    assert good
    later = steam_upcoming.fetch_coming_soon(     # past the 6 h TTL, store down
        html_getter=lambda u: (_ for _ in ()).throw(OSError), now=lambda: 10 ** 6)
    assert later == good


# ---- stores audit S7 / S24 --------------------------------------------------

def test_a_failed_detail_call_is_not_pinned_for_six_hours():
    """Per-game detail failures were swallowed and the short list cached for the
    whole TTL - one rate-limited call and the Store's "coming soon" shelf showed
    a partial list until the afternoon."""
    steam_upcoming.reset_cache()
    state = {"fail": True}

    def details(a):
        if a == "333" and state["fail"]:
            raise OSError("rate limited")
        return DETAILS[a]

    first = steam_upcoming.fetch_coming_soon(
        html_getter=lambda u: HTML, details_get=details, now=lambda: 1)
    assert [c["name"] for c in first] == ["Alpha"]
    state["fail"] = False
    second = steam_upcoming.fetch_coming_soon(
        html_getter=lambda u: HTML, details_get=details, now=lambda: 2)
    assert [c["name"] for c in second] == ["Alpha", "Gamma"]
    steam_upcoming.reset_cache()


def test_an_empty_list_from_a_page_that_had_games_is_never_cached():
    steam_upcoming.reset_cache()
    state = {"fail": True}

    def details(a):
        if state["fail"]:
            raise OSError("down")
        return DETAILS[a]

    # …and it is not answered as "no games" either: nothing could be read from a
    # page that HAD games, so the store was unreachable as far as anyone can tell
    # (audit V2-10 — the route says `unavailable`, the Store words it neutrally)
    import pytest
    with pytest.raises(StoreUnreachable):
        steam_upcoming.fetch_coming_soon(
            html_getter=lambda u: HTML, details_get=details, now=lambda: 1)
    state["fail"] = False
    got = steam_upcoming.fetch_coming_soon(
        html_getter=lambda u: HTML, details_get=details, now=lambda: 2)
    assert [c["name"] for c in got] == ["Alpha", "Gamma"]
    steam_upcoming.reset_cache()


def test_a_complete_answer_is_still_cached():
    steam_upcoming.reset_cache()
    calls = []

    def details(a):
        calls.append(a)
        return DETAILS[a]

    for t in (1, 2):
        steam_upcoming.fetch_coming_soon(
            html_getter=lambda u: HTML, details_get=details, now=lambda t=t: t)
    assert calls == ["111", "222", "333"], "the second call came from the cache"
    steam_upcoming.reset_cache()


def test_the_detail_calls_stop_when_the_requests_time_is_spent():
    steam_upcoming.reset_cache()
    t = {"v": 0.0}
    asked = []

    def details(a):
        asked.append(a)
        t["v"] += 4
        return DETAILS[a]

    got = steam_upcoming.fetch_coming_soon(
        html_getter=lambda u: HTML, details_get=details, now=lambda: 1,
        clock=lambda: t["v"], budget=5)
    assert asked == ["111", "222"], asked
    assert [c["name"] for c in got] == ["Alpha"]
    assert steam_upcoming._CACHE["data"] is None, "a cut-short answer is not cached"
    steam_upcoming.reset_cache()
