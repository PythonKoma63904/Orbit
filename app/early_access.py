"""Out of Early Access — the day to come back.

Some games the user has played are still in Early Access (Sample Quest,
Lost Isle 2…). orbit remembers which, from Steam's own store answer — the
`appdetails` genre with id 70, "Early Access" — and notices the day one of them
answers "not any more": a quiet line in the bell (never a pop-up, app.js skips
the kind) and the game in Home's banner for a week (`early-access-derive.js`).

It rides the scan cycle (ScanScheduler), so it waits while a game is played
(`hold` before every request) and costs nothing between cycles:

  * a game Steam lists as Early Access is asked again once a day
    (RECHECK_HOURS after its last ANSWER — the scan runs every few hours);
  * a game orbit has never had an answer for is asked FIRST_PASS at a time, so
    a 300-game library is learnt over a few cycles rather than in one burst
    against Steam's ~200-requests-per-5-minutes budget;
  * a game Steam says is NOT Early Access is never asked again — a released
    game does not go back.

**A failed check is never remembered as an answer.** A request that
raises, a reply that is not JSON, a reply without this appid — nothing is
written, not even the time, and the pass stops (one failure is almost always
the connection, and asking 59 more times proves it 59 more times). Only a reply
that really carries Steam's genre list can move `early_access`, so an empty or
half reply can never flip a game to "left Early Access".
"""
from __future__ import annotations

import logging
import time
from datetime import datetime, timedelta, timezone
from sqlite3 import Connection

from app import notices

logger = logging.getLogger(__name__)

EA_GENRE_ID = "70"        # Steam's "Early Access" genre (ids are strings there)
RECHECK_HOURS = 20        # "once a day" on a scan cycle that runs every few hours
UNKNOWN_RETRY_DAYS = 7    # Steam answered without a genre list: ask again weekly
FIRST_PASS = 60           # never-answered games asked per cycle
PACE_SECS = 1.6           # between requests — Steam allows ~200 per 5 minutes
KIND = "early_access"     # the notice kind (bell group, never a toast)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def parse(payload, appid) -> tuple[bool, bool | None]:
    """(answered, early_access) for one appdetails reply.

    `answered` is False when this is not Steam's answer at all (no reply, the
    wrong shape, no entry for this appid) — the caller writes nothing. When
    Steam DID answer, `early_access` is True/False only if the reply carries the
    genre list, and None when it does not (`success: false` for a delisted or
    region-locked app, or a page with no genres) — an answer, but not about
    Early Access, so it moves nothing."""
    if not isinstance(payload, dict):
        return False, None
    entry = payload.get(str(appid))
    if not isinstance(entry, dict) or "success" not in entry:
        return False, None
    if entry.get("success") is not True:
        return True, None
    data = entry.get("data")
    genres = data.get("genres") if isinstance(data, dict) else None
    if not isinstance(genres, list):
        return True, None
    ids = {str(g.get("id")) for g in genres if isinstance(g, dict)}
    return True, EA_GENRE_ID in ids


# Owned or played, on Steam, and not hidden — hidden means "not this one".
_POOL = ("provider = 'steam' AND provider_game_id GLOB '[0-9]*' AND hidden = 0"
         " AND (owned = 1 OR COALESCE(total_playtime_secs, 0) > 0"
         "      OR COALESCE(account_playtime_secs, 0) > 0"
         "      OR last_played_at IS NOT NULL)")


def due(conn: Connection, now: datetime, *, first_pass: int = FIRST_PASS) -> list[dict]:
    """The rows to ask Steam about this cycle: every Early Access game whose
    last answer is a day old, then up to `first_pass` never-answered ones."""
    stamp = lambda d: d.isoformat(timespec="seconds")       # noqa: E731
    recheck = stamp(now - timedelta(hours=RECHECK_HOURS))
    retry = stamp(now - timedelta(days=UNKNOWN_RETRY_DAYS))
    cols = "id, title, provider_game_id, cover_path, early_access"
    ea = conn.execute(
        f"SELECT {cols} FROM games WHERE {_POOL} AND early_access = 1"
        " AND (early_access_checked_at IS NULL OR early_access_checked_at < ?)"
        " ORDER BY id", (recheck,)).fetchall()
    fresh = conn.execute(
        f"SELECT {cols} FROM games WHERE {_POOL} AND early_access IS NULL"
        " AND (early_access_checked_at IS NULL OR early_access_checked_at < ?)"
        " ORDER BY early_access_checked_at IS NOT NULL, id LIMIT ?",
        (retry, first_pass)).fetchall()
    return [dict(r) for r in ea] + [dict(r) for r in fresh]


def _image(cover_path) -> str | None:
    """A notice image is painted as-is (`<img src>`) — the small resize the
    bell draws, not the 600x900 original."""
    if not cover_path:
        return None
    s = str(cover_path)
    return s if s.startswith("http") else "/media/thumb/96/" + s.lstrip("/")


def check(conn: Connection, *, fetch, now=_now, hold=None, pause=time.sleep,
          first_pass: int = FIRST_PASS) -> dict:
    """Ask Steam about every row that is due; returns counts.

    `fetch(appid)` is store_meta's appdetails getter (injected — tests never
    reach the network). `hold()` runs before each request: the scan cycle's
    wait-out-the-game. Every row is committed on its own, and nothing is held
    open across a request (the SELECT above takes no write lock)."""
    rows = due(conn, now(), first_pass=first_pass)
    out = {"asked": 0, "early_access": 0, "left": []}
    for i, r in enumerate(rows):
        if hold is not None:
            hold()
        if i:
            pause(PACE_SECS)
        try:
            payload = fetch(r["provider_game_id"])
        except Exception:
            logger.warning("Early Access check: Steam did not answer for %s"
                           " — stopping this pass, nothing remembered", r["title"])
            break
        answered, verdict = parse(payload, r["provider_game_id"])
        if not answered:
            logger.warning("Early Access check: no usable reply for %s — "
                           "stopping this pass, nothing remembered", r["title"])
            break
        out["asked"] += 1
        at = now().isoformat(timespec="seconds")
        if verdict is None:
            conn.execute("UPDATE games SET early_access_checked_at = ? WHERE id = ?",
                         (at, r["id"]))
            conn.commit()
            continue
        left = r["early_access"] == 1 and verdict is False
        conn.execute(
            "UPDATE games SET early_access = ?, early_access_checked_at = ?"
            + (", left_early_access_at = ?" if left else "") + " WHERE id = ?",
            (int(verdict), at, *((at,) if left else ()), r["id"]))
        conn.commit()
        out["early_access"] += verdict
        if left:
            out["left"].append(r["id"])
            notices.add(conn, KIND, str(r["id"]),
                        title=f"{r['title']} is out of Early Access",
                        body="The full release is out — a good day to come back",
                        url=f"#/game/{r['id']}", image=_image(r["cover_path"]),
                        at=at)
    return out
