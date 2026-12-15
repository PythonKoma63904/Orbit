"""DLC deals for games the user already owns.

Source: the IGDB DLC lists already stored on game rows (`games.dlcs`).
Pricing: ITAD name-search per DLC (per-name id cache) + ONE batched prices
call; only on-sale entries surface. Capped at the DLCs of the most-played
games so a big library stays cheap. Fail-soft: keyless / any error → [].

**A failure is not an answer.** The callers hand in `search` and `prices` that
RAISE when ITAD does not answer (`price_compare(..., strict=True)`) and return
None / {} only when ITAD answered "nothing". That difference is what is
remembered: a definitive "ITAD has never heard of this DLC" is kept for
MISS_TTL (a found id for good — an ITAD id never changes), a hiccup is kept
for nothing, and a deals list built from a hiccup (a name that could not be
looked up, a price call that failed, the request's time spent) is returned but
never cached. Before this, an outage was cached as "no such DLC" for the life
of the process and as "no deals" for six hours.

# ponytail: name-search per DLC, cap 60 — a persistent itad-id cache table
# only if this measurably annoys.
"""
from __future__ import annotations

import json
import logging
import time
from sqlite3 import Connection

from app import region
from app.db import games_repo

logger = logging.getLogger(__name__)

CAP = 60
CACHE_TTL = 6 * 3600
MISS_TTL = 6 * 3600                   # how long "ITAD does not know it" is believed
BUDGET_SECS = 12                      # one request handler's time for name searches
_IDS: dict = {}                       # dlc name -> (itad id | None, asked at)
_CACHE: dict = {"at": 0.0, "data": None, "region": None}


def reset_cache() -> None:
    _IDS.clear()
    _CACHE["at"] = 0.0
    _CACHE["data"] = None
    _CACHE["region"] = None


def gather_dlc_names(conn: Connection, cap: int = CAP) -> list[tuple]:
    """[(dlc name, cover_url, owning game title)] from owned, non-hidden
    games — most-played first, capped."""
    out = []
    # most-played by THE definition (games_repo.effective_playtime) — it
    # ordered by the account's number alone, so a game the user played through orbit
    # or on Xbox ranked as never played (the studio seed's S-1, again)
    rows = sorted((dict(r) for r in conn.execute(
        f"SELECT id, title, dlcs, {games_repo.PLAYTIME_SQL} FROM games"
        " WHERE hidden = 0 AND dlcs IS NOT NULL AND dlcs != '[]'")),
        key=lambda g: (-games_repo.effective_playtime(g), g["id"]))
    for r in rows:
        try:
            dlcs = json.loads(r["dlcs"])
        except Exception:
            continue
        for d in dlcs:
            if d.get("name"):
                out.append((d["name"], d.get("cover_url"), r["title"]))
            if len(out) >= cap:
                return out
    return out


def _resolve_ids(names, search, t, clock, deadline):
    """({name: itad id} for the names that have one, complete?).

    `complete` is False when any name could not be settled — the search raised
    (ITAD did not answer) or the request's time ran out. Those names are left
    alone, so the next request asks about them again."""
    ids, complete = {}, True
    for name in names:
        hit = _IDS.get(name)
        if hit is not None and (hit[0] or (t - hit[1]) < MISS_TTL):
            gid = hit[0]
        elif clock() >= deadline:
            complete = False
            continue
        else:
            try:
                gid = search(name) or None
            except Exception as exc:
                logger.warning("ITAD search failed for %r: %s", name, exc)
                complete = False
                continue
            _IDS[name] = (gid, t)
        if gid:
            ids[name] = gid
    return ids, complete


def prices_for_names(names: list[str], *, key: str, search, prices,
                     now=time.time, clock=time.monotonic,
                     budget: float = BUDGET_SECS) -> dict:
    """Best current price per DLC name → {name: {cents, cut, shop, url}}
    (game-page price chips). Shares the per-name id
    cache with deals_for; unlike deals_for it keeps non-sale prices too.
    Fail-soft {}."""
    if not key or not names:
        return {}
    try:
        ids, _ = _resolve_ids(names, search, now(), clock, clock() + budget)
        wanted = {gid: n for n, gid in ids.items()}
        offers = (prices(list(wanted)) or {}) if wanted else {}
        out = {}
        for itad_id, offer in offers.items():
            if itad_id not in wanted or not offer or offer.get("amount") is None:
                continue
            out[wanted[itad_id]] = {
                "cents": round(offer["amount"] * 100),
                "cut": offer.get("cut") or 0,
                "shop": offer.get("shop"), "url": offer.get("url")}
        return out
    except Exception:
        logger.exception("dlc prices failed")
        return {}


def deals_for(conn: Connection, *, key: str, search, prices,
              now=time.time, clock=time.monotonic,
              budget: float = BUDGET_SECS,
              country: str = region.DEFAULT_COUNTRY) -> list[dict]:
    """On-sale DLC of owned games → [{name, game, cover, cents,
    regular_cents, cut, shop, url}]. Cached CACHE_TTL — but only a COMPLETE
    answer is cached; fail-soft []."""
    if not key:
        return []
    t = now()
    hit = region.fresh(_CACHE, country, t, CACHE_TTL)
    if hit is not None:
        return hit
    try:
        names = gather_dlc_names(conn)
        ids, complete = _resolve_ids([n for n, _, _ in names], search, t,
                                     clock, clock() + budget)
        wanted = {ids[n]: (n, cover, game) for n, cover, game in names
                  if n in ids}
        offers = (prices(list(wanted)) or {}) if wanted else {}
        out = []
        for itad_id, offer in offers.items():
            if itad_id not in wanted or not offer or not offer.get("cut"):
                continue
            name, cover, game = wanted[itad_id]
            reg = offer.get("regular")
            out.append({"name": name, "game": game, "cover": cover,
                        "cents": round(offer["amount"] * 100),
                        "regular_cents": round(reg * 100) if reg else None,
                        "cut": offer["cut"], "shop": offer.get("shop"),
                        "url": offer.get("url")})
        out.sort(key=lambda d: -d["cut"])
    except Exception:
        logger.exception("dlc deals failed")
        return []
    if complete:
        region.put(_CACHE, country, t, out)
    return out
