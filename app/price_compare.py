"""IsThereAnyDeal (ITAD) price compare for the Store — cheapest current price
across shops (the "key price" line) + Epic on-sale listings. Needs a free ITAD
API key; every path is fail-soft (no key / error → empty). Mirrors store_deals.py.
"""
from __future__ import annotations

import json
import time
from urllib.parse import urlencode
from urllib.request import Request, urlopen

from app import region

API = "https://api.isthereanydeal.com"
EPIC_SHOP_ID = 16            # ITAD's shop id for the Epic Games Store
COUNTRY = region.DEFAULT_COUNTRY   # the fallback; callers pass the chosen region
CACHE_TTL = 3 * 3600
# both are keyed by country (`region.fresh`): a switch is a miss, never old prices
_CACHE: dict = {"at": 0.0, "data": None, "region": None}
_BUNDLE_CACHE: dict = {"at": 0.0, "data": None, "region": None}
# steam appid -> ITAD game id (None = ITAD doesn't know it). A game's ITAD id
# never changes, so this is remembered for the life of the process — misses
# included, or every page view re-asks for the same unknown appids.
_ID_BY_APPID: dict[str, str | None] = {}


# One request handler's time for the sequential lookups below. A request thread
# is a waitress thread: a slow ITAD used to be able to hold one for minutes
# (50 unknown appids x an 8 s timeout each). Out of time, a function answers
# with what it has; anything it learned is remembered, so the next request
# carries on instead of starting again.
BUDGET_SECS = 12


def reset_cache() -> None:
    for slot in (_CACHE, _BUNDLE_CACHE):
        slot["at"], slot["data"], slot["region"] = 0.0, None, None
    _ID_BY_APPID.clear()


def _get_json(url: str, timeout: int = 8) -> dict:
    req = Request(url, headers={"User-Agent": "UniversalLibrary/1.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _post_json(url: str, body, timeout: int = 8):
    data = json.dumps(body).encode("utf-8")
    req = Request(url, data=data, headers={
        "User-Agent": "UniversalLibrary/1.0", "Content-Type": "application/json"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


# ---- pure parsers --------------------------------------------------------

def parse_epic_deals(payload: dict, currency: str = "EUR") -> list[dict]:
    """ITAD /deals/v2 → dealCard-shaped dicts (final_price in cents) for reuse
    by the existing deal card. Rows without a price are skipped."""
    out = []
    for it in (payload or {}).get("list") or []:
        deal = it.get("deal") or {}
        amount = (deal.get("price") or {}).get("amount")
        if amount is None:
            continue
        reg = (deal.get("regular") or {}).get("amount")
        assets = it.get("assets") or {}
        out.append({
            "appid": None,
            "name": it.get("title"),
            "discount_percent": deal.get("cut") or 0,
            "final_price": round(amount * 100),
            "original_price": round(reg * 100) if reg is not None else None,
            "currency": (deal.get("price") or {}).get("currency") or currency,
            "image": assets.get("banner400") or assets.get("boxart"),
            "store_url": deal.get("url"),
            "source": "epic",
        })
    return out


# ITAD shop names counted as first-party/official storefronts (the
# "official stores only" switch, wave 1). Key resellers = everything not here.
OFFICIAL_SHOPS = {"Steam", "GOG", "Epic Game Store", "Epic Games Store",
                  "Microsoft Store", "EA App", "Ubisoft Store", "Battle.net",
                  "Humble Store", "itch.io"}


def parse_cheapest(entry: dict, *, official_only: bool = False,
                   currency: str = "EUR"):
    """Lowest-priced shop in one /games/prices/v2 entry →
    {amount,currency,shop,url,cut,regular,history_low}. Min across ALL shops —
    Steam's own sale included — so the surfaced price is never the bigger one.
    official_only drops shops outside OFFICIAL_SHOPS (no key resellers).
    history_low = ITAD's all-time low, None when absent."""
    best = None
    for d in (entry or {}).get("deals") or []:
        amt = (d.get("price") or {}).get("amount")
        shop = (d.get("shop") or {}).get("name")
        if amt is None:
            continue
        if official_only and shop not in OFFICIAL_SHOPS:
            continue
        if best is None or amt < best["amount"]:
            best = {"amount": amt,
                    "currency": (d.get("price") or {}).get("currency") or currency,
                    "shop": shop,
                    "url": d.get("url"),
                    "cut": d.get("cut") or 0,
                    "regular": (d.get("regular") or {}).get("amount")}
    if best is not None:
        best["history_low"] = (((entry or {}).get("historyLow") or {})
                               .get("all") or {}).get("amount")
    return best


def parse_price_history(payload) -> list[dict]:
    """ITAD /games/history/v2 → [{at, cents, regular_cents, cut, shop}], one
    row per recorded price event.

    Shape verified live 2026-09-01 (one game, about a hundred events over a year):

        {"timestamp": "2026-08-14T17:00:00+02:00",
         "shop": {"id": 61, "name": "Steam"},
         "deal": {"price":   {"amount": 5.99, "amountInt": 599, ...},
                  "regular": {"amount": 19.99, "amountInt": 1999, ...},
                  "cut": 70}}

    Two traps worth naming, because both were guessed wrong first:
      * `shop` is a SIBLING of `deal`, not a field inside it (that is where it
        lives in /games/prices/v2, which is the endpoint this file already
        talked to);
      * `amountInt` is already cents, so it is used as-is. Going through
        `round(amount * 100)` would be a second money conversion for the same
        number, and this app has one already.

    An event with no price is dropped rather than stored as 0 — "free" is a
    real price and a missing one must never be able to impersonate it.
    """
    out = []
    for ev in payload or []:
        deal = (ev or {}).get("deal") or {}
        cents = (deal.get("price") or {}).get("amountInt")
        at = (ev or {}).get("timestamp")
        if cents is None or not at:
            continue
        out.append({
            "at": at,
            "cents": int(cents),
            "regular_cents": (deal.get("regular") or {}).get("amountInt"),
            "cut": deal.get("cut") or 0,
            "shop": ((ev.get("shop") or {}).get("name")) or "",
        })
    return out


def price_history_for_id(itad_id, *, key, country=COUNTRY, since=None,
                         get=None, strict=False) -> list[dict]:
    """A year of recorded prices for one ITAD game id. No key / error → [].

    `strict=True` lets a failed request RAISE instead of reading as "ITAD has no
    history": a caller that stamps "asked at <time>" on the answer (the wishlist
    history sync) must be able to tell the two apart, or one network blip costs
    the row a week of history. Everyone else keeps the fail-soft [].
    """
    if not key or not itad_id:
        return []
    try:
        params = {"key": key, "id": itad_id, "country": country}
        if since:
            params["since"] = since
        return parse_price_history((get or _get_json)(
            f"{API}/games/history/v2?" + urlencode(params)))
    except Exception:
        if strict:
            raise
        return []


def _loose(s: str) -> str:
    """Title reduced to letters and digits — ™/®, dashes, colons and spacing
    differ constantly between ITAD and store titles."""
    return "".join(c for c in (s or "").casefold() if c.isalnum())


def parse_search_best(payload, title: str):
    """Best hit id from /games/search/v1 (a list of {id,slug,title,...}).

    Exact title, then a punctuation-insensitive match, then a hit whose title
    is the start of ours (or ours of it) so an edition suffix still finds the
    base game. A hit that is none of those is NOT accepted: the id is written
    to the wishlist row and never re-checked, so one blind first-hit guess
    pinned that card to another game's price and sale alerts forever, with no
    way to correct it from the UI.
    """
    hits = payload or []
    want = (title or "").strip().casefold()
    for h in hits:
        if (h.get("title") or "").strip().casefold() == want:
            return h.get("id")
    loose = _loose(title)
    if not loose:
        return None
    for h in hits:
        if _loose(h.get("title")) == loose:
            return h.get("id")
    for h in hits:
        other = _loose(h.get("title"))
        if len(other) >= 4 and (loose.startswith(other) or other.startswith(loose)):
            return h.get("id")
    return None


# ---- orchestration (fail-soft) -------------------------------------------

def cheapest_prices(appids, *, key, country=COUNTRY, official_only=False,
                    lookup_get=None, prices_post=None, clock=time.monotonic,
                    budget=BUDGET_SECS) -> dict:
    """{appid(str): {amount,currency,shop,url}} — the cheapest current price per
    appid. No key / any error → {}. `lookup_get(appid)->payload` and
    `prices_post(itad_ids)->payload` are injectable for tests."""
    if not key or not appids:
        return {}
    try:
        lg = lookup_get or (lambda a: _get_json(
            f"{API}/games/lookup/v1?" + urlencode({"key": key, "appid": a})))
        pp = prices_post or (lambda ids: _post_json(
            f"{API}/games/prices/v2?" + urlencode({"key": key, "country": country}), ids))
        deadline = clock() + budget
        gid_to_appid = {}
        for a in appids:
            # appid -> ITAD id never changes, and a miss stays a miss: without
            # this the Store page and Home re-ran up to 50 sequential HTTP
            # lookups on every visit and every scroll page, holding a server
            # thread for as long as ITAD felt like taking.
            a = str(a)
            if a not in _ID_BY_APPID:
                if clock() >= deadline:
                    continue              # out of time: price what is resolved
                try:
                    res = lg(a)
                except Exception:
                    # one failed lookup costs that game, not the page — and is
                    # NOT remembered: "ITAD did not answer" is not "ITAD has
                    # never heard of it"
                    continue
                _ID_BY_APPID[a] = ((res or {}).get("game") or {}).get("id") \
                    if (res or {}).get("found") else None
            gid = _ID_BY_APPID[a]
            if gid:
                gid_to_appid[gid] = a
        if not gid_to_appid:
            return {}
        out = {}
        for entry in pp(list(gid_to_appid)) or []:
            best = parse_cheapest(entry, official_only=official_only,
                                  currency=region.currency_for(country))
            gid = entry.get("id")
            if best and gid in gid_to_appid:
                out[gid_to_appid[gid]] = best
        return out
    except Exception:
        return {}


def search_game_id(title: str, *, key, get=None, strict=False):
    """ITAD id for a title via /games/search/v1 (shape verified live
    2026-07-03). No key / no hit / any error → None.

    `strict=True` re-raises a failed request, so a caller that REMEMBERS the
    answer can tell "ITAD has never heard of it" (None, safe to remember) from
    "ITAD did not answer" (raises, must not be remembered as a miss)."""
    if not key or not (title or "").strip():
        return None
    try:
        payload = (get or _get_json)(
            f"{API}/games/search/v1?" + urlencode({"key": key, "title": title}))
        return parse_search_best(payload, title)
    except Exception:
        if strict:
            raise
        return None


def prices_for_ids(ids, *, key, country=COUNTRY, official_only=False,
                   prices_post=None, strict=False) -> dict:
    """{itad_id: cheapest-dict} via /games/prices/v2 — min across all shops
    (Steam sales included). No key / error → {}.

    `strict=True` re-raises a failed request: `{}` then means "ITAD answered and
    nothing is on offer", never "ITAD did not answer" (callers that cache the
    result need the difference)."""
    if not key or not ids:
        return {}
    try:
        pp = prices_post or (lambda i: _post_json(
            f"{API}/games/prices/v2?" + urlencode({"key": key, "country": country}), i))
        out = {}
        for entry in pp(list(ids)) or []:
            best = parse_cheapest(entry, official_only=official_only,
                                  currency=region.currency_for(country))
            if best and entry.get("id"):
                out[entry["id"]] = best
        return out
    except Exception:
        if strict:
            raise
        return {}


def parse_bundles(payload) -> list[dict]:
    """ITAD /bundles/v1 (shape verified live 2026-07-07) → flat
    {id,title,shop,url,expiry,game_ids,game_titles} per bundle."""
    out = []
    for b in payload or []:
        ids, titles = [], {}
        for tier in b.get("tiers") or []:
            for g in tier.get("games") or []:
                gid = g.get("id")
                if gid and gid not in titles:
                    ids.append(gid)
                    titles[gid] = g.get("title")
        out.append({"id": b.get("id"), "title": b.get("title"),
                    "shop": (b.get("page") or {}).get("name"),
                    "url": b.get("url"), "expiry": b.get("expiry"),
                    "game_ids": ids, "game_titles": titles})
    return out


def fetch_bundles(*, key, country=COUNTRY, get=None, now=time.time) -> list[dict]:
    """Cached, fail-soft live bundle list (bundle-watch, wave 2). No key → []."""
    if not key:
        return []
    t = now()
    hit = region.fresh(_BUNDLE_CACHE, country, t, CACHE_TTL)
    if hit is not None:
        return hit
    try:
        url = f"{API}/bundles/v1?" + urlencode({
            "key": key, "country": country, "expired": "false"})
        data = parse_bundles((get or _get_json)(url))
    except Exception:
        return region.stale(_BUNDLE_CACHE, country, [])
    region.put(_BUNDLE_CACHE, country, t, data)
    return data


def fetch_epic_deals(*, key, country=COUNTRY, get=None, now=time.time) -> list[dict]:
    """Cached, fail-soft Epic on-sale list via ITAD /deals/v2. No key → []."""
    if not key:
        return []
    t = now()
    hit = region.fresh(_CACHE, country, t, CACHE_TTL)
    if hit is not None:
        return hit
    try:
        url = f"{API}/deals/v2?" + urlencode({
            "key": key, "country": country, "shops": EPIC_SHOP_ID,
            "sort": "-cut", "limit": 20})
        data = parse_epic_deals((get or _get_json)(url),
                                currency=region.currency_for(country))
    except Exception:
        return region.stale(_CACHE, country, [])
    region.put(_CACHE, country, t, data)
    return data
