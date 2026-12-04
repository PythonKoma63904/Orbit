from app.server import create_app


def _app(tmp_path, **fetchers):
    app = create_app(tmp_path)
    for k, v in fetchers.items():
        app.config[k] = v
    return app


def test_store_free_aggregates_sources(tmp_path):
    app = _app(
        tmp_path,
        EPIC_FREE_FETCHER=lambda: {"now": [{"title": "Clockwork Captain"}],
                                   "next": [{"title": "RCT3"}]},
        STEAM_FREE_FETCHER=lambda: [{"title": "Portal 2"}],
        GOG_GIVEAWAY_FETCHER=lambda: [{"title": "Freebie"}],
    )
    body = app.test_client().get("/api/store/free").get_json()
    assert [c["title"] for c in body["epic_now"]] == ["Clockwork Captain"]
    assert [c["title"] for c in body["epic_next"]] == ["RCT3"]
    assert [c["title"] for c in body["steam"]] == ["Portal 2"]
    assert [c["title"] for c in body["gog"]] == ["Freebie"]


def test_store_free_flags_what_the_user_already_claimed(tmp_path):
    """Claim the Epic weekly, let the sync pull it in, and the band kept
    offering it with a Claim button for the rest of the week."""
    from app import db
    from app.db import games_repo
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "Clockwork Captain", "C:\\cc.exe")
    conn.close()
    app = _app(
        tmp_path,
        EPIC_FREE_FETCHER=lambda: {"now": [{"title": "Clockwork Captain"},
                                           {"title": "Not Mine Yet"}],
                                   "next": []},
        STEAM_FREE_FETCHER=lambda: [], GOG_GIVEAWAY_FETCHER=lambda: [])
    body = app.test_client().get("/api/store/free").get_json()
    owned = {c["title"]: c["owned"] for c in body["epic_now"]}
    assert owned == {"Clockwork Captain": True, "Not Mine Yet": False}


def test_store_free_failsoft_per_source(tmp_path):
    def boom():
        raise RuntimeError("down")
    app = _app(tmp_path, EPIC_FREE_FETCHER=boom, STEAM_FREE_FETCHER=boom,
               GOG_GIVEAWAY_FETCHER=boom)
    res = app.test_client().get("/api/store/free")
    assert res.status_code == 200
    # every source down: empty lists AND the word for it (audit V2-10) — the
    # Store used to answer "Nothing free to claim right now" to a dead network
    assert res.get_json() == {"epic_now": [], "epic_next": [], "steam": [], "gog": [],
                              "unavailable": True}


def test_store_free_one_source_down_still_serves_the_rest_and_says_so(tmp_path):
    def boom():
        raise RuntimeError("down")
    app = _app(tmp_path, EPIC_FREE_FETCHER=boom,
               STEAM_FREE_FETCHER=lambda: [{"title": "Portal 2"}],
               GOG_GIVEAWAY_FETCHER=lambda: [])
    body = app.test_client().get("/api/store/free").get_json()
    assert [c["title"] for c in body["steam"]] == ["Portal 2"]
    assert body["unavailable"] is True


def test_store_free_all_sources_answering_is_not_marked_unavailable(tmp_path):
    app = _app(tmp_path, EPIC_FREE_FETCHER=lambda: {"now": [], "next": []},
               STEAM_FREE_FETCHER=lambda: [], GOG_GIVEAWAY_FETCHER=lambda: [])
    body = app.test_client().get("/api/store/free").get_json()
    assert "unavailable" not in body          # an honest "nothing free this week"


def test_store_free_unreachable_steam_is_flagged(tmp_path):
    from app.store_errors import StoreUnreachable

    def down():
        raise StoreUnreachable("steam did not answer")
    app = _app(tmp_path, EPIC_FREE_FETCHER=lambda: {"now": [], "next": []},
               STEAM_FREE_FETCHER=down, GOG_GIVEAWAY_FETCHER=lambda: [])
    assert app.test_client().get("/api/store/free").get_json()["unavailable"] is True


def test_store_free_survives_a_source_of_the_wrong_shape(tmp_path):
    """"Fail-soft per source" only covered a fetcher that RAISES. One that
    returns the wrong shape — a list where the Epic feed used to hand back
    {now, next} — sailed past `safe()` and then died on `.get`, so the whole
    Free-to-grab endpoint 500'd on a page that shows four other sources.
    Found in the server log while verifying something else (round 9)."""
    app = _app(tmp_path,
               EPIC_FREE_FETCHER=lambda: [],          # the old/other shape
               STEAM_FREE_FETCHER=lambda: [{"title": "Portal 2"}],
               GOG_GIVEAWAY_FETCHER=lambda: [])
    res = app.test_client().get("/api/store/free")
    assert res.status_code == 200, res.get_data(as_text=True)[:400]
    body = res.get_json()
    assert body["epic_now"] == [] and body["epic_next"] == []
    # the sources that DID answer still come through
    assert [s["title"] for s in body["steam"]] == ["Portal 2"]
