"""Which country's prices orbit asks the stores for (r27, "follow Windows").

One place answers it, so a Store card, a deal, a wishlist price and a price
alert cannot disagree about whose prices they are. Until round 27 every store
call said `country=DE` and every screen printed euros; a UK or US user saw
euros for a game they could only buy in pounds or dollars.

The answer is a COUNTRY (ISO 3166 alpha-2, "DE"). Stores take it as `cc=`
(Steam), `country=` (Epic, ITAD); the currency each one answers in follows
from it and is looked up here (`CURRENCY`) only where a store's reply does not
say (Steam's search page is HTML). Everything that remembers an answer keys it
by country, so a switch can never show the old country's numbers.

Which country (`current`):
  * `settings["store_region"]` is a country code the user picked, or "" = follow
    Windows;
  * following reads the Windows "Region -> Country or region" setting (the
    HOME LOCATION - where the user says they are, which is what a shop prices by), via
    `GetUserDefaultGeoName` (Windows 10 2004+/11, docs: learn.microsoft.com
    /windows/win32/api/winnls/nf-winnls-getuserdefaultgeoname), then the older
    `GetUserGeoID(GEOCLASS_NATION)` + `GetGeoInfoW(GEO_ISO2)`, then the region
    part of the user locale name (`GetUserDefaultLocaleName`, "en-GB" -> GB).
    The LOCALE is the weakest of the three - it is the language/format choice
    ("English (United Kingdom)" on a PC in Germany) - so it is last;
  * anything unreadable or unknown falls back to Germany/euros, exactly what
    orbit has always asked for.

`windows_country` is injectable (`current(settings, windows=...)`) so tests
never depend on the PC they run on.
"""
from __future__ import annotations

import ctypes
import sys

DEFAULT_COUNTRY = "DE"

# country -> (English name, currency). The Settings picker offers exactly these;
# they are the countries Steam sells in (or the nearest of its) currencies.
# Argentina and Turkey are USD on Steam since late 2023.
COUNTRIES: dict[str, tuple[str, str]] = {
    "DE": ("Germany", "EUR"), "AT": ("Austria", "EUR"), "BE": ("Belgium", "EUR"),
    "CY": ("Cyprus", "EUR"), "EE": ("Estonia", "EUR"), "ES": ("Spain", "EUR"),
    "FI": ("Finland", "EUR"), "FR": ("France", "EUR"), "GR": ("Greece", "EUR"),
    "HR": ("Croatia", "EUR"), "IE": ("Ireland", "EUR"), "IT": ("Italy", "EUR"),
    "LT": ("Lithuania", "EUR"), "LU": ("Luxembourg", "EUR"),
    "LV": ("Latvia", "EUR"), "MT": ("Malta", "EUR"), "NL": ("Netherlands", "EUR"),
    "PT": ("Portugal", "EUR"), "SI": ("Slovenia", "EUR"), "SK": ("Slovakia", "EUR"),
    "GB": ("United Kingdom", "GBP"), "US": ("United States", "USD"),
    "CA": ("Canada", "CAD"), "AU": ("Australia", "AUD"),
    "NZ": ("New Zealand", "NZD"), "CH": ("Switzerland", "CHF"),
    "NO": ("Norway", "NOK"), "PL": ("Poland", "PLN"), "BR": ("Brazil", "BRL"),
    "JP": ("Japan", "JPY"), "KR": ("South Korea", "KRW"), "CN": ("China", "CNY"),
    "IN": ("India", "INR"), "ID": ("Indonesia", "IDR"), "MY": ("Malaysia", "MYR"),
    "PH": ("Philippines", "PHP"), "SG": ("Singapore", "SGD"),
    "TH": ("Thailand", "THB"), "VN": ("Vietnam", "VND"), "TW": ("Taiwan", "TWD"),
    "HK": ("Hong Kong", "HKD"), "MX": ("Mexico", "MXN"), "CL": ("Chile", "CLP"),
    "PE": ("Peru", "PEN"), "CO": ("Colombia", "COP"), "UY": ("Uruguay", "UYU"),
    "CR": ("Costa Rica", "CRC"), "ZA": ("South Africa", "ZAR"),
    "SA": ("Saudi Arabia", "SAR"), "AE": ("United Arab Emirates", "AED"),
    "IL": ("Israel", "ILS"), "KW": ("Kuwait", "KWD"), "QA": ("Qatar", "QAR"),
    "KZ": ("Kazakhstan", "KZT"), "UA": ("Ukraine", "UAH"),
    "AR": ("Argentina", "USD"), "TR": ("Turkey", "USD"),
}

# "Under 5" on the Store: five of a euro-sized currency is a bargain, five yen
# is nothing. Whole currency units; anything not listed is 5.
_CHEAP_CAP = {"JPY": 700, "KRW": 7000, "VND": 120000, "IDR": 80000,
              "CLP": 4500, "COP": 20000, "INR": 400, "PHP": 300, "THB": 180,
              "TWD": 150, "MXN": 100, "KZT": 2500, "UAH": 200, "CRC": 2500,
              "UYU": 200, "HKD": 40, "CNY": 35, "NOK": 50, "PLN": 20,
              "ZAR": 90, "BRL": 25, "TRY": 50, "AED": 20, "SAR": 20, "ILS": 20,
              "QAR": 20, "SEK": 50}


def currency_for(country: str) -> str:
    """The currency Steam/ITAD answer in for `country` (USD for a country they
    have no pricing of its own for - what Steam itself does)."""
    return COUNTRIES.get(country, (None, "USD"))[1]


def cheap_cap(currency: str) -> int:
    return _CHEAP_CAP.get(currency, 5)


def _valid(code) -> str | None:
    code = (code or "").strip().upper() if isinstance(code, str) else ""
    return code if code in COUNTRIES else None


# ---- Windows ---------------------------------------------------------------

def _from_geo_name(k32) -> str | None:
    buf = ctypes.create_unicode_buffer(16)
    return buf.value if k32.GetUserDefaultGeoName(buf, 16) > 0 else None


def _from_geo_id(k32) -> str | None:
    geo = k32.GetUserGeoID(16)                 # GEOCLASS_NATION
    if geo in (0, -1, 0xFFFFFFFF):
        return None
    buf = ctypes.create_unicode_buffer(8)
    return buf.value if k32.GetGeoInfoW(geo, 4, buf, 8, 0) > 0 else None   # GEO_ISO2


def _from_locale(k32) -> str | None:
    buf = ctypes.create_unicode_buffer(85)
    if k32.GetUserDefaultLocaleName(buf, 85) <= 0:
        return None
    parts = buf.value.replace("_", "-").split("-")
    return parts[-1] if len(parts) > 1 else None


def read_windows_country() -> str | None:
    """The user's Windows home country as an upper-case code, or None when
    Windows (or this OS) will not say. Never raises."""
    if sys.platform != "win32":
        return None
    try:
        k32 = ctypes.windll.kernel32
    except Exception:
        return None
    for probe in (_from_geo_name, _from_geo_id, _from_locale):
        try:
            code = _valid(probe(k32))
        except Exception:
            code = None
        if code:
            return code
    return None


# What `current` calls; the test suite swaps THIS name for a fixed country (the
# developer's own PC reads United States), `read_windows_country` stays real.
windows_country = read_windows_country


# ---- the answer ------------------------------------------------------------

def current(settings: dict | None, windows=None) -> dict:
    """{country, currency, following, windows} - the region every store call
    and every price on screen uses right now.

    `following` is True when no country was picked. `windows` is the Windows
    country (or None when unreadable) - kept in the answer so Settings can say
    "Follow Windows (Germany)" without a second read. `windows=` injects it."""
    picked = _valid((settings or {}).get("store_region"))
    seen = _valid((windows or windows_country)())
    country = picked or seen or DEFAULT_COUNTRY
    return {"country": country, "currency": currency_for(country),
            "following": picked is None, "windows": seen}


def choices() -> list[dict]:
    """The picker's countries, alphabetical by name."""
    return sorted(({"code": c, "name": n, "currency": cur}
                   for c, (n, cur) in COUNTRIES.items()),
                  key=lambda r: r["name"])


# ---- region-keyed caches ---------------------------------------------------
# Every module-level cache slot is `{"at", "data"}`; it gains a `"region"` so a
# slot filled for Germany is a MISS for Britain, and the stale-on-failure
# fallback never serves one country's numbers to another.

def fresh(slot: dict, region: str, t: float, ttl: float):
    if (slot.get("data") is not None and slot.get("region") == region
            and (t - slot["at"]) < ttl):
        return slot["data"]
    return None


def stale(slot: dict, region: str, default):
    return slot["data"] if slot.get("region") == region and slot.get("data") \
        is not None else default


def put(slot: dict, region: str, t: float, data) -> None:
    slot["at"], slot["data"], slot["region"] = t, data, region
