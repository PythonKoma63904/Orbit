"""PCGamingWiki lookup (wave 5, additions round 2).

One cargo query resolves a game's wiki page — by Steam appid when we have
one (exact), else by title. The card only promises what this reliably
gives: the page exists + its URL (save locations, tweaks and fixes live in
page wikitext, not cargo — so orbit links instead of pretending).
Fail-soft: any error → None. Controller-support backfill via PCGW stays
deferred (no clean cargo field).
"""
from __future__ import annotations

import json
import logging
import time
from urllib.parse import quote
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

API = "https://www.pcgamingwiki.com/w/api.php"
CACHE_TTL = 24 * 3600
_CACHE: dict = {}


def reset_cache() -> None:
    _CACHE.clear()


def _get_json(url: str, timeout: int = 10) -> dict:
    req = Request(url, headers={"User-Agent": "orbit/1.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def parse_page(payload) -> str | None:
    rows = (payload or {}).get("cargoquery") or []
    return (rows[0].get("title") or {}).get("Page") if rows else None


def page_for(*, appid=None, title=None, get=None, now=time.time):
    """{page, url} for a game's PCGW page, or None. Cached per lookup key."""
    key = ("appid", str(appid)) if appid else ("title", (title or "").strip())
    if not key[1]:
        return None
    hit = _CACHE.get(key)
    t = now()
    if hit and (t - hit["at"]) < CACHE_TTL:
        return hit["data"]
    fetch = get or _get_json
    try:
        if appid:
            where = quote(f'Infobox_game.Steam_AppID HOLDS "{appid}"')
        else:
            safe = (title or "").replace('"', "")
            where = quote(f'Infobox_game._pageName = "{safe}"')
        page = parse_page(fetch(
            f"{API}?action=cargoquery&tables=Infobox_game"
            f"&fields=Infobox_game._pageName%3DPage&where={where}&format=json"))
        data = ({"page": page,
                 "url": "https://www.pcgamingwiki.com/wiki/"
                        + quote(page.replace(" ", "_"))}
                if page else None)
    except Exception:
        logger.exception("pcgw lookup failed")
        return None
    _CACHE[key] = {"at": t, "data": data}
    return data
