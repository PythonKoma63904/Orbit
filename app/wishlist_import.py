"""One-way Steam + GOG wishlist import (wave 1, additions round 2).

Steam: IWishlistService/GetWishlist with the connector's stored key+steamid.
GOG:   embed.gog.com/user/wishlist.json with the connector's bearer token.
Titles/art: Steam CDN poster by appid; GOG products endpoint. Every fetcher
is injectable and fail-soft; orbit never edits the remote wishlists.
Imported rows land with tier='someday' (by rule — the user promotes what
matters to 'must' by hand).
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from sqlite3 import Connection
from urllib.request import Request, urlopen

logger = logging.getLogger(__name__)

STEAM_API = ("https://api.steampowered.com/IWishlistService/GetWishlist/v1/"
             "?key={key}&steamid={steamid}")
STEAM_POSTER = ("https://cdn.cloudflare.steamstatic.com/steam/apps/"
                "{appid}/library_600x900.jpg")
GOG_WISHLIST = "https://embed.gog.com/user/wishlist.json"
GOG_PRODUCT = "https://api.gog.com/products/{pid}"
STEAM_STORE = "https://store.steampowered.com/app/{appid}/"


def _get_json(url: str, headers: dict | None = None, timeout: int = 30):
    req = Request(url, headers={"User-Agent": "orbit/1.0", **(headers or {})})
    with urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return json.loads(resp.read().decode("utf-8"))


# ---- pure parsers ----------------------------------------------------------

def parse_steam_wishlist(payload) -> list[str]:
    items = ((payload or {}).get("response") or {}).get("items") or []
    return [str(i["appid"]) for i in items if i.get("appid")]


def parse_gog_wishlist(payload) -> list[str]:
    return list(((payload or {}).get("wishlist") or {}).keys())


def parse_gog_product(payload) -> tuple[str | None, str | None, str | None]:
    """(title, cover, store page). The store page is what the wishlist card's
    Open button uses — imported rows used to carry an empty url, so Open
    answered "only http(s) links can be opened" on every one of them."""
    title = (payload or {}).get("title")
    img = ((payload or {}).get("images") or {}).get("logo2x")
    if img and img.startswith("//"):
        img = "https:" + img
    url = ((payload or {}).get("links") or {}).get("product_card")
    if not url and (payload or {}).get("slug"):
        url = f"https://www.gog.com/game/{payload['slug']}"
    return title, img, url


# ---- orchestration ---------------------------------------------------------

def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _known(conn: Connection) -> tuple[set, set, set]:
    """(source,source_id) pairs already wishlisted · loose titles already
    wishlisted or owned · (provider, provider_game_id) pairs owned.

    Titles are compared LOOSELY (`wishlist_repo.loose_title`): a store dresses
    a name up ("ELDEN RING™"), the wishlist and library say "ELDEN RING", and a
    plain lower-cased compare made those two games."""
    from app.db.wishlist_repo import loose_title, owned_keys
    wl = conn.execute("SELECT title, source, source_id FROM wishlist").fetchall()
    pairs = {(r["source"], r["source_id"]) for r in wl if r["source_id"]}
    titles = {loose_title(r["title"]) for r in wl} | owned_keys(conn)
    owned = {(r["provider"], r["provider_game_id"]) for r in conn.execute(
        "SELECT provider, provider_game_id FROM games")}
    return pairs, titles - {""}, owned


def _insert(conn: Connection, title: str, source: str, source_id: str,
            cover_url: str | None, save_cover, url: str | None = None) -> None:
    """Write one row, COMMIT it, and only then fetch its cover.

    The cover download is an HTTP call (and the file is named after the new row
    id, so the row has to exist first). Leaving the insert uncommitted across
    it held the writer lock for the whole import — see `import_wishlists`."""
    cur = conn.execute(
        "INSERT INTO wishlist (title, url, added_at, source, source_id, tier)"
        " VALUES (?, ?, ?, ?, ?, 'someday')",
        (title, url or "", _now(), source, source_id))
    conn.commit()
    if cover_url:
        path = None
        try:
            path = save_cover(cur.lastrowid, cover_url)
        except Exception:
            logger.exception("wishlist cover failed for %r", title)
        if path:
            conn.execute("UPDATE wishlist SET cover_path = ? WHERE id = ?",
                         (path, cur.lastrowid))
            conn.commit()


def import_wishlists(conn: Connection, *, steam_appids, steam_title,
                     gog_ids, gog_product, save_cover) -> dict:
    """Insert unseen wishlist entries from both sides; dedupe by
    (source, source_id) AND by loose title against wishlist + owned games;
    each side fails soft alone. Returns
    {"steam": n, "gog": n, "skipped": n, "unresolved": n}: how many rows each
    side added, how many were already here or already owned, and how many the
    store would not name (rate limit, delisted, region-locked — those are NOT
    "already known" and must not be reported as such).

    **No write lock is held while waiting on a store.** A first import resolves
    hundreds of titles and downloads their covers one after another; every fetch is made
    BEFORE its row is written, and each row is committed on its own, so the
    playtime watcher's `record_session` is never made to wait out
    `busy_timeout` behind a download (it failed "database is locked" after
    5.5 s on a real wishlist). A crash part-way also keeps the rows already
    imported instead of rolling back the lot."""
    from app.db.wishlist_repo import loose_title
    pairs, titles, owned = _known(conn)
    out = {"steam": 0, "gog": 0, "skipped": 0, "unresolved": 0}

    def _side(name, ids_fn, resolve):
        try:
            ids = list(dict.fromkeys(ids_fn()))     # order-keeping dedupe
        except Exception:
            logger.exception("%s wishlist fetch failed", name)
            return
        for sid in ids:
            sid = str(sid)
            if (name, sid) in pairs or (name, sid) in owned:
                out["skipped"] += 1
                continue
            # resolvers may return (title, cover) or (title, cover, store url)
            try:
                title, cover, *rest = resolve(sid)
            except Exception:
                logger.exception("%s wishlist title lookup failed for %s", name, sid)
                title, cover, rest = None, None, []
            if not title:
                # NOT "already known": the lookup failed (rate limit, delisted,
                # region-locked). Counting it as skipped told the user "all N are
                # already here" when in truth nothing could be read.
                out["unresolved"] += 1
                continue
            key = loose_title(title)
            if key in titles:
                out["skipped"] += 1
                continue
            _insert(conn, title, name, sid, cover, save_cover,
                    rest[0] if rest else None)
            titles.add(key)
            pairs.add((name, sid))
            out[name] += 1

    _side("steam", steam_appids,
          lambda a: (steam_title(a), STEAM_POSTER.format(appid=a),
                     STEAM_STORE.format(appid=a)))
    _side("gog", gog_ids, gog_product)
    return out


def run(conn: Connection, *, base) -> dict:
    """Import both wishlists using the stored connections; a side that isn't
    connected is silently skipped (returns 0). Called by the scheduler each
    scan cycle and by POST /api/wishlist/import."""
    from app.sync import connections_repo

    steam = connections_repo.get(base, "steam")
    gog_bearer = None
    try:
        from app.sync.gog_sync import GOGSyncConnector
        g = GOGSyncConnector(base)
        if g.status() == "connected":
            # ponytail: reuse the connector's private token logic — it already
            # handles refresh; a public wrapper for one caller isn't worth it
            gog_bearer = g._access_token()
    except Exception:
        logger.exception("gog bearer unavailable")

    def steam_appids():
        if not steam.get("connected"):
            return []
        return parse_steam_wishlist(_get_json(STEAM_API.format(
            key=steam["api_key"], steamid=steam["steam_id"])))

    def steam_title(appid):
        try:
            from app import store_meta
            return store_meta.app_name(appid)
        except Exception:
            return None

    def gog_ids():
        if not gog_bearer:
            return []
        return parse_gog_wishlist(_get_json(
            GOG_WISHLIST, headers={"Authorization": f"Bearer {gog_bearer}"}))

    def gog_product(pid):
        try:
            return parse_gog_product(_get_json(GOG_PRODUCT.format(pid=pid)))
        except Exception:
            return (None, None)

    def save_cover(item_id, url):
        from app.metadata import media_cache
        suffix = ".png" if url.split("?")[0].endswith(".png") else ".jpg"
        return media_cache.download_single(
            base, f"wishlist/{item_id}{suffix}", url)

    return import_wishlists(conn, steam_appids=steam_appids,
                            steam_title=steam_title, gog_ids=gog_ids,
                            gog_product=gog_product, save_cover=save_cover)
