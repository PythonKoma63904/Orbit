"""DLC deals for owned games (wave 3): gather names from games.dlcs, resolve
ITAD ids by name (cached), one batched prices call, only on-sale results.
Everything injected — no network."""
import json

from app import db as _db
from app import dlc_deals


def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


def _add_game(conn, title, dlcs, playtime=0, hidden=0):
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at, account_playtime_secs, hidden, dlcs) VALUES"
        " (?, ?, 'steam', ?, '2026-01-01', '2026-01-01', ?, ?, ?)",
        (title, title.lower(), title, playtime, hidden, json.dumps(dlcs)))
    conn.commit()


DLC_A = [{"igdb_id": 1, "name": "Factorio: Space Age",
          "cover_url": "https://img/sa.jpg"}]
DLC_B = [{"igdb_id": 2, "name": "DRG: Heavy Duty", "cover_url": None}]


def test_gather_orders_by_playtime_and_caps(tmp_path):
    conn = _conn(tmp_path)
    _add_game(conn, "Factorio", DLC_A, playtime=100)
    _add_game(conn, "DRG Survivor", DLC_B, playtime=999)
    _add_game(conn, "Hidden One", DLC_A, playtime=5000, hidden=1)
    out = dlc_deals.gather_dlc_names(conn, cap=10)
    assert [n for n, _, _ in out] == ["DRG: Heavy Duty", "Factorio: Space Age"]
    assert out[1] == ("Factorio: Space Age", "https://img/sa.jpg", "Factorio")
    assert dlc_deals.gather_dlc_names(conn, cap=1) == [
        ("DRG: Heavy Duty", None, "DRG Survivor")]


def test_deals_for_returns_only_on_sale(tmp_path):
    dlc_deals.reset_cache()
    conn = _conn(tmp_path)
    _add_game(conn, "Factorio", DLC_A + DLC_B, playtime=10)
    ids = {"Factorio: Space Age": "uuid-sa", "DRG: Heavy Duty": "uuid-hd"}
    prices = {"uuid-sa": {"amount": 28.79, "regular": 35.99, "cut": 20,
                          "shop": "Steam", "url": "https://s/sa",
                          "currency": "EUR", "history_low": None},
              "uuid-hd": {"amount": 3.99, "regular": 3.99, "cut": 0,
                          "shop": "Steam", "url": "https://s/hd",
                          "currency": "EUR", "history_low": None}}
    out = dlc_deals.deals_for(conn, key="K",
                              search=lambda name: ids.get(name),
                              prices=lambda i: prices)
    assert len(out) == 1
    d = out[0]
    assert d["name"] == "Factorio: Space Age" and d["game"] == "Factorio"
    assert d["cents"] == 2879 and d["cut"] == 20 and d["shop"] == "Steam"


def test_deals_for_keyless_and_failsoft_and_cached(tmp_path):
    dlc_deals.reset_cache()
    conn = _conn(tmp_path)
    _add_game(conn, "Factorio", DLC_A, playtime=10)
    assert dlc_deals.deals_for(conn, key="", search=None, prices=None) == []

    calls = []

    def search(name):
        calls.append(name)
        return "uuid-sa"

    prices = {"uuid-sa": {"amount": 1.0, "regular": 2.0, "cut": 50,
                          "shop": "GOG", "url": "u", "currency": "EUR",
                          "history_low": None}}
    out1 = dlc_deals.deals_for(conn, key="K", search=search,
                               prices=lambda i: prices)
    out2 = dlc_deals.deals_for(conn, key="K", search=search,
                               prices=lambda i: prices)
    assert len(out1) == 1 and out2 == out1
    assert calls == ["Factorio: Space Age"]      # result cached, no re-search

    dlc_deals.reset_cache()
    assert dlc_deals.deals_for(
        conn, key="K",
        search=lambda n: (_ for _ in ()).throw(OSError),
        prices=lambda i: {}) == []               # errors → honest empty


def test_prices_for_names_keeps_non_sale_prices(tmp_path):
    dlc_deals.reset_cache()
    ids = {"Factorio: Space Age": "uuid-sa", "DRG: Heavy Duty": "uuid-hd"}
    prices = {"uuid-sa": {"amount": 28.79, "regular": 35.99, "cut": 20,
                          "shop": "Steam", "url": "https://s/sa"},
              "uuid-hd": {"amount": 3.99, "regular": 3.99, "cut": 0,
                          "shop": "Steam", "url": "https://s/hd"}}
    out = dlc_deals.prices_for_names(
        ["Factorio: Space Age", "DRG: Heavy Duty", "Unknown One"],
        key="K", search=lambda n: ids.get(n), prices=lambda i: prices)
    assert out["Factorio: Space Age"]["cents"] == 2879
    assert out["Factorio: Space Age"]["cut"] == 20
    assert out["DRG: Heavy Duty"]["cents"] == 399   # cut 0 still priced
    assert "Unknown One" not in out                 # unresolved name skipped
    # keyless / empty / error → honest {}
    assert dlc_deals.prices_for_names(["A"], key="", search=None,
                                      prices=None) == {}
    assert dlc_deals.prices_for_names([], key="K", search=None,
                                      prices=None) == {}
    assert dlc_deals.prices_for_names(
        ["A"], key="K", search=lambda n: (_ for _ in ()).throw(OSError),
        prices=lambda i: {}) == {}


def test_dlc_prices_route_injectable(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path)
    seen = []

    def fake(names):
        seen.extend(names)
        return {n: {"cents": 100, "cut": 0, "shop": "Steam", "url": "u"}
                for n in names}

    app.config["DLC_PRICES_FETCHER"] = fake
    res = app.test_client().get(
        "/api/store/dlc-prices?n=A%20DLC&n=B").get_json()
    assert seen == ["A DLC", "B"]
    assert res["A DLC"]["cents"] == 100
    # keyless default path → honest empty, no crash
    app.config["DLC_PRICES_FETCHER"] = None
    assert app.test_client().get(
        "/api/store/dlc-prices?n=A").get_json() == {}


def test_dlc_deals_route_injectable(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path)
    app.config["DLC_DEALS_FETCHER"] = lambda conn: [
        {"name": "X DLC", "game": "X", "cover": None, "cents": 100,
         "regular_cents": 200, "cut": 50, "shop": "Steam", "url": "u"}]
    res = app.test_client().get("/api/store/dlc-deals").get_json()
    assert res["deals"][0]["name"] == "X DLC"
    # keyless default path → no crash, and it SAYS it never asked: the tab
    # used to word this as "No DLC of your games is on sale right now"
    app.config["DLC_DEALS_FETCHER"] = None
    assert app.test_client().get(
        "/api/store/dlc-deals").get_json() == {"deals": [], "needs_key": True}


# ---- stores audit S6 / S24 --------------------------------------------------

import pytest  # noqa: E402


class _Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def spend(self, secs):
        self.t += secs


def _itad_outage_then_recovery(monkeypatch, state):
    """ITAD at the HTTP layer: down until state["up"], then a real-shaped answer."""
    from app import price_compare

    def get_json(url, timeout=8):
        if not state["up"]:
            raise OSError("itad down")
        return [{"id": "uuid-sa", "slug": "sa", "title": "Factorio: Space Age",
                 "type": "game"}]

    def post_json(url, body, timeout=8):
        if not state["up"]:
            raise OSError("itad down")
        return [{"id": "uuid-sa", "historyLow": {}, "deals": [
            {"shop": {"id": 61, "name": "Steam"},
             "price": {"amount": 28.79, "currency": "EUR"},
             "regular": {"amount": 35.99, "currency": "EUR"}, "cut": 20,
             "url": "https://s/sa"}]}]

    monkeypatch.setattr(price_compare, "_get_json", get_json)
    monkeypatch.setattr(price_compare, "_post_json", post_json)


def test_an_itad_outage_is_not_remembered_as_no_deals(tmp_path, monkeypatch):
    """An ITAD hiccup was cached as "no such DLC" for the life of the process
    and as "no deals" for six hours: the search helper swallowed the error into
    None, the cache stored the None as a definitive miss. Driven through the
    real route and the real ITAD wrappers, because that is where the swallowing
    happens."""
    from app import config
    from app.server import create_app
    dlc_deals.reset_cache()
    app = create_app(tmp_path)
    settings = config.load_settings(tmp_path)
    settings["itad_api_key"] = "K"
    config.save_settings(tmp_path, settings)
    conn = _db.connect(tmp_path / "library.db")
    _add_game(conn, "Factorio", DLC_A, playtime=10)
    conn.close()
    state = {"up": False}
    _itad_outage_then_recovery(monkeypatch, state)
    client = app.test_client()
    assert client.get("/api/store/dlc-deals").get_json() == {"deals": []}
    assert client.get("/api/store/dlc-prices?n=Factorio:%20Space%20Age"
                      ).get_json() == {}
    state["up"] = True
    deals = client.get("/api/store/dlc-deals").get_json()["deals"]
    assert [d["name"] for d in deals] == ["Factorio: Space Age"]
    prices = client.get("/api/store/dlc-prices?n=Factorio:%20Space%20Age").get_json()
    assert prices["Factorio: Space Age"]["cents"] == 2879
    dlc_deals.reset_cache()


def test_a_failed_price_call_is_never_cached(tmp_path):
    dlc_deals.reset_cache()
    conn = _conn(tmp_path)
    _add_game(conn, "Factorio", DLC_A, playtime=10)
    state = {"down": True}

    def prices(ids):
        if state["down"]:
            raise OSError("itad down")
        return {"uuid-sa": {"amount": 1.0, "regular": 2.0, "cut": 50,
                            "shop": "GOG", "url": "u"}}

    assert dlc_deals.deals_for(conn, key="K", search=lambda n: "uuid-sa",
                               prices=prices) == []
    state["down"] = False
    out = dlc_deals.deals_for(conn, key="K", search=lambda n: "uuid-sa",
                              prices=prices)
    assert [d["name"] for d in out] == ["Factorio: Space Age"]
    dlc_deals.reset_cache()


def test_a_dlc_itad_does_not_know_is_remembered_only_for_a_while():
    """A definitive "ITAD has never heard of it" is worth remembering - the game
    page asks for the same names every visit - but not for the life of the
    process: ITAD adds games, and the answer can change."""
    dlc_deals.reset_cache()
    asked = []
    clock = {"t": 1000.0}

    def search(name):
        asked.append(name)
        return None

    def run():
        return dlc_deals.prices_for_names(
            ["Soundtrack"], key="K", search=search, prices=lambda ids: {},
            now=lambda: clock["t"])

    run()
    clock["t"] += 60
    run()
    assert asked == ["Soundtrack"], "a recent miss is not re-asked"
    clock["t"] += dlc_deals.MISS_TTL + 1
    run()
    assert asked == ["Soundtrack", "Soundtrack"]
    dlc_deals.reset_cache()


def test_a_found_dlc_id_is_remembered_for_good():
    dlc_deals.reset_cache()
    asked = []
    clock = {"t": 0.0}

    def search(name):
        asked.append(name)
        return "uuid-1"

    for t in (0, 10 ** 9):
        clock["t"] = t
        dlc_deals.prices_for_names(["Real DLC"], key="K", search=search,
                                   prices=lambda ids: {}, now=lambda: clock["t"])
    assert asked == ["Real DLC"]
    dlc_deals.reset_cache()


def test_a_search_that_fails_for_one_name_costs_that_name_only(tmp_path):
    dlc_deals.reset_cache()
    conn = _conn(tmp_path)
    _add_game(conn, "Factorio", DLC_A + DLC_B, playtime=10)

    def search(name):
        if name == "DRG: Heavy Duty":
            raise OSError("timeout")
        return "uuid-sa"

    prices = lambda ids: {"uuid-sa": {"amount": 1.0, "regular": 2.0, "cut": 50,
                                      "shop": "GOG", "url": "u"}}
    out = dlc_deals.deals_for(conn, key="K", search=search, prices=prices)
    assert [d["name"] for d in out] == ["Factorio: Space Age"]
    # an incomplete answer is not pinned for six hours
    assert dlc_deals._CACHE["data"] is None
    dlc_deals.reset_cache()


def test_dlc_lookups_stop_when_the_requests_time_is_spent(tmp_path):
    """One sequential ITAD search per DLC name (cap 60), no overall limit."""
    dlc_deals.reset_cache()
    conn = _conn(tmp_path)
    dlcs = [{"igdb_id": i, "name": f"DLC {i}", "cover_url": None} for i in range(12)]
    _add_game(conn, "Big Game", dlcs, playtime=10)
    clock = _Clock()
    asked = []

    def search(name):
        asked.append(name)
        clock.spend(4)
        return f"uuid-{name}"

    out = dlc_deals.deals_for(conn, key="K", search=search,
                              prices=lambda ids: {}, clock=clock, budget=10)
    assert out == [] and len(asked) == 3, asked
    assert dlc_deals._CACHE["data"] is None, "a partial answer is not cached"
    names = [f"DLC {i}" for i in range(12)]
    asked.clear()
    clock.t = 0
    dlc_deals.prices_for_names(names, key="K", search=search,
                               prices=lambda ids: {}, clock=clock, budget=10)
    assert asked == ["DLC 3", "DLC 4", "DLC 5"], "progress was kept"
    dlc_deals.reset_cache()
