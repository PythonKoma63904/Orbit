from app import price_compare as pc

DEALS = {"list": [
    {"title": "Alan Wake 2", "assets": {"banner400": "https://img/aw2.jpg"},
     "deal": {"shop": {"id": 16, "name": "Epic Game Store"},
              "price": {"amount": 24.99, "currency": "EUR"},
              "regular": {"amount": 49.99, "currency": "EUR"},
              "cut": 50, "url": "https://store.epicgames.com/p/alan-wake-2"}},
    {"title": "No price entry", "deal": {"shop": {"id": 16}, "url": "x"}},   # dropped
]}

LOOKUP = {"found": True, "game": {"id": "gid-1", "slug": "x", "title": "X"}}
MISSING = {"found": False}
PRICES = [{"id": "gid-1", "deals": [
    {"shop": {"id": 61, "name": "Steam"}, "price": {"amount": 9.99, "currency": "EUR"},
     "regular": {"amount": 19.99, "currency": "EUR"}, "cut": 50, "url": "s"},
    {"shop": {"id": 35, "name": "Fanatical"}, "price": {"amount": 8.49, "currency": "EUR"},
     "regular": {"amount": 19.99, "currency": "EUR"}, "cut": 58, "url": "f"},
]}]


def test_parse_epic_deals_to_dealcard_shape():
    out = pc.parse_epic_deals(DEALS)
    assert len(out) == 1                     # the price-less row is dropped
    d = out[0]
    assert d["name"] == "Alan Wake 2"
    assert d["discount_percent"] == 50
    assert d["final_price"] == 2499 and d["original_price"] == 4999
    assert d["currency"] == "EUR"
    assert d["image"] == "https://img/aw2.jpg"
    assert d["store_url"].startswith("https://store.epicgames.com")
    assert d["source"] == "epic"


def test_parse_cheapest_picks_lowest_shop():
    best = pc.parse_cheapest(PRICES[0])
    assert best == {"amount": 8.49, "currency": "EUR", "shop": "Fanatical",
                    "url": "f", "cut": 58, "regular": 19.99,
                    "history_low": None}
    assert pc.parse_cheapest({"deals": []}) is None


KEYSHOP_ENTRY = {"id": "g1", "deals": [
    {"price": {"amount": 11.99, "currency": "EUR"}, "regular": {"amount": 20.0},
     "cut": 40, "url": "https://kinguin.example/x", "shop": {"name": "Kinguin"}},
    {"price": {"amount": 14.62, "currency": "EUR"}, "regular": {"amount": 19.5},
     "cut": 25, "url": "https://store.steampowered.com/x",
     "shop": {"name": "Steam"}},
], "historyLow": {"all": {"amount": 4.99}}}


def test_parse_cheapest_official_only_skips_key_shops():
    best = pc.parse_cheapest(KEYSHOP_ENTRY, official_only=True)
    assert best["shop"] == "Steam" and best["amount"] == 14.62


def test_parse_cheapest_default_keeps_lowest():
    assert pc.parse_cheapest(KEYSHOP_ENTRY)["amount"] == 11.99


def test_parse_cheapest_reports_history_low():
    assert pc.parse_cheapest(KEYSHOP_ENTRY)["history_low"] == 4.99


def test_prices_for_ids_passes_official_only():
    got = pc.prices_for_ids(["g1"], key="K", official_only=True,
                            prices_post=lambda ids: [KEYSHOP_ENTRY])
    assert got["g1"]["shop"] == "Steam"


# shape captured live from /bundles/v1 on 2026-07-07
BUNDLES = [{"id": 16361, "title": "Build Your Own Field of Glory Bundle",
            "page": {"id": 8, "name": "Fanatical"},
            "url": "https://www.fanatical.com/x",
            "expiry": "2026-08-09T17:00:00+02:00",
            "tiers": [{"price": None, "games": [
                {"id": "uuid-fog", "title": "Field of Glory: Empires"}]}]},
           {"id": 2, "title": "No games bundle", "page": {}, "tiers": []}]


def test_parse_bundles_flattens_games():
    out = pc.parse_bundles(BUNDLES)
    assert out[0] == {"id": 16361,
                      "title": "Build Your Own Field of Glory Bundle",
                      "shop": "Fanatical", "url": "https://www.fanatical.com/x",
                      "expiry": "2026-08-09T17:00:00+02:00",
                      "game_ids": ["uuid-fog"],
                      "game_titles": {"uuid-fog": "Field of Glory: Empires"}}
    assert out[1]["game_ids"] == []
    assert pc.parse_bundles(None) == []


def test_fetch_bundles_failsoft_and_cached():
    pc.reset_cache()
    calls = []

    def get(url):
        calls.append(url)
        return BUNDLES

    out = pc.fetch_bundles(key="K", get=get)
    assert out[0]["shop"] == "Fanatical"
    pc.fetch_bundles(key="K", get=get)          # second call: cached
    assert len(calls) == 1
    assert pc.fetch_bundles(key="") == []       # keyless → empty
    pc.reset_cache()
    assert pc.fetch_bundles(
        key="K", get=lambda u: (_ for _ in ()).throw(OSError)) == []


def test_cheapest_prices_maps_appid_to_lowest():
    got = pc.cheapest_prices(
        [620], key="K",
        lookup_get=lambda appid: LOOKUP,
        prices_post=lambda ids: PRICES)
    assert got == {"620": {"amount": 8.49, "currency": "EUR", "shop": "Fanatical",
                           "url": "f", "cut": 58, "regular": 19.99,
                           "history_low": None}}


def test_cheapest_prices_skips_unfound_and_is_failsoft():
    assert pc.cheapest_prices([1], key="K",
                              lookup_get=lambda a: MISSING,
                              prices_post=lambda ids: []) == {}
    assert pc.cheapest_prices([1], key="") == {}          # no key -> empty
    assert pc.cheapest_prices([1], key="K",
                              lookup_get=lambda a: (_ for _ in ()).throw(OSError),
                              prices_post=lambda ids: []) == {}


def test_fetch_epic_deals_failsoft_and_no_key():
    pc.reset_cache()
    assert pc.fetch_epic_deals(key="") == []               # no key -> empty, no call
    assert pc.fetch_epic_deals(key="K", get=lambda u: (_ for _ in ()).throw(OSError),
                               now=lambda: 0) == []
    pc.reset_cache()
    cards = pc.fetch_epic_deals(key="K", get=lambda u: DEALS, now=lambda: 1)
    assert [c["name"] for c in cards] == ["Alan Wake 2"]


# ---- stores audit S6 / S24: a failure is not an answer, and time is finite --

import pytest  # noqa: E402


class _Clock:
    """A monotonic clock that only moves when a fake network call "takes time"."""

    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def spend(self, secs):
        self.t += secs


def _down(*a, **kw):
    raise OSError("itad is down")


def test_a_strict_call_raises_where_a_plain_one_reads_as_no_result():
    """Callers that REMEMBER the answer (a DLC that ITAD "does not know", the
    deals list cached for six hours) need to tell "ITAD said no" from "ITAD did
    not answer"; everyone else keeps the fail-soft empty."""
    assert pc.search_game_id("X", key="K", get=_down) is None
    assert pc.prices_for_ids(["a"], key="K", prices_post=_down) == {}
    assert pc.price_history_for_id("a", key="K", get=_down) == []
    with pytest.raises(OSError):
        pc.search_game_id("X", key="K", get=_down, strict=True)
    with pytest.raises(OSError):
        pc.prices_for_ids(["a"], key="K", prices_post=_down, strict=True)
    with pytest.raises(OSError):
        pc.price_history_for_id("a", key="K", get=_down, strict=True)
    # ...and "ITAD answered, nothing found" is still just an empty result
    assert pc.search_game_id("X", key="K", get=lambda u: [], strict=True) is None
    assert pc.prices_for_ids(["a"], key="K", prices_post=lambda i: [],
                             strict=True) == {}


def _lookup_for(appid):
    return {"found": True, "game": {"id": f"gid-{appid}"}}


def test_cheapest_prices_stops_asking_when_its_time_is_spent_and_keeps_its_progress():
    """The Store page and Home send up to 50 appids; each unknown one was a
    sequential 8 s request with no overall limit, so one slow ITAD held a
    server thread for minutes. Out of time it prices what it has resolved - and
    what it did resolve is remembered, so the next request carries on."""
    pc.reset_cache()
    clock = _Clock()
    looked = []

    def lookup(appid):
        looked.append(appid)
        clock.spend(4)
        return _lookup_for(appid)

    posted = []

    def prices(ids):
        posted.append(list(ids))
        return [{"id": i, "deals": [{"shop": {"name": "Steam"},
                                     "price": {"amount": 5.0}, "cut": 50,
                                     "regular": {"amount": 10.0}, "url": "u"}]}
                for i in ids]

    appids = [f"dl-{i}" for i in range(10)]
    got = pc.cheapest_prices(appids, key="K", lookup_get=lookup,
                             prices_post=prices, clock=clock, budget=10)
    assert len(looked) == 3, looked          # 0s, 4s, 8s start inside the budget
    assert sorted(got) == ["dl-0", "dl-1", "dl-2"]
    assert posted == [["gid-dl-0", "gid-dl-1", "gid-dl-2"]]
    looked.clear()
    clock.t = 0
    pc.cheapest_prices(appids, key="K", lookup_get=lookup, prices_post=prices,
                       clock=clock, budget=10)
    assert looked == ["dl-3", "dl-4", "dl-5"], "earlier lookups are remembered"
    pc.reset_cache()


def test_one_failed_lookup_costs_that_game_not_the_whole_page():
    pc.reset_cache()

    def lookup(appid):
        if appid == "flaky-1":
            raise OSError("timeout")
        return _lookup_for(appid)

    got = pc.cheapest_prices(
        ["flaky-0", "flaky-1", "flaky-2"], key="K", lookup_get=lookup,
        prices_post=lambda ids: [
            {"id": i, "deals": [{"shop": {"name": "Steam"},
                                 "price": {"amount": 5.0}, "cut": 0,
                                 "regular": {"amount": 5.0}, "url": "u"}]}
            for i in ids])
    assert sorted(got) == ["flaky-0", "flaky-2"]
    # ...and the failed one is NOT remembered as "ITAD has never heard of it"
    again = pc.cheapest_prices(["flaky-1"], key="K", lookup_get=_lookup_for,
                               prices_post=lambda ids: [
                                   {"id": i, "deals": [{"shop": {"name": "Steam"},
                                                        "price": {"amount": 4.0},
                                                        "cut": 0, "regular": {"amount": 4.0},
                                                        "url": "u"}]} for i in ids])
    assert list(again) == ["flaky-1"]
    pc.reset_cache()
