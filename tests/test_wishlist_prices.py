"""Wishlist price-drop alerts (additions round): the checker resolves each
item's ITAD id once, stores the cheapest current offer (min across shops —
Steam sales included), and emits a drop event once per NEW price level, gated
by the optional per-item threshold. Everything fail-soft."""
import pytest

from app import db as _db
from app import wishlist_prices
from app.db import wishlist_repo
from app.price_compare import parse_search_best
from app.server import create_app


# ---- parse_search_best ----------------------------------------------------

SEARCH = [
    {"id": "uuid-iron", "slug": "ironglass", "title": "IRONGLASS", "type": "game"},
    {"id": "uuid-iron2", "slug": "ironglass-2", "title": "Ironglass 2", "type": "game"},
]


def test_parse_search_best_prefers_exact_title_case_insensitive():
    assert parse_search_best(SEARCH, "Ironglass") == "uuid-iron"


def test_parse_search_best_matches_an_edition_to_its_base_game():
    assert parse_search_best(SEARCH, "Ironglass — Ultimate") == "uuid-iron"
    assert parse_search_best(SEARCH, "IRONGLASS™") == "uuid-iron"


def test_alert_rearms_once_the_price_goes_back_up(tmp_path):
    """The first alert used to be the last one that game would ever send —
    a better sale six months later stayed silent (round 6)."""
    from app import db as _db
    from app import wishlist_prices
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    conn.execute("INSERT INTO wishlist (title, url, added_at, itad_id,"
                 " notified_price_cents) VALUES ('Mudfrog', '', '2026-01-01',"
                 " 'uuid-mudfrog', 649)")
    conn.commit()
    full = {"uuid-mudfrog": {"amount": 16.99, "cut": 0, "regular": 16.99,
                           "shop": "Steam", "url": "u"}}
    sale = {"uuid-mudfrog": {"amount": 8.49, "cut": 50, "regular": 16.99,
                           "shop": "Steam", "url": "u"}}

    # back to full price: no alert, but the watch is re-armed
    out = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=lambda ids: full)
    assert out["drops"] == []
    assert conn.execute("SELECT notified_price_cents FROM wishlist"
                        ).fetchone()[0] is None

    # the next sale speaks up again, even though it is DEARER than the last
    out = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=lambda ids: sale)
    assert [d["title"] for d in out["drops"]] == ["Mudfrog"]
    conn.close()


def test_check_can_target_one_row(tmp_path):
    """The "this isn't the right game" button re-checks that row now, instead
    of waiting for the next scan cycle."""
    from app import db as _db
    from app import wishlist_prices
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    for title in ("Mudfrog", "Ironglass"):
        conn.execute("INSERT INTO wishlist (title, url, added_at, itad_id)"
                     " VALUES (?, '', '2026-01-01', ?)", (title, f"id-{title}"))
    conn.commit()
    one = conn.execute("SELECT id FROM wishlist WHERE title = 'Mudfrog'").fetchone()[0]
    asked = []

    def prices(ids):
        asked.append(list(ids))
        return {i: {"amount": 5.0, "cut": 50, "regular": 10.0,
                    "shop": "S", "url": "u"} for i in ids}

    wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=prices, only=one)
    assert asked == [["id-Mudfrog"]]
    conn.close()


def test_parse_search_best_refuses_an_unrelated_first_hit():
    """The id is stored on the wishlist row and never re-checked, so accepting
    "whatever came first" pinned a card to another game's price and alerts
    permanently."""
    assert parse_search_best(SEARCH, "Silent Hill f") is None


def test_parse_search_best_empty():
    assert parse_search_best([], "X") is None
    assert parse_search_best(None, "X") is None


# ---- the checker -----------------------------------------------------------

def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


def _prices(amount, cut=50, regular=None):
    return {"amount": amount, "currency": "EUR", "shop": "GOG",
            "url": "https://gog.com/x", "cut": cut,
            "regular": regular if regular is not None else amount * 2}


def test_checker_resolves_id_once_and_stores_cheapest(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "Ironglass", "https://example.com")
    searches, price_calls = [], []

    def search(title):
        searches.append(title)
        return "uuid-iron"

    def prices(ids):
        price_calls.append(list(ids))
        return {"uuid-iron": _prices(49.99)}

    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=search, prices=prices)
    assert res["checked"] == 1
    assert len(res["drops"]) == 1                      # first sale sighting
    assert res["drops"][0]["title"] == "Ironglass"
    assert res["drops"][0]["price_cents"] == 4999
    row = wishlist_repo.get_item(conn, item["id"])
    assert row["itad_id"] == "uuid-iron"
    assert row["last_price_cents"] == 4999
    assert row["last_price_shop"] == "GOG"
    assert row["notified_price_cents"] == 4999

    # second run, same price: id cached (no new search), NO new drop
    res2 = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=search, prices=prices)
    assert searches == ["Ironglass"]
    assert res2["drops"] == []


def test_checker_realerts_only_on_a_deeper_drop(tmp_path):
    conn = _conn(tmp_path)
    wishlist_repo.add_item(conn, "Game", "https://example.com")
    price = {"v": 20.0}
    fetch = lambda ids: {"uuid-g": _prices(price["v"])}
    search = lambda t: "uuid-g"
    assert len(wishlist_prices.check_wishlist_prices(
        conn, key="k", search=search, prices=fetch)["drops"]) == 1
    price["v"] = 15.0                                   # deeper drop -> alert
    assert len(wishlist_prices.check_wishlist_prices(
        conn, key="k", search=search, prices=fetch)["drops"]) == 1
    price["v"] = 17.0                                   # back up -> silent
    assert wishlist_prices.check_wishlist_prices(
        conn, key="k", search=search, prices=fetch)["drops"] == []


def test_checker_threshold_gates_alerts_but_still_stores_price(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "Game", "https://example.com")
    conn.execute("UPDATE wishlist SET alert_below_cents = 1000 WHERE id = ?",
                 (item["id"],))
    conn.commit()
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: "u", prices=lambda ids: {"u": _prices(15.0)})
    assert res["drops"] == []                           # 15 > the €10 threshold
    row = wishlist_repo.get_item(conn, item["id"])
    assert row["last_price_cents"] == 1500              # price still recorded
    res2 = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: "u", prices=lambda ids: {"u": _prices(9.5)})
    assert len(res2["drops"]) == 1                      # crossed below €10
    assert res2["drops"][0]["below_threshold"] is True


def test_checker_ignores_full_price_listings(tmp_path):
    conn = _conn(tmp_path)
    wishlist_repo.add_item(conn, "Game", "https://example.com")
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: "u",
        prices=lambda ids: {"u": {"amount": 60.0, "currency": "EUR",
                                  "shop": "Steam", "url": "https://s",
                                  "cut": 0, "regular": 60.0}})
    assert res["drops"] == []                           # not on sale — no alert


def test_someday_tier_alerts_only_at_history_low(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    conn.execute("UPDATE wishlist SET tier = 'someday', itad_id = 'id-a' "
                 "WHERE id = ?", (item["id"],))
    conn.commit()
    offer = dict(_prices(5.0, cut=75), history_low=4.0)   # not the low yet
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None,
        prices=lambda ids: {"id-a": dict(offer)})
    assert res["drops"] == []
    # price snapshot still stored even though no alert fired
    assert wishlist_repo.get_item(conn, item["id"])["last_price_cents"] == 500

    offer["amount"] = 4.0                                  # at the all-time low
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None,
        prices=lambda ids: {"id-a": dict(offer)})
    assert len(res["drops"]) == 1


def test_someday_without_history_data_never_alerts(tmp_path):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    conn.execute("UPDATE wishlist SET tier = 'someday', itad_id = 'id-a' "
                 "WHERE id = ?", (item["id"],))
    conn.commit()
    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None,
        prices=lambda ids: {"id-a": _prices(1.0, cut=95)})   # no history_low key
    assert res["drops"] == []


def test_default_prices_fn_passes_official_only(tmp_path, monkeypatch):
    conn = _conn(tmp_path)
    item = wishlist_repo.add_item(conn, "A", "")
    conn.execute("UPDATE wishlist SET itad_id = 'id-a' WHERE id = ?",
                 (item["id"],))
    conn.commit()
    seen = {}

    def fake_prices_for_ids(ids, *, key, official_only=False, **kw):
        seen["official_only"] = official_only
        return {}

    monkeypatch.setattr(wishlist_prices.price_compare, "prices_for_ids",
                        fake_prices_for_ids)
    wishlist_prices.check_wishlist_prices(conn, key="k", official_only=True,
                                          search=lambda t: None)
    assert seen["official_only"] is True


def test_checker_fail_soft(tmp_path):
    conn = _conn(tmp_path)
    wishlist_repo.add_item(conn, "Game", "https://example.com")
    assert wishlist_prices.check_wishlist_prices(
        conn, key="", search=None, prices=None) == {"checked": 0, "drops": []}

    def boom(*a):
        raise OSError("down")

    res = wishlist_prices.check_wishlist_prices(
        conn, key="k", search=boom, prices=boom)
    assert res["drops"] == []                           # never raises


# ---- routes ----------------------------------------------------------------

@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path)
    app.config["ITAD_KEY_GETTER"] = lambda: "k"
    app.config["ITAD_SEARCH"] = lambda title: "uuid-x"
    app.config["ITAD_PRICES"] = lambda ids: {"uuid-x": _prices(12.5)}
    return app.test_client()


def test_wishlist_game_route_carries_price_block(client):
    # wave 2: the detail route surfaces the stored snapshot + all-time low
    item = client.post("/api/wishlist", json={
        "title": "Game", "url": "https://example.com"}).get_json()
    client.post("/api/wishlist/check-prices")          # writes the snapshot
    g = client.get(f"/api/wishlist/{item['id']}/game").get_json()
    assert g["price"]["cents"] == 1250
    assert g["price"]["shop"] == "GOG"
    # the fixture's ITAD_PRICES has no history_low → honest None
    assert g["price"]["history_low_cents"] is None


def test_gamepass_flags_gated_on_xbox_connection(tmp_path):
    # wave 3, binding note: the badge only exists when Xbox/GP is
    # actually connected — matches alone are not enough.
    from app.server import create_app
    from app.sync import connections_repo
    app = create_app(tmp_path)
    app.config["CATALOG_FETCHER"] = lambda: [{"title": "Lantern Drift"}]
    c = app.test_client()
    item = c.post("/api/wishlist", json={"title": "Lantern Drift",
                                         "url": "https://example.com"}).get_json()
    assert c.get("/api/wishlist/gamepass").get_json() == {"flags": {}}
    connections_repo.save(tmp_path, "xbox", {"connected": True})
    flags = c.get("/api/wishlist/gamepass").get_json()["flags"]
    assert flags == {str(item["id"]): True}


def test_wishlist_demos_route(tmp_path):
    from app import db as adb
    from app.server import create_app
    app = create_app(tmp_path)
    app.config["DEMO_APPID_GETTER"] = lambda appid: (
        4242 if appid == "9100002" else None)
    conn = adb.connect(tmp_path / "library.db")
    conn.execute("INSERT INTO wishlist (title,url,added_at,source,source_id)"
                 " VALUES ('Clockwork Captain','','2026-01-01','steam','9100002')")
    conn.execute("INSERT INTO wishlist (title,url,added_at,source,source_id)"
                 " VALUES ('No Demo','','2026-01-01','steam','2')")
    conn.execute("INSERT INTO wishlist (title,url,added_at) VALUES"
                 " ('Manual','','2026-01-01')")
    conn.commit()
    ids = {r[1]: r[0] for r in conn.execute("SELECT id, title FROM wishlist")}
    conn.close()
    res = app.test_client().get("/api/wishlist/demos").get_json()
    assert res["demos"] == {str(ids["Clockwork Captain"]): 4242}


def test_wishlist_import_route(client, monkeypatch):
    from app import wishlist_import
    monkeypatch.setattr(wishlist_import, "run",
                        lambda conn, *, base: {"steam": 2, "gog": 1,
                                               "skipped": 3})
    res = client.post("/api/wishlist/import")
    assert res.status_code == 200
    assert res.get_json() == {"steam": 2, "gog": 1, "skipped": 3}


def test_check_prices_route_and_drops_feed(client):
    item = client.post("/api/wishlist", json={
        "title": "Game", "url": "https://example.com"}).get_json()
    res = client.post("/api/wishlist/check-prices").get_json()
    assert res == {"checked": 1, "drops": 1}
    feed = client.get("/api/wishlist/drops").get_json()
    assert len(feed["active"]) == 1                     # the Home row source
    assert feed["active"][0]["last_price_cents"] == 1250
    assert len(feed["unseen"]) == 1                     # toast source
    assert feed["unseen"][0]["id"] == item["id"]
    # ack -> not unseen any more, still active
    client.post("/api/wishlist/drops/ack", json={"id": item["id"]})
    feed2 = client.get("/api/wishlist/drops").get_json()
    assert feed2["unseen"] == []
    assert len(feed2["active"]) == 1


def test_patch_wishlist_alert_threshold_validated(client):
    item = client.post("/api/wishlist", json={
        "title": "Game", "url": "https://example.com"}).get_json()
    ok = client.patch(f"/api/wishlist/{item['id']}",
                      json={"alert_below_cents": 1999})
    assert ok.status_code == 200
    assert ok.get_json()["alert_below_cents"] == 1999
    ok = client.patch(f"/api/wishlist/{item['id']}",
                      json={"alert_below_cents": None})   # clear it
    assert ok.get_json()["alert_below_cents"] is None
    bad = client.patch(f"/api/wishlist/{item['id']}",
                       json={"alert_below_cents": "cheap"})
    assert bad.status_code == 400


def test_check_prices_route_without_key_is_honest_empty(tmp_path):
    app = create_app(tmp_path)
    app.config["ITAD_KEY_GETTER"] = lambda: ""
    client = app.test_client()
    assert client.post("/api/wishlist/check-prices").get_json() == {
        "checked": 0, "drops": 0}


# ---- stores audit: an ended sale, a stuck latch, a held lock --------------

from datetime import datetime, timedelta, timezone  # noqa: E402

from tests.lock_probe import WriteProbe  # noqa: E402


def _seed(conn, title, itad_id=None, **cols):
    sets = {"title": title, "url": "", "added_at": "2026-01-01", **cols}
    if itad_id:
        sets["itad_id"] = itad_id
    conn.execute(
        "INSERT INTO wishlist (" + ", ".join(sets) + ") VALUES ("
        + ", ".join("?" * len(sets)) + ")", tuple(sets.values()))
    conn.commit()
    return conn.execute("SELECT id FROM wishlist WHERE title = ?",
                        (title,)).fetchone()[0]


def _ago_iso(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(
        timespec="seconds")


SNAPSHOT_COLS = ("last_price_cents", "last_regular_cents", "last_price_cut",
                 "last_price_shop", "last_price_url")


def _on_sale_row(conn, title, itad_id, **extra):
    return _seed(conn, title, itad_id, last_price_cents=1299,
                 last_regular_cents=1999, last_price_cut=35,
                 last_price_shop="Steam", last_price_url="https://s/x",
                 last_checked_at="2026-03-04T09:15:00+00:00",
                 notified_price_cents=1299, drop_ack_cents=1299, **extra)


def _check(conn, answer, **kw):
    return wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=lambda ids: answer, **kw)


def test_a_sale_that_has_ended_stops_being_shown_as_current(tmp_path):
    """ITAD answers only about games that are discounted right now. A game it
    stopped answering for kept its last snapshot FOREVER: a wishlisted game still
    read "-35% EUR 12.99, checked 03-04" three weeks later - on the card and in
    Home's "Price drops" - long after its sale ended (its own history was back
    at full price), and because nothing ever saw the sale END, its
    alert could never re-arm."""
    conn = _conn(tmp_path)
    ended = _on_sale_row(conn, "Starfall Legion 2", "id-u2")
    live = _seed(conn, "Mudfrog", "id-n")
    _check(conn, {"id-n": _prices(6.49, cut=65, regular=18.49)})
    row = wishlist_repo.get_item(conn, ended)
    for col in SNAPSHOT_COLS + ("notified_price_cents", "drop_ack_cents"):
        assert row[col] is None, f"{col} still describes a sale that is over"
    assert row["last_checked_at"] > "2026-03-04T09:15:00+00:00", (
        "we DID look this time; the stamp must say so")
    assert wishlist_repo.get_item(conn, live)["last_price_cents"] == 649


def test_a_forgotten_sale_lets_the_next_one_speak_even_if_dearer(tmp_path):
    conn = _conn(tmp_path)
    ended = _on_sale_row(conn, "Starfall Legion 2", "id-u2")
    _seed(conn, "Mudfrog", "id-n")
    anchor = {"id-n": _prices(6.49, cut=65, regular=18.49)}
    _check(conn, anchor)                       # the sale is over: forgotten
    res = _check(conn, {**anchor,
                        "id-u2": _prices(15.99, cut=20, regular=19.99)})
    assert [d["id"] for d in res["drops"] if d["id"] == ended] == [ended], (
        "the next sale of a game whose last sale ended must be announced, "
        "even though EUR 15.99 is dearer than the EUR 12.99 the user was told about")


def test_a_targeted_row_is_re_armed_when_its_offer_disappears(tmp_path):
    conn = _conn(tmp_path)
    row = _seed(conn, "Cheap", "id-c", alert_below_cents=1000,
                last_price_cents=900, last_regular_cents=900,
                last_price_cut=0, notified_price_cents=900, drop_ack_cents=900)
    _seed(conn, "Mudfrog", "id-n")
    _check(conn, {"id-n": _prices(6.49, cut=65, regular=18.49)})
    got = wishlist_repo.get_item(conn, row)
    assert got["last_price_cents"] is None and got["notified_price_cents"] is None


def test_an_empty_answer_forgets_nothing(tmp_path):
    """A request that came back with nothing at all is indistinguishable from
    a hiccup. Wiping every card on that evidence would turn a bad minute into
    a lost sale memory (and a re-toast of every deal afterwards)."""
    conn = _conn(tmp_path)
    row = _on_sale_row(conn, "Starfall Legion 2", "id-u2")
    _check(conn, {})
    assert wishlist_repo.get_item(conn, row)["last_price_cents"] == 1299


def test_a_failed_request_forgets_nothing(tmp_path):
    conn = _conn(tmp_path)
    row = _on_sale_row(conn, "Starfall Legion 2", "id-u2")

    def boom(ids):
        raise OSError("itad down")

    wishlist_prices.check_wishlist_prices(
        conn, key="k", search=lambda t: None, prices=boom)
    got = wishlist_repo.get_item(conn, row)
    assert got["last_price_cents"] == 1299 and got["notified_price_cents"] == 1299


def test_a_row_that_never_had_an_offer_is_left_alone(tmp_path):
    """VARO has never been priced. There is nothing to forget, and stamping it
    "checked" would claim a price check that found nothing to record."""
    conn = _conn(tmp_path)
    varo = _seed(conn, "VARO", "id-varo")
    _seed(conn, "Mudfrog", "id-n")
    _check(conn, {"id-n": _prices(6.49, cut=65, regular=18.49)})
    assert wishlist_repo.get_item(conn, varo)["last_checked_at"] is None


def test_two_rows_that_share_one_itad_game_both_get_its_price(tmp_path):
    """`parse_search_best` lets an edition suffix find its base game, so two
    rows can legitimately carry one ITAD id. The id -> row map kept only the
    LAST of them and the other never saw a price."""
    conn = _conn(tmp_path)
    a = _seed(conn, "Ironglass", "id-p")
    b = _seed(conn, "Ironglass - Deluxe", "id-p")
    _check(conn, {"id-p": _prices(39.99, cut=33, regular=59.99)})
    assert wishlist_repo.get_item(conn, a)["last_price_cents"] == 3999
    assert wishlist_repo.get_item(conn, b)["last_price_cents"] == 3999


# ---- the alert latch follows the price UP (stores audit S3) ----------------

def _latched(conn, notified, *, title="Ironglass", cut=20, **cols):
    return _seed(conn, title, "id-p", last_price_cents=notified,
                 last_regular_cents=5999, last_price_cut=cut,
                 notified_price_cents=notified, drop_ack_cents=notified, **cols)


def test_a_price_that_climbs_well_past_the_announced_one_moves_the_bar_up(tmp_path):
    """A wishlisted game was announced at EUR 34.99 and now sits at EUR 44.99, still
    "on sale" because a key reseller is ALWAYS discounted against its own list
    price. The latch re-opened only when the cheapest offer stopped being a
    sale, so it never re-opened: about half the rows on a real wishlist sat
    below their current price, silent until the price fell under a number it no
    longer visited."""
    conn = _conn(tmp_path)
    row = _latched(conn, 3499)
    res = _check(conn, {"id-p": _prices(44.99, cut=25, regular=59.99)})
    assert res["drops"] == [], (
        "a HIGHER price is not a drop; the bar moves, nothing is announced")
    got = wishlist_repo.get_item(conn, row)
    assert got["notified_price_cents"] == 4499 and got["drop_ack_cents"] == 4499
    # ...so the next real dip below today's price IS news
    res = _check(conn, {"id-p": _prices(40.99, cut=32, regular=59.99)})
    assert [d["price_cents"] for d in res["drops"]] == [4099]


def test_an_ordinary_wobble_does_not_move_the_bar(tmp_path):
    conn = _conn(tmp_path)
    row = _latched(conn, 3499)
    res = _check(conn, {"id-p": _prices(35.99, cut=40, regular=59.99)})   # +2.9%
    assert res["drops"] == []
    assert wishlist_repo.get_item(conn, row)["notified_price_cents"] == 3499


def test_the_bar_never_moves_up_for_a_row_with_a_price_of_its_own(tmp_path):
    """The user's number is the authority: it re-arms when the price goes back OVER
    it (already guarded above) and not because the price merely wiggled."""
    conn = _conn(tmp_path)
    row = _latched(conn, 500, alert_below_cents=1000)
    _check(conn, {"id-p": _prices(9.0, cut=0, regular=9.0)})              # +80%
    assert wishlist_repo.get_item(conn, row)["notified_price_cents"] == 500


# ---- "official stores only" keeps the Someday gate honest (S22) ------------

def _someday_with_history(conn):
    row = _seed(conn, "A", "id-a", tier="someday")
    wishlist_repo.save_price_history(conn, row, [
        {"at": _ago_iso(100), "cents": 300, "shop": "Kinguin"},
        {"at": _ago_iso(50), "cents": 500, "shop": "Steam"},
        {"at": _ago_iso(10), "cents": 900, "shop": "Steam"}])
    conn.commit()
    return row


def test_official_only_judges_a_someday_row_by_the_official_low(tmp_path):
    """The offer is the cheapest OFFICIAL price, but `history_low` is ITAD's
    all-shops low - which a key reseller usually owns. An official price can
    almost never reach it, so with the switch on, Someday rows went silent."""
    conn = _conn(tmp_path)
    _someday_with_history(conn)
    offer = dict(_prices(5.0, cut=75), shop="Steam", history_low=3.0)
    res = _check(conn, {"id-a": offer}, official_only=True)
    assert len(res["drops"]) == 1, "EUR 5.00 IS the lowest any official store has had"


def test_without_the_switch_the_all_shops_low_is_still_the_yardstick(tmp_path):
    conn = _conn(tmp_path)
    _someday_with_history(conn)
    offer = dict(_prices(5.0, cut=75), shop="Steam", history_low=3.0)
    assert _check(conn, {"id-a": offer}, official_only=False)["drops"] == []


def test_official_only_without_any_official_history_keeps_the_old_yardstick(tmp_path):
    conn = _conn(tmp_path)
    _seed(conn, "A", "id-a", tier="someday")           # no history rows at all
    offer = dict(_prices(5.0, cut=75), shop="Steam", history_low=3.0)
    assert _check(conn, {"id-a": offer}, official_only=True)["drops"] == []
    offer["history_low"] = 5.0
    assert len(_check(conn, {"id-a": offer}, official_only=True)["drops"]) == 1


# ---- no write lock is held across a network call (PERS-11 / S9) ------------

def test_the_price_check_holds_no_write_lock_while_it_waits_for_itad(tmp_path):
    conn = _conn(tmp_path)
    for t in ("One", "Two", "Three"):
        _seed(conn, t)                                  # no itad_id yet
    probe = WriteProbe(tmp_path / "library.db")

    def search(title):
        probe(f"search {title}")
        return f"id-{title}"

    def prices(ids):
        probe("prices")
        return {i: _prices(5.0) for i in ids}

    wishlist_prices.check_wishlist_prices(conn, key="k", search=search,
                                          prices=prices)
    assert probe.attempts == 4 and probe.locked == [], probe.locked


def test_the_history_sync_holds_no_write_lock_while_it_waits_for_itad(tmp_path):
    conn = _conn(tmp_path)
    for t in ("One", "Two", "Three"):
        _seed(conn, t, f"id-{t}")
    probe = WriteProbe(tmp_path / "library.db")

    def history(gid, since):
        probe(f"history {gid}")
        return [{"at": _ago_iso(5), "cents": 500, "shop": "S"}]

    assert wishlist_prices.sync_price_history(conn, key="k", history=history) == 3
    assert probe.attempts == 3 and probe.locked == [], probe.locked


def test_a_history_fetch_that_failed_is_retried_not_stamped_as_empty(
        tmp_path, monkeypatch):
    """`price_history_for_id` swallowed every error into [] and the sync then
    stamped the row "synced" - a network blip cost a week of history. Driven
    through the DEFAULT fetcher, because that is where the swallowing lived."""
    from app import price_compare
    conn = _conn(tmp_path)
    row = _seed(conn, "A", "id-a")

    def down(url, timeout=8):
        raise OSError("offline")

    monkeypatch.setattr(price_compare, "_get_json", down)
    assert wishlist_prices.sync_price_history(conn, key="k") == 0
    assert wishlist_repo.get_item(conn, row)["history_synced_at"] is None
    assert conn.execute("SELECT COUNT(*) FROM wishlist WHERE history_synced_at"
                        " IS NULL").fetchone()[0] == 1, "still due next cycle"


def test_a_history_fetch_that_answered_nothing_is_stamped(tmp_path, monkeypatch):
    """...whereas ITAD answering "nothing yet" (an unreleased game) is a real
    answer and must not be re-asked every cycle."""
    from app import price_compare
    conn = _conn(tmp_path)
    row = _seed(conn, "A", "id-a")
    monkeypatch.setattr(price_compare, "_get_json", lambda url, timeout=8: [])
    assert wishlist_prices.sync_price_history(conn, key="k") == 1
    assert wishlist_repo.get_item(conn, row)["history_synced_at"] is not None


# ---- the drops feed: a named price, and a snapshot nobody refreshed --------

def _feed_titles(client):
    body = client.get("/api/wishlist/drops").get_json()
    return ({r["title"] for r in body["active"]},
            {r["title"] for r in body["unseen"]})


def _feed_app(tmp_path):
    app = create_app(tmp_path)
    return app, _db.connect(tmp_path / "library.db")


def test_a_price_the_user_named_is_toasted_even_when_it_is_not_a_sale(tmp_path):
    """w3-target-price: "tell me under EUR 10" made the checker RECORD a game
    sitting at EUR 9 with no discount - and the drops feed then dropped it,
    because `active` demanded a cut. It was never toasted, never on Home, never
    in the bell: the alert the user asked for existed only in the database."""
    app, conn = _feed_app(tmp_path)
    _seed(conn, "Named", alert_below_cents=1000, last_price_cents=900,
          last_regular_cents=900, last_price_cut=0, notified_price_cents=900,
          last_checked_at=_ago_iso(0))
    _seed(conn, "Over", alert_below_cents=1000, last_price_cents=1200,
          last_regular_cents=1200, last_price_cut=0, notified_price_cents=None,
          last_checked_at=_ago_iso(0))
    _seed(conn, "No target", last_price_cents=900, last_regular_cents=900,
          last_price_cut=0, notified_price_cents=900,
          last_checked_at=_ago_iso(0))
    conn.close()
    active, unseen = _feed_titles(app.test_client())
    assert active == {"Named"}, active
    assert unseen == {"Named"}, unseen


def test_a_named_price_the_user_already_owns_is_not_offered(tmp_path):
    app, conn = _feed_app(tmp_path)
    _seed(conn, "Hades", alert_below_cents=1000, last_price_cents=900,
          last_regular_cents=900, last_price_cut=0, notified_price_cents=900,
          last_checked_at=_ago_iso(0))
    conn.execute("INSERT INTO games (title, sort_title, provider,"
                 " provider_game_id, added_at, updated_at) VALUES"
                 " ('HADES', 'hades', 'epic', 'h', '2026-01-01', '2026-01-01')")
    conn.commit()
    conn.close()
    assert _feed_titles(app.test_client()) == (set(), set())


def test_the_drops_feed_ignores_a_snapshot_nobody_has_refreshed(tmp_path):
    """A real row read "-35% EUR 12.99, checked 03-04" three weeks later. Forgetting
    ended sales is the fix; this is the backstop for when checks cannot run at
    all (no key, ITAD down for days) - without it the Home row would show a
    sale from last month as if it were on today."""
    app, conn = _feed_app(tmp_path)
    for title, age in (("Fresh", 0.2), ("Last night", 1), ("Old", 20)):
        _seed(conn, title, last_price_cents=1000, last_regular_cents=2000,
              last_price_cut=50, notified_price_cents=1000,
              last_checked_at=_ago_iso(age))
    _seed(conn, "Unstamped", last_price_cents=1000, last_regular_cents=2000,
          last_price_cut=50, notified_price_cents=1000)
    conn.close()
    active, unseen = _feed_titles(app.test_client())
    assert active == {"Fresh", "Last night", "Unstamped"}, active
    assert unseen == active


def test_the_staleness_window_is_two_scan_intervals_but_never_under_three_days():
    from datetime import timedelta
    f = wishlist_prices.snapshot_max_age
    assert f({"auto_scan": {"interval_hours": 6}}) == timedelta(hours=72)
    assert f({"auto_scan": {"interval_hours": 0}}) == timedelta(hours=72)
    assert f({}) == timedelta(hours=72)
    assert f({"auto_scan": {"interval_hours": 48}}) == timedelta(hours=96)
    assert f({"auto_scan": {"interval_hours": "junk"}}) == timedelta(hours=72)


# ---- rematch: the old game's history goes with the old game ----------------

def _rematch_app(tmp_path, *, key="k"):
    app = create_app(tmp_path)
    app.config["ITAD_KEY_GETTER"] = lambda: key
    app.config["ITAD_SEARCH"] = lambda title: "uuid-right"
    app.config["ITAD_PRICES"] = lambda ids: {"uuid-right": _prices(12.5)}
    app.config["ITAD_HISTORY"] = lambda gid, since: (
        [{"at": _ago_iso(3), "cents": 1250, "shop": "GOG"}]
        if gid == "uuid-right" else [])
    client = app.test_client()
    item = client.post("/api/wishlist", json={
        "title": "Game", "url": "https://example.com"}).get_json()
    conn = _db.connect(tmp_path / "library.db")
    conn.execute("UPDATE wishlist SET itad_id = 'uuid-wrong',"
                 " history_synced_at = ? WHERE id = ?", (_ago_iso(1), item["id"]))
    wishlist_repo.save_price_history(conn, item["id"], [
        {"at": _ago_iso(200), "cents": 9999, "shop": "Steam"}])
    conn.close()
    return client, item["id"]


def test_rematch_throws_away_the_wrong_games_price_history(tmp_path):
    """The match nulled `itad_id` and the snapshot but kept the old game's
    year of prices and its "synced a day ago" stamp - so the sparkline and the
    "is this a good price?" verdict kept judging the new match by the OLD
    game's numbers, for a week, until the stamp came due."""
    client, wid = _rematch_app(tmp_path)
    client.post(f"/api/wishlist/{wid}/rematch")
    hist = client.get("/api/wishlist/price-history").get_json()["history"]
    cents = [p["cents"] for p in hist.get(str(wid), [])]
    assert 9999 not in cents, "the wrong game's prices survived the rematch"
    assert cents == [1250], "the right game's history should be fetched at once"


def test_rematch_without_a_key_still_forgets_the_old_history(tmp_path):
    client, wid = _rematch_app(tmp_path, key="")
    client.post(f"/api/wishlist/{wid}/rematch")
    assert client.get("/api/wishlist/price-history").get_json()["history"] == {}
    conn = _db.connect(tmp_path / "library.db")
    assert conn.execute("SELECT history_synced_at FROM wishlist WHERE id = ?",
                        (wid,)).fetchone()[0] is None
    conn.close()
