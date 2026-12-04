"""Generic one-shot notices (wave 2, additions round 2): migration 0022, the
add/unseen/ack core, and the release/freebie/free-now/bundle checkers. All
fetchers injected — no network."""
from app import db as _db


def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


def test_migration_notices_and_release_date(tmp_path):
    conn = _conn(tmp_path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(notices)")}
    assert {"kind", "ref", "title", "body", "url", "image",
            "created_at", "seen_at"} <= cols
    assert "release_date" in {r[1] for r in
                              conn.execute("PRAGMA table_info(wishlist)")}


# ---- core ------------------------------------------------------------------

def test_add_is_once_ever_and_unseen_ack(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    assert notices.add(conn, "freebie", "u1", title="Free: X", url="https://e/x")
    assert not notices.add(conn, "freebie", "u1", title="Free: X")   # dedupe
    items = notices.unseen(conn)
    assert len(items) == 1 and items[0]["title"] == "Free: X"
    notices.ack(conn, items[0]["id"])
    assert notices.unseen(conn) == []


def test_add_calls_notify_only_when_new(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    pings = []
    notices.add(conn, "release", "1", title="Out", notify=lambda t, b: pings.append(t))
    notices.add(conn, "release", "1", title="Out", notify=lambda t, b: pings.append(t))
    assert pings == ["Out"]


# ---- release-day checker ----------------------------------------------------

def test_release_check_fires_on_fresh_release_only(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO wishlist (title,url,added_at,igdb_id) VALUES"
                 " ('Ironglass','https://s/p','2026-01-01',111)")
    conn.execute("INSERT INTO wishlist (title,url,added_at,igdb_id) VALUES"
                 " ('Old Game','','2026-01-01',222)")
    conn.commit()
    dates = {111: "2026-07-07", 222: "2020-05-01"}
    n = notices.check_releases(conn, fetch_dates=lambda ids: dates,
                               today=lambda: "2026-07-07")
    assert n == 1
    (it,) = notices.unseen(conn)
    assert "Ironglass" in it["title"] and it["kind"] == "release"
    assert it["url"] == "https://s/p"
    # cached date, second run: no re-fire, and rows with a past date are not
    # re-queried (fetch_dates must not even be needed)
    assert notices.check_releases(conn, fetch_dates=lambda ids: {},
                                  today=lambda: "2026-07-07") == 0


def test_release_check_refetches_future_dates(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO wishlist (title,url,added_at,igdb_id,release_date)"
                 " VALUES ('Delayed','','2026-01-01',333,'2026-09-01')")
    conn.commit()
    # the date slipped forward — checker re-asks and updates the cache
    notices.check_releases(conn, fetch_dates=lambda ids: {333: "2026-12-01"},
                           today=lambda: "2026-07-07")
    row = conn.execute("SELECT release_date FROM wishlist").fetchone()[0]
    assert row == "2026-12-01"


# ---- freebie + free-now checkers ---------------------------------------------

def test_two_freebies_without_a_page_slug_both_announce(tmp_path):
    """Epic sometimes serves an offer with no slug; the fetcher then falls back
    to the generic free-games URL. That URL was the notice's ref, and the table
    is UNIQUE(kind, ref) — so the SECOND such freebie (and every one after it,
    forever) was silently dropped."""
    from app import notices
    conn = _conn(tmp_path)
    generic = "https://store.epicgames.com/en-US/free-games"
    offers = [{"title": "Game One", "store_url": generic, "source": "epic"},
              {"title": "Game Two", "store_url": generic, "source": "epic"}]
    assert notices.check_freebies(conn, offers) == 2
    assert len(notices.unseen(conn)) == 2
    assert notices.check_freebies(conn, offers) == 0      # still once each


def test_a_wishlist_game_turning_free_pops_once_not_twice(tmp_path):
    """The price watcher announces "€0.00 · −100% · Steam" and the free-now
    checker announced "is free right now" for the same row in the same tick."""
    from app import notices
    conn = _conn(tmp_path)
    # (a regular price above zero: these two were CUT to nothing, they are not
    # free-to-play games - see test_a_game_that_is_always_free_...)
    conn.execute("INSERT INTO wishlist (title, url, added_at, last_price_cents,"
                 " last_regular_cents, notified_price_cents) VALUES ('Freebie',"
                 " '', '2026-01-01', 0, 1999, 0)")
    conn.execute("INSERT INTO wishlist (title, url, added_at, last_price_cents,"
                 " last_regular_cents) VALUES ('Quietly Free', '', '2026-01-01',"
                 " 0, 1999)")
    conn.commit()
    assert notices.check_free_now(conn) == 1
    (it,) = notices.unseen(conn)
    assert "Quietly Free" in it["title"]


def test_freebie_check_once_per_offer(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    offers = [{"title": "Pocket Comet 2", "was": "€35.99",
               "end": "2026-07-09T15:00:00.000Z",
               "store_url": "https://epic/rcg2", "source": "epic",
               "image": "https://img/rcg2.png"}]
    # (a fixed clock: an offer whose end date has passed is never announced,
    # and this fixture's week is long gone)
    now = _at("2026-07-08T10:00:00+00:00")
    assert notices.check_freebies(conn, offers, now=now) == 1
    (it,) = notices.unseen(conn)
    assert it["kind"] == "freebie" and "Pocket Comet 2" in it["title"]
    assert "Epic" in it["title"] or "Epic" in it["body"]
    assert notices.check_freebies(conn, offers, now=now) == 0    # once, ever


def test_free_now_fires_for_zero_price_wishlist_rows(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO wishlist (title,url,added_at,last_price_cents,"
                 "last_regular_cents,last_price_shop,last_price_url) VALUES"
                 " ('Rail Rascals 2','','2026-01-01',0,1999,'Steam','https://s/rr2')")
    conn.execute("INSERT INTO wishlist (title,url,added_at,last_price_cents)"
                 " VALUES ('Paid Game','','2026-01-01',499)")
    conn.commit()
    assert notices.check_free_now(conn) == 1
    (it,) = notices.unseen(conn)
    assert it["kind"] == "freenow" and "Rail Rascals 2" in it["title"]
    assert notices.check_free_now(conn) == 0


# ---- bundle checker ----------------------------------------------------------

def test_bundle_check_matches_wishlist_itad_ids(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO wishlist (title,url,added_at,itad_id) VALUES"
                 " ('Field of Glory: Empires','','2026-01-01','uuid-fog')")
    conn.commit()
    bundles = [{"id": 16361, "title": "Build Your Own FoG Bundle",
                "shop": "Fanatical", "url": "https://fanatical/x",
                "expiry": "2026-08-09T17:00:00+02:00",
                "game_ids": ["uuid-fog"],
                "game_titles": {"uuid-fog": "Field of Glory: Empires"}}]
    assert notices.check_bundles(conn, bundles) == 1
    (it,) = notices.unseen(conn)
    assert it["kind"] == "bundle" and "Field of Glory" in it["title"]
    assert notices.check_bundles(conn, bundles) == 0
    # no wishlist match → silent
    assert notices.check_bundles(conn, [{"id": 2, "title": "B", "shop": "S",
                                         "url": "", "expiry": "",
                                         "game_ids": ["other"],
                                         "game_titles": {}}]) == 0


# ---- check_all ---------------------------------------------------------------

def test_notices_routes(tmp_path):
    from app import notices
    from app.server import create_app
    app = create_app(tmp_path)
    client = app.test_client()
    import app.db as adb
    conn = adb.connect(tmp_path / "library.db")
    notices.add(conn, "freebie", "u9", title="Free: Y", url="https://e/y")
    conn.close()
    feed = client.get("/api/notices").get_json()
    assert len(feed["unseen"]) == 1 and feed["unseen"][0]["title"] == "Free: Y"
    nid = feed["unseen"][0]["id"]
    assert client.post("/api/notices/ack", json={"id": nid}).status_code == 200
    assert client.get("/api/notices").get_json()["unseen"] == []


def test_acking_a_notice_without_a_usable_id_is_a_400_not_a_crash(tmp_path):
    from app.server import create_app
    client = create_app(tmp_path).test_client()
    for body in ({"id": "x"}, {"id": None}, {}):
        assert client.post("/api/notices/ack", json=body).status_code == 400, body


def test_check_all_fires_a_real_gog_giveaway(tmp_path):
    """fetch_gog_giveaway returns a LIST (0 or 1 offers) — check_all must
    extend the offers with it, not append the list itself. The nested list
    crashed the freebie checker the moment GOG actually ran a giveaway."""
    from app import notices
    conn = _conn(tmp_path)
    gog = [{"title": "Cyberpunk 2077", "image": None, "was": "€59.99",
            "start": None, "end": None, "source": "gog",
            "store_url": "https://www.gog.com/game/cyberpunk"}]
    res = notices.check_all(
        conn, settings={"itad_api_key": ""},
        igdb_factory=lambda: None,
        epic_fetch=lambda: {"now": [{"title": "Epic Freebie",
                                     "store_url": "https://epic/x"}],
                            "next": []},
        gog_fetch=lambda: gog, bundles_fetch=lambda: [])
    assert res["freebie"] == 2          # the Epic one AND the GOG one
    titles = [n["title"] for n in notices.unseen(conn)]
    assert any("Cyberpunk" in t and "GOG" in t for t in titles)


def test_check_all_is_failsoft_per_feed(tmp_path):
    from app import notices
    conn = _conn(tmp_path)

    def boom():
        raise RuntimeError("down")

    res = notices.check_all(
        conn, settings={"itad_api_key": ""},
        igdb_factory=lambda: None, epic_fetch=boom, gog_fetch=boom,
        bundles_fetch=boom)
    assert res == {"release": 0, "freebie": 0, "freenow": 0, "bundle": 0}


# ---- "a quieter Store" (display.store_alerts, w3-free-only) ------------------

def test_the_default_answer_is_the_widest_one():
    """A setting that ships quieter than the app used to be is a silent
    regression for anyone who never opens Settings. "deals" is the widest of
    the three answers OFFERED (it is still narrower than the app was before
    the setting: a 30% cut no longer toasts unless the user named a price), so it is
    what a fresh install gets."""
    from app import config
    assert config.DEFAULT_SETTINGS["display"]["store_alerts"] == "deals"


def test_store_alert_modes_decide_in_one_place():
    """The whole table, because this is the only thing that decides."""
    from app.notices import store_alert_allowed as ok

    # free games are free under both answers that aren't "off"
    for mode in ("deals", "free"):
        assert ok(mode, "freebie")
        assert ok(mode, "freenow")
    # a price cut is a deal only when it is a real one, and only under "deals"
    assert ok("deals", "drop", cut=60)
    assert not ok("deals", "drop", cut=30)
    assert not ok("free", "drop", cut=90)
    # a bundle still costs money, so it is a deal, not a freebie
    assert ok("deals", "bundle")
    assert not ok("free", "bundle")
    # "nothing" means nothing
    for kind in ("freebie", "freenow", "bundle", "drop"):
        assert not ok("off", kind, cut=99)
    # a release day is news about a game and an achievement is orbit's own —
    # neither is a shop's offer, so neither is ever gated
    for mode in ("deals", "free", "off"):
        assert ok(mode, "release")
        assert ok(mode, "achievement")


def test_a_price_the_user_typed_by_hand_still_speaks_under_a_quieter_store():
    """w3-target-price: `alert_below_cents` is the authority, and a global
    "which deals" answer is exactly the kind of guess that ruling forbids.
    Only switching the shops OFF outright silences it — that is the user's call."""
    from app.notices import store_alert_allowed as ok
    assert ok("free", "drop", cut=5, targeted=True)
    assert ok("deals", "drop", cut=5, targeted=True)
    assert not ok("off", "drop", cut=5, targeted=True)


def test_check_all_asks_no_shop_it_was_told_to_ignore(tmp_path):
    """"Off" must not merely drop the notice — it must not make the request."""
    from app import notices
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO wishlist (title,url,added_at,itad_id,"
                 " last_price_cents, last_regular_cents) VALUES ('Freebie','',"
                 " '2026-01-01', 'uuid-1', 0, 1999)")
    conn.commit()
    asked = []

    def epic():
        asked.append("epic")
        return {"now": [{"title": "Epic Freebie",
                         "store_url": "https://epic/x"}], "next": []}

    def bundles():
        asked.append("bundles")
        return [{"id": 7, "title": "Big bundle", "game_ids": ["uuid-1"]}]

    res = notices.check_all(
        conn, settings={"itad_api_key": "k",
                        "display": {"store_alerts": "off"}},
        igdb_factory=lambda: None, epic_fetch=epic, gog_fetch=lambda: [],
        bundles_fetch=bundles)
    assert res == {"release": 0, "freebie": 0, "freenow": 0, "bundle": 0}
    assert asked == [], f"a silenced shop was still fetched: {asked}"
    assert notices.unseen(conn) == []


def test_free_only_keeps_the_giveaways_and_drops_the_bundle(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO wishlist (title,url,added_at,itad_id,"
                 " last_price_cents, last_regular_cents) VALUES ('Freebie','',"
                 " '2026-01-01', 'uuid-1', 0, 1999)")
    conn.commit()
    res = notices.check_all(
        conn, settings={"itad_api_key": "k",
                        "display": {"store_alerts": "free"}},
        igdb_factory=lambda: None,
        epic_fetch=lambda: {"now": [{"title": "Epic Freebie",
                                     "store_url": "https://epic/x"}]},
        gog_fetch=lambda: [],
        bundles_fetch=lambda: [{"id": 7, "title": "Big bundle",
                                "game_ids": ["uuid-1"]}])
    assert res["freebie"] == 1 and res["freenow"] == 1
    assert res["bundle"] == 0, "a bundle still costs money — it is not free"


def _drop_row(conn, title, *, cut, cents=1000, target=None):
    conn.execute(
        "INSERT INTO wishlist (title, url, added_at, last_price_cents,"
        " last_regular_cents, last_price_cut, notified_price_cents,"
        " alert_below_cents) VALUES (?, '', '2026-01-01', ?, 5000, ?, ?, ?)",
        (title, cents, cut, cents, target))
    conn.commit()


def test_the_drops_feed_speaks_only_about_the_deals_the_user_asked_for(tmp_path):
    """The toast, the tray balloon and the bell's badge all read `unseen`, so
    the filter belongs on the feed — not repeated in three consumers."""
    import app.db as adb
    from app import config
    from app.server import create_app

    app = create_app(tmp_path)
    conn = adb.connect(tmp_path / "library.db")
    _drop_row(conn, "Small cut", cut=30)
    _drop_row(conn, "Big cut", cut=70)
    _drop_row(conn, "My price", cut=10, cents=400, target=500)
    conn.close()
    client = app.test_client()

    def feed():
        body = client.get("/api/wishlist/drops").get_json()
        return ({r["title"] for r in body["unseen"]},
                {r["title"] for r in body["active"]})

    unseen, active = feed()
    assert unseen == {"Big cut", "My price"}, unseen
    assert active == {"Small cut", "Big cut", "My price"}, (
        "the wishlist and Home's price-drop row are places you went looking — "
        "quietening the alerts must not empty them")

    settings = config.load_settings(tmp_path)
    settings["display"]["store_alerts"] = "free"
    config.save_settings(tmp_path, settings)
    unseen, active = feed()
    assert unseen == {"My price"}, unseen

    settings["display"]["store_alerts"] = "off"
    config.save_settings(tmp_path, settings)
    unseen, active = feed()
    assert unseen == set(), unseen
    assert len(active) == 3


# ---- stores audit S5/S15: release dates for rows that never had an igdb_id --

def _wl(conn, title, **cols):
    sets = {"title": title, "url": "", "added_at": "2026-01-01", **cols}
    conn.execute("INSERT INTO wishlist (" + ", ".join(sets) + ") VALUES ("
                 + ", ".join("?" * len(sets)) + ")", tuple(sets.values()))
    conn.commit()
    return conn.execute("SELECT id FROM wishlist WHERE title = ?",
                        (title,)).fetchone()[0]


def _igdb_of(conn, row_id):
    return conn.execute("SELECT igdb_id, igdb_checked_at FROM wishlist"
                        " WHERE id = ?", (row_id,)).fetchone()


def test_a_row_with_no_igdb_id_gets_the_one_it_can_prove(tmp_path):
    """Release dates, the calendar and "X is out" only existed for rows with an
    igdb_id - and only the hand-typed autocomplete ever set one. Most rows of a
    real wishlist had none, so its notices table never held a `release` row."""
    from app import notices
    conn = _conn(tmp_path)
    steam = _wl(conn, "Cinder Moth", source="steam", source_id="9000005")
    manual = _wl(conn, "Brine: Divers Of Kelport")
    unknown = _wl(conn, "Not On IGDB Yet")
    asked = []

    def by_store(source, source_id):
        asked.append(("store", source, source_id))
        return {("steam", "9000005"): 1001}.get((source, source_id))

    def by_title(title):
        asked.append(("title", title))
        return {"Brine: Divers Of Kelport": 2002}.get(title)

    assert notices.backfill_igdb_ids(conn, by_store=by_store,
                                     by_title=by_title) == 2
    assert _igdb_of(conn, steam)["igdb_id"] == 1001
    assert _igdb_of(conn, manual)["igdb_id"] == 2002
    assert _igdb_of(conn, unknown)["igdb_id"] is None
    # the store id is tried before any title guess, and a hit stops the search
    assert ("title", "Cinder Moth") not in asked
    # every row that was ASKED about is stamped, hit or miss
    assert all(_igdb_of(conn, r)["igdb_checked_at"] for r in (steam, manual, unknown))


def test_a_game_igdb_does_not_know_yet_is_asked_about_once_a_week(tmp_path):
    from datetime import datetime, timedelta, timezone
    from app import notices
    conn = _conn(tmp_path)
    row = _wl(conn, "Not On IGDB Yet")
    calls = []

    def by_title(title):
        calls.append(title)
        return None

    t0 = datetime(2026, 11, 2, tzinfo=timezone.utc)
    for when in (t0, t0 + timedelta(days=3), t0 + timedelta(days=8)):
        notices.backfill_igdb_ids(conn, by_store=lambda s, i: None,
                                  by_title=by_title, now=lambda w=when: w)
    assert calls == ["Not On IGDB Yet"] * 2, (
        "asked at day 0 and again at day 8, but not at day 3")
    assert _igdb_of(conn, row)["igdb_id"] is None


def test_igdb_being_down_is_not_a_miss_and_stops_the_pass(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    rows = [_wl(conn, t) for t in ("One", "Two", "Three")]
    calls = []

    def by_title(title):
        calls.append(title)
        raise OSError("igdb unreachable")

    assert notices.backfill_igdb_ids(conn, by_store=lambda s, i: None,
                                     by_title=by_title) == 0
    assert calls == ["One"], "no point asking twenty more times while it is down"
    assert all(_igdb_of(conn, r)["igdb_checked_at"] is None for r in rows), (
        "a failed call is not an answer: retry next cycle")


def test_one_title_igdb_rejects_costs_that_row_not_the_pass(tmp_path):
    from app import notices
    from app.metadata.igdb import IGDBError
    conn = _conn(tmp_path)
    bad = _wl(conn, "A Title IGDB Chokes On")
    good = _wl(conn, "Fine Game")

    def by_title(title):
        if title.startswith("A Title"):
            raise IGDBError("IGDB 400")
        return 77

    assert notices.backfill_igdb_ids(conn, by_store=lambda s, i: None,
                                     by_title=by_title) == 1
    assert _igdb_of(conn, good)["igdb_id"] == 77
    assert _igdb_of(conn, bad)["igdb_checked_at"], (
        "IGDB answered, and the answer was no: stamped so it is not retried "
        "(and blocking the rows behind it) every cycle")


def test_the_backfill_is_capped_per_cycle(tmp_path):
    from app import notices
    conn = _conn(tmp_path)
    for i in range(10):
        _wl(conn, f"Game {i}")
    seen = []
    notices.backfill_igdb_ids(conn, by_store=lambda s, i: None,
                              by_title=lambda t: seen.append(t) or None, limit=4)
    assert len(seen) == 4


class _FakeIGDB:
    """Just enough of IGDBClient for the release path."""

    def __init__(self, titles=None, steam=None, released=None):
        self.titles = titles or {}            # search term -> [ {id, name} ]
        self.steam = steam or {}
        self.released = released or {}        # igdb id -> epoch seconds
        self.queries = []

    def search(self, name, limit=10):
        return self.titles.get(name, [])

    def game_id_by_steam_appid(self, appid):
        return self.steam.get(appid)

    def game_id_by_gog_id(self, pid):
        return None

    def _query(self, endpoint, body):
        self.queries.append(body)
        import re
        ids = [int(i) for i in re.search(r"\(([\d,]+)\)", body).group(1).split(",")]
        return [{"id": i, "first_release_date": self.released[i]}
                for i in ids if i in self.released]


def test_title_matching_is_exact_after_normalising_and_never_a_guess():
    from app import notices
    igdb = _FakeIGDB(titles={
        "Brine: Divers Of Kelport": [{"id": 5, "name": "BRINE: Divers of Kelport"}],
        "Elden Ring": [{"id": 10, "name": "Elden Ring: Nightreign"},
                       {"id": 11, "name": "Elden Ring Shadow of the Erdtree"}],
        "Prey": [{"id": 20, "name": "Prey"}, {"id": 21, "name": "PREY"}],
        "ELDEN RING": [{"id": 12, "name": "Elden Ring"}],
        "Pokemon Cafe": [{"id": 30, "name": "Pokémon Café"}]})
    find = notices._igdb_by_title(igdb)
    assert find("Brine: Divers Of Kelport") == 5, "case is not a difference"
    assert find("ELDEN RING") == 12
    assert find("Pokemon Cafe") == 30, "accents are not a difference"
    assert find("Elden Ring") is None, "a sequel/DLC is not the game"
    assert find("Prey") is None, "two games with one name: refuse to guess"
    assert find("") is None and find("Zzz Nothing") is None


def test_check_all_finds_release_dates_for_rows_that_had_no_igdb_id(tmp_path):
    """The whole path: a Steam wishlist import has no igdb_id, the backfill
    finds one through the store id, the batched date query fills the date, and
    a game that came out today finally produces a `release` notice."""
    import calendar
    from datetime import date, datetime, timezone
    from app import notices
    conn = _conn(tmp_path)
    today = date.today()
    ts = calendar.timegm(datetime(today.year, today.month, today.day,
                                  tzinfo=timezone.utc).timetuple())
    row = _wl(conn, "Cinder Moth", source="steam", source_id="9000005",
              url="https://store.steampowered.com/app/9000005/")
    igdb = _FakeIGDB(steam={"9000005": 1001}, released={1001: ts})
    res = notices.check_all(conn, settings={"itad_api_key": ""},
                            igdb_factory=lambda: igdb, epic_fetch=None,
                            gog_fetch=None, bundles_fetch=None)
    assert res["release"] == 1
    got = conn.execute("SELECT igdb_id, release_date FROM wishlist WHERE id = ?",
                       (row,)).fetchone()
    assert got["igdb_id"] == 1001 and got["release_date"] == today.isoformat()
    (note,) = notices.unseen(conn)
    assert note["kind"] == "release" and "Cinder Moth" in note["title"]


def test_release_dates_are_fetched_in_chunks_with_an_explicit_limit(tmp_path):
    """`where id = (...)` with no `limit` returns IGDB's default 10 rows, so a
    wishlist of more than ten games silently got dates for ten of them; and one
    hundred-odd ids in one query body is asking for a 400."""
    from app import notices
    ids = list(range(1000, 1250))
    igdb = _FakeIGDB(released={i: 1_900_000_000 for i in ids})
    out = notices._igdb_dates(igdb)(ids)
    assert len(out) == 250, "every id must come back, not just the first page"
    assert len(igdb.queries) == 3
    for q in igdb.queries:
        assert "limit 500;" in q
        assert q.count(",") + 1 <= 100


def test_an_igdb_id_that_is_not_a_number_never_reaches_the_query():
    from app import notices
    igdb = _FakeIGDB(released={5: 1_900_000_000})
    out = notices._igdb_dates(igdb)([5, "1); fields *", None, True])
    assert out == {5: "2030-03-17"}
    assert all("fields *" not in q for q in igdb.queries)


# ---- stores audit S11: no notice title starts with an emoji ----------------

def _migrate_to(conn, upto):
    """Apply migrations 0001..upto - the library as it really is on disk."""
    conn.execute("CREATE TABLE IF NOT EXISTS schema_meta (version INTEGER NOT NULL)")
    conn.execute("INSERT INTO schema_meta (version) VALUES (0)")
    for path in sorted(_db.MIGRATIONS_DIR.glob("*.sql")):
        number = int(path.name.split("_")[0])
        if number <= upto:
            conn.executescript(path.read_text(encoding="utf-8"))
            conn.execute("PRAGMA foreign_keys = ON")
            conn.execute("UPDATE schema_meta SET version = ?", (number,))
    conn.commit()


GIFT, ROCKET, VS16 = "\U0001F381", "\U0001F680", "️"


def test_migration_strips_the_emoji_old_notices_were_stored_with(tmp_path):
    """Freebie notices stored by older builds start with a gift pictograph and
    still show it in the bell. Only a LEADING emoji goes: one inside a title is
    the game's own name."""
    conn = _db.connect(tmp_path / "t.db")
    _migrate_to(conn, 28)
    rows = [("a", f"{GIFT} Free on Epic: Pocket Comet 2"),
            ("b", f"{ROCKET} Ironglass is out"),
            ("c", f"{GIFT}{VS16} Free on GOG: X"),
            ("d", "Free on Epic: Mudfrog"),
            ("e", f"Achievement unlocked — {GIFT} Gift Wrapped"),
            ("f", f"{GIFT}NoSpace")]
    for ref, title in rows:
        conn.execute("INSERT INTO notices (kind, ref, title, created_at)"
                     " VALUES ('freebie', ?, ?, '2026-07-07')", (ref, title))
    conn.commit()
    assert _db.migrate(conn) >= 29
    got = {r["ref"]: r["title"] for r in conn.execute("SELECT ref, title FROM notices")}
    assert got["a"] == "Free on Epic: Pocket Comet 2"
    assert got["b"] == "Ironglass is out"
    assert got["c"] == "Free on GOG: X"
    assert got["d"] == "Free on Epic: Mudfrog"
    assert got["e"] == f"Achievement unlocked — {GIFT} Gift Wrapped"
    assert got["f"] == "NoSpace"
    assert _db.migrate(conn) == _db.latest_schema_version()      # idempotent
    assert {r["ref"]: r["title"] for r in conn.execute(
        "SELECT ref, title FROM notices")} == got


def test_migration_adds_the_igdb_check_stamp_without_touching_rows(tmp_path):
    conn = _db.connect(tmp_path / "t.db")
    _migrate_to(conn, 28)
    conn.execute("INSERT INTO wishlist (title, url, added_at, igdb_id)"
                 " VALUES ('Ironglass', '', '2026-01-01', 990030)")
    conn.commit()
    _db.migrate(conn)
    row = conn.execute("SELECT title, igdb_id, igdb_checked_at FROM wishlist"
                       ).fetchone()
    assert (row["title"], row["igdb_id"], row["igdb_checked_at"]) == (
        "Ironglass", 990030, None)


def _starts_with_emoji(text):
    return bool(text) and 0x1F000 <= ord(text[0]) <= 0x1FAFF


def test_no_checker_ever_files_a_title_that_starts_with_an_emoji(tmp_path):
    """The bell derives its icon from the notice's kind, so an emoji in the
    title is duplicate AND banned. Every checker, run on real-shaped data."""
    import calendar
    from datetime import date, datetime, timezone
    from app import notices
    conn = _conn(tmp_path)
    today = date.today()
    ts = calendar.timegm(datetime(today.year, today.month, today.day,
                                  tzinfo=timezone.utc).timetuple())
    _wl(conn, "Out Today", igdb_id=1, url="https://s/o")
    _wl(conn, "Freebie Row", last_price_cents=0, last_regular_cents=1999,
        last_price_cut=100, last_price_shop="Steam", itad_id="uuid-1")
    notices.check_all(
        conn, settings={"itad_api_key": "k"},
        igdb_factory=lambda: _FakeIGDB(released={1: ts}),
        epic_fetch=lambda: {"now": [{"title": "Epic Game", "store_url": "https://e/x",
                                     "source": "epic", "was": "€9.99"}]},
        gog_fetch=lambda: [{"title": "Gog Game", "store_url": "https://g/x",
                            "source": "gog"}],
        bundles_fetch=lambda: [{"id": 1, "title": "Bundle", "game_ids": ["uuid-1"]}])
    got = notices.unseen(conn)
    assert {n["kind"] for n in got} == {"release", "freebie", "freenow", "bundle"}
    assert [n["title"] for n in got if _starts_with_emoji(n["title"])] == []


# ---- stores audit S8/S20: "free right now" and "in a bundle" -----------------

def test_a_game_that_is_always_free_is_not_free_right_now(tmp_path):
    """A permanently free-to-play wishlist game has a price of 0 every day of
    its life, and was announced as "is free right now ... try it while it
    lasts". The event is a price being CUT to nothing, so there has to be a
    price that was cut: a discount, or a regular price above zero."""
    from app import notices
    conn = _conn(tmp_path)
    _wl(conn, "Skyward Realms Online", last_price_cents=0, last_regular_cents=0,
        last_price_cut=0)
    _wl(conn, "Unknown history", last_price_cents=0)
    _wl(conn, "Giveaway", last_price_cents=0, last_regular_cents=2999,
        last_price_cut=100)
    _wl(conn, "Cut to nothing", last_price_cents=0, last_price_cut=100)
    assert notices.check_free_now(conn) == 2
    assert sorted(n["title"] for n in notices.unseen(conn)) == [
        "Cut to nothing is free right now", "Giveaway is free right now"]


def test_free_right_now_and_in_a_bundle_skip_games_the_user_already_owns(tmp_path):
    """The wishlist keeps a game after it is bought (it just wears an "in
    library" badge), and the notice checkers kept announcing it: "Hades is free
    right now" for a game already on the shelf."""
    from app import notices
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO games (title, sort_title, provider,"
                 " provider_game_id, added_at, updated_at) VALUES"
                 " ('HADES', 'hades', 'epic', 'h1', '2026-01-01', '2026-01-01')")
    conn.commit()
    for t in ("Hades", "Fresh"):
        _wl(conn, t, last_price_cents=0, last_regular_cents=2499,
            last_price_cut=100, itad_id=f"uuid-{t}")
    assert notices.check_free_now(conn) == 1
    bundle = {"id": 9, "title": "Big bundle", "shop": "Humble", "url": "",
              "expiry": "", "game_ids": ["uuid-Hades", "uuid-Fresh"]}
    assert notices.check_bundles(conn, [bundle]) == 1
    titles = sorted(n["title"] for n in notices.unseen(conn))
    assert titles == ["Fresh is free right now", "Fresh is in a bundle"]


# ---- stores audit S12/S13/S19: freebies --------------------------------------

def _epic(title, start="2026-06-18T15:00:00.000Z", end="2026-06-25T15:00:00.000Z",
          url=None, **kw):
    return {"title": title, "store_url": url or f"https://epic/{title}",
            "source": "epic", "start": start, "end": end, **kw}


def _at(iso):
    from datetime import datetime
    return lambda: datetime.fromisoformat(iso)


def test_an_epic_title_that_runs_again_is_announced_again(tmp_path):
    """A freebie's identity was its title alone, and the table is UNIQUE(kind,
    ref): the second time Epic gave the same game away (they re-run them) the
    notice was silently dropped, for ever."""
    from app import notices
    conn = _conn(tmp_path)
    first = _epic("Borderlands 2", "2026-01-08T16:00:00.000Z",
                  "2026-01-15T16:00:00.000Z")
    again = _epic("Borderlands 2", "2026-09-10T15:00:00.000Z",
                  "2026-09-17T15:00:00.000Z")
    assert notices.check_freebies(conn, [first], now=_at("2026-01-09T10:00:00+00:00")) == 1
    assert notices.check_freebies(conn, [first], now=_at("2026-01-09T16:00:00+00:00")) == 0
    assert notices.check_freebies(conn, [again], now=_at("2026-09-11T10:00:00+00:00")) == 1
    assert len(notices.unseen(conn)) == 2


def test_two_gog_giveaways_never_share_one_notice(tmp_path):
    """Every GOG giveaway whose banner title the regex misses was named "Free
    on GOG", so all of them collided on the one ref `gog:Free on GOG`."""
    from app import notices
    conn = _conn(tmp_path)
    a = {"title": "Free on GOG", "store_url": "https://www.gog.com/en/game/aaa",
         "source": "gog", "start": None, "end": None}
    b = dict(a, store_url="https://www.gog.com/en/game/bbb")
    now = _at("2026-11-02T10:00:00+00:00")
    assert notices.check_freebies(conn, [a], now=now) == 1
    assert notices.check_freebies(conn, [b], now=now) == 1
    assert notices.check_freebies(conn, [a, b], now=now) == 0


def test_a_freebie_announced_under_an_older_ref_scheme_is_not_announced_twice(tmp_path):
    """Two rows with ref = the store URL and two with ref = "epic:<title>" were
    the SAME two giveaways, announced twice because the ref scheme changed
    between two scan cycles. Whatever the ref scheme, an offer announced in the
    last three weeks is not news again."""
    from app import notices
    conn = _conn(tmp_path)
    offer = _epic("Harbor Lights Inn", "2026-08-06T15:00:00.000Z", "2026-08-13T15:00:00.000Z",
                  url="https://store.epicgames.com/en-US/p/harbor-lights-inn-1a2b3c")
    for ref in (offer["store_url"], "epic:Harbor Lights Inn"):
        conn.execute(
            "INSERT INTO notices (kind, ref, title, url, created_at) VALUES"
            " ('freebie', ?, 'Free on Epic: Harbor Lights Inn', ?, '2026-08-06T17:00:00+00:00')",
            (ref, offer["store_url"]))
    conn.commit()
    assert notices.check_freebies(conn, [offer],
                                  now=_at("2026-08-08T10:00:00+00:00")) == 0
    # ...but a run months later is news, whatever scheme the old row used
    rerun = dict(offer, start="2026-12-03T15:00:00.000Z", end="2026-12-10T15:00:00.000Z")
    assert notices.check_freebies(conn, [rerun],
                                  now=_at("2026-12-04T10:00:00+00:00")) == 1


def test_an_offer_that_is_already_over_is_never_announced(tmp_path):
    """The Epic list is cached (and served stale when Epic is down), so it can
    outlive its own end dates: "until 2026-06-25 - claim it" on the 3rd of
    July."""
    from app import notices
    conn = _conn(tmp_path)
    over = _epic("Old Freebie")
    live = _epic("Live Freebie", "2026-06-25T15:00:00.000Z", "2026-07-02T15:00:00.000Z")
    assert notices.check_freebies(conn, [over, live],
                                  now=_at("2026-06-26T10:00:00+00:00")) == 1
    assert [n["title"] for n in notices.unseen(conn)] == ["Free on Epic: Live Freebie"]


def test_a_free_item_with_no_original_price_does_not_say_was_0(tmp_path):
    """A notice used to read: "Starter Spellbook Bundle - was 0 - until 2026-07-15 - claim it"."""
    from app import notices
    conn = _conn(tmp_path)
    for was in ("0", "€0.00", "0,00 €", None, ""):
        notices.check_freebies(
            conn, [_epic(f"Freebie {was}", was=was)],
            now=_at("2026-06-19T10:00:00+00:00"))
    notices.check_freebies(conn, [_epic("Priced", was="€17.99")],
                           now=_at("2026-06-19T10:00:00+00:00"))
    bodies = {n["title"]: n["body"] for n in notices.unseen(conn)}
    assert all("was" not in b for t, b in bodies.items() if t != "Free on Epic: Priced")
    assert bodies["Free on Epic: Priced"].startswith("was €17.99 · ")
