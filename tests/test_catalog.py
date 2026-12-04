from app import catalog

DETAILS = {"Products": [
    {"ProductId": "ABC", "LocalizedProperties": [
        {"ProductTitle": "Forza",
         "Images": [{"ImagePurpose": "Poster", "Uri": "//img/forza.jpg"}]}]},
    {"ProductId": "DEF", "LocalizedProperties": [{"ProductTitle": "Halo", "Images": []}]},
    {"LocalizedProperties": [{"ProductTitle": "NoId"}]},   # skipped: no ProductId
]}


def test_parse_catalog():
    r = catalog.parse_catalog(DETAILS)
    assert len(r) == 2
    assert r[0]["title"] == "Forza" and r[0]["cover"] == "https://img/forza.jpg"
    assert r[0]["store_url"].endswith("/ABC")
    assert r[1]["title"] == "Halo" and r[1]["cover"] is None


def test_parse_empty():
    assert catalog.parse_catalog({}) == []
    assert catalog.parse_catalog(None) == []


def test_fetch_failsoft():
    catalog.reset_cache()
    def boom(url):
        raise OSError("down")
    assert catalog.fetch_gamepass_catalog(getter=boom) == []


def test_fetch_two_step():
    catalog.reset_cache()
    calls = []
    def getter(url):
        calls.append(url)
        if "sigls" in url:
            return [{"siglId": "meta"}, {"id": "ABC"}, {"id": "DEF"}]
        return DETAILS
    r = catalog.fetch_gamepass_catalog(getter=getter)
    assert len(r) == 2
    assert any("sigls" in c for c in calls) and any("displaycatalog" in c for c in calls)


def test_the_catalogue_is_asked_for_the_chosen_country():
    """Game Pass titles differ by market, and `market=US` was hard-coded — a
    player in Germany browsed the American list (found by the from-the-code
    manual's comparison, 2026-12-02). The market follows the region now, and a
    switch is a cache miss, never the other country's list."""
    from app import catalog
    catalog.reset_cache()
    asked = []

    def getter(url):
        asked.append(url)
        if "sigls" in url:
            return [{"id": "9NBLGGH4R315"}]
        return {"Products": [{"ProductId": "9NBLGGH4R315",
                              "LocalizedProperties": [{"ProductTitle": "Game"}]}]}

    catalog.fetch_gamepass_catalog(getter, now=lambda: 1000.0, market="DE")
    assert asked and all("market=DE" in u for u in asked), asked
    asked.clear()
    catalog.fetch_gamepass_catalog(getter, now=lambda: 1001.0, market="GB")
    assert asked and all("market=GB" in u for u in asked), "a switch reused DE's list"
    asked.clear()
    catalog.fetch_gamepass_catalog(getter, now=lambda: 1002.0, market="GB")
    assert asked == [], "the same market within the TTL is the cache"
    catalog.reset_cache()
