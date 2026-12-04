"""'What changed' — recent Steam news/patch notes for the user's games
(additions round).

Keyless public endpoint (`ISteamNews/GetNewsForApp`), one call per appid,
newest item kept when it's fresh enough. Cached per appid (6 h), fully
fail-soft: any network/parse problem just drops that game from the shelf.
"""
from __future__ import annotations

import html
import json
import re
import time
from urllib.request import Request, urlopen

# feeds=steam_community_announcements keeps it to the DEVELOPERS' own posts —
# without it the payload mixes in third-party RSS noise (SteamDB charts etc.,
# seen live 2026-07-04).
NEWS_URL = ("https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
            "?appid={appid}&count=3&maxlength=400&format=json"
            "&feeds=steam_community_announcements")
# the per-game Updates panel (wave 5) wants a longer tail + fuller bodies
HISTORY_URL = ("https://api.steampowered.com/ISteamNews/GetNewsForApp/v2/"
               "?appid={appid}&count=8&maxlength=800&format=json"
               "&feeds=steam_community_announcements")
CACHE_TTL = 6 * 3600
MAX_AGE_DAYS = 30           # older news isn't "what changed" any more
MAX_APPIDS = 20             # polite cap per refresh
BUDGET_SECS = 15            # one request handler's time for the per-appid calls

_CACHE: dict = {}           # appid(str) -> {"at": monotonic, "item": dict|None}


def reset_cache() -> None:
    _CACHE.clear()


def _http_get_json(url: str, timeout: int = 8) -> dict:
    req = Request(url, headers={"User-Agent": "UniversalLibrary/1.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


def parse_news(payload: dict, *, now=time.time,
               max_age_days: int = MAX_AGE_DAYS):
    """Newest fresh item from one GetNewsForApp payload →
    {headline, url, date, snippet, feed} or None."""
    items = ((payload or {}).get("appnews") or {}).get("newsitems") or []
    fresh = [i for i in items
             if i.get("title") and i.get("date")
             and (now() - i["date"]) <= max_age_days * 86400]
    if not fresh:
        return None
    it = max(fresh, key=lambda i: i["date"])
    return {"headline": it["title"], "url": it.get("url"),
            "date": it["date"],
            "snippet": _clean(it.get("contents") or ""),
            "feed": it.get("feedlabel") or ""}


# Steam announcements embed media as BBCode whose PAYLOAD is not prose:
# `[img]{STEAM_CLAN_IMAGE}/39049601/abc.png[/img]`, `[previewyoutube=ID;full]`.
# Stripping only the tags left the payload sitting in the sentence. The length
# limit (`maxlength=`) can also end the text INSIDE such a block, so an
# unterminated one runs to the end of the string.
_MEDIA_BLOCK = re.compile(
    r"\[(img|previewyoutube|video|youtube|sharedfile|dynamiclink)\b[^\]]*\]"
    r".*?(?:\[/\1\]|$)", re.I | re.S)
_CLAN_TOKEN = re.compile(r"\{STEAM_CLAN_\w*IMAGE\}\S*", re.I)
# ...and it can end the text in the middle of a TAG: "[previewyoutube=abcDE",
# "<img src=\"https://..." with no closing bracket. Only at the very end.
_CUT_TAG = re.compile(r"(?:\[/?[a-zA-Z*][^\]]*|<[a-zA-Z/!][^>]*)$")


def _clean(text: str) -> str:
    """Steam news contents mix HTML and BBCode - strip both for a plain
    snippet (the full formatted notes live behind the item's url). Media blocks
    go first (payload and all), entities are decoded LAST so that an escaped
    "&lt;b&gt;" in the text is never mistaken for a tag."""
    text = _MEDIA_BLOCK.sub(" ", text)
    text = re.sub(r"<[^>]+>", " ", text)            # HTML tags
    text = re.sub(r"\[/?[a-zA-Z*][^\]]*\]", " ", text)  # BBCode tags
    text = _CUT_TAG.sub(" ", text)
    text = _CLAN_TOKEN.sub(" ", text)
    text = html.unescape(text)
    return re.sub(r"\s+", " ", text).strip()


def parse_news_history(payload: dict, count: int = 8) -> list[dict]:
    """Up to `count` recent items from one GetNewsForApp payload, newest
    first — the per-game Updates panel (wave 5). No freshness cutoff (it's
    a history), bodies cleaned like the shelf."""
    items = ((payload or {}).get("appnews") or {}).get("newsitems") or []
    items = [i for i in items if i.get("title") and i.get("date")]
    items.sort(key=lambda i: i["date"], reverse=True)
    return [{"title": i["title"], "date": i["date"], "url": i.get("url"),
             "body": _clean(i.get("contents") or "")[:600]}
            for i in items[:count]]


def news_history(appid, *, get=None, now=time.monotonic,
                 count: int = 8) -> list[dict]:
    """Cached update history for ONE appid; fail-soft []."""
    get = get or _http_get_json
    key = f"hist:{appid}"
    t = now()
    cached = _CACHE.get(key)
    if cached is not None and (t - cached["at"]) < CACHE_TTL:
        return cached["item"]
    try:
        items = parse_news_history(get(HISTORY_URL.format(appid=appid)), count)
    except Exception:
        return []
    _CACHE[key] = {"at": t, "item": items}
    return items


def fetch_news_for(appids, *, get=None, now=time.time,
                   parse=parse_news, clock=time.monotonic,
                   budget=BUDGET_SECS) -> dict:
    """{appid(str): item} for up to MAX_APPIDS appids; per-appid cache + a
    remembered miss (so a quiet game isn't re-asked every render). Out of time
    it answers with what it has; every appid answered so far is cached, so the
    next request carries on rather than starting again."""
    get = get or _http_get_json
    out = {}
    t = time.monotonic()
    deadline = clock() + budget
    for appid in list(appids)[:MAX_APPIDS]:
        key = str(appid)
        cached = _CACHE.get(key)
        if cached is not None and (t - cached["at"]) < CACHE_TTL:
            if cached["item"]:
                out[key] = cached["item"]
            continue
        if clock() >= deadline:
            break
        try:
            item = parse(get(NEWS_URL.format(appid=key)), now=now)
        except Exception:
            continue            # fail-soft: drop this game, no cache poison
        _CACHE[key] = {"at": t, "item": item}
        if item:
            out[key] = item
    return out
