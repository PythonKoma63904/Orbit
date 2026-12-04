"""Generic one-shot notices (wave 2, additions round 2).

One table, one feed, four checkers of its own: a release day, a store giveaway,
a wishlist game turning free, a bundle with a wishlist game in it. Achievement
unlocks (`achievement_poll`) are filed in the same table through `add()` and
are the fifth `kind`. UNIQUE(kind, ref) in the schema makes every checker
idempotent: an event can only ever produce ONE row, so re-running a check costs
nothing and needs no bookkeeping.

Checkers are pure over injected data; `check_all` wires the real fetchers
and rides the scan cycle (ScanScheduler). The 90 s toast tick in app.js
drains `unseen` via GET /api/notices.

A notice title never starts with an emoji: icons come from icons.js and the
bell derives one from the notice's `kind`.
"""
from __future__ import annotations

import logging
import re
from datetime import date, datetime, timedelta, timezone
from sqlite3 import Connection

from app.db import wishlist_repo

logger = logging.getLogger(__name__)

FRESH_RELEASE_DAYS = 3   # "out today" grace window — never back-catalog

# ---- what the shops are allowed to interrupt the user about -----------------
#
# `display.store_alerts` — "a quieter Store" (w3-free-only). Three answers:
#   "deals"  free games, bundle matches and a price cut of DEAL_CUT% or more
#            (the default, and the widest of the THREE — but not as wide as the
#            app was before this setting existed: a 30% cut used to toast, and
#            now only does on a game with a price the user named. No answer
#            exists for "every discount", so "widest" means widest offered.)
#   "free"   free games only — nothing that still costs money
#   "off"    the shops say nothing at all
#
# It gates the OFFERS-AND-DEALS family and only that family. A release day is
# news about a game, not a shop's offer, and an achievement is orbit's own —
# both stay outside this, which is also how the sidebar bell already groups
# them (app/web/js/notify-bell.js). One function, used by the scan cycle and
# by the price-drop feed, because two copies of "is this worth saying?" is
# exactly how this codebase grows a contradiction.
STORE_ALERT_KINDS = ("freebie", "freenow", "bundle", "drop")
DEAL_CUT = 50            # "deals over 50%", in percent off


def store_alert_allowed(mode, kind, *, cut=0, targeted=False) -> bool:
    """Is this store notice one the user asked to hear about?"""
    if kind not in STORE_ALERT_KINDS:
        return True                     # not a shop's news; not ours to gate
    if mode == "off":
        return False
    if kind in ("freebie", "freenow"):
        return True                     # free is free under both other answers
    if targeted:
        # w3-target-price: a price the user TYPED for that one game is the authority,
        # and a global "which deals" setting is precisely the kind of guess
        # that ruling was written against. "off" above is a different thing —
        # that is the user switching the shops off, not orbit overruling them.
        return True
    if mode == "free":
        return False
    return kind == "bundle" or (cut or 0) >= DEAL_CUT


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# ---- core -------------------------------------------------------------------

def add(conn: Connection, kind: str, ref: str, *, title: str, body: str = "",
        url: str = "", image: str | None = None, notify=None,
        at: str | None = None) -> bool:
    """Insert once, ever. Returns True when the notice is new; fires the
    optional `notify(title, body)` (tray balloon) only then. `at` stamps
    `created_at` for a caller that works to its own (injected) clock."""
    cur = conn.execute(
        "INSERT OR IGNORE INTO notices (kind, ref, title, body, url, image,"
        " created_at) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (kind, str(ref), title, body, url, image, at or _now()))
    conn.commit()
    is_new = cur.rowcount == 1
    if is_new and notify:
        try:
            notify(title, body)
        except Exception:
            logger.exception("notify failed")
    return is_new


def unseen(conn: Connection) -> list[dict]:
    return [dict(r) for r in conn.execute(
        "SELECT * FROM notices WHERE seen_at IS NULL ORDER BY id")]


def ack(conn: Connection, notice_id: int) -> None:
    conn.execute("UPDATE notices SET seen_at = ? WHERE id = ?",
                 (_now(), notice_id))
    conn.commit()


def history(conn: Connection, limit: int = 50) -> list[dict]:
    """Newest-first notices, seen or not — the bell panel's feed (toasts
    disappear fast, and they need to be re-readable)."""
    return [dict(r) for r in conn.execute(
        "SELECT * FROM notices ORDER BY id DESC LIMIT ?", (limit,))]


def ack_all(conn: Connection) -> int:
    cur = conn.execute(
        "UPDATE notices SET seen_at = ? WHERE seen_at IS NULL", (_now(),))
    conn.commit()
    return cur.rowcount


# ---- checkers ----------------------------------------------------------------

def check_releases(conn: Connection, *, fetch_dates, today, notify=None) -> int:
    """Fill/refresh wishlist release dates (one batched fetch) and fire a
    notice for rows released today .. FRESH_RELEASE_DAYS ago. Never fires for
    back-catalog games (their date is long past when first seen)."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, url, igdb_id, release_date FROM wishlist"
        " WHERE igdb_id IS NOT NULL")]
    t = date.fromisoformat(today())
    # (re)fetch: rows with no date, or a future date (dates slip)
    ask = [r["igdb_id"] for r in rows
           if not r["release_date"] or date.fromisoformat(r["release_date"]) > t]
    if ask:
        try:
            dates = fetch_dates(ask) or {}
        except Exception:
            logger.exception("release-date fetch failed")
            dates = {}
        for r in rows:
            new = dates.get(r["igdb_id"])
            if new and new != r["release_date"]:
                conn.execute("UPDATE wishlist SET release_date = ? WHERE id = ?",
                             (new, r["id"]))
                r["release_date"] = new
        conn.commit()
    fired = 0
    for r in rows:
        if not r["release_date"]:
            continue
        d = date.fromisoformat(r["release_date"])
        if t - timedelta(days=FRESH_RELEASE_DAYS) <= d <= t:
            fired += add(conn, "release", str(r["id"]),
                         title=f"{r['title']} is out",
                         body="on your wishlist — released "
                              + ("today" if d == t else d.isoformat()),
                         url=r["url"] or "", notify=notify)
    return fired


FRESH_FREEBIE_DAYS = 21   # a giveaway announced this recently is not news again


def _iso(value) -> datetime | None:
    """An ISO-8601 timestamp (Epic writes "...000Z") as an aware datetime."""
    if not value:
        return None
    try:
        t = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _freebie_ref(o: dict, clock: datetime) -> str:
    """Identity of ONE giveaway: where + what + WHEN it started.

    The ref used to be source+title, so the second time a shop gave the same
    game away (Epic re-runs them) the notice collided with the first on
    UNIQUE(kind, ref) and was dropped for ever; and a GOG giveaway the banner
    regex could not name was filed as "Free on GOG", so every one of those
    shared a single ref. A GOG giveaway IS a store page, so the page is its
    identity; Epic's is the title plus the day its offer started; an offer
    with no start date falls back to the ISO week it was first seen in."""
    source = o.get("source") or "store"
    ident = o["store_url"] if source == "gog" else o["title"]
    period = (o.get("start") or "")[:10]
    if not period:
        year, week, _ = clock.isocalendar()
        period = f"{year}-W{week:02d}"
    return f"{source}:{ident}:{period}"


def _announced_lately(conn: Connection, title: str, url: str,
                      clock: datetime) -> bool:
    """Was this giveaway filed in the last FRESH_FREEBIE_DAYS, under ANY ref?

    The ref scheme has changed twice (the store URL, then source+title, now
    source+title+start): in a real notices table, two pairs of rows were the
    same two Epic giveaways announced twice because a scan cycle straddled the
    change. Judging by what was filed (title + page) rather than by how it was
    keyed means the next change of scheme cannot repeat that."""
    since = (clock - timedelta(days=FRESH_FREEBIE_DAYS)).isoformat(timespec="seconds")
    return conn.execute(
        "SELECT 1 FROM notices WHERE kind = 'freebie' AND title = ? AND url = ?"
        " AND created_at >= ? LIMIT 1", (title, url, since)).fetchone() is not None


def check_freebies(conn: Connection, offers: list[dict], *, notify=None,
                   now=None) -> int:
    """One notice per store giveaway (Epic weekly / GOG).

    An offer whose end date has passed is skipped: the Epic list is cached (and
    served stale when Epic is down), so it can outlive its own offers, and "until
    2026-06-25 - claim it" on the 3rd of July is a lie. `now` (a callable
    returning an aware datetime) is injectable for tests.
    """
    clock = now() if now else datetime.now(timezone.utc)
    fired = 0
    for o in offers or []:
        if not o.get("title") or not o.get("store_url"):
            continue
        end = _iso(o.get("end"))
        if end is not None and end <= clock:
            continue
        shop = "Epic" if o.get("source") == "epic" else "GOG"
        title = f"Free on {shop}: {o['title']}"
        if _announced_lately(conn, title, o["store_url"], clock):
            continue
        until = (o.get("end") or "")[:10]
        # "was 0" is what an item that was never sold for money used to print
        was = o.get("was") or ""
        if not re.search(r"[1-9]", was):
            was = ""
        fired += add(conn, "freebie", _freebie_ref(o, clock),
                     title=title,
                     body=(f"was {was} · " if was else "")
                          + (f"until {until} — " if until else "")
                          + "claim it",
                     url=o["store_url"], image=o.get("image"), notify=notify,
                     at=clock.isoformat(timespec="seconds"))
    return fired


def check_free_now(conn: Connection, *, notify=None) -> int:
    """A wishlist game whose cheapest current price has just been CUT to 0
    (free weekend or giveaway, from the price data wave 1 already fetches).
    Once per row.

    A price of 0 alone is not the event: a permanently free-to-play game has
    sat at 0 for its whole life and read "free right now ... try it while it
    lasts". There must be a price that was cut - a discount, or a regular price
    above zero. And a game the user already owns is not news."""
    owned = wishlist_repo.owned_keys(conn)
    fired = 0
    for r in conn.execute(
            "SELECT id, title, last_price_shop, last_price_url FROM wishlist"
            " WHERE last_price_cents = 0"
            " AND (COALESCE(last_price_cut, 0) > 0"
            "      OR COALESCE(last_regular_cents, 0) > 0)"
            # the price-drop watcher already announced this exact event
            # ("0.00 - -100% - Steam") - two pop-ups for one thing
            " AND (notified_price_cents IS NULL OR notified_price_cents != 0)"
    ).fetchall():
        if wishlist_repo.loose_title(r["title"]) in owned:
            continue
        fired += add(conn, "freenow", str(r["id"]),
                     title=f"{r['title']} is free right now",
                     body=f"on {r['last_price_shop'] or 'a store'} — "
                          "on your wishlist, try it while it lasts",
                     url=r["last_price_url"] or "", notify=notify)
    return fired


def check_bundles(conn: Connection, bundles: list[dict], *, notify=None) -> int:
    """A bundle containing a wishlist game (matched by ITAD uuid). Once per
    bundle. Silent when nothing matches - and a game the user already owns does not
    count as a match."""
    owned = wishlist_repo.owned_keys(conn)
    wl = {r["itad_id"]: r["title"] for r in conn.execute(
        "SELECT itad_id, title FROM wishlist WHERE itad_id IS NOT NULL")
        if wishlist_repo.loose_title(r["title"]) not in owned}
    fired = 0
    for b in bundles or []:
        hits = [gid for gid in b.get("game_ids") or [] if gid in wl]
        if not hits:
            continue
        expiry = (b.get("expiry") or "")[:10]
        fired += add(conn, "bundle", str(b["id"]),
                     title=f"{wl[hits[0]]} is in a bundle",
                     body=f"{b['title']} · {b.get('shop') or 'bundle shop'}"
                          + (f" — until {expiry}" if expiry else ""),
                     url=b.get("url") or "", notify=notify)
    return fired


# ---- giving wishlist rows an IGDB id (so they can have a release date) ---------

BACKFILL_RETRY_DAYS = 7     # a game IGDB does not know yet is asked about weekly
BACKFILL_PER_CYCLE = 25     # polite cap: a long wishlist is matched over a few cycles


def backfill_igdb_ids(conn: Connection, *, by_store, by_title, now=None,
                      limit: int = BACKFILL_PER_CYCLE) -> int:
    """Give wishlist rows that have no `igdb_id` the one id we can PROVE.

    Release dates, the calendar and "X is out" all hang off `igdb_id`, and only
    the hand-typed title autocomplete ever set one - most rows of a real wishlist
    had none, so no `release` notice was ever possible for them. For each such
    row: `by_store(source, source_id)` first (a Steam/GOG import carries the
    store's own id, which IGDB maps exactly), then `by_title(title)` (an EXACT
    normalised match only - see `_igdb_by_title`). Returns how many rows got an id.

    Every row that was ASKED ABOUT is stamped (`igdb_checked_at`) so a miss is
    retried weekly rather than every scan cycle; a lookup that FAILED is not an
    answer - it stamps nothing, and a connectivity failure ends the pass instead
    of repeating itself for every remaining row. Each row is committed on its
    own, so no write lock spans two IGDB calls.
    """
    from app.metadata.igdb import IGDBError
    clock = now() if now else datetime.now(timezone.utc)
    stamp = clock.isoformat(timespec="seconds")
    retry = (clock - timedelta(days=BACKFILL_RETRY_DAYS)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT id, title, source, source_id FROM wishlist WHERE igdb_id IS NULL"
        " AND (igdb_checked_at IS NULL OR igdb_checked_at < ?) ORDER BY id LIMIT ?",
        (retry, limit)).fetchall()
    found = 0
    for r in rows:
        try:
            gid = None
            if r["source_id"] and r["source"] in ("steam", "gog"):
                gid = by_store(r["source"], r["source_id"])
            if gid is None:
                gid = by_title(r["title"])
        except IGDBError:
            gid = None                       # IGDB answered, and the answer was no
        except Exception:
            logger.exception("IGDB lookup failed for %r - will retry next cycle",
                             r["title"])
            break
        conn.execute("UPDATE wishlist SET igdb_id = ?, igdb_checked_at = ?"
                     " WHERE id = ? AND igdb_id IS NULL", (gid, stamp, r["id"]))
        conn.commit()
        found += gid is not None
    return found


# ---- orchestration -------------------------------------------------------------

IGDB_DATE_CHUNK = 100       # ids per query: IGDB answers at most 500 rows, and a
                            # short body is a polite one


def _igdb_dates(igdb_client):
    """fetch_dates(ids) built on the IGDB client: batched queries, epoch ->
    ISO date.

    Two traps, both silent: a query with no `limit` returns IGDB's DEFAULT of
    10 rows, so a wishlist of more than ten games got dates for ten of them;
    and the ids are spliced into the query text, so only real whole numbers
    go in."""
    def fetch(ids):
        clean = sorted({i for i in ids
                        if isinstance(i, int) and not isinstance(i, bool) and i > 0})
        out = {}
        for at in range(0, len(clean), IGDB_DATE_CHUNK):
            chunk = clean[at:at + IGDB_DATE_CHUNK]
            rows = igdb_client._query(  # ponytail: reuse the client's one door
                "games", "fields first_release_date; where id = ("
                         + ",".join(str(i) for i in chunk) + "); limit 500;")
            for r in rows:
                ts = r.get("first_release_date")
                if ts:
                    out[r["id"]] = datetime.fromtimestamp(
                        ts, tz=timezone.utc).date().isoformat()
        return out
    return fetch


def _igdb_by_store(igdb_client):
    """by_store(source, source_id) -> IGDB game id through the store's own id."""
    def find(source, source_id):
        if source == "steam":
            return igdb_client.game_id_by_steam_appid(source_id)
        if source == "gog":
            return igdb_client.game_id_by_gog_id(source_id)
        return None
    return find


def _igdb_by_title(igdb_client):
    """by_title(title) -> IGDB game id, or None.

    EXACT after normalising (case, accents, TM/R signs, punctuation) and UNIQUE
    among the hits - never "the first result". The id is saved on the row and
    drives its metadata page and release date, so a wrong guess is worse than
    none: "Elden Ring" must not become "Elden Ring: Nightreign", and two games
    that share one name (Prey, 2006 and 2017) are refused, not coin-flipped."""
    def find(title):
        want = wishlist_repo.loose_title(title)
        if not want:
            return None
        ids = {r["id"] for r in igdb_client.search(title, limit=10)
               if r.get("id") and wishlist_repo.loose_title(r.get("name")) == want}
        return next(iter(ids)) if len(ids) == 1 else None
    return find


def check_all(conn: Connection, *, settings: dict, igdb_factory=None,
              epic_fetch=None, gog_fetch=None, bundles_fetch=None,
              notify=None) -> dict:
    """Run every checker; each fails soft alone. Returns counts per kind."""
    res = {"release": 0, "freebie": 0, "freenow": 0, "bundle": 0}
    # A silenced shop is not fetched either: a store check the user switched off
    # has no business making a request on their connection.
    alerts = (settings.get("display") or {}).get("store_alerts", "deals")

    try:
        client = igdb_factory() if igdb_factory else None
        if client is not None:
            # rows without an igdb_id can never have a release date: find the
            # ones we can prove first (failures stay inside; they never cost
            # the release check below its turn)
            try:
                backfill_igdb_ids(conn, by_store=_igdb_by_store(client),
                                  by_title=_igdb_by_title(client))
            except Exception:
                logger.exception("igdb id backfill failed")
            res["release"] = check_releases(
                conn, fetch_dates=_igdb_dates(client),
                today=lambda: date.today().isoformat(), notify=notify)
    except Exception:
        logger.exception("release check failed")

    try:
        offers = []
        if store_alert_allowed(alerts, "freebie"):
            if epic_fetch:
                offers += (epic_fetch() or {}).get("now") or []
            if gog_fetch:
                # fetch_gog_giveaway returns a LIST (0 or 1 offers) — extend,
                # never append, or the nested list crashes the whole check the
                # moment GOG actually runs a giveaway
                offers += gog_fetch() or []
        res["freebie"] = check_freebies(conn, offers, notify=notify)
    except Exception:
        logger.exception("freebie check failed")

    try:
        if store_alert_allowed(alerts, "freenow"):
            res["freenow"] = check_free_now(conn, notify=notify)
    except Exception:
        logger.exception("free-now check failed")

    try:
        key = settings.get("itad_api_key", "")
        if key and bundles_fetch and store_alert_allowed(alerts, "bundle"):
            res["bundle"] = check_bundles(conn, bundles_fetch(), notify=notify)
    except Exception:
        logger.exception("bundle check failed")

    return res
