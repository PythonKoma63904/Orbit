from app.server import create_app


def _app(tmp_path, **cfg):
    app = create_app(tmp_path)
    for k, v in cfg.items():
        app.config[k] = v
    return app


def test_upcoming_route_uses_fetcher(tmp_path):
    app = _app(tmp_path, COMING_SOON_FETCHER=lambda: [{"name": "Alpha"}])
    body = app.test_client().get("/api/store/upcoming").get_json()
    assert [g["name"] for g in body["upcoming"]] == ["Alpha"]


def test_upcoming_route_failsoft(tmp_path):
    """Fail-soft is still a 200 — but it SAYS it could not ask (audit V2-10), so
    the Store never answers "no upcoming games" for a store it never reached."""
    def boom():
        raise RuntimeError("down")
    app = _app(tmp_path, COMING_SOON_FETCHER=boom)
    res = app.test_client().get("/api/store/upcoming")
    assert res.status_code == 200
    assert res.get_json() == {"upcoming": [], "unavailable": True}


def test_upcoming_route_says_unavailable_for_an_unreachable_store(tmp_path):
    from app.store_errors import StoreUnreachable

    def down():
        raise StoreUnreachable("steam did not answer")
    app = _app(tmp_path, COMING_SOON_FETCHER=down)
    body = app.test_client().get("/api/store/upcoming").get_json()
    assert body == {"upcoming": [], "unavailable": True}


def test_a_store_that_answered_is_never_marked_unavailable(tmp_path):
    """An honest empty list is "nothing on sale" — a different sentence."""
    app = _app(tmp_path, COMING_SOON_FETCHER=lambda: [],
               STEAM_SEARCH_FETCHER=lambda **kw: {"deals": [], "more": False, "next": 0})
    c = app.test_client()
    assert "unavailable" not in c.get("/api/store/upcoming").get_json()
    assert "unavailable" not in c.get("/api/store/onsale").get_json()
    assert "unavailable" not in c.get("/api/store/cheap").get_json()


def test_dlc_deals_and_epic_deals_say_unavailable_when_they_blow_up(tmp_path):
    def boom(*a, **k):
        raise RuntimeError("down")
    app = _app(tmp_path, DLC_DEALS_FETCHER=boom, EPIC_DEALS_FETCHER=boom)
    c = app.test_client()
    assert c.get("/api/store/dlc-deals").get_json() == {"deals": [], "unavailable": True}
    assert c.get("/api/store/epic-deals").get_json() == {"deals": [], "unavailable": True}


def test_onsale_route_uses_search_fetcher(tmp_path):
    def fake(start=0, **kw):
        return {"deals": [{"appid": 1, "name": "A"}], "more": True, "next": start + 1}
    app = _app(tmp_path, STEAM_SEARCH_FETCHER=fake)
    body = app.test_client().get("/api/store/onsale?start=0").get_json()
    assert [d["appid"] for d in body["deals"]] == [1] and body["more"] is True


def test_onsale_route_failsoft(tmp_path):
    def boom(**kw):
        raise RuntimeError("down")
    app = _app(tmp_path, STEAM_SEARCH_FETCHER=boom)
    res = app.test_client().get("/api/store/onsale")
    assert res.status_code == 200 and res.get_json()["deals"] == []
    assert res.get_json()["unavailable"] is True


def test_cheap_route_passes_price_cap(tmp_path):
    seen = {}

    def fake(start=0, sort=None, max_cents=None, **kw):
        seen.update(start=start, sort=sort, max_cents=max_cents)
        return {"deals": [], "more": False, "next": start}
    app = _app(tmp_path, STEAM_SEARCH_FETCHER=fake)
    app.test_client().get("/api/store/cheap?start=20&max=5")
    assert seen == {"start": 20, "sort": "Price_ASC", "max_cents": 500}


def test_cheap_route_failsoft(tmp_path):
    def boom(**kw):
        raise RuntimeError("down")
    app = _app(tmp_path, STEAM_SEARCH_FETCHER=boom)
    res = app.test_client().get("/api/store/cheap")
    assert res.status_code == 200 and res.get_json()["deals"] == []
    assert res.get_json()["unavailable"] is True
