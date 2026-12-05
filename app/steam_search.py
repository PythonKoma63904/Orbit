"""Paginated Steam store search → dealCard-shaped dicts, for the Store page's
infinite scroll (On sale, Under €5). Uses Steam's own infinite-scroll endpoint
(`results_html`), parsed into cards. Discovery only, fail-soft + cached per page.
Mirrors store_deals.py.
"""
from __future__ import annotations

from html import unescape
import json
import re
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import region

SEARCH_URL = "https://store.steampowered.com/search/results/"
CACHE_TTL = 30 * 60
_CACHE: dict = {}   # (country, start, count, sort, max_cents) -> (at, data)

_ROW = re.compile(r'<a\b[^>]*\bdata-ds-appid="(\d+)"[^>]*>(.*?)</a>', re.S)
_TITLE = re.compile(r'class="title">([^<]+)<')
_IMG = re.compile(r'search_capsule"><img[^>]+src="([^"]+)"')
_PCT = re.compile(r'discount_pct">[^\d-]*-?(\d+)%')
_FINAL = re.compile(r'discount_final_price">([^<]+)<')
# Steam also writes the final price as whole cents on the row itself, whatever
# the currency - the string is only a fallback (a yen price has no decimals and
# "1,980" must not be read as 1.98).
_FINAL_CENTS = re.compile(r'data-price-final="(\d+)"')
_ORIG = re.compile(r'discount_original_price">([^<]+)<')


def reset_cache() -> None:
    _CACHE.clear()
    _HEADERS.clear()


def _http_get_json(url: str, timeout: int = 10) -> dict:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _to_cents(s):
    """'17,99€' / '1.799,99€' / '$17.99' / '¥ 1,980' / 'Free' → integer cents.

    The decimal mark is the last separator, and only when one or two digits
    follow it; otherwise it is a thousands mark ('1,980' is 1980, not 1.98)."""
    if not s:
        return None
    if re.search(r"free|kostenlos", s, re.I):
        return 0
    t = re.sub(r"[^\d.,]", "", s)
    if not t:
        return None
    last = max(t.rfind("."), t.rfind(","))
    if last >= 0:
        if len(t) - last - 1 in (1, 2):        # a decimal mark: "17,99" "$0.99"
            t = re.sub(r"[.,]", "", t[:last]) + "." + t[last + 1:]
        else:                                  # thousands marks only
            t = re.sub(r"[.,]", "", t)
    try:
        return round(float(t) * 100)
    except ValueError:
        return None


def _header(appid):
    # The hash-free legacy header (460x215) — exists for nearly every app, unlike
    # the search capsule's per-asset-hash big variants (which 404 inconsistently).
    return f"https://cdn.cloudflare.steamstatic.com/steam/apps/{appid}/header.jpg"


ASSETS_URL = "https://api.steampowered.com/IStoreBrowseService/GetItems/v1/"
ASSET_CDN = "https://shared.akamai.steamstatic.com/store_item_assets/"
_HEADERS: dict = {}   # appid -> its hashed header URL, from Steam's asset list


def _real_headers(appids, country, getter) -> dict:
    """{appid: header URL} from Steam's asset list, ONE call for a page.

    For an app whose art moved to hashed paths the legacy `_header` answers 200
    with a grey "Header Capsule" placeholder (SILENT HILL f, 2026-12-05) — a
    200, so the card's onerror fallback never fires. Raises when Steam does not
    answer; the caller keeps the legacy URL then."""
    want = [a for a in appids if a not in _HEADERS]
    if want:
        q = {"ids": [{"appid": a} for a in want],
             "context": {"language": "english", "country_code": country},
             "data_request": {"include_assets": True}}
        payload = getter(ASSETS_URL + "?" + urlencode({"input_json": json.dumps(q)}))
        for item in (payload.get("response") or {}).get("store_items") or []:
            a = item.get("assets") or {}
            if item.get("appid") and a.get("header") and a.get("asset_url_format"):
                _HEADERS[item["appid"]] = ASSET_CDN + a["asset_url_format"].replace(
                    "${FILENAME}", a["header"])
    return {a: _HEADERS[a] for a in appids if a in _HEADERS}


def parse_results(html: str, currency: str = "EUR") -> list[dict]:
    """Steam search `results_html` → dealCard-shaped dicts (final_price cents,
    in `currency` - the page is plain HTML and does not name it)."""
    out = []
    for appid, inner in _ROW.findall(html or ""):
        title = _TITLE.search(inner)
        if not title:
            continue
        img = _IMG.search(inner)
        pct = _PCT.search(inner)
        final = _FINAL.search(inner)
        cents = _FINAL_CENTS.search(inner)
        orig = _ORIG.search(inner)
        out.append({
            "appid": int(appid),
            # HTML text: "Mice &amp; Magic" is "Mice & Magic" (the card escapes it)
            "name": unescape(title.group(1).strip()),
            "discount_percent": int(pct.group(1)) if pct else 0,
            "final_price": (int(cents.group(1)) if cents else
                            _to_cents(final.group(1)) if final else None),
            "original_price": _to_cents(orig.group(1)) if orig else None,
            "currency": currency,
            "image": _header(appid),                 # nice wide art, loads for most
            "image_fallback": img.group(1) if img else None,  # search capsule (always loads)
            "store_url": f"https://store.steampowered.com/app/{appid}/",
            "source": "steam",
        })
    return out


def fetch_specials(start=0, count=50, sort=None, max_cents=None,
                   getter=None, now=time.time,
                   country: str = region.DEFAULT_COUNTRY) -> dict:
    """One page of Steam specials → {deals, more, total}. `max_cents` (with
    sort='Price_ASC') gives the Under-€N page: keep rows ≤ cap, and stop paging
    once a dearer row appears. Cached per page; fail-soft."""
    key = (country, start, count, sort, max_cents)
    t = now()
    hit = _CACHE.get(key)
    if hit and (t - hit[0]) < CACHE_TTL:
        return hit[1]
    params = {"query": "", "start": start, "count": count, "specials": 1,
              "infinite": 1, "cc": country.lower(), "l": "en", "ndl": 1}
    if sort:
        params["sort_by"] = sort
    try:
        payload = (getter or _http_get_json)(SEARCH_URL + "?" + urlencode(params))
        total = int(payload.get("total_count") or 0)
        deals = parse_results(payload.get("results_html") or "",
                              region.currency_for(country))
    except Exception:
        # Not cached (the early return skips the store below) and not silent:
        # "the store did not answer" is a different sentence from "nothing is on
        # sale" and the Store page words them differently (audit V2-10).
        return {"deals": [], "more": False, "total": 0, "next": start,
                "unavailable": True}
    try:
        heads = _real_headers([d["appid"] for d in deals], country,
                              getter or _http_get_json)
        for d in deals:
            d["image"] = heads.get(d["appid"], d["image"])
    except Exception:
        pass                      # the legacy header is right for most games
    # Advance by the requested page size — Steam indexes `start` over ALL result
    # rows (incl. bundles we skip), so paging by the parsed count would drift and
    # re-show items. (count rows consumed per page.)
    n = len(deals)
    nxt = start + count
    more = bool(deals) and nxt < total
    if max_cents is not None:
        kept = [d for d in deals if d.get("final_price") is not None
                and d["final_price"] <= max_cents]
        # Stop paging only at a row that is genuinely DEARER. "Fewer kept than
        # fetched" also happens when a row's price simply failed to parse, and
        # one unreadable price ended the Under-5 tab's scroll for good.
        if any(d.get("final_price") is not None and d["final_price"] > max_cents
               for d in deals):
            more = False
        deals = kept
    data = {"deals": deals, "more": more, "total": total, "next": nxt}
    _CACHE[key] = (t, data)
    return data
