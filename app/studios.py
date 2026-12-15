"""Studios the user loves.

The followed list is seeded ONCE from the developers of the user's top-played,
IGDB-matched games (their taste, projected forward) and stored in settings
`followed_studios` — `None` means "never seeded", `[]` means "the user removed
them all, leave it". Upcoming releases + per-studio pages ride three thin
IGDBClient methods; both are module-cached and fail-soft.
"""
from __future__ import annotations

import logging
import time
from sqlite3 import Connection

from app.db import games_repo

logger = logging.getLogger(__name__)

SEED_FROM_TOP = 8
CACHE_TTL = 12 * 3600
# After a failed fetch, leave the host alone this long. Not remembered as an
# answer - `_DOWN` is a stamp of its own and `_CACHE` is never written - but
# without it every page view re-paid a 10-20 s timeout for as long as the host
# was down.
FAIL_COOLDOWN = 5 * 60
_CACHE: dict = {}          # key -> {"at": ts, "data": ...}
_DOWN: dict = {}           # key -> time before which we do not ask again


def _now() -> float:
    return time.time()


def reset_cache() -> None:
    _CACHE.clear()
    _DOWN.clear()


def followed(conn: Connection, settings: dict, save,
             *, igdb_factory) -> list[dict]:
    """The followed-studios list, seeding it on first use. `save(patch)`
    persists the seeded list (routes pass a settings-writing lambda)."""
    current = settings.get("followed_studios")
    if current is not None:
        return current
    try:
        igdb = igdb_factory() if igdb_factory else None
        if igdb is None:
            return []                      # keyless — try again later
        # ranked by the hours the Stats deck counts — THE definition,
        # games_repo.effective_playtime, not a SQL copy of it (the copy here
        # knew orbit and the account, and would never have learnt imports)
        played = sorted((dict(r) for r in conn.execute(
            f"SELECT igdb_id, {games_repo.PLAYTIME_SQL} FROM games"
            " WHERE igdb_id IS NOT NULL AND hidden=0")),
            key=games_repo.effective_playtime, reverse=True)
        ids = [r["igdb_id"] for r in played[:SEED_FROM_TOP]]
        if not ids:
            return []
        seeded = igdb.developers_for(ids)[:SEED_FROM_TOP]
        save({"followed_studios": seeded})
        return seeded
    except Exception:
        logger.exception("studio seed failed")
        return []


def unfollow(settings: dict, save, company_id: int) -> list[dict]:
    kept = [s for s in settings.get("followed_studios") or []
            if s.get("id") != company_id]
    save({"followed_studios": kept})
    return kept


def _cached(key, fetch):
    hit = _CACHE.get(key)
    t = _now()
    if hit and (t - hit["at"]) < CACHE_TTL:
        return hit["data"]
    stale = hit["data"] if hit else []        # an old answer beats none
    if _DOWN.get(key, 0) > t:
        return stale
    try:
        data = fetch()
    except Exception as exc:
        logger.warning("studio fetch failed for %s: %s", key, exc)
        _DOWN[key] = t + FAIL_COOLDOWN
        return stale
    _DOWN.pop(key, None)
    _CACHE[key] = {"at": t, "data": data}
    return data


def upcoming(igdb_factory, company_ids) -> list[dict]:
    ids = tuple(sorted(int(i) for i in company_ids or []))
    if not ids:
        return []
    try:
        igdb = igdb_factory() if igdb_factory else None
    except Exception:
        logger.exception("igdb factory failed")
        return []
    if igdb is None:
        return []
    return _cached(("up", ids), lambda: igdb.upcoming_by_companies(
        ids, now_ts=time.time()))


def studio_games(igdb_factory, company_id: int) -> list[dict]:
    try:
        igdb = igdb_factory() if igdb_factory else None
    except Exception:
        logger.exception("igdb factory failed")
        return []
    if igdb is None:
        return []
    return _cached(("games", int(company_id)),
                   lambda: igdb.games_by_company(int(company_id)))
