from app import epic_store

CUR = {
    "title": "Lantern Drift",
    "keyImages": [{"type": "Thumbnail", "url": "https://img/thumb.jpg"},
                  {"type": "OfferImageWide", "url": "https://img/wide.jpg"}],
    "price": {"totalPrice": {"discountPrice": 0,
                             "fmtPrice": {"originalPrice": "€17.99"}}},
    "promotions": {"promotionalOffers": [{"promotionalOffers": [
        {"startDate": "2026-06-18T15:00:00.000Z",
         "endDate": "2026-06-25T15:00:00.000Z",
         "discountSetting": {"discountPercentage": 0}}]}],
                   "upcomingPromotionalOffers": []},
    # real-data shape: no productSlug, urlSlug is a GUID that 404s, the usable
    # slug is in catalogNs.mappings — the URL must use the mapping, not the GUID.
    "productSlug": "",
    "urlSlug": "0f1e2d3c4b5a49788796a5b4c3d2e1f0",
    "catalogNs": {"mappings": [{"pageSlug": "lantern-drift-512734"}]},
}
UPCOMING = {
    "title": "RollerCoaster Tycoon 3",
    "keyImages": [{"type": "OfferImageWide", "url": "https://img/rct3.jpg"}],
    "price": {"totalPrice": {"discountPrice": 1999,
                             "fmtPrice": {"originalPrice": "€19.99"}}},
    "promotions": {"promotionalOffers": [],
                   "upcomingPromotionalOffers": [{"promotionalOffers": [
                       {"startDate": "2026-06-25T15:00:00.000Z",
                        "endDate": "2026-07-02T15:00:00.000Z",
                        "discountSetting": {"discountPercentage": 0}}]}]},
    "catalogNs": {"mappings": [{"pageSlug": "rollercoaster-tycoon-3/home"}]},
}
PAID = {  # a plain catalogue entry with no promo -> ignored
    "title": "Clockwork Captain's Crew",
    "keyImages": [{"type": "OfferImageWide", "url": "https://img/ccc.jpg"}],
    "price": {"totalPrice": {"discountPrice": 1999, "fmtPrice": {"originalPrice": "€19.99"}}},
    "promotions": None,
}
PAYLOAD = {"data": {"Catalog": {"searchStore": {"elements": [CUR, UPCOMING, PAID]}}}}


def test_parse_epic_free_splits_now_and_next():
    out = epic_store.parse_epic_free(PAYLOAD)
    assert [c["title"] for c in out["now"]] == ["Lantern Drift"]
    assert [c["title"] for c in out["next"]] == ["RollerCoaster Tycoon 3"]
    now = out["now"][0]
    assert now["image"] == "https://img/wide.jpg"          # prefers wide over thumb
    assert now["was"] == "€17.99"
    assert now["end"] == "2026-06-25T15:00:00.000Z"
    assert now["store_url"] == "https://store.epicgames.com/en-US/p/lantern-drift-512734"
    assert now["source"] == "epic"
    # slug from catalogNs.mappings, trailing "/home" stripped
    assert out["next"][0]["store_url"] == \
        "https://store.epicgames.com/en-US/p/rollercoaster-tycoon-3"


def test_parse_epic_free_empty_payload():
    assert epic_store.parse_epic_free({}) == {"now": [], "next": []}
    assert epic_store.parse_epic_free(None) == {"now": [], "next": []}


def test_fetch_failsoft_then_stale():
    epic_store.reset_cache()
    assert epic_store.fetch_epic_free(getter=lambda u: (_ for _ in ()).throw(OSError),
                                      now=lambda: 0) == {"now": [], "next": []}
    epic_store.fetch_epic_free(getter=lambda u: PAYLOAD, now=lambda: 1)
    stale = epic_store.fetch_epic_free(
        getter=lambda u: (_ for _ in ()).throw(OSError),
        now=lambda: epic_store.CACHE_TTL + 2)
    assert stale["now"][0]["title"] == "Lantern Drift"


# ---- stores audit S12/S19 ------------------------------------------------------

def _epic_el(title, *, original_cents=None, fmt_original="0", **over):
    total = {"discountPrice": 0, "fmtPrice": {"originalPrice": fmt_original}}
    if original_cents is not None:
        total["originalPrice"] = original_cents
    el = {"title": title, "keyImages": [], "price": {"totalPrice": total},
          "promotions": {"promotionalOffers": [{"promotionalOffers": [
              {"startDate": "2026-08-20T15:00:00.000Z",
               "endDate": "2026-08-27T15:00:00.000Z",
               "discountSetting": {"discountPercentage": 0}}]}],
                         "upcomingPromotionalOffers": []},
          "productSlug": title.lower().replace(" ", "-")}
    el.update(over)
    return el


def _payload(*els):
    return {"data": {"Catalog": {"searchStore": {"elements": list(els)}}}}


def test_a_zero_priced_item_has_no_was_price():
    """A real notice: "Starfall Supply Pack - was 0 - until <date>". The item was
    never sold for money, so there is no "was" to print."""
    out = epic_store.parse_epic_free(_payload(
        _epic_el("Starfall Supply Pack", original_cents=0, fmt_original="0"),
        _epic_el("Zero by text", fmt_original="€0.00"),
        _epic_el("Real Game", original_cents=1799, fmt_original="€17.99")))
    was = {c["title"]: c["was"] for c in out["now"]}
    assert was == {"Starfall Supply Pack": None, "Zero by text": None,
                   "Real Game": "€17.99"}


def test_the_cached_list_never_serves_an_offer_past_its_end_date():
    """The list is cached for 3 h and served STALE when Epic is down - so a
    cache outlives its own end dates and kept offering "until <past date>"."""
    from datetime import datetime, timezone

    def epoch(iso):
        return datetime.fromisoformat(iso).replace(tzinfo=timezone.utc).timestamp()

    epic_store.reset_cache()
    payload = _payload(
        _epic_el("Ends Soon", original_cents=999, fmt_original="€9.99",
                 promotions={"promotionalOffers": [{"promotionalOffers": [
                     {"startDate": "2026-08-20T15:00:00.000Z",
                      "endDate": "2026-08-27T15:00:00.000Z",
                      "discountSetting": {"discountPercentage": 0}}]}],
                             "upcomingPromotionalOffers": []}),
        _epic_el("Runs Longer", original_cents=999, fmt_original="€9.99",
                 promotions={"promotionalOffers": [{"promotionalOffers": [
                     {"startDate": "2026-08-20T15:00:00.000Z",
                      "endDate": "2026-09-03T15:00:00.000Z",
                      "discountSetting": {"discountPercentage": 0}}]}],
                             "upcomingPromotionalOffers": []}))
    first = epic_store.fetch_epic_free(
        getter=lambda u: payload, now=lambda: epoch("2026-08-27T13:00:00"))
    assert [c["title"] for c in first["now"]] == ["Ends Soon", "Runs Longer"]
    # within the 3 h TTL, but past the first offer's end date
    cached = epic_store.fetch_epic_free(
        getter=lambda u: (_ for _ in ()).throw(AssertionError("should be cached")),
        now=lambda: epoch("2026-08-27T15:30:00"))
    assert [c["title"] for c in cached["now"]] == ["Runs Longer"]
    # and a stale answer served because Epic is down
    down = epic_store.fetch_epic_free(
        getter=lambda u: (_ for _ in ()).throw(OSError("down")),
        now=lambda: epoch("2026-09-04T09:00:00"))
    assert down == {"now": [], "next": []}
    epic_store.reset_cache()
