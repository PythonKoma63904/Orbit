from app.metadata.igdb import (TwitchAuth, derive_multiplayer, image_url,
                               parse_game, standalone_members)

IGDB_GAME = {
    "id": 72, "name": "Portal 2",
    "summary": "Sequel to the acclaimed Portal.",
    "first_release_date": 1303084800,
    "total_rating": 93.2, "aggregated_rating": 95.0,
    "genres": [{"name": "Puzzle"}, {"name": "Shooter"}],
    "themes": [{"name": "Science fiction"}],
    "keywords": [{"name": "roguelike"}, {"name": "tower defense"}],
    "game_modes": [1, 2, 3],
    "multiplayer_modes": [{"lancoop": False, "onlinecoop": True, "onlinemax": 2}],
    "involved_companies": [
        {"company": {"name": "Valve"}, "developer": True, "publisher": True}],
    "cover": {"image_id": "co1rs4"},
    "screenshots": [{"image_id": "sc1"}, {"image_id": "sc2"}],
    "artworks": [{"image_id": "ar1"}],
    "videos": [{"video_id": "dVVZaZ8yO6o"}],
}


def test_parse_game_maps_fields():
    meta = parse_game(IGDB_GAME)
    assert meta["igdb_id"] == 72
    assert meta["summary"].startswith("Sequel")
    assert meta["genres"] == ["Puzzle", "Shooter"]
    assert meta["themes"] == ["Science fiction"]
    assert meta["keywords"] == ["roguelike", "tower defense"]
    assert meta["developer"] == "Valve"
    assert meta["publisher"] == "Valve"
    assert meta["release_date"] == "2011-04-18"
    assert meta["rating"] == 93.2
    assert meta["critics_rating"] == 95.0
    assert meta["multiplayer"] == "online"
    assert meta["videos"] == ["dVVZaZ8yO6o"]
    assert meta["cover_image_id"] == "co1rs4"
    assert meta["screenshot_ids"] == ["sc1", "sc2"]
    assert meta["artwork_ids"] == ["ar1"]


def test_parse_game_minimal():
    meta = parse_game({"id": 1, "name": "X"})
    assert meta["igdb_id"] == 1
    assert meta["multiplayer"] == "unknown"
    assert meta["genres"] == []
    assert meta["keywords"] == []


def test_derive_multiplayer_rules():
    assert derive_multiplayer([1], []) == "none"
    assert derive_multiplayer([1, 4], []) == "none"
    assert derive_multiplayer([1, 2], []) == "online"
    assert derive_multiplayer([5], []) == "online"
    assert derive_multiplayer([1], [{"lancoop": True}]) == "lan"
    assert derive_multiplayer([2], [{"lancoop": True}]) == "lan_online"
    assert derive_multiplayer([], []) == "unknown"
    assert derive_multiplayer([3], []) == "unknown"


def test_image_url():
    assert image_url("co1rs4", "cover_big_2x") == \
        "https://images.igdb.com/igdb/image/upload/t_cover_big_2x/co1rs4.jpg"


def test_twitch_auth_caches_token():
    calls = []
    def fake_post(url, data, timeout):
        calls.append(url)
        class R:
            status_code = 200
            def json(self):
                return {"access_token": "tok123", "expires_in": 3600}
            def raise_for_status(self): pass
        return R()
    auth = TwitchAuth("cid", "secret", post=fake_post)
    assert auth.token() == "tok123"
    assert auth.token() == "tok123"
    assert len(calls) == 1


def test_parse_game_merges_franchises_and_collection():
    g = dict(IGDB_GAME)
    g["franchises"] = [{"id": 1, "name": "Brickworld"}, {"id": 2, "name": "Starfall"}]
    g["collection"] = {"id": 9, "name": "Brickworld Starfall"}
    meta = parse_game(g)
    assert meta["franchises"] == [
        {"id": 1, "name": "Brickworld", "kind": "franchise"},
        {"id": 2, "name": "Starfall", "kind": "franchise"},
        {"id": 9, "name": "Brickworld Starfall", "kind": "collection"}]


def test_parse_game_no_franchises():
    assert parse_game({"id": 1, "name": "X"})["franchises"] == []


def test_parse_game_collects_dlcs_and_expansions():
    g = {"id": 1, "name": "Game",
         "dlcs": [{"id": 10, "name": "Story DLC", "cover": {"image_id": "d1"}}],
         "expansions": [{"id": 20, "name": "Big Expansion"}]}
    dlcs = parse_game(g)["dlcs"]
    assert dlcs == [
        {"igdb_id": 10, "name": "Story DLC",
         "cover_url": image_url("d1", "cover_big")},
        {"igdb_id": 20, "name": "Big Expansion", "cover_url": None}]


def test_parse_game_no_dlcs():
    assert parse_game({"id": 1, "name": "X"})["dlcs"] == []


def test_game_id_by_gog_id_queries_source_5():
    captured = {}
    def fake_post(url, data=None, headers=None, timeout=None):
        captured["body"] = data.decode()
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return [{"game": 99}]
        return R()
    from app.metadata.igdb import IGDBClient, TwitchAuth
    auth = TwitchAuth("id", "secret")
    auth._token, auth._expires_at = "t", 10 ** 12
    client = IGDBClient(auth, post=fake_post)
    assert client.game_id_by_gog_id("1900000004") == 99
    assert 'uid = "1900000004"' in captured["body"]
    assert "= 5;" in captured["body"]


def test_time_to_beat_maps_normally_and_completely():
    captured = {}
    def fake_post(url, data=None, headers=None, timeout=None):
        captured["url"] = url
        captured["body"] = data.decode()
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return [{"normally": 200000, "hastily": 100000,
                                     "completely": 800000}]
        return R()
    from app.metadata.igdb import IGDBClient, TwitchAuth
    auth = TwitchAuth("id", "secret")
    auth._token, auth._expires_at = "t", 10 ** 12
    client = IGDBClient(auth, post=fake_post)
    assert client.time_to_beat(1879) == {"main": 200000, "extra": None, "full": 800000}
    assert "game_time_to_beats" in captured["url"]
    assert "game_id = 1879" in captured["body"]


def test_time_to_beat_empty_when_no_record():
    def fake_post(url, data=None, headers=None, timeout=None):
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return []
        return R()
    from app.metadata.igdb import IGDBClient, TwitchAuth
    auth = TwitchAuth("id", "secret")
    auth._token, auth._expires_at = "t", 10 ** 12
    client = IGDBClient(auth, post=fake_post)
    assert client.time_to_beat(999) == {}


def test_steam_appid_by_game_id_reads_external_uid():
    captured = {}
    def fake_post(url, data=None, headers=None, timeout=None):
        captured["endpoint"] = url
        captured["body"] = data.decode()
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return [{"uid": "570"}]
        return R()
    from app.metadata.igdb import IGDBClient, TwitchAuth
    auth = TwitchAuth("id", "secret")
    auth._token, auth._expires_at = "t", 10 ** 12
    client = IGDBClient(auth, post=fake_post)
    assert client.steam_appid_by_game_id(123) == "570"
    assert "external_games" in captured["endpoint"]
    assert "game = 123" in captured["body"]
    assert "= 1;" in captured["body"]


def test_steam_appid_by_game_id_none_when_no_external():
    def fake_post(url, data=None, headers=None, timeout=None):
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return []
        return R()
    from app.metadata.igdb import IGDBClient, TwitchAuth
    auth = TwitchAuth("id", "secret")
    auth._token, auth._expires_at = "t", 10 ** 12
    client = IGDBClient(auth, post=fake_post)
    assert client.steam_appid_by_game_id(123) is None


def _live_shape_post(row_json):
    """Mimics the LIVE IGDB API (observed 2026-07-02): filtering external_games
    on the renamed `external_game_source` field returns the row, but filtering
    on the legacy `category` name returns an EMPTY 200 (not a 400). A client
    that gives up on the first empty result finds nothing."""
    def fake_post(url, data=None, headers=None, timeout=None):
        body = data.decode()
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self):
                return row_json if "external_game_source" in body else []
        return R()
    return fake_post


def _client(post):
    from app.metadata.igdb import IGDBClient, TwitchAuth
    auth = TwitchAuth("id", "secret")
    auth._token, auth._expires_at = "t", 10 ** 12
    return IGDBClient(auth, post=post)


def test_game_id_by_steam_appid_on_live_api_shape():
    # regression for the silent bridge death: `category = 1` now empty-succeeds
    client = _client(_live_shape_post([{"game": 990002}]))
    assert client.game_id_by_steam_appid("9000002") == 990002


def test_game_id_by_gog_id_on_live_api_shape():
    client = _client(_live_shape_post([{"game": 990001}]))
    assert client.game_id_by_gog_id("1900000004") == 990001


def test_steam_appid_by_game_id_on_live_api_shape():
    client = _client(_live_shape_post([{"uid": "9000002"}]))
    assert client.steam_appid_by_game_id(990002) == "9000002"


def test_external_bridge_still_works_when_new_field_errors():
    # old-API compatibility: if `external_game_source` were the unknown name
    # (400), the client must fall back to `category` and still find the game.
    from app.metadata.igdb import IGDBError

    def fake_post(url, data=None, headers=None, timeout=None):
        body = data.decode()
        class R:
            status_code = 400 if "external_game_source" in body else 200
            text = "unknown field"
            def raise_for_status(self): pass
            def json(self): return [{"game": 72}]
        return R()
    client = _client(fake_post)
    assert client.game_id_by_steam_appid("620") == 72


def _canned_post(rows):
    def fake_post(url, data=None, headers=None, timeout=None):
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self): return rows
        return R()
    return fake_post


def test_developers_for_flattens_companies():
    # wave 4: studios from top-played games via involved_companies
    client = _client(_canned_post([
        {"id": 1, "game": 100, "developer": True,
         "company": {"id": 51, "name": "Ghost Ship Games"}},
        {"id": 2, "game": 101, "developer": True,
         "company": {"id": 70, "name": "Example Studio"}},
        {"id": 3, "game": 100, "developer": True,
         "company": {"id": 51, "name": "Ghost Ship Games"}},   # dup
    ]))
    out = client.developers_for([100, 101])
    assert out == [{"id": 51, "name": "Ghost Ship Games"},
                   {"id": 70, "name": "Example Studio"}]
    assert client.developers_for([]) == []


def test_upcoming_by_companies_shapes_rows():
    client = _client(_canned_post([
        {"id": 9, "name": "Hollow Drill", "first_release_date": 1790000000,
         "cover": {"image_id": "cHD"},
         "involved_companies": [{"company": {"id": 51, "name": "Ghost Ship Games"}}]},
        {"id": 10, "name": "No date one"},                     # dropped
    ]))
    out = client.upcoming_by_companies([51], now_ts=1750000000)
    assert len(out) == 1
    row = out[0]
    assert row["name"] == "Hollow Drill" and row["company"] == "Ghost Ship Games"
    assert row["date"] == "2026-09-21"
    assert "cHD" in row["cover_url"]


def test_games_by_company_shapes_rows():
    client = _client(_canned_post([
        {"id": 7, "name": "Deep Rock Galactic", "first_release_date": 1520000000,
         "cover": {"image_id": "cDRG"}, "total_rating": 85.2},
    ]))
    out = client.games_by_company(51)
    assert out == [{"igdb_id": 7, "name": "Deep Rock Galactic", "year": 2018,
                    "cover_url": "https://images.igdb.com/igdb/image/upload/"
                                 "t_cover_big/cDRG.jpg", "rating": 85}]


def test_company_by_name_prefers_exact():
    client = _client(_canned_post([
        {"id": 5, "name": "Bethesda Softworks"},
        {"id": 6, "name": "Bethesda Game Studios"},
    ]))
    assert client.company_by_name("Bethesda Game Studios") == 6
    assert client.company_by_name("bethesda softworks") == 5
    assert client.company_by_name("Totally Unknown") == 5     # first hit


def test_standalone_members_filters_addons_and_dedupes():
    # mirrors a real franchise's shape: mains kept (incl. a late sequel),
    # DLC/bundle/pack dropped, a duplicate name collapsed, order preserved.
    rows = [
        {"id": 1, "name": "Series One", "first_release_date": 946684800,
         "game_type": 0, "cover": {"image_id": "c1"}},          # main -> keep
        {"id": 2, "name": "Series One: Big DLC", "game_type": 1},   # dlc -> drop
        {"id": 3, "name": "Series Bundle", "game_type": 3},         # bundle -> drop
        {"id": 4, "name": "Series Two", "game_type": 0},            # main -> keep
        {"id": 5, "name": "series one", "game_type": 0},            # dup name -> drop
        {"id": 6, "name": "Series Cosmetic Pack", "game_type": 13}, # pack -> drop
        {"id": 7, "name": "Series Three", "first_release_date": 1704067200,
         "game_type": 0},                                          # late main -> keep
        {"id": 8, "name": None, "game_type": 0},                   # no name -> drop
    ]
    out = standalone_members(rows)
    assert [m["name"] for m in out] == ["Series One", "Series Two", "Series Three"]
    assert out[0] == {"igdb_id": 1, "name": "Series One", "year": 2000,
                      "cover_url": image_url("c1", "cover_big"), "rating_count": 0,
                      "steam_appid": None, "store_url": None}
    assert out[2]["year"] == 2024


def test_standalone_members_adds_best_store_url():
    rows = [{"id": 1, "name": "G", "game_type": 0, "external_games": [
        {"external_game_source": 26, "uid": "ep", "url": "https://epic/g"},
        {"external_game_source": 5, "uid": "gog1", "url": "https://gog/g"},
        {"external_game_source": 1, "uid": "49520"},          # Steam, no url
    ]}]
    # Steam wins (priority), and with no url we build the app page from the uid
    assert standalone_members(rows)[0]["store_url"] == \
        "https://store.steampowered.com/app/49520/"


def test_standalone_members_store_url_none_when_no_known_store():
    rows = [{"id": 1, "name": "G", "game_type": 0, "external_games": [
        {"external_game_source": 20, "uid": "amzn", "url": "https://amazon/g"}]}]
    assert standalone_members(rows)[0]["store_url"] is None


def test_standalone_members_extracts_steam_appid():
    rows = [{"id": 1, "name": "A", "game_type": 0, "external_games": [
        {"external_game_source": 20, "uid": "amazonX"},   # Amazon — ignored
        {"external_game_source": 1, "uid": "49520"},       # Steam — taken
    ]}]
    assert standalone_members(rows)[0]["steam_appid"] == "49520"


def test_standalone_members_keeps_only_real_series_when_named():
    # Named-series case: drop loose tie-ins (off-franchise name AND not primary),
    # keep title-matched games and differently-named games whose PRIMARY franchise
    # is this one.
    rows = [
        {"id": 1, "name": "Brambleton: Snow Day!", "game_type": 0},          # name match -> keep
        {"id": 2, "name": "Brambleton Rally", "game_type": 0},               # name match -> keep
        {"id": 3, "name": "Zen Pinball World", "game_type": 0,
         "franchise": 843, "franchises": [843, 28]},                         # off-series -> drop
        {"id": 4, "name": "Planet of Rockets 2", "game_type": 0,
         "franchises": [28]},                                                # no name/primary -> drop
        {"id": 5, "name": "Lara Croft GO", "game_type": 0, "franchise": 28}, # primary franchise -> keep
    ]
    out = [m["name"] for m in
           standalone_members(rows, name="Brambleton", primary_ids=frozenset({28}))]
    assert out == ["Brambleton: Snow Day!", "Brambleton Rally", "Lara Croft GO"]


def test_games_in_franchise_and_collection_build_queries():
    captured = {}
    def fake_post(url, data=None, headers=None, timeout=None):
        captured["endpoint"] = url
        captured["body"] = data.decode()
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def json(self):
                return [{"id": 5, "name": "Brickworld City",
                         "first_release_date": 1303084800,
                         "cover": {"image_id": "co5"}}]
        return R()
    from app.metadata.igdb import IGDBClient, TwitchAuth
    auth = TwitchAuth("id", "secret")
    auth._token, auth._expires_at = "t", 10 ** 12
    client = IGDBClient(auth, post=fake_post)
    members = client.games_in_franchise(1)
    assert "where franchises = (1)" in captured["body"]
    assert members == [{"igdb_id": 5, "name": "Brickworld City", "year": 2011,
                        "cover_url": image_url("co5", "cover_big"), "rating_count": 0,
                        "steam_appid": None, "store_url": None}]
    client.games_in_collection(9)
    assert "where collection = (9)" in captured["body"]
