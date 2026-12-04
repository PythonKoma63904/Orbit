"""Whose prices orbit shows (r27): the Windows region decides, a Settings choice
overrides, and everything downstream - every store request, every cache, every
wishlist price and alert - follows that ONE answer.

Nothing here touches the network or the PC's real region: the Windows country
and every fetcher are injected."""
import json

import pytest

from app import (backup, config, dlc_deals, epic_store, price_compare, region,
                 steam_search, steam_upcoming, store_deals, wishlist_prices)
from app import db as _db
from app.server import create_app


# ---- which country ---------------------------------------------------------

def test_follow_windows_uses_the_windows_country():
    got = region.current({"store_region": ""}, windows=lambda: "GB")
    assert (got["country"], got["currency"], got["following"]) == ("GB", "GBP", True)
    assert got["windows"] == "GB"


def test_a_picked_country_beats_windows():
    got = region.current({"store_region": "US"}, windows=lambda: "GB")
    assert (got["country"], got["currency"], got["following"]) == ("US", "USD", False)
    assert got["windows"] == "GB"          # Settings still says what Windows says


@pytest.mark.parametrize("windows", [None, "", "ZZ", "xx", 5])
def test_an_unreadable_or_unknown_region_is_germany_and_euros(windows):
    got = region.current({"store_region": ""}, windows=lambda: windows)
    assert (got["country"], got["currency"]) == ("DE", "EUR")


def test_a_garbage_setting_is_not_a_country():
    got = region.current({"store_region": "Mars"}, windows=lambda: "FR")
    assert got["country"] == "FR" and got["following"] is True


def test_no_settings_at_all_still_answers():
    assert region.current(None, windows=lambda: None)["country"] == "DE"


def test_every_country_in_the_picker_has_a_currency_code():
    assert region.currency_for("DE") == "EUR"
    assert region.currency_for("GB") == "GBP"
    assert region.currency_for("US") == "USD"
    assert region.currency_for("JP") == "JPY"
    assert region.currency_for("Nowhere") == "USD"      # what Steam itself does
    for row in region.choices():
        assert len(row["currency"]) == 3 and len(row["code"]) == 2


class _K32:
    """A fake kernel32 - each probe answers or fails as told."""
    def __init__(self, geo_name=None, geo_id=None, iso2=None, locale=None):
        self.geo_name, self.geo_id, self.iso2, self.locale = \
            geo_name, geo_id, iso2, locale

    @staticmethod
    def _fill(buf, text):
        if text is None:
            return 0
        buf.value = text
        return len(text) + 1

    def GetUserDefaultGeoName(self, buf, n):
        return self._fill(buf, self.geo_name)

    def GetUserGeoID(self, cls):
        assert cls == 16                                # GEOCLASS_NATION
        return self.geo_id if self.geo_id is not None else -1

    def GetGeoInfoW(self, geo, kind, buf, n, lang):
        assert kind == 4                                # GEO_ISO2
        return self._fill(buf, self.iso2)

    def GetUserDefaultLocaleName(self, buf, n):
        return self._fill(buf, self.locale)


def _windows(monkeypatch, k32):
    import types
    monkeypatch.setattr(region.sys, "platform", "win32")
    monkeypatch.setattr(region.ctypes, "windll",
                        types.SimpleNamespace(kernel32=k32), raising=False)
    return region.read_windows_country()


def test_windows_home_location_is_read_first(monkeypatch):
    # the locale says en-GB; the HOME LOCATION (where the user shops from) says DE
    assert _windows(monkeypatch, _K32(geo_name="DE", locale="en-GB")) == "DE"


def test_older_windows_falls_back_to_the_geo_id(monkeypatch):
    assert _windows(monkeypatch, _K32(geo_id=94, iso2="FR", locale="en-GB")) == "FR"


def test_the_locale_is_the_last_resort(monkeypatch):
    assert _windows(monkeypatch, _K32(locale="en-GB")) == "GB"
    assert _windows(monkeypatch, _K32(locale="de-DE")) == "DE"
    assert _windows(monkeypatch, _K32(locale="en")) is None      # no region part


def test_a_probe_that_throws_is_skipped(monkeypatch):
    class Boom(_K32):
        def GetUserDefaultGeoName(self, buf, n):
            raise OSError("no such export on this Windows")
    assert _windows(monkeypatch, Boom(locale="pl-PL")) == "PL"


def test_a_region_windows_will_not_say_is_none(monkeypatch):
    assert _windows(monkeypatch, _K32()) is None


def test_off_windows_it_is_none(monkeypatch):
    monkeypatch.setattr(region.sys, "platform", "linux")
    assert region.read_windows_country() is None


# ---- the setting -----------------------------------------------------------

def test_a_new_install_follows_windows(tmp_path):
    assert config.load_settings(tmp_path)["store_region"] == ""


def test_an_existing_install_keeps_the_prices_it_has_always_seen(tmp_path):
    """An existing settings.json predates the key. The Windows region (this PC
    says United States) must not quietly turn the Store into dollars."""
    (tmp_path / "settings.json").write_text(
        json.dumps({"onboarded": True, "port": 8756}), encoding="utf-8")
    assert config.load_settings(tmp_path)["store_region"] == "DE"


def test_a_file_that_already_chose_is_left_alone(tmp_path):
    (tmp_path / "settings.json").write_text(
        json.dumps({"onboarded": True, "store_region": ""}), encoding="utf-8")
    assert config.load_settings(tmp_path)["store_region"] == ""


def test_the_picker_refuses_an_unknown_country(tmp_path):
    c = create_app(tmp_path).test_client()
    assert c.put("/api/settings", json={"store_region": "Mars"}).status_code == 400
    assert c.put("/api/settings", json={"store_region": "GB"}).status_code == 200
    assert c.put("/api/settings", json={"store_region": ""}).status_code == 200


def test_a_restore_keeps_this_pcs_region_not_the_backups():
    here = {**config.DEFAULT_SETTINGS, "store_region": "GB"}
    theirs = {**config.DEFAULT_SETTINGS, "store_region": "DE"}
    assert backup.restored_settings(here, theirs)["store_region"] == "GB"
    assert ("store_region",) in backup.THIS_PC_KEYS


def test_the_region_route_says_what_it_follows(tmp_path, monkeypatch):
    monkeypatch.setattr(region, "windows_country", lambda: "GB")
    c = create_app(tmp_path).test_client()
    got = c.get("/api/region").get_json()
    assert (got["country"], got["currency"], got["following"]) == ("GB", "GBP", True)
    assert got["windows_name"] == "United Kingdom"
    c.put("/api/settings", json={"store_region": "US"})
    got = c.get("/api/region").get_json()
    assert (got["country"], got["currency"], got["following"]) == ("US", "USD", False)
    assert {"code": "DE", "name": "Germany", "currency": "EUR"} in got["choices"]


# ---- what each store is asked ---------------------------------------------

@pytest.mark.parametrize("country,currency", [("DE", "EUR"), ("GB", "GBP"),
                                              ("US", "USD")])
class TestEveryStoreAsksForTheChosenCountry:
    def test_steam_specials(self, country, currency):
        urls = []
        store_deals.reset_cache()
        store_deals.fetch_steam_deals(
            getter=lambda u: urls.append(u) or {"specials": {"items": [
                {"id": 1, "name": "G", "discount_percent": 10,
                 "final_price": 100, "original_price": 110}]}},
            country=country)
        assert f"cc={country.lower()}" in urls[0] and "l=en" in urls[0]
        deals = store_deals.fetch_steam_deals(getter=None, country=country)
        assert deals[0]["currency"] == currency      # even when Steam omits it

    def test_steam_free(self, country, currency):
        urls = []
        store_deals.reset_cache()
        store_deals.fetch_steam_free(
            getter=lambda u: urls.append(u) or {}, country=country)
        assert f"cc={country.lower()}" in urls[0]

    def test_steam_search(self, country, currency):
        urls = []
        steam_search.reset_cache()
        out = steam_search.fetch_specials(
            getter=lambda u: urls.append(u) or {"total_count": 1,
                                                "results_html": ROW},
            country=country)
        assert f"cc={country.lower()}" in urls[0]
        assert out["deals"][0]["currency"] == currency

    def test_steam_coming_soon(self, country, currency):
        urls = []
        steam_upcoming.reset_cache()
        steam_upcoming.fetch_coming_soon(
            html_getter=lambda u: urls.append(u) or "", details_get=lambda a: {},
            country=country)
        assert f"cc={country.lower()}" in urls[0]
        assert f"cc={country.lower()}" in steam_upcoming.DETAILS_URL.format(
            appid=1, cc=country.lower())

    def test_epic_free_games(self, country, currency):
        urls = []
        epic_store.reset_cache()
        epic_store.fetch_epic_free(getter=lambda u: urls.append(u) or {},
                                   country=country)
        assert f"country={country}" in urls[0]
        assert f"allowCountries={country}" in urls[0]

    def test_itad_everything(self, country, currency):
        urls = []
        price_compare.reset_cache()
        price_compare.fetch_epic_deals(key="k", country=country,
                                       get=lambda u: urls.append(u) or {})
        price_compare.fetch_bundles(key="k", country=country,
                                    get=lambda u: urls.append(u) or [])
        price_compare.price_history_for_id("id", key="k", country=country,
                                           get=lambda u: urls.append(u) or [])
        assert len(urls) == 3
        assert all(f"country={country}" in u for u in urls)

    def test_itad_prices_post(self, country, currency):
        urls = []
        price_compare._ID_BY_APPID.clear()
        price_compare.cheapest_prices(
            [620], key="k", country=country,
            lookup_get=lambda a: {"found": True, "game": {"id": "g"}},
            prices_post=lambda ids: [{"id": "g", "deals": [
                {"price": {"amount": 1.0}, "shop": {"name": "Steam"}}]}])
        out = price_compare.cheapest_prices(
            [620], key="k", country=country,
            lookup_get=lambda a: {"found": True, "game": {"id": "g"}},
            prices_post=lambda ids: [{"id": "g", "deals": [
                {"price": {"amount": 1.0}, "shop": {"name": "Steam"}}]}])
        # ITAD names the currency itself; when a row omits it, the country's
        assert out["620"]["currency"] == currency


ROW = ('<a data-ds-appid="7" class="x"><span class="title">Game</span>'
       '<div class="discount_pct">-50%</div>'
       '<div class="discount_prices"><div class="discount_original_price">'
       '$20.00</div><div class="discount_final_price">$10.00</div></div></a>')


def test_the_itad_calls_really_put_the_country_in_the_url(monkeypatch):
    seen = []
    monkeypatch.setattr(price_compare, "_post_json",
                        lambda u, b, timeout=8: seen.append(u) or [])
    price_compare.prices_for_ids(["a"], key="k", country="GB")
    price_compare._ID_BY_APPID["9"] = "g"
    price_compare.cheapest_prices([9], key="k", country="GB",
                                  lookup_get=lambda a: None)
    assert seen and all("country=GB" in u for u in seen)


# ---- the Steam search page prints prices as text ---------------------------

@pytest.mark.parametrize("text,cents", [
    ("17,99€", 1799), ("1.799,99€", 179999), ("$17.99", 1799), ("£9.99", 999),
    ("¥ 1,980", 198000), ("₩ 12,000", 1200000), ("R$ 29,99", 2999),
    ("Free", 0), ("Kostenlos", 0), ("", None), ("n/a", None)])
def test_a_shop_price_string_is_read_in_every_currencys_style(text, cents):
    assert steam_search._to_cents(text) == cents


def test_steams_own_cents_beat_the_text():
    html = ('<a data-ds-appid="7"><span class="title">G</span>'
            '<div data-price-final="198000"><div class="discount_final_price">'
            '¥ 1,980</div></div></a>')
    assert steam_search.parse_results(html, "JPY")[0]["final_price"] == 198000


# ---- a switch never shows the old country's numbers ------------------------

def test_a_cached_answer_belongs_to_its_country():
    calls = []
    store_deals.reset_cache()

    def getter(url):
        calls.append(url)
        cc = "gb" if "cc=gb" in url else "de"
        return {"specials": {"items": [{"id": 1, "name": cc, "discount_percent": 1,
                                        "final_price": 1}]}}
    de = store_deals.fetch_steam_deals(getter=getter, country="DE", now=lambda: 0)
    gb = store_deals.fetch_steam_deals(getter=getter, country="GB", now=lambda: 1)
    assert (de[0]["name"], gb[0]["name"]) == ("de", "gb") and len(calls) == 2
    # and each stays cached for its own country's slot only
    store_deals.fetch_steam_deals(getter=getter, country="GB", now=lambda: 2)
    assert len(calls) == 2


def test_an_outage_after_a_switch_never_serves_the_other_countrys_prices():
    store_deals.reset_cache()
    ok = {"specials": {"items": [{"id": 1, "name": "g", "discount_percent": 1,
                                  "final_price": 1}]}}
    store_deals.fetch_steam_deals(getter=lambda u: ok, country="DE", now=lambda: 0)

    def down(u):
        raise OSError("down")
    assert store_deals.fetch_steam_deals(getter=down, country="GB",
                                         now=lambda: 10 ** 9) == []
    assert store_deals.fetch_steam_deals(getter=down, country="DE",
                                         now=lambda: 10 ** 9) != []   # same country: stale ok


def test_every_cache_in_the_stores_is_keyed_by_country():
    """The sixth cache added next year must be keyed too: a slot dict with no
    `region` is the bug this round exists to remove."""
    for mod, names in ((price_compare, ("_CACHE", "_BUNDLE_CACHE")),
                       (epic_store, ("_CACHE",)),
                       (store_deals, ("_CACHE", "_FREE_CACHE")),
                       (steam_upcoming, ("_CACHE",)),
                       (dlc_deals, ("_CACHE",))):
        for n in names:
            assert "region" in getattr(mod, n), f"{mod.__name__}.{n}"
    steam_search.reset_cache()
    steam_search.fetch_specials(getter=lambda u: {"total_count": 0,
                                                  "results_html": ""},
                                country="GB")
    assert all(k[0] == "GB" for k in steam_search._CACHE)


def test_the_dlc_deals_cache_is_per_country(tmp_path):
    conn = _db.connect(tmp_path / "l.db")
    _db.migrate(conn)
    conn.execute("INSERT INTO games (title, sort_title, provider, dlcs, hidden, added_at, updated_at)"
                 " VALUES ('G','g','manual','[{\"name\": \"Pack\"}]', 0, 'x', 'x')")
    conn.commit()
    dlc_deals.reset_cache()
    seen = []

    def prices(ids):
        seen.append(1)
        return {ids[0]: {"amount": 5.0, "regular": 10.0, "cut": 50}}
    for country in ("DE", "GB", "GB"):
        dlc_deals.deals_for(conn, key="k", search=lambda n: "id1", prices=prices,
                            country=country, now=lambda: 0)
    assert len(seen) == 2


# ---- the wishlist: prices and alerts know their currency -------------------

def _wishlist(tmp_path, **cols):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    names = ["title", "url", "added_at", "itad_id"] + list(cols)
    vals = ["Cinder Moth", "", "2026-01-01", "uuid-cinder-moth"] + list(cols.values())
    conn.execute(f"INSERT INTO wishlist ({','.join(names)}) VALUES"
                 f" ({','.join('?' * len(names))})", vals)
    conn.commit()
    return conn


def _row(conn):
    return dict(conn.execute("SELECT * FROM wishlist").fetchone())


def test_a_switch_forgets_the_old_countrys_snapshot_and_history(tmp_path):
    conn = _wishlist(tmp_path, last_price_cents=899, last_regular_cents=1799,
                     last_price_cut=50, notified_price_cents=899,
                     drop_ack_cents=899, history_synced_at="2026-01-02")
    conn.execute("INSERT INTO wishlist_price_history (wishlist_id, at, cents,"
                 " cut, shop) VALUES (1, '2026-01-01', 899, 0, 'Steam')")
    conn.commit()
    assert wishlist_prices.adopt_currency(conn, "EUR") == 0     # already euros: untouched
    assert _row(conn)["last_price_cents"] == 899
    assert wishlist_prices.adopt_currency(conn, "GBP") == 1
    row = _row(conn)
    assert row["last_price_cents"] is None and row["notified_price_cents"] is None
    assert row["history_synced_at"] is None and row["price_currency"] == "GBP"
    assert conn.execute("SELECT COUNT(*) FROM wishlist_price_history").fetchone()[0] == 0
    assert row["itad_id"] == "uuid-cinder-moth"          # the match survives
    assert wishlist_prices.adopt_currency(conn, "GBP") == 0     # idempotent


def test_an_alert_set_in_euros_is_paused_in_pounds_and_returns_with_euros(tmp_path):
    conn = _wishlist(tmp_path, alert_below_cents=1000)          # legacy = EUR
    offer = {"uuid-cinder-moth": {"amount": 8.0, "cut": 0, "regular": 8.0,
                            "shop": "Steam", "url": "u"}}
    out = wishlist_prices.check_wishlist_prices(
        conn, key="k", prices=lambda ids: offer, country="GB")
    assert out["drops"] == []                       # 8 GBP is not "under 10 EUR"
    row = _row(conn)
    assert row["alert_below_cents"] == 1000 and row["price_currency"] == "GBP"
    assert wishlist_prices.alert_applies(row, "GBP") is False
    assert wishlist_prices.alert_applies(row, "EUR") is True
    out = wishlist_prices.check_wishlist_prices(
        conn, key="k", prices=lambda ids: offer, country="DE")
    assert [d["price_cents"] for d in out["drops"]] == [800]
    assert out["drops"][0]["currency"] == "EUR" and out["drops"][0]["below_threshold"]


def test_an_alert_typed_in_pounds_speaks_in_pounds(tmp_path):
    conn = _wishlist(tmp_path, alert_below_cents=1000, alert_currency="GBP")
    offer = {"uuid-cinder-moth": {"amount": 8.0, "cut": 0, "regular": 8.0,
                            "shop": "Steam", "url": "u"}}
    out = wishlist_prices.check_wishlist_prices(
        conn, key="k", prices=lambda ids: offer, country="GB")
    assert [d["price_cents"] for d in out["drops"]] == [800]


def test_the_checker_asks_itad_for_the_chosen_country(tmp_path, monkeypatch):
    conn = _wishlist(tmp_path)
    seen = []
    monkeypatch.setattr(price_compare, "_post_json",
                        lambda u, b, timeout=8: seen.append(u) or [])
    wishlist_prices.check_wishlist_prices(conn, key="k", country="US")
    assert seen and "country=US" in seen[0]


def test_the_wishlist_routes_follow_the_region(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    conn.execute("INSERT INTO wishlist (title, url, added_at, itad_id,"
                 " last_price_cents, alert_below_cents) VALUES ('Cinder Moth', '',"
                 " '2026-01-01', 'u', 899, 1000)")
    conn.commit()
    c = app.test_client()
    row = c.get("/api/wishlist").get_json()[0]
    assert (row["currency"], row["alert_active"], row["last_price_cents"]) == \
        ("EUR", True, 899)                                  # Germany: exactly as before
    c.put("/api/settings", json={"store_region": "GB"})
    row = c.get("/api/wishlist").get_json()[0]
    assert row["currency"] == "GBP" and row["last_price_cents"] is None
    assert row["alert_active"] is False and row["alert_below_cents"] == 1000
    # a price typed now is a pound price, whatever the client claims
    got = c.patch(f"/api/wishlist/{row['id']}",
                  json={"alert_below_cents": 700, "alert_currency": "JPY"}).get_json()
    assert got["alert_currency"] == "GBP" and got["alert_active"] is True
    got = c.patch(f"/api/wishlist/{row['id']}", json={"alert_below_cents": None}).get_json()
    assert got["alert_currency"] is None


def test_germany_with_a_legacy_wishlist_is_byte_for_byte_what_it_was(tmp_path):
    """An existing view must not change: the default region on a seed is DE/EUR,
    and the wishlist rows already there keep their prices and alerts."""
    app = create_app(tmp_path)
    got = app.test_client().get("/api/region").get_json()
    assert (got["country"], got["currency"]) == ("DE", "EUR")
    conn = _wishlist_for(tmp_path)
    row = app.test_client().get("/api/wishlist").get_json()[0]
    assert row["last_price_cents"] == 899 and row["alert_active"] is True


def _wishlist_for(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    conn.execute("INSERT INTO wishlist (title, url, added_at, last_price_cents,"
                 " alert_below_cents) VALUES ('X', '', '2026-01-01', 899, 1000)")
    conn.commit()
    return conn


def test_itad_and_epic_caches_do_not_cross_countries():
    price_compare.reset_cache()
    epic_store.reset_cache()
    seen = []

    def itad(url):
        seen.append(url)
        return {"list": []} if "deals" in url else []
    for country in ("DE", "DE", "GB", "GB"):
        price_compare.fetch_epic_deals(key="k", country=country, get=itad)
        price_compare.fetch_bundles(key="k", country=country, get=itad)
    assert len(seen) == 4                    # 2 countries x 2 calls, then cached

    seen.clear()
    for country in ("DE", "DE", "GB", "GB"):
        epic_store.fetch_epic_free(getter=lambda u: seen.append(u) or {},
                                   country=country)
    assert len(seen) == 2


def test_a_check_in_a_new_country_clears_what_it_cannot_refresh(tmp_path):
    """ITAD may not answer at all after the switch; the old country's price
    must be gone anyway - not 'until the next check that works'."""
    conn = _wishlist(tmp_path, last_price_cents=899, notified_price_cents=899,
                     history_synced_at="2026-01-02")
    wishlist_prices.check_wishlist_prices(conn, key="k", prices=lambda ids: {},
                                          country="GB")
    row = _row(conn)
    assert row["last_price_cents"] is None and row["notified_price_cents"] is None
    assert row["price_currency"] == "GBP"
    # and the history sync adopts as well, on its own
    conn = _wishlist(tmp_path / "b" if (tmp_path / "b").mkdir() is None else tmp_path,
                     last_price_cents=1)
    wishlist_prices.sync_price_history(conn, key="k", history=lambda g, s: [],
                                       country="US")
    assert _row(conn)["price_currency"] == "USD"
