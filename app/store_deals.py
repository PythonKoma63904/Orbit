"""Store deals/sales for the Home page (a discovery widget).

We never sell or download anything — this just surfaces public Steam store
specials so the Home screen can show "On sale now", like Steam's own front
page. Fully fail-soft: any network/parse problem yields an empty (or last
known) list so Home never breaks offline.
"""
from __future__ import annotations

import json
import time
from urllib.request import Request, urlopen

from app import region
from app.store_errors import StoreUnreachable

# English + the chosen country's currency (cc=): matches the Store page so Home
# isn't the app's one dollar surface (2026-07-03 additions round).
# l=en keeps field names/labels deterministic.
STEAM_FEATURED = "https://store.steampowered.com/api/featuredcategories?cc={cc}&l=en"
CACHE_TTL = 6 * 3600  # specials change slowly; don't hammer Steam

_CACHE: dict = {"at": 0.0, "data": None, "region": None}
_FREE_CACHE: dict = {"at": 0.0, "data": None, "region": None}


def reset_cache() -> None:
    """Test hook — forget the in-memory caches."""
    for slot in (_CACHE, _FREE_CACHE):
        slot["at"], slot["data"], slot["region"] = 0.0, None, None


def _http_get_json(url: str, timeout: int = 8) -> dict:
    req = Request(url, headers={"User-Agent": "UniversalLibrary/1.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https host)
        return json.loads(resp.read().decode("utf-8"))


def _card(it: dict, currency: str = "EUR") -> dict:
    appid = it.get("id")
    return {
        "appid": appid,
        "name": it.get("name"),
        "discount_percent": it.get("discount_percent") or 0,
        "final_price": it.get("final_price"),
        "original_price": it.get("original_price"),
        "currency": it.get("currency") or currency,
        "image": it.get("large_capsule_image") or it.get("header_image"),
        "store_url": f"https://store.steampowered.com/app/{appid}/",
    }


def parse_deals(payload: dict, limit: int = 60,
                currency: str = "EUR") -> list[dict]:
    """More sale items (P3): the front-page `specials`, PLUS any *discounted*
    titles from `top_sellers` / `new_releases` — all from the same keyless
    featuredcategories endpoint, de-duped by appid."""
    out, seen = [], set()
    for cat in ("specials", "top_sellers", "new_releases"):
        items = ((payload or {}).get(cat) or {}).get("items") or []
        for it in items:
            appid = it.get("id")
            if not appid or appid in seen:
                continue
            # specials are all on sale; from the other categories only keep discounts
            if cat != "specials" and not (it.get("discount_percent") or 0):
                continue
            seen.add(appid)
            out.append(_card(it, currency))
            if len(out) >= limit:
                return out
    return out


def fetch_steam_deals(getter=None, now=time.time,
                      country: str = region.DEFAULT_COUNTRY) -> list[dict]:
    """Cached, fail-soft list of Steam specials. `getter(url) -> dict` and
    `now()` are injectable for tests."""
    t = now()
    hit = region.fresh(_CACHE, country, t, CACHE_TTL)
    if hit is not None:
        return hit
    try:
        payload = (getter or _http_get_json)(STEAM_FEATURED.format(cc=country.lower()))
        deals = parse_deals(payload, currency=region.currency_for(country))
    except Exception:
        # offline / bad response: serve the last good data if we have it,
        # else an empty list — and DON'T refresh the timestamp (retry sooner).
        return region.stale(_CACHE, country, [])
    region.put(_CACHE, country, t, deals)
    return deals


def free_to_keep(payload: dict) -> list[dict]:
    """Steam games that are *free to keep* right now (a 100%-off special, i.e.
    final_price 0) — for the "Free to grab" section. Not free-to-play."""
    items = ((payload or {}).get("specials") or {}).get("items") or []
    out, seen = [], set()
    for it in items:
        appid = it.get("id")
        if not appid or appid in seen:
            continue
        if (it.get("discount_percent") or 0) < 100 and it.get("final_price") != 0:
            continue
        seen.add(appid)
        out.append({
            "title": it.get("name"),
            "image": it.get("large_capsule_image") or it.get("header_image"),
            "was": None,
            "start": None,
            "end": None,
            "store_url": f"https://store.steampowered.com/app/{appid}/",
            "source": "steam",
        })
    return out


def fetch_steam_free(getter=None, now=time.time,
                     country: str = region.DEFAULT_COUNTRY) -> list[dict]:
    """Cached list of Steam free-to-keep specials (own cache slot so it never
    disturbs the deals cache). Serves the last good list when the store goes
    away; with nothing older it raises `StoreUnreachable` so the Free tab can say
    the store was unreachable instead of "nothing free" (audit V2-10)."""
    t = now()
    hit = region.fresh(_FREE_CACHE, country, t, CACHE_TTL)
    if hit is not None:
        return hit
    try:
        data = free_to_keep((getter or _http_get_json)(
            STEAM_FEATURED.format(cc=country.lower())))
    except Exception as exc:
        old = region.stale(_FREE_CACHE, country, None)
        if old is not None:
            return old
        raise StoreUnreachable("Steam's specials did not answer") from exc
    region.put(_FREE_CACHE, country, t, data)
    return data
