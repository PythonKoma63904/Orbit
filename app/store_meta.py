"""Live Steam store extras for the game page (a discovery widget).

Keyless public endpoints — current player count, the review summary, Metacritic,
DLC and Steam-style screenshots for a Steam appid. Fully fail-soft and cached
per appid, so opening a game page never blocks and never breaks offline. Steam
only; non-Steam games get no live data (their page just hides these blocks).
Mirrors store_deals.py.
"""
from __future__ import annotations

import json
import time
from urllib.request import Request, urlopen

PLAYERS_URL = ("https://api.steampowered.com/ISteamUserStats/"
               "GetNumberOfCurrentPlayers/v1/?appid={appid}")
# Steam's old store.steampowered.com/appreviews address now answers 302 to the
# front page (HTML). Its replacement is the keyless IUserReviewsService.
REVIEWS_URL = ("https://api.steampowered.com/IUserReviewsService/GetAppReviews/v1/"
               "?appid={appid}&language=all&purchase_type=all&num_per_page=0")
DETAILS_URL = ("https://store.steampowered.com/api/appdetails"
               "?appids={appid}&l=en&cc=us")
MOVIES_URL = ("https://store.steampowered.com/api/appdetails"
              "?appids={appid}&filters=movies")
CACHE_TTL = 30 * 60  # players move; reviews/details barely — 30 min is plenty
TRAILER_TTL = 12 * 60 * 60   # a game's trailer list changes on a patch, not an evening
BUDGET_SECS = 12     # one request handler's time for sequential detail calls

_CACHE: dict = {}


def reset_cache() -> None:
    """Test hook — forget the per-appid cache."""
    _CACHE.clear()


# ---- parsers (pure) -------------------------------------------------------

def parse_players(payload: dict) -> int | None:
    return ((payload or {}).get("response") or {}).get("player_count")


def parse_reviews(payload: dict) -> dict | None:
    """The review summary from GetAppReviews' reply (summary under `response`)."""
    response = (payload or {}).get("response")
    if not isinstance(response, dict):
        return None
    q = response.get("query_summary") or {}
    total = q.get("total_reviews") or 0
    if not total:
        return None
    positive = q.get("total_positive") or 0
    return {
        "desc": q.get("review_score_desc"),
        "total": total,
        "positive": positive,
        "percent": round(positive / total * 100),
    }


def parse_appdetails(payload: dict, appid) -> dict:
    entry = (payload or {}).get(str(appid)) or {}
    if not entry.get("success"):
        return {}
    data = entry.get("data") or {}
    return {
        "metacritic": (data.get("metacritic") or {}).get("score"),
        "recommendations": (data.get("recommendations") or {}).get("total"),
        "screenshots": [s["path_full"] for s in data.get("screenshots") or []
                        if s.get("path_full")],
        "dlc_appids": list(data.get("dlc") or []),
        "release_date": (data.get("release_date") or {}).get("date"),
    }


def parse_trailer(payload: dict, appid) -> dict:
    """A game's main Steam trailer as {hls, thumb}, or {} when it has none.

    Steam serves trailers as HLS/DASH streams from its own CDN (the mp4/webm
    links were retired in 2025), and WebView2 plays HLS natively. They replace
    YouTube embeds, which a fresh WebView with no Google login meets with a
    "Sign in to confirm you're not a bot" wall. The `highlight` movie is the
    one Steam puts first on the store page; failing that, the first one.
    """
    entry = (payload or {}).get(str(appid)) or {}
    movies = [m for m in ((entry.get("data") or {}).get("movies") or [])
              if isinstance(m, dict) and m.get("hls_h264")]
    if not movies:
        return {}
    best = next((m for m in movies if m.get("highlight")), movies[0])
    return {"hls": best["hls_h264"], "thumb": best.get("thumbnail")}


# Steam store category ids that denote controller support.
_CAT_FULL = 28      # "Full controller support"
_CAT_PARTIAL = 18   # "Partial Controller Support"


def parse_controller_support(data: dict) -> str | None:
    """Map one appdetails `data` block to 'full' | 'partial' | 'none'.
    Returns None only when there's no data block to judge from."""
    if not data:
        return None
    field = (data.get("controller_support") or "").lower()
    cats = {c.get("id") for c in (data.get("categories") or [])}
    if field == "full" or _CAT_FULL in cats:
        return "full"
    if field == "partial" or _CAT_PARTIAL in cats:
        return "partial"
    return "none"   # Steam answered but shows no controller category


# ---- fetch (cached, fail-soft) -------------------------------------------

def _http_get_json(url: str, timeout: int = 8) -> dict:
    req = Request(url, headers={"User-Agent": "UniversalLibrary/1.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310 (fixed https hosts)
        return json.loads(resp.read().decode("utf-8"))


def _default_players(appid):
    return _http_get_json(PLAYERS_URL.format(appid=appid))


def _default_reviews(appid):
    # Anything that is not the service's JSON object (an HTML page from a
    # redirect, an empty body, a changed shape) RAISES: _safe turns that into
    # None, so a failed call is never cached as "no reviews".
    payload = _http_get_json(REVIEWS_URL.format(appid=appid))
    if not isinstance(payload, dict) or not isinstance(payload.get("response"), dict):
        raise ValueError("reviews reply has no response object")
    return payload


def _default_details(appid):
    return _http_get_json(DETAILS_URL.format(appid=appid))


def _default_movies(appid):
    return _http_get_json(MOVIES_URL.format(appid=appid))


def appdetails(appid) -> dict:
    """One raw, UNCACHED appdetails reply — raises on any failure. The Early
    Access check (app/early_access.py) reads its genre list, and must be able
    to tell a failed request from an answer, so nothing here swallows one."""
    return _default_details(appid)


def fetch_trailer(appid, *, get=_default_movies, now=time.time) -> dict:
    """{hls, thumb} for a Steam appid, {} when Steam says it has no trailer.

    Cached per appid for TRAILER_TTL — the Home hero and couch mode ask again
    every time a game comes round. Only an ANSWER is cached: a failed request
    (offline, a 429 from Steam's ~200-per-5-minutes budget) returns {} for now
    and asks again next time, never pinning "no trailer" for twelve hours.
    """
    key = f"trailer:{appid}"
    hit = _CACHE.get(key)
    if hit and (now() - hit["at"]) < TRAILER_TTL:
        return hit["data"]
    raw = _safe(get, appid)
    if not isinstance(raw, dict) or str(appid) not in raw:
        return {}
    data = parse_trailer(raw, appid)
    _CACHE[key] = {"at": now(), "data": data}
    return data


def _safe(getter, appid):
    """Run one getter; any failure yields None so the others still answer."""
    try:
        return getter(appid)
    except Exception:
        return None


def parse_dlc_detail(payload: dict, appid) -> dict | None:
    """One DLC appid's basic appdetails -> {appid, name, image, store_url}."""
    entry = (payload or {}).get(str(appid)) or {}
    if not entry.get("success"):
        return None
    data = entry.get("data") or {}
    if not data.get("name"):
        return None
    return {
        "appid": appid,
        "name": data["name"],
        "image": data.get("header_image"),
        "store_url": f"https://store.steampowered.com/app/{appid}/",
    }


def demo_appid(appid, *, get=_default_details, now=time.time):
    """The appid of a game's free demo from its (cached) basic appdetails —
    None when there is none (most games). The 'Try the demo' chip."""
    key = f"demo:{appid}"
    hit = _CACHE.get(key)
    if hit and (now() - hit["at"]) < CACHE_TTL:
        return hit["data"]
    raw = _safe(get, appid)
    entry = (raw or {}).get(str(appid)) or {}
    demos = ((entry.get("data") or {}).get("demos")
             if entry.get("success") else None) or []
    demo = demos[0].get("appid") if demos else None
    # Only an ANSWER is remembered. A failed call used to be cached as "no
    # demo" for half an hour, so one offline moment hid every demo chip.
    if raw is not None:
        _CACHE[key] = {"at": now(), "data": demo}
    return demo


def app_name(appid, *, get=_default_details, now=time.time) -> str | None:
    """A game's display name from its (cached) basic appdetails; fail-soft →
    None. Used by the wishlist import to name Steam wishlist appids."""
    key = f"name:{appid}"
    hit = _CACHE.get(key)
    if hit and (now() - hit["at"]) < CACHE_TTL:
        return hit["data"]
    raw = _safe(get, appid)
    entry = (raw or {}).get(str(appid)) or {}
    name = (entry.get("data") or {}).get("name") if entry.get("success") else None
    if name:
        _CACHE[key] = {"at": now(), "data": name}
    return name


def resolve_dlc(appids, *, get=_default_details, limit=6, now=time.time,
                clock=time.monotonic, budget=BUDGET_SECS) -> list:
    """Resolve a game's DLC appids into showable cards (name + header image),
    one cached basic-appdetails call each (Steam dropped reliable multi-appid
    batches). Fail-soft: an appid that errors is simply skipped; out of time it
    answers with the cards it has."""
    out = []
    deadline = clock() + budget
    for appid in list(appids)[:limit]:
        key = f"dlc:{appid}"
        hit = _CACHE.get(key)
        if hit and (now() - hit["at"]) < CACHE_TTL:
            card = hit["data"]
        else:
            if clock() >= deadline:
                break
            raw = _safe(get, appid)
            card = parse_dlc_detail(raw, appid) if raw else None
            if card:
                _CACHE[key] = {"at": now(), "data": card}
        if card:
            out.append(card)
    return out


def fetch_store_extras(appid, *, players_get=_default_players,
                       reviews_get=_default_reviews,
                       details_get=_default_details, now=time.time) -> dict:
    """Assemble the live extras for a Steam appid. Per-field fail-soft, cached
    per appid for CACHE_TTL. Getters are injectable (tests pass fakes — never
    network)."""
    key = str(appid)
    hit = _CACHE.get(key)
    if hit and (now() - hit["at"]) < CACHE_TTL:
        return hit["data"]

    # Three independent requests: made one after another a slow Steam cost the
    # game page 3 x its 8 s timeout inside one handler. Together it is the
    # slowest of them. (`_safe` already turns a failure into None per field.)
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_players = pool.submit(_safe, players_get, appid)
        f_reviews = pool.submit(_safe, reviews_get, appid)
        f_details = pool.submit(_safe, details_get, appid)
        raw_players = f_players.result()
        raw_reviews = f_reviews.result()
        raw_details = f_details.result()
    details = parse_appdetails(raw_details, appid) if raw_details else {}
    extras = {
        "players": parse_players(raw_players) if raw_players else None,
        "review": parse_reviews(raw_reviews) if raw_reviews else None,
        "metacritic": details.get("metacritic"),
        "recommendations": details.get("recommendations"),
        "screenshots": details.get("screenshots", []),
        "dlc_appids": details.get("dlc_appids", []),
        "release_date": details.get("release_date"),
    }
    # only cache when at least one source answered — a fully-offline fetch
    # should retry soon, not pin empties for the whole TTL.
    if raw_players or raw_reviews or raw_details:
        _CACHE[key] = {"at": now(), "data": extras}
    return extras


def fetch_controller_support(appid, *, get=_default_details, now=time.time):
    """'full' | 'partial' | 'none' for a Steam appid, or None on any failure.
    Cached per appid (reuses the appdetails CACHE_TTL); getter injectable so
    tests never hit the network. Used by the metadata worker to fill the column."""
    key = f"ctrl:{appid}"
    hit = _CACHE.get(key)
    if hit and (now() - hit["at"]) < CACHE_TTL:
        return hit["data"]
    raw = _safe(get, appid)
    if raw is None:
        return None
    entry = (raw or {}).get(str(appid)) or {}
    value = parse_controller_support(entry.get("data")) if entry.get("success") else None
    if value is not None:
        _CACHE[key] = {"at": now(), "data": value}
    return value
