from app import store_deals
from app.server import create_app

SAMPLE = {
    "specials": {"items": [
        {"id": 620, "name": "Portal 2", "discount_percent": 80,
         "final_price": 199, "original_price": 999, "currency": "USD",
         "large_capsule_image": "https://img/620.jpg"},
        {"id": 0, "name": "no appid — skipped"},
        {"id": 400, "name": "Portal", "discount_percent": 75,
         "final_price": 249, "original_price": 999, "currency": "USD",
         "header_image": "https://img/400.jpg"},
    ]},
}


def test_featured_url_asks_for_the_chosen_countrys_prices_in_english():
    # Decided (2026-07-03): Home deals read in the Store's currency, never
    # the old cc=us dollar. Since r27 "the Store's currency" is the chosen
    # region (tests/test_region.py); Germany's is what orbit always asked for.
    assert "cc={cc}" in store_deals.STEAM_FEATURED
    assert "l=en" in store_deals.STEAM_FEATURED
    urls = []
    store_deals.reset_cache()
    store_deals.fetch_steam_deals(getter=lambda u: urls.append(u) or {})
    assert "cc=de" in urls[0] and "cc=us" not in urls[0].lower()


def test_parse_deals_normalises_and_skips_bad():
    deals = store_deals.parse_deals(SAMPLE)
    assert [d["appid"] for d in deals] == [620, 400]  # id 0 skipped
    d = deals[0]
    assert d["discount_percent"] == 80
    assert d["image"] == "https://img/620.jpg"
    assert d["store_url"] == "https://store.steampowered.com/app/620/"
    # falls back to header_image when no large capsule
    assert deals[1]["image"] == "https://img/400.jpg"


def test_parse_deals_respects_limit():
    payload = {"specials": {"items": [
        {"id": i, "name": str(i)} for i in range(1, 30)]}}
    assert len(store_deals.parse_deals(payload, limit=5)) == 5


def test_parse_deals_merges_specials_and_discounted_top_sellers():
    # P3: more sale items — specials + discounted top_sellers/new_releases, de-duped
    payload = {
        "specials": {"items": [{"id": 1, "name": "A", "discount_percent": 50}]},
        "top_sellers": {"items": [
            {"id": 2, "name": "B", "discount_percent": 20},   # discounted → kept
            {"id": 3, "name": "C", "discount_percent": 0},    # full price → skipped
            {"id": 1, "name": "A dup", "discount_percent": 50},  # dup appid → skipped
        ]},
        "new_releases": {"items": [{"id": 4, "name": "D", "discount_percent": 10}]},
    }
    deals = store_deals.parse_deals(payload)
    assert [d["appid"] for d in deals] == [1, 2, 4]


def test_parse_deals_default_limit_is_large_and_dedupes(tmp_path=None):
    # P3: surface more sale items, and never the same appid twice
    items = [{"id": i, "name": str(i)} for i in range(1, 41)]
    items += [{"id": 1, "name": "dup"}, {"id": 2, "name": "dup"}]  # duplicate appids
    deals = store_deals.parse_deals({"specials": {"items": items}})
    assert len(deals) == 40                       # all 40 unique kept (default limit 60)
    assert len(deals) == len({d["appid"] for d in deals})   # de-duped


def test_parse_deals_empty_payload():
    assert store_deals.parse_deals({}) == []
    assert store_deals.parse_deals(None) == []


def test_fetch_caches_within_ttl_then_refreshes():
    store_deals.reset_cache()
    calls = []

    def getter(url):
        calls.append(url)
        return SAMPLE

    t = [1000.0]
    store_deals.fetch_steam_deals(getter=getter, now=lambda: t[0])
    store_deals.fetch_steam_deals(getter=getter, now=lambda: t[0] + 10)
    assert len(calls) == 1  # second call served from cache

    t[0] += store_deals.CACHE_TTL + 1
    store_deals.fetch_steam_deals(getter=getter, now=lambda: t[0])
    assert len(calls) == 2  # cache expired -> refetched


def test_fetch_failsoft_empty_then_stale():
    store_deals.reset_cache()

    def bad(url):
        raise OSError("offline")

    def good(url):
        return SAMPLE

    # no cache yet + error -> empty, never raises
    assert store_deals.fetch_steam_deals(getter=bad, now=lambda: 0) == []

    # populate, then expire and fail -> serves the last good (stale) data
    store_deals.fetch_steam_deals(getter=good, now=lambda: 1)
    stale = store_deals.fetch_steam_deals(
        getter=bad, now=lambda: store_deals.CACHE_TTL + 2)
    assert stale and stale[0]["name"] == "Portal 2"


def test_deals_route_uses_fetcher(tmp_path):
    app = create_app(tmp_path)
    app.config["DEALS_FETCHER"] = lambda: store_deals.parse_deals(SAMPLE)
    body = app.test_client().get("/api/deals").get_json()
    assert [d["appid"] for d in body["deals"]] == [620, 400]


def test_deals_route_failsoft(tmp_path):
    app = create_app(tmp_path)

    def boom():
        raise RuntimeError("nope")

    app.config["DEALS_FETCHER"] = boom
    res = app.test_client().get("/api/deals")
    assert res.status_code == 200
    assert res.get_json() == {"deals": []}


FREE_SAMPLE = {"specials": {"items": [
    {"id": 620, "name": "Portal 2 (free weekend keep)", "discount_percent": 100,
     "final_price": 0, "original_price": 999, "large_capsule_image": "https://img/620.jpg"},
    {"id": 400, "name": "Half-price, not free", "discount_percent": 50,
     "final_price": 499, "original_price": 999, "header_image": "https://img/400.jpg"},
    {"id": 0, "name": "no appid"},
]}}


def test_free_to_keep_only_100pct_or_zero_price():
    free = store_deals.free_to_keep(FREE_SAMPLE)
    assert [f["title"] for f in free] == ["Portal 2 (free weekend keep)"]
    f = free[0]
    assert f["image"] == "https://img/620.jpg"
    assert f["store_url"] == "https://store.steampowered.com/app/620/"
    assert f["source"] == "steam"


def test_fetch_steam_free_failsoft():
    import pytest

    from app.store_errors import StoreUnreachable
    store_deals.reset_cache()
    # nothing older to show: it SAYS the store was unreachable (audit V2-10)
    with pytest.raises(StoreUnreachable):
        store_deals.fetch_steam_free(
            getter=lambda u: (_ for _ in ()).throw(OSError), now=lambda: 0)
    store_deals.fetch_steam_free(getter=lambda u: FREE_SAMPLE, now=lambda: 1)
    again = store_deals.fetch_steam_free(getter=lambda u: FREE_SAMPLE, now=lambda: 5)
    assert again[0]["title"] == "Portal 2 (free weekend keep)"
    # the store goes away after the TTL: the last good list is served, not nothing
    stale = store_deals.fetch_steam_free(
        getter=lambda u: (_ for _ in ()).throw(OSError), now=lambda: 10 ** 6)
    assert stale == again
