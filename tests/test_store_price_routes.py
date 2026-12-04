from app.server import create_app


def _app(tmp_path, **cfg):
    app = create_app(tmp_path)
    for k, v in cfg.items():
        app.config[k] = v
    return app


def test_epic_deals_route_uses_fetcher(tmp_path):
    app = _app(tmp_path, EPIC_DEALS_FETCHER=lambda: [{"name": "Alan Wake 2"}])
    body = app.test_client().get("/api/store/epic-deals").get_json()
    assert [d["name"] for d in body["deals"]] == ["Alan Wake 2"]


def test_epic_deals_route_failsoft(tmp_path):
    def boom():
        raise RuntimeError("down")
    app = _app(tmp_path, EPIC_DEALS_FETCHER=boom)
    res = app.test_client().get("/api/store/epic-deals")
    # Fail-soft, and honest about it (V2-10): an outage is not "no deals".
    assert res.status_code == 200
    assert res.get_json() == {"deals": [], "unavailable": True}


def test_prices_route_no_key_returns_empty(tmp_path):
    app = _app(tmp_path, ITAD_KEY_GETTER=lambda: "")
    res = app.test_client().post("/api/store/prices", json={"appids": [620]})
    assert res.status_code == 200 and res.get_json() == {"prices": {}}


def test_prices_route_with_key_uses_price_compare(tmp_path, monkeypatch):
    from app import price_compare
    monkeypatch.setattr(price_compare, "cheapest_prices",
                        lambda appids, **kw: {"620": {"amount": 8.49, "currency": "EUR",
                                                      "shop": "Fanatical", "url": "f"}})
    app = _app(tmp_path, ITAD_KEY_GETTER=lambda: "K")
    body = app.test_client().post("/api/store/prices", json={"appids": [620]}).get_json()
    assert body["prices"]["620"]["shop"] == "Fanatical"
