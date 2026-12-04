"""Wishlist price checking (additions round; stores audit, round 25).

For every wishlist item: resolve its ITAD game id once (cached on the row),
fetch the cheapest CURRENT offer — the minimum across all shops, Steam's own
sale included, so the app never surfaces the bigger price — store it, and emit
a "drop" event when the price reaches a NEW low the user hasn't been told
about yet.

Who decides when a row SPEAKS (`check_wishlist_prices`):

  * a row with a price of the user's own (`alert_below_cents`) speaks at or under that
    price. The typed number is the AUTHORITY, not a gate standing beside the
    other rules: it is neither required to be a "sale" nor held back by the
    Someday tier (w3-target-price);
  * every other row speaks for a real sale, and a Someday row only at an
    all-time low.

What a check KNOWS, and what it must not guess:

  * ITAD answers only about games that have something on offer right now. A row
    it stops answering for has no discounted offer — its sale ended — so its
    snapshot is forgotten and its alert latch re-armed. That is only believed
    when ITAD answered about OTHER rows in the same request: an empty or failed
    answer is a hiccup, not "every sale ended".
  * Nothing here holds a write transaction while it waits for the network.
    Every fetch happens first; each row is then written and committed on its
    own (the playtime watcher shares this file and waits `busy_timeout` for it).

Runs inside the normal scan cycle (ScanScheduler) and on demand via
POST /api/wishlist/check-prices. Fully fail-soft: no key or a dead ITAD
answers {"checked": 0-ish, "drops": []} and never raises.
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone
from sqlite3 import Connection

from app import price_compare, region
from app.db import wishlist_repo

logger = logging.getLogger(__name__)

# How much history the card charts, and how often we re-ask ITAD for it.
# A week is plenty: the chart is a year wide, so a point landing six days late
# moves nothing a human eye can see, and N wishlist rows would otherwise cost
# N extra HTTP calls on every scan cycle to redraw the identical line.
HISTORY_DAYS = 365
HISTORY_REFRESH_DAYS = 7

# The alert latch (`notified_price_cents`) is "the lowest price the user was told
# about". It re-opens when the sale ends — but a key reseller is ALWAYS
# discounted against its own list price, so "the cheapest offer stopped being a
# sale" never happened for many rows and their latch sat BELOW
# the current price for good. So it also follows the price UP: once the price
# is more than this many percent over the announced one, that is not the sale
# the user was told about, and the bar to beat becomes today's price. (Chosen over
# an expiry date: no schema change, it reacts to a move visible on the card,
# and it never repeats an unchanged deal every month.)
RISE_REARM_PCT = 10

# A snapshot nothing has refreshed for this long stops counting as "current"
# on the Home row and in the toast feed. The floor is three days, not two scan
# intervals (12 h by default): orbit is closed overnight and over weekends, and
# a Home row that blanks every Monday morning is a worse lie than a snapshot
# that is a few hours old. The normal remedy for an ended sale is
# `_forget_offer`; this is the backstop for when checks cannot run at all.
STALE_SNAPSHOT_FLOOR_HOURS = 72


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _days_ago(days: int) -> str:
    return (datetime.now(timezone.utc)
            - timedelta(days=days)).isoformat(timespec="seconds")


def snapshot_max_age(settings: dict) -> timedelta:
    """How old a price snapshot may be and still be shown as current: two scan
    intervals, never under `STALE_SNAPSHOT_FLOOR_HOURS`."""
    try:
        interval = float((settings.get("auto_scan") or {}).get("interval_hours") or 0)
    except (TypeError, ValueError):
        interval = 0.0
    return timedelta(hours=max(STALE_SNAPSHOT_FLOOR_HOURS, 2 * interval))


def snapshot_is_current(row: dict, max_age: timedelta, *, now=None) -> bool:
    """False only when the row says WHEN it was last checked and that was too
    long ago. A snapshot with no stamp is given the benefit of the doubt: every
    write path stamps it, so "no stamp" only ever means a hand-made row."""
    stamp = row.get("last_checked_at")
    if not stamp:
        return True
    try:
        seen = datetime.fromisoformat(stamp)
    except ValueError:
        return True
    if seen.tzinfo is None:
        seen = seen.replace(tzinfo=timezone.utc)
    return (now or datetime.now(timezone.utc)) - seen <= max_age


def alert_applies(row: dict, currency: str) -> bool:
    """The user's own price speaks only in the currency it was typed in. A row from
    before currencies existed (NULL) is euros."""
    return (row.get("alert_below_cents") is not None
            and (row.get("alert_currency") or "EUR") == currency)


def adopt_currency(conn: Connection, currency: str) -> int:
    """Make every row's snapshot a snapshot of `currency`'s prices (r27).

    Cents are bare numbers: 1000 stored in euros and read in pounds is a wrong
    price on screen and a wrong alert in the bell. A row whose snapshot is in
    another currency is NOT converted (an exchange rate is a guess; the stores'
    own prices are the truth) - its snapshot, charted history and alert latches
    are forgotten, and the next check fills them in the new currency. The typed
    alert price is kept and keeps its own currency (`alert_applies`). Returns
    how many rows changed; a write only when something is out of date."""
    stale = [r["id"] for r in conn.execute(
        "SELECT id FROM wishlist WHERE COALESCE(price_currency, 'EUR') != ?",
        (currency,))]
    for item_id in stale:
        conn.execute("DELETE FROM wishlist_price_history WHERE wishlist_id = ?",
                     (item_id,))
        conn.execute(
            """UPDATE wishlist SET last_price_cents = NULL,
               last_regular_cents = NULL, last_price_cut = NULL,
               last_price_shop = NULL, last_price_url = NULL,
               notified_price_cents = NULL, drop_ack_cents = NULL,
               history_synced_at = NULL, price_currency = ? WHERE id = ?""",
            (currency, item_id))
    if stale:
        conn.commit()
    return len(stale)


def sync_price_history(conn: Connection, *, key: str, history=None,
                       now=None, only: int | None = None,
                       country: str = region.DEFAULT_COUNTRY) -> int:
    """Refresh the cached ITAD price history of every wishlist row that is due
    (or of the one row `only` names, if it is due).

    Returns how many rows were refreshed. Fail-soft throughout: a row whose
    fetch dies keeps the history it already had and is retried next cycle.
    Each row is fetched, then written and committed on its own — see the module
    docstring for why no lock may span two fetches.
    """
    if not key:
        return 0
    adopt_currency(conn, region.currency_for(country))
    # strict: a request that FAILED must raise, not read as "no history" — the
    # stamp below says "asked", and stamping a failure cost a week of history
    history = history or (lambda gid, since: price_compare.price_history_for_id(
        gid, key=key, since=since, country=country, strict=True))
    stamp = now() if now else _now()
    stale = _days_ago(HISTORY_REFRESH_DAYS)
    since = _days_ago(HISTORY_DAYS)
    rows = conn.execute(
        "SELECT id, itad_id FROM wishlist WHERE itad_id IS NOT NULL"
        " AND (history_synced_at IS NULL OR history_synced_at < ?)"
        + (" AND id = ?" if only else ""),
        (stale, only) if only else (stale,)).fetchall()
    done = 0
    for row in rows:
        try:
            points = history(row["itad_id"], since)
        except Exception:
            logger.exception("ITAD history fetch failed for row %s", row["id"])
            continue
        # Stamped even when ITAD returned nothing: an unreleased game has no
        # history and never will until it ships, and re-asking every cycle
        # forever is how a fail-soft path turns into a rate limit.
        wishlist_repo.save_price_history(conn, row["id"], points, synced_at=stamp)
        done += 1
    return done


def _official_low_cents(conn: Connection, item_id: int):
    """The lowest price any OFFICIAL store has had for this row, from the
    history we keep (a year). None when we hold none yet."""
    shops = sorted(price_compare.OFFICIAL_SHOPS)
    marks = ",".join("?" * len(shops))
    return conn.execute(
        "SELECT MIN(cents) FROM wishlist_price_history"
        f" WHERE wishlist_id = ? AND shop IN ({marks})",
        (item_id, *shops)).fetchone()[0]


def _forget_offer(conn: Connection, it: dict, stamp: str) -> int:
    """ITAD answered, but has no discounted offer for this row any more: its
    sale ended. Drop the snapshot (the card and Home must not show an ended
    sale as current) and re-arm the alert, so the NEXT sale speaks even when it
    is dearer than the one the user was told about. Returns 1 if anything changed."""
    held = ("last_price_cents", "notified_price_cents", "drop_ack_cents")
    if all(it.get(col) is None for col in held):
        return 0                      # never priced (or already forgotten)
    conn.execute(
        """UPDATE wishlist SET last_price_cents = NULL, last_regular_cents = NULL,
           last_price_cut = NULL, last_price_shop = NULL, last_price_url = NULL,
           notified_price_cents = NULL, drop_ack_cents = NULL,
           last_checked_at = ? WHERE id = ?""", (stamp, it["id"]))
    return 1


def _record_offer(conn: Connection, it: dict, offer: dict, stamp: str, *,
                  official_only: bool, currency: str = "EUR"):
    """Store this row's cheapest offer and decide whether it deserves an alert.
    Returns the drop event, or None."""
    cents = round(offer["amount"] * 100)
    regular = offer.get("regular")
    regular_cents = round(regular * 100) if regular is not None else None
    cut = offer.get("cut") or 0
    # the currency the store actually answered in is the truth, the chosen
    # region's only the fallback for a reply that does not name one
    currency = offer.get("currency") or currency
    conn.execute(
        """UPDATE wishlist SET last_price_cents = ?, last_regular_cents = ?,
           last_price_cut = ?, last_price_shop = ?, last_price_url = ?,
           last_checked_at = ?, price_currency = ? WHERE id = ?""",
        (cents, regular_cents, cut, offer.get("shop"), offer.get("url"),
         stamp, currency, it["id"]))
    # a real deal only (never alert on a plain full-price listing)
    on_sale = cut > 0 or (regular_cents is not None and cents < regular_cents)
    # **A price the user typed is the authority** (w3-target-price).
    # `alert_below_cents` has existed since 0018, but it could only ever
    # make orbit QUIETER: it was one more AND beside the "is this a real
    # sale?" and "someday rows wait for an all-time low" heuristics. So
    # setting "tell me under €10" on a Someday row — and most rows on a
    # real wishlist are Someday — still bought silence at €9, because ITAD's
    # all-time low was €7. Those heuristics exist to guess a price worth
    # hearing about; once the user has NAMED that price there is nothing left
    # to guess, and guessing over it is how the feature reads as broken.
    threshold = (it.get("alert_below_cents")
                 if alert_applies(it, currency) else None)
    targeted = threshold is not None
    notified = it.get("notified_price_cents")
    # Re-arm symmetrically with whatever is doing the gating, or the first
    # alert is the last one this row ever sends (round 6). Untargeted:
    # the sale we announced ended. Targeted: it went back OVER the user's price.
    rearm = cents > threshold if targeted else not on_sale
    # ...and a sale that "never ended" because a reseller is always discounted:
    # the price has climbed clearly past what the user was told, so move the bar to
    # today's price. Silent on purpose — a HIGHER price is not a drop — and the
    # next real dip below it is news. Untargeted rows only: the user's own number
    # already says exactly when a row should speak or re-arm.
    climbed = (not targeted and not rearm and notified is not None
               and cents * 100 > notified * (100 + RISE_REARM_PCT))
    if rearm and notified is not None:
        conn.execute("UPDATE wishlist SET notified_price_cents = NULL,"
                     " drop_ack_cents = NULL WHERE id = ?", (it["id"],))
        notified = None
    elif climbed:
        conn.execute("UPDATE wishlist SET notified_price_cents = ?,"
                     " drop_ack_cents = ? WHERE id = ?", (cents, cents, it["id"]))
        notified = cents
    new_low = notified is None or cents < notified
    # Someday rows speak only at an all-time low. `history_low` is ITAD's
    # all-SHOPS low, but with "official stores only" the offer is the cheapest
    # OFFICIAL price — which a key reseller's low almost always undercuts, so
    # the gate could never open. Judge an official price by the official low.
    hl = offer.get("history_low")
    low_cents = round(hl * 100) if hl is not None else None
    if official_only:
        low_cents = _official_low_cents(conn, it["id"]) or low_cents
    tier_ok = (it.get("tier") or "must") != "someday" or (
        low_cents is not None and cents <= low_cents)
    speak = (cents <= threshold) if targeted else (on_sale and tier_ok)
    if speak and new_low:
        conn.execute("UPDATE wishlist SET notified_price_cents = ? WHERE id = ?",
                     (cents, it["id"]))
        return {"id": it["id"], "title": it["title"],
                "price_cents": cents, "regular_cents": regular_cents,
                "cut": cut, "shop": offer.get("shop"),
                "url": offer.get("url"),
                "currency": currency,
                "below_threshold": threshold is not None}
    return None


def check_wishlist_prices(conn: Connection, *, key: str,
                          official_only: bool = False,
                          search=None, prices=None, only: int | None = None,
                          country: str = region.DEFAULT_COUNTRY) -> dict:
    """Update every wishlist row's price snapshot; return
    {"checked": n, "drops": [event…]} where each event =
    {id, title, price_cents, regular_cents, cut, shop, url, below_threshold}.
    Tier rule (wave 1): 'must' rows alert as always; 'someday' rows alert
    only when the price is at/below ITAD's all-time low (no history data →
    no alert, snapshot still stored). A price the user typed overrides both
    (see the module docstring)."""
    if not key:
        return {"checked": 0, "drops": []}
    search = search or (lambda title: price_compare.search_game_id(title, key=key))
    prices = prices or (lambda ids: price_compare.prices_for_ids(
        ids, key=key, official_only=official_only, country=country))
    currency = region.currency_for(country)
    adopt_currency(conn, currency)

    # `only` = re-check one row right now (the "this isn't the right game"
    # button), instead of waiting for the next scan cycle
    items = [dict(r) for r in conn.execute(
        "SELECT * FROM wishlist" + (" WHERE id = ?" if only else ""),
        (only,) if only else ())]
    if not items:
        return {"checked": 0, "drops": []}

    # resolve missing ITAD ids (once per item; a miss is retried next cycle —
    # wishlists are small and new games appear on ITAD over time). The fetch
    # comes first and the write straight after it, committed per row: a
    # transaction left open here would span every search still to come.
    for it in items:
        if it.get("itad_id"):
            continue
        try:
            found = search(it["title"])
        except Exception:
            logger.exception("ITAD search failed for %r", it["title"])
            found = None
        if found:
            it["itad_id"] = found
            conn.execute("UPDATE wishlist SET itad_id = ? WHERE id = ?",
                         (found, it["id"]))
            conn.commit()

    # Two rows can carry one ITAD id (an edition suffix finds its base game),
    # so an id maps to ROWS — a plain {id: row} kept only the last of them.
    by_id: dict[str, list[dict]] = {}
    for it in items:
        if it.get("itad_id"):
            by_id.setdefault(it["itad_id"], []).append(it)
    if not by_id:
        return {"checked": 0, "drops": []}
    try:
        offers = prices(list(by_id)) or {}
    except Exception:
        logger.exception("ITAD prices fetch failed")
        offers = {}

    def usable(itad_id):
        offer = offers.get(itad_id)
        return bool(offer) and offer.get("amount") is not None

    # Only believe "no offer" when ITAD demonstrably answered about OTHER rows
    # in this very request; an empty answer is indistinguishable from a hiccup.
    answered = any(usable(i) for i in by_id)
    stamp = _now()
    drops, checked, forgotten = [], 0, 0
    for itad_id, rows in by_id.items():
        for it in rows:
            if usable(itad_id):
                checked += 1
                drop = _record_offer(conn, it, offers[itad_id], stamp,
                                     official_only=official_only,
                                     currency=currency)
                if drop:
                    drops.append(drop)
            elif answered:
                forgotten += _forget_offer(conn, it, stamp)
    conn.commit()
    if forgotten:
        logger.info("wishlist: %d row(s) no longer have an offer", forgotten)
    return {"checked": checked, "drops": drops, "forgotten": forgotten}
