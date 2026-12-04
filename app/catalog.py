"""Game Pass (PC) catalog browser — discovery only. Microsoft has no official
public API, so this hits the community-known sigls + displaycatalog endpoints
(the same approach the GOG Galaxy plugin uses). **Fail-soft + injectable**, like
the account connectors / store_meta: parsing is fixture-tested, and the live
endpoints are best-effort — an empty list (honest empty state) if MS changes
them. We never sell/download; a title can be added to the wishlist or installed
via the existing Xbox deep link.
"""
from __future__ import annotations

import json
import time
from urllib.request import Request, urlopen

# "PC Game Pass" collection (community-known GUID; tunable if MS changes it).
PC_GAMEPASS_ID = "fdd9e2a7-0fee-49f6-ad69-4354098401ff"
# The MARKET follows the region (app/region.py): titles differ by country.
_SIGLS = "https://catalog.gamepass.com/sigls/v2?id={id}&language=en-us&market={market}"
_DETAILS = ("https://displaycatalog.mp.microsoft.com/v7.0/products"
            "?bigIds={ids}&market={market}&languages=en-us&MS-CV=x")
CACHE_TTL = 12 * 3600
# After a failed fetch, leave the hosts alone this long: every page view re-paid
# two 10 s timeouts for as long as Microsoft's endpoints were down. A stamp of
# its own - the failure is never stored as the catalogue.
FAIL_COOLDOWN = 5 * 60
_CACHE: dict = {"at": 0.0, "data": None, "down_until": 0.0, "market": None}


def reset_cache() -> None:
    _CACHE["at"] = 0.0
    _CACHE["data"] = None
    _CACHE["down_until"] = 0.0
    _CACHE["market"] = None


def _get(url: str) -> dict | list:
    req = Request(url, headers={"User-Agent": "UniversalLibrary/1.0"})
    with urlopen(req, timeout=10) as resp:  # noqa: S310 (fixed https hosts)
        return json.loads(resp.read().decode("utf-8"))


def parse_catalog(details_json: dict, limit: int = 80) -> list[dict]:
    """Normalise a displaycatalog products response into discovery cards."""
    out = []
    for p in (details_json or {}).get("Products", []):
        pid = p.get("ProductId")
        loc = (p.get("LocalizedProperties") or [{}])[0]
        title = loc.get("ProductTitle")
        if not (pid and title):
            continue
        poster = None
        for img in loc.get("Images", []):
            if img.get("ImagePurpose") in ("Poster", "BoxArt", "SuperHeroArt") \
                    and img.get("Uri"):
                poster = img["Uri"]
                break
        if poster and poster.startswith("//"):
            poster = "https:" + poster
        out.append({"title": title, "cover": poster,
                    "store_url": f"https://www.xbox.com/games/store/_/{pid}"})
        if len(out) >= limit:
            break
    return out


def fetch_gamepass_catalog(getter=None, now=time.time, market="DE") -> list[dict]:
    """Cached, fail-soft PC Game Pass catalog for one market (a country code
    from app/region.py). `getter(url)` + `now()` injectable. One slot, keyed by
    the market: a switch is a miss, never the other country's list."""
    t = now()
    market = (market or "DE").upper()
    if _CACHE["market"] != market:
        reset_cache()
        _CACHE["market"] = market
    if _CACHE["data"] is not None and (t - _CACHE["at"]) < CACHE_TTL:
        return _CACHE["data"]
    if t < _CACHE["down_until"]:
        return _CACHE["data"] or []
    g = getter or _get
    try:
        sigls = g(_SIGLS.format(id=PC_GAMEPASS_ID, market=market))
        ids = [e["id"] for e in (sigls or [])
               if isinstance(e, dict) and e.get("id")]
        if not ids:
            _CACHE["down_until"] = t + FAIL_COOLDOWN
            return _CACHE["data"] or []
        details = g(_DETAILS.format(ids=",".join(ids[:200]), market=market))
        catalog = parse_catalog(details)
    except Exception:
        _CACHE["down_until"] = t + FAIL_COOLDOWN
        return _CACHE["data"] or []
    _CACHE["at"] = t
    _CACHE["data"] = catalog
    return catalog
