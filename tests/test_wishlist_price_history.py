"""Price history for wishlist rows (w3-price-history) + the user's own target
price being the authority on when orbit speaks (w3-target-price).

0018 stored only the CURRENT snapshot, overwritten on every check, so there was
never anything to chart. These cover the new cached-history half: the ITAD
parser, the sync's freshness rule, the cascade on delete, and the read API.
"""
import json
from datetime import datetime, timedelta, timezone

import pytest

from app import db as _db
from app import wishlist_prices
from app.db import wishlist_repo
from app.price_compare import parse_price_history
from app.server import create_app


def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


def _ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(
        timespec="seconds")


# ---- the ITAD parser (shape verified live 2026-09-01) ----------------------

# One synthetic event in the exact shape of ITAD's /games/history/v2 answer
# (verified live 2026-09-01; the numbers and timestamp here are made up, the
# SHAPE is the real one). The two things this parser gets wrong if guessed are
# both visible here — `shop` is a SIBLING of `deal` (in /games/prices/v2 it is
# nested inside), and `amountInt` is already cents.
LIVE_EVENT = json.loads("""
{"timestamp": "2030-01-02T03:04:05+00:00",
 "shop": {"id": 61, "name": "Steam"},
 "deal": {"price":   {"amount": 4.2, "amountInt": 420, "currency": "EUR"},
          "regular": {"amount": 14.0, "amountInt": 1400, "currency": "EUR"},
          "cut": 70}}
""")


def test_parse_price_history_reads_the_live_shape():
    [row] = parse_price_history([LIVE_EVENT])
    assert row == {"at": "2030-01-02T03:04:05+00:00", "cents": 420,
                   "regular_cents": 1400, "cut": 70, "shop": "Steam"}


def test_parse_price_history_takes_the_shop_from_the_event_not_the_deal():
    """The regression this guard exists for: `shop` sits beside `deal`, and
    reading `deal["shop"]` yields "" for every point — a chart whose series
    all collapse into one nameless shop, which silently breaks the
    cheapest-across-shops fold downstream."""
    assert parse_price_history([LIVE_EVENT])[0]["shop"] == "Steam"


def test_parse_price_history_drops_priceless_events_rather_than_zeroing_them():
    """A missing price must never impersonate "free"."""
    assert parse_price_history([{"timestamp": "2026-01-01T00:00:00Z",
                                 "deal": {"cut": 0}}]) == []
    assert parse_price_history([{"deal": {"price": {"amountInt": 100}}}]) == []
    assert parse_price_history(None) == []
    assert parse_price_history([]) == []


# ---- storing + reading ----------------------------------------------------

def test_history_round_trips_and_is_deduped_by_shop_and_time(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "Lantern Drift", "https://e.com")
    pts = [{"at": _ago(100), "cents": 2000, "regular_cents": 2000, "cut": 0,
            "shop": "Steam"},
           {"at": _ago(50), "cents": 499, "regular_cents": 1999, "cut": 75,
            "shop": "GOG"}]
    wishlist_repo.save_price_history(conn, item["id"], pts)
    # a re-sync overlaps the window we already hold — it must not duplicate
    wishlist_repo.save_price_history(conn, item["id"], pts)
    conn.commit()
    got = wishlist_repo.price_history(conn, since=_ago(365))
    assert [p["cents"] for p in got[str(item["id"])]] == [2000, 499]


def test_two_shops_at_the_same_timestamp_both_survive(tmp_path):
    """ITAD backfills a whole day at 02:00, so GOG and Humble legitimately
    share a timestamp. A primary key without the shop would keep only one and
    silently lose half the cheapest-across-shops fold."""
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    at = _ago(30)
    wishlist_repo.save_price_history(conn, item["id"], [
        {"at": at, "cents": 509, "shop": "GOG"},
        {"at": at, "cents": 585, "shop": "Humble Store"}])
    conn.commit()
    rows = wishlist_repo.price_history(conn, since=_ago(365))[str(item["id"])]
    assert sorted(p["cents"] for p in rows) == [509, 585]


def test_history_is_keyed_by_string_id_like_the_other_grid_decorations(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    wishlist_repo.save_price_history(
        conn, item["id"], [{"at": _ago(10), "cents": 100, "shop": "S"}])
    conn.commit()
    got = wishlist_repo.price_history(conn, since=_ago(365))
    assert list(got) == [str(item["id"])]        # the grid looks up dataset.wlid


def test_removing_a_game_takes_its_history_with_it(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    wishlist_repo.save_price_history(
        conn, item["id"], [{"at": _ago(10), "cents": 100, "shop": "S"}])
    conn.commit()
    wishlist_repo.delete_item(conn, item["id"])
    assert conn.execute(
        "SELECT COUNT(*) FROM wishlist_price_history").fetchone()[0] == 0


def test_the_window_really_excludes_older_points(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    wishlist_repo.save_price_history(conn, item["id"], [
        {"at": _ago(900), "cents": 9999, "shop": "S"},
        {"at": _ago(10), "cents": 100, "shop": "S"}])
    conn.commit()
    rows = wishlist_repo.price_history(conn, since=_ago(365))[str(item["id"])]
    assert [p["cents"] for p in rows] == [100]


# ---- the sync -------------------------------------------------------------

def test_sync_fetches_only_rows_with_an_itad_id(tmp_path):
    conn = _conn(tmp_path)
    known = wishlist_repo.add_item(conn, "Known", "")
    wishlist_repo.add_item(conn, "Unmatched", "")     # no itad_id yet
    conn.execute("UPDATE wishlist SET itad_id = 'id-k' WHERE id = ?",
                 (known["id"],))
    conn.commit()
    asked = []

    def history(gid, since):
        asked.append(gid)
        return [{"at": _ago(20), "cents": 500, "shop": "S"}]

    assert wishlist_prices.sync_price_history(
        conn, key="k", history=history) == 1
    assert asked == ["id-k"]


def test_sync_does_not_re_ask_for_a_row_it_just_refreshed(tmp_path):
    """Without a fetch stamp this would re-download every row on every scan
    cycle — and "newest stored event" cannot serve as one, because a game whose
    price has not moved in three months has a three-month-old newest event."""
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    conn.execute("UPDATE wishlist SET itad_id = 'id-a' WHERE id = ?",
                 (item["id"],))
    conn.commit()
    calls = []
    history = lambda gid, since: (calls.append(gid), [])[1]

    wishlist_prices.sync_price_history(conn, key="k", history=history)
    wishlist_prices.sync_price_history(conn, key="k", history=history)
    assert calls == ["id-a"], "the second cycle must not re-fetch"

    # ...but a stale stamp is due again
    conn.execute("UPDATE wishlist SET history_synced_at = ? WHERE id = ?",
                 (_ago(30), item["id"]))
    conn.commit()
    wishlist_prices.sync_price_history(conn, key="k", history=history)
    assert calls == ["id-a", "id-a"]


def test_sync_stamps_a_row_even_when_itad_knows_nothing(tmp_path):
    """An unreleased game has no history and will not until it ships. Leaving
    it unstamped means re-asking forever, which is how a fail-soft path turns
    into a rate limit."""
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "Unreleased", "")
    conn.execute("UPDATE wishlist SET itad_id = 'id-u' WHERE id = ?",
                 (item["id"],))
    conn.commit()
    wishlist_prices.sync_price_history(conn, key="k", history=lambda g, s: [])
    assert conn.execute("SELECT history_synced_at FROM wishlist WHERE id = ?",
                        (item["id"],)).fetchone()[0] is not None


def test_sync_is_fail_soft_and_keeps_what_it_had(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    conn.execute("UPDATE wishlist SET itad_id = 'id-a' WHERE id = ?",
                 (item["id"],))
    wishlist_repo.save_price_history(
        conn, item["id"], [{"at": _ago(10), "cents": 100, "shop": "S"}])
    conn.commit()

    def boom(gid, since):
        raise OSError("itad down")

    assert wishlist_prices.sync_price_history(
        conn, key="k", history=boom) == 0          # never raises
    assert conn.execute(
        "SELECT COUNT(*) FROM wishlist_price_history").fetchone()[0] == 1
    assert wishlist_prices.sync_price_history(conn, key="") == 0   # no key


# ---- the route ------------------------------------------------------------

def test_price_history_route_serves_the_grid(tmp_path):
    app = create_app(tmp_path)
    c = app.test_client()
    item = c.post("/api/wishlist", json={"title": "A",
                                         "url": "https://e.com"}).get_json()
    conn = _db.connect(tmp_path / "library.db")
    wishlist_repo.save_price_history(conn, item["id"], [
        {"at": _ago(200), "cents": 2000, "shop": "S"},
        {"at": _ago(20), "cents": 499, "shop": "GOG"}])
    conn.commit()
    conn.close()
    body = c.get("/api/wishlist/price-history").get_json()
    assert [p["cents"] for p in body["history"][str(item["id"])]] == [2000, 499]


def test_price_history_route_is_empty_not_broken_without_data(tmp_path):
    app = create_app(tmp_path)
    assert app.test_client().get(
        "/api/wishlist/price-history").get_json() == {"history": {}}


# ---- w3-target-price: the user's own price is the authority ---------------

def _offer(amount, cut=0, regular=None):
    return {"amount": amount, "currency": "EUR", "shop": "GOG",
            "url": "https://gog.com/x", "cut": cut,
            "regular": regular if regular is not None else amount}


def _with_target(tmp_path, cents, **cols):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    sets = {"alert_below_cents": cents, "itad_id": "id-a", **cols}
    conn.execute(
        "UPDATE wishlist SET " + ", ".join(f"{k} = ?" for k in sets)
        + " WHERE id = ?", (*sets.values(), item["id"]))
    conn.commit()
    return conn, item


def test_the_users_own_price_beats_the_someday_all_time_low_rule(tmp_path):
    """The bug this fixes: `alert_below_cents` could only ever make orbit
    QUIETER — it was one more AND beside the Someday tier's "wait for an
    all-time low" rule. Most rows on a real wishlist are Someday, so
    "tell me under €10" bought silence at €9 whenever ITAD's low was €7."""
    conn, _ = _with_target(tmp_path, 1000, tier="someday")
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None,
        prices=lambda ids: {"id-a": dict(_offer(9.0, cut=50, regular=18.0),
                                         history_low=7.0)})
    assert [d["price_cents"] for d in res["drops"]] == [900]


def test_the_users_own_price_alerts_even_when_it_is_not_a_sale(tmp_path):
    """"Alert me only under my own price" cuts both ways. A game sitting at
    €9 with no discount is under the user's €10 and they want to hear about it;
    the on-sale heuristic exists to guess a price worth hearing about, and they
    have stopped guessing by naming one."""
    conn, _ = _with_target(tmp_path, 1000)
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None,
        prices=lambda ids: {"id-a": _offer(9.0, cut=0)})   # full price, cheap
    assert [d["price_cents"] for d in res["drops"]] == [900]


def test_above_the_users_price_orbit_stays_silent_even_on_a_huge_sale(tmp_path):
    conn, _ = _with_target(tmp_path, 1000)
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None,
        prices=lambda ids: {"id-a": dict(_offer(15.0, cut=75, regular=60.0),
                                         history_low=15.0)})
    assert res["drops"] == []
    # the snapshot is still recorded — silence is about alerts, not data
    assert conn.execute(
        "SELECT last_price_cents FROM wishlist").fetchone()[0] == 1500


def test_a_targeted_row_rearms_when_it_goes_back_over_the_users_price(tmp_path):
    """Re-arming has to be symmetric with whatever is doing the gating, or the
    first alert is the last one this row ever sends (round 6). For a
    targeted row the trigger is "back OVER the user's price", not "the sale ended" —
    a permanent price cut to €9 never had a sale to end."""
    conn, _ = _with_target(tmp_path, 1000)
    price = {"v": 9.0}
    fetch = lambda ids: {"id-a": _offer(price["v"], cut=0)}
    assert len(wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=fetch)["drops"]) == 1
    price["v"] = 12.0                       # back over the price -> re-arm
    assert wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=fetch)["drops"] == []
    assert conn.execute(
        "SELECT notified_price_cents FROM wishlist").fetchone()[0] is None
    price["v"] = 9.5                        # under again -> speaks up again
    assert len(wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=fetch)["drops"]) == 1


def test_a_targeted_row_does_not_repeat_itself_while_it_stays_cheap(tmp_path):
    conn, _ = _with_target(tmp_path, 1000)
    fetch = lambda ids: {"id-a": _offer(9.0, cut=0)}
    assert len(wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=fetch)["drops"]) == 1
    assert wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=fetch)["drops"] == []


def test_rows_without_a_target_keep_the_old_behaviour(tmp_path):
    """No target = nothing named, so the sale/tier heuristics still rule."""
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    conn.execute("UPDATE wishlist SET itad_id = 'id-a', tier = 'someday'"
                 " WHERE id = ?", (item["id"],))
    conn.commit()
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None,
        prices=lambda ids: {"id-a": dict(_offer(9.0, cut=50, regular=18.0),
                                         history_low=7.0)})
    assert res["drops"] == []           # someday, above the all-time low
