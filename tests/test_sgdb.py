from app.metadata.sgdb import SGDBClient


def fake_get_factory(responses):
    calls = []
    def fake_get(url, headers, params=None, timeout=None):
        calls.append(url)
        class R:
            status_code = 200
            def json(self):
                for fragment, payload in responses.items():
                    if fragment in url:
                        return {"success": True, "data": payload}
                return {"success": True, "data": []}
            def raise_for_status(self): pass
        return R()
    return fake_get, calls


def test_lookup_by_steam_appid():
    fake_get, _ = fake_get_factory({"/games/steam/620": {"id": 33}})
    client = SGDBClient("key", get=fake_get)
    assert client.game_id_by_steam_appid("620") == 33


def test_lookup_by_gog_id():
    fake_get, _ = fake_get_factory({"/games/gog/1900000004": {"id": 77}})
    client = SGDBClient("key", get=fake_get)
    assert client.game_id_by_gog_id("1900000004") == 77


def test_404_is_not_found_not_an_error():
    # SGDB returns 404 when it has no entry for a game/asset (very common). It must
    # NOT raise — that used to abort the whole fetch and discard a good IGDB match.
    def get_404(url, headers, params=None, timeout=None):
        class R:
            status_code = 404
            def json(self): return {}
            def raise_for_status(self):
                raise AssertionError("404 must be swallowed before raise_for_status")
        return R()
    client = SGDBClient("key", get=get_404)
    assert client.game_id_by_steam_appid("999") is None
    assert client.game_id_by_gog_id("999") is None
    assert client.search("nope") == []
    assert client.assets(123) == {"cover": None, "hero": None, "logo": None, "icon": None}


def test_search_returns_candidates():
    fake_get, _ = fake_get_factory(
        {"/search/autocomplete/": [{"id": 1, "name": "Portal"},
                                   {"id": 2, "name": "Portal 2"}]})
    client = SGDBClient("key", get=fake_get)
    assert client.search("portal") == [(1, "Portal"), (2, "Portal 2")]


def test_assets_pick_first_urls():
    fake_get, calls = fake_get_factory({
        "/grids/game/33": [{"url": "https://x/grid.png"}],
        "/heroes/game/33": [{"url": "https://x/hero.png"}],
        "/logos/game/33": [{"url": "https://x/logo.png"}],
        "/icons/game/33": [],
    })
    client = SGDBClient("key", get=fake_get)
    assets = client.assets(33)
    assert assets == {"cover": "https://x/grid.png", "hero": "https://x/hero.png",
                      "logo": "https://x/logo.png", "icon": None}
    assert any("/grids/" in u for u in calls)


def test_grids_and_heroes_return_url_thumb_lists():
    fake_get, _ = fake_get_factory({
        "/grids/game/33": [{"url": "https://x/g1.png", "thumb": "https://x/t1.png"},
                           {"url": "https://x/g2.png", "thumb": "https://x/t2.png"}],
        "/heroes/game/33": [{"url": "https://x/h1.png", "thumb": "https://x/ht1.png"}],
    })
    client = SGDBClient("key", get=fake_get)
    assert client.grids(33) == [
        {"url": "https://x/g1.png", "thumb": "https://x/t1.png"},
        {"url": "https://x/g2.png", "thumb": "https://x/t2.png"}]
    assert client.heroes(33) == [
        {"url": "https://x/h1.png", "thumb": "https://x/ht1.png"}]


def _get_status(code, body=None):
    def get(url, headers, params=None, timeout=None):
        class R:
            status_code = code
            def json(self):
                if body is None:
                    raise ValueError("not json — an HTML error page")
                return body
            def raise_for_status(self):
                raise AssertionError(
                    f"{code} must be swallowed: SGDB is the optional half of a "
                    f"fetch and may never abort a job that IGDB already answered")
        return R()
    return get


def test_no_sgdb_failure_can_abort_a_fetch():
    """SteamGridDB art is optional — a failure here is "no art", never an error.

    `_query` runs AFTER IGDB has answered and BEFORE `apply_metadata` writes, so
    an exception escaping it discards a match that already succeeded. Round 22
    fixed that for 404 alone. Measured in round 23 with IGDB answering perfectly,
    every other status still wiped the result:

        SGDB 404 -> match_status=auto,      igdb_id=11208, summary saved
        SGDB 429 -> match_status=unmatched, igdb_id=None,  summary gone
        SGDB 500 -> match_status=unmatched, igdb_id=None,  summary gone
        SGDB 401 -> match_status=unmatched, igdb_id=None,  summary gone

    and `match_strikes` stayed 0, so the game retried forever against the same
    failing endpoint. One rate-limited afternoon could mark a whole library
    "no catalogue match" while every IGDB lookup in it had worked.
    """
    for code in (400, 401, 403, 429, 500, 502, 503):
        client = SGDBClient("key", get=_get_status(code))
        assert client.game_id_by_steam_appid("620") is None, f"{code} leaked"
        assert client.search("anything") == [], f"{code} leaked"

    # a 200 carrying an HTML body, and a 200 whose JSON is the wrong shape
    for body in (None, [], "nope", {"success": False}):
        client = SGDBClient("key", get=_get_status(200, body))
        assert client.game_id_by_steam_appid("620") is None
        assert client.search("anything") == []
