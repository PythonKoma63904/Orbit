"""GOG free-to-keep giveaway (best-effort) for the "Free to grab" section.

GOG runs occasional giveaways with no official API, so we read the giveaway
banner off the homepage. Almost always there is none -> []. Fully fail-soft.
"""
from __future__ import annotations

import re
import time
from html import unescape
from urllib.request import Request, urlopen

GOG_HOME = "https://www.gog.com/en"
CACHE_TTL = 3 * 3600
_CACHE: dict = {"at": 0.0, "data": None}

_HREF_RE = re.compile(
    r'giveaway-banner__button"[^>]*href="(?P<url>https://www\.gog\.com/[^"]+)"', re.I)
_TITLE_RE = re.compile(r'giveaway-banner__title"[^>]*>(?P<title>[^<]+)<', re.I)
_SLUG_RE = re.compile(r"/game/(?P<slug>[a-z0-9_-]+)", re.I)


def reset_cache() -> None:
    _CACHE["at"] = 0.0
    _CACHE["data"] = None


def _http_get_text(url: str, timeout: int = 8) -> str:
    req = Request(url, headers={"User-Agent": "Mozilla/5.0"})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return resp.read().decode("utf-8", "replace")


def _title_from_url(url: str) -> str | None:
    """"Some Cool Game" from .../game/some_cool_game - the page IS the game."""
    m = _SLUG_RE.search(url or "")
    words = re.split(r"[_-]+", m.group("slug")) if m else []
    return " ".join(w.capitalize() for w in words if w) or None


def parse_gog_giveaway(html: str) -> list[dict]:
    """1-item list if a giveaway banner is present, else [].

    The title comes from the banner when its markup matches; when it does not,
    from the store page's own slug - NOT a fixed "Free on GOG", which named every
    giveaway the regex missed the same thing (and let them share one notice)."""
    if "giveaway" not in (html or "").lower():
        return []
    href = _HREF_RE.search(html)
    if not href:
        return []
    title = _TITLE_RE.search(html)
    return [{
        "title": (unescape(title.group("title").strip()) if title else
                  _title_from_url(href.group("url")) or "Free on GOG"),
        "image": None,
        "was": None,
        "start": None,
        "end": None,
        "store_url": href.group("url"),
        "source": "gog",
    }]


def fetch_gog_giveaway(getter=None, now=time.time) -> list[dict]:
    t = now()
    if _CACHE["data"] is not None and (t - _CACHE["at"]) < CACHE_TTL:
        return _CACHE["data"]
    try:
        data = parse_gog_giveaway((getter or _http_get_text)(GOG_HOME))
    except Exception:
        return _CACHE["data"] or []
    _CACHE["at"] = t
    _CACHE["data"] = data
    return data
