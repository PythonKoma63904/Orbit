"""Steam 'popular coming soon' for the Store page, enriched with genres so the
frontend can rank by the user's taste. Discovery only, fail-soft + cached
(mirrors store_deals.py)."""
from __future__ import annotations

import json
import re
import time
from urllib.request import Request, urlopen

from app import region
from app.store_errors import StoreUnreachable

COMING_URL = ("https://store.steampowered.com/search/"
              "?filter=popularcomingsoon&os=win&ndl=1&cc={cc}&l=en")
DETAILS_URL = "https://store.steampowered.com/api/appdetails?appids={appid}&l=en&cc={cc}"
CACHE_TTL = 6 * 3600
BUDGET_SECS = 15            # one request handler's time for the detail calls
_LIMIT = 15
_APPID_RE = re.compile(r'data-ds-appid="(\d+)"')
_CACHE: dict = {"at": 0.0, "data": None, "region": None}


def reset_cache() -> None:
    _CACHE["at"] = 0.0
    _CACHE["data"] = None
    _CACHE["region"] = None


def _http_get_text(url: str, timeout: int = 8) -> str:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("utf-8", "replace")


def _http_get_json(url: str, timeout: int = 8) -> dict:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def _default_details(appid, country: str = region.DEFAULT_COUNTRY):
    return _http_get_json(DETAILS_URL.format(appid=appid, cc=country.lower()))


def parse_appids(html: str, limit: int = _LIMIT) -> list[str]:
    out, seen = [], set()
    for m in _APPID_RE.finditer(html or ""):
        a = m.group(1)
        if a in seen:
            continue
        seen.add(a)
        out.append(a)
        if len(out) >= limit:
            break
    return out


def parse_card(payload: dict, appid) -> dict | None:
    entry = (payload or {}).get(str(appid)) or {}
    if not entry.get("success"):
        return None
    d = entry.get("data") or {}
    if d.get("type") != "game":
        return None
    return {
        "appid": int(appid),
        "name": d.get("name"),
        "image": d.get("header_image"),
        "genres": [g["description"] for g in (d.get("genres") or [])
                   if g.get("description")],
        "release_date": (d.get("release_date") or {}).get("date"),
        "store_url": f"https://store.steampowered.com/app/{appid}/",
    }


def fetch_coming_soon(html_getter=None, details_get=None, now=time.time,
                      limit=_LIMIT, clock=time.monotonic,
                      budget=BUDGET_SECS,
                      country: str = region.DEFAULT_COUNTRY) -> list[dict]:
    """Cached list of enriched coming-soon games. `html_getter(url)` and
    `details_get(appid)` are injectable for tests.

    Only a COMPLETE answer is cached for six hours. One rate-limited detail call
    used to leave a short list cached until the afternoon, and every detail call
    failing cached `[]` from a page that had fifteen games on it. A cut-short
    answer (a failed call, the request's time spent, nothing usable) is returned
    for this request - or the older cached list if that is longer - and the next
    request asks again.

    And it never answers "no games" for a store it could not ask (audit V2-10):
    when the store did not answer — or every details call failed — and there is
    NOTHING older to serve, it raises `StoreUnreachable`, which the route turns
    into `unavailable: true` so the Store words it as "couldn't reach the store".
    """
    t = now()
    hit = region.fresh(_CACHE, country, t, CACHE_TTL)
    if hit is not None:
        return hit
    try:
        appids = parse_appids((html_getter or _http_get_text)(
            COMING_URL.format(cc=country.lower())), limit)
        get = details_get or (lambda a: _default_details(a, country))
        deadline = clock() + budget
        cards, complete = [], True
        for a in appids:
            if clock() >= deadline:
                complete = False
                break
            try:
                card = parse_card(get(a), a)
            except Exception:
                complete = False
                continue
            if card and card["name"]:
                cards.append(card)
    except Exception as exc:
        old = region.stale(_CACHE, country, None)
        if old:
            return old
        raise StoreUnreachable("Steam's coming-soon list did not answer") from exc
    if not complete or not cards:
        stale = region.stale(_CACHE, country, None) or []
        if not cards and not complete and not stale:
            # the page answered but nothing could be read from it: that is not
            # "no upcoming games" (it is not cached either way)
            raise StoreUnreachable("none of Steam's game details answered")
        return cards if len(cards) >= len(stale) else stale
    region.put(_CACHE, country, t, cards)
    return cards
