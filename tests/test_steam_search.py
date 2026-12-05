from app import steam_search as ss

ROW = ('<a href="https://store.steampowered.com/app/{id}/X/?snr=1" '
       'data-ds-appid="{id}" class="search_result_row ds_collapse_flag">'
       '<div class="search_capsule"><img src="https://img/{id}/capsule_231x87.jpg?t=1"></div>'
       '<div class="search_name ellipsis"><span class="title">{name}</span></div>'
       '{price}</a>')
DISC = ('<div class="discount_block"><div class="discount_pct">-{pct}%</div>'
        '<div class="discount_prices">'
        '<div class="discount_original_price">{orig}</div>'
        '<div class="discount_final_price">{fin}</div></div></div>')


def _row(i, name, pct=None, orig=None, fin=None):
    price = (DISC.format(pct=pct, orig=orig, fin=fin) if pct
             else f'<div class="discount_final_price">{fin or ""}</div>')
    return ROW.format(id=i, name=name, price=price)


HTML = (_row(1091500, "Cyberpunk 2077", 70, "59,99€", "17,99€")
        + _row(620, "Portal 2", 80, "9,99€", "1,99€"))


def test_parse_results():
    out = ss.parse_results(HTML)
    assert [d["appid"] for d in out] == [1091500, 620]
    d = out[0]
    assert d["name"] == "Cyberpunk 2077"
    assert d["discount_percent"] == 70
    assert d["final_price"] == 1799 and d["original_price"] == 5999
    assert d["currency"] == "EUR"
    assert d["image"] == "https://cdn.cloudflare.steamstatic.com/steam/apps/1091500/header.jpg"
    assert d["image_fallback"] == "https://img/1091500/capsule_231x87.jpg?t=1"   # always-loads fallback
    assert d["store_url"] == "https://store.steampowered.com/app/1091500/"
    assert d["source"] == "steam"


def test_a_name_is_read_as_text_not_as_html():
    """The page is HTML, so "Mice & Magic" arrives as `Mice &amp; Magic`. The
    card escapes the name itself, so a name kept escaped painted the entity on
    screen ("Hela: of Mice &amp; Magic" on the Store page)."""
    out = ss.parse_results(_row(1, "Hela: of Mice &amp; Magic", fin="9,99€")
                           + _row(2, "Tom Clancy&#39;s The Division", fin="9,99€"))
    assert [d["name"] for d in out] == ["Hela: of Mice & Magic",
                                        "Tom Clancy's The Division"]


def test_to_cents_european_and_free():
    assert ss._to_cents("17,99€") == 1799
    assert ss._to_cents("1.799,99€") == 179999
    assert ss._to_cents("Free") == 0
    assert ss._to_cents("") is None


def test_fetch_specials_pagination_filter_and_failsoft():
    ss.reset_cache()
    payload = {"total_count": 120, "results_html": HTML}
    r = ss.fetch_specials(start=0, count=50, getter=lambda u: payload, now=lambda: 1)
    assert [d["appid"] for d in r["deals"]] == [1091500, 620]
    assert r["more"] is True and r["total"] == 120

    r2 = ss.fetch_specials(start=0, count=50, sort="Price_ASC", max_cents=500,
                           getter=lambda u: payload, now=lambda: 2)
    assert [d["appid"] for d in r2["deals"]] == [620]   # only the 1,99€ one
    assert r2["more"] is False                           # the 17,99€ row passed the cap

    ss.reset_cache()   # avoid the (0,50,None,None) page cached above
    # an unreachable store says so: "no sales" and "could not ask" are not the
    # same answer (audit V2-10), and the Store page words them differently
    assert ss.fetch_specials(getter=lambda u: (_ for _ in ()).throw(OSError),
                             now=lambda: 3) == {"deals": [], "more": False, "total": 0,
                                                "next": 0, "unavailable": True}


def test_fetch_specials_an_honest_empty_page_is_not_unavailable_and_failure_is_not_cached():
    ss.reset_cache()
    empty = {"total_count": 0, "results_html": ""}
    ok = ss.fetch_specials(getter=lambda u: empty, now=lambda: 1)
    assert ok["deals"] == [] and "unavailable" not in ok          # nothing on sale: true
    ss.reset_cache()
    down = ss.fetch_specials(getter=lambda u: (_ for _ in ()).throw(OSError),
                             now=lambda: 2)
    assert down["unavailable"] is True
    # the failure was not remembered: the very next ask reaches the store again
    payload = {"total_count": 1, "results_html": HTML}
    back = ss.fetch_specials(getter=lambda u: payload, now=lambda: 3)
    assert back["deals"] and "unavailable" not in back


# ---- stores audit S23c ------------------------------------------------------

def test_under_five_paging_does_not_stop_at_a_row_whose_price_did_not_parse():
    """`kept` came back shorter than the page whenever ANY row failed price
    parsing, and that was read as "a dearer row appeared": one unparseable
    price ended the Under-5 tab's infinite scroll for good."""
    ss.reset_cache()
    html = (_row(1, "Cheap", 50, "4,00€", "2,00€")
            + _row(2, "No price shown")
            + _row(3, "Also cheap", 60, "5,00€", "2,00€"))
    page = {"total_count": 200, "results_html": html}
    r = ss.fetch_specials(start=0, count=50, sort="Price_ASC", max_cents=500,
                          getter=lambda u: page, now=lambda: 1)
    assert [d["appid"] for d in r["deals"]] == [1, 3]
    assert r["more"] is True, "an unreadable price is not a reason to stop paging"
    ss.reset_cache()


def test_under_five_paging_still_stops_at_a_genuinely_dearer_row():
    ss.reset_cache()
    html = (_row(1, "Cheap", 50, "4,00€", "2,00€")
            + _row(2, "No price shown")
            + _row(3, "Dear", 10, "50,00€", "45,00€"))
    page = {"total_count": 200, "results_html": html}
    r = ss.fetch_specials(start=0, count=50, sort="Price_ASC", max_cents=500,
                          getter=lambda u: page, now=lambda: 1)
    assert [d["appid"] for d in r["deals"]] == [1]
    assert r["more"] is False
    ss.reset_cache()


def test_a_deal_wears_its_real_header_not_steams_placeholder():
    """The hash-free legacy `header.jpg` answers 200 with a grey "Header
    Capsule" placeholder for an app whose art moved to hashed paths (SILENT
    HILL f, 2026-12-05) - a 200, so the card's onerror fallback never fires
    and the Store showed the placeholder as the game's art. The page's real
    headers come from Steam's asset list, in one call per page; when that
    call fails the legacy URL stays (it is right for most games)."""
    search = {"total_count": 2, "results_html": HTML}
    assets = {"response": {"store_items": [
        {"appid": 1091500, "assets": {
            "asset_url_format": "steam/apps/1091500/${FILENAME}?t=9",
            "header": "abc123/header.jpg"}},
        {"appid": 620, "assets": {}}]}}
    asked = []

    def getter(url):
        asked.append(url)
        return assets if "IStoreBrowseService" in url else search
    ss.reset_cache()
    deals = ss.fetch_specials(getter=getter, now=lambda: 1, country="US")["deals"]
    assert deals[0]["image"] == ("https://shared.akamai.steamstatic.com/store_item_assets/"
                                 "steam/apps/1091500/abc123/header.jpg?t=9")
    assert deals[1]["image"] == "https://cdn.cloudflare.steamstatic.com/steam/apps/620/header.jpg"
    assert sum("IStoreBrowseService" in u for u in asked) == 1      # one call a page

    def broken(url):
        if "IStoreBrowseService" in url:
            raise OSError("down")
        return search
    ss.reset_cache()
    deals = ss.fetch_specials(getter=broken, now=lambda: 1, country="US")["deals"]
    assert [d["appid"] for d in deals] == [1091500, 620]          # the page still shows
    assert deals[0]["image"] == "https://cdn.cloudflare.steamstatic.com/steam/apps/1091500/header.jpg"
