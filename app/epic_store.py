"""Epic Games Store free-game promotions for the Home "Free to grab" section.

Discovery only — we never buy or download. Surfaces Epic's weekly free games
(current + next week) so the user can claim them before they rotate. Fully
fail-soft: any network/parse problem yields an empty (or last known) result.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime
from urllib.request import Request, urlopen

from app import region

# country=XX -> the "was" price is printed in that country's currency (Epic
# formats the string itself); locale en-US -> English field text.
EPIC_FREE_URL = ("https://store-site-backend-static.ak.epicgames.com/"
                 "freeGamesPromotions?locale=en-US&country={cc}&allowCountries={cc}")
CACHE_TTL = 3 * 3600
EPIC_BASE = "https://store.epicgames.com/en-US/p/"
EPIC_FREE_PAGE = "https://store.epicgames.com/en-US/free-games"
_WIDE = ("OfferImageWide", "DieselStoreFrontWide", "VaultClosed", "Featured")

_CACHE: dict = {"at": 0.0, "data": None, "region": None}


def reset_cache() -> None:
    """Test hook — forget the in-memory cache."""
    _CACHE["at"] = 0.0
    _CACHE["data"] = None
    _CACHE["region"] = None


def _http_get_json(url: str, timeout: int = 8) -> dict:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https host)
        return json.loads(resp.read().decode("utf-8"))


def _image(el: dict):
    imgs = el.get("keyImages") or []
    for want in _WIDE:
        for im in imgs:
            if im.get("type") == want and im.get("url"):
                return im["url"]
    return imgs[0].get("url") if imgs else None


def _slug(el: dict) -> str:
    # productSlug is the clean page slug when present. `urlSlug` is a GUID
    # "sandbox" id that 404s on /p/<id> — skip it and use the catalog/offer
    # mapping pageSlug (e.g. "lantern-drift-944858") instead.
    slug = el.get("productSlug")
    if not slug:
        maps = ((el.get("catalogNs") or {}).get("mappings")
                or el.get("offerMappings") or [])
        for m in maps:
            if m.get("pageSlug"):
                slug = m["pageSlug"]
                break
    if not slug:
        return EPIC_FREE_PAGE
    return EPIC_BASE + slug.split("/")[0]   # drop a trailing "/home"


def _is_free(offer: dict) -> bool:
    return (offer.get("discountSetting") or {}).get("discountPercentage") == 0


def _was(total: dict):
    """The "was" price to print, or None when the item was never sold for money.

    Epic gives zero-priced items (bundles of free assets, demos) an
    `originalPrice` of 0 and a display string of "0", which the freebie notice
    printed as "was 0" (a free asset bundle). The integer cents are the
    authority; only when a payload lacks them is the display string trusted,
    and then only if it shows some amount other than zero."""
    cents = total.get("originalPrice")
    shown = (total.get("fmtPrice") or {}).get("originalPrice")
    if isinstance(cents, (int, float)) and not isinstance(cents, bool):
        return shown if cents > 0 and shown else None
    return shown if shown and re.search(r"[1-9]", shown) else None


def _card(el: dict, offer: dict) -> dict:
    total = (el.get("price") or {}).get("totalPrice") or {}
    return {
        "title": el.get("title"),
        "image": _image(el),
        "was": _was(total),
        "start": offer.get("startDate"),
        "end": offer.get("endDate"),
        "store_url": _slug(el),
        "source": "epic",
    }


def parse_epic_free(payload: dict) -> dict:
    """Split Epic's promotions feed into current vs upcoming *free* games.

    `now`  = a current 100%-off offer whose total discountPrice is 0.
    `next` = an upcoming 100%-off offer.
    Non-free promos and plain catalogue entries are ignored.
    """
    els = ((((payload or {}).get("data") or {}).get("Catalog") or {})
           .get("searchStore") or {}).get("elements") or []
    now, nxt = [], []
    for el in els:
        promos = el.get("promotions") or {}
        disc = ((el.get("price") or {}).get("totalPrice") or {}).get("discountPrice")
        cur = [o for grp in (promos.get("promotionalOffers") or [])
               for o in (grp.get("promotionalOffers") or [])]
        up = [o for grp in (promos.get("upcomingPromotionalOffers") or [])
              for o in (grp.get("promotionalOffers") or [])]
        free_cur = next((o for o in cur if _is_free(o)), None)
        if free_cur and disc == 0:
            now.append(_card(el, free_cur))
            continue
        free_up = next((o for o in up if _is_free(o)), None)
        if free_up:
            nxt.append(_card(el, free_up))
    return {"now": now, "next": nxt}


def _epoch(iso) -> float | None:
    try:
        return datetime.fromisoformat(str(iso).replace("Z", "+00:00")).timestamp()
    except (TypeError, ValueError):
        return None


def _still_on(data: dict, t: float) -> dict:
    """`data` minus every offer whose own end date has passed.

    The list is cached for CACHE_TTL and served STALE for as long as Epic is
    unreachable, so a cached answer can outlive the offers inside it - and the
    Home shelf then offered "until <last week> - claim it"."""
    def alive(card):
        end = _epoch(card.get("end"))
        return end is None or end > t
    return {"now": [c for c in data["now"] if alive(c)],
            "next": [c for c in data["next"] if alive(c)]}


def fetch_epic_free(getter=None, now=time.time,
                    country: str = region.DEFAULT_COUNTRY) -> dict:
    """Cached, fail-soft `{"now": [...], "next": [...]}`. `getter(url)->dict`
    and `now()` are injectable for tests. Offers past their end date are never
    returned, cached or not."""
    t = now()
    hit = region.fresh(_CACHE, country, t, CACHE_TTL)
    if hit is not None:
        return _still_on(hit, t)
    try:
        data = parse_epic_free((getter or _http_get_json)(
            EPIC_FREE_URL.format(cc=country)))
    except Exception:
        old = region.stale(_CACHE, country, None)
        if old is None:
            return {"now": [], "next": []}
        return _still_on(old, t)
    region.put(_CACHE, country, t, data)
    return _still_on(data, t)
