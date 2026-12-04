"""GET /api/games/<id>/store-extras + /dlc — live Steam extras, fail-soft,
Steam-only. The fetcher/resolver are injected so tests never hit the network."""
import json

from app import db
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app


def _app(tmp_path):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = []
    return app


def _add(app, provider, pgid, title):
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, provider, [DetectedGame(pgid, title, "C:\\X")])
    conn.close()


def test_store_extras_steam_game(tmp_path):
    app = _app(tmp_path)
    app.config["STORE_EXTRAS_FETCHER"] = lambda appid: {
        "players": 1234, "metacritic": 88,
        "review": {"desc": "Very Positive", "percent": 95,
                   "total": 1000, "positive": 950},
        "screenshots": [], "dlc_appids": [111]}
    _add(app, "steam", "620", "Portal 2")
    res = app.test_client().get("/api/games/1/store-extras")
    assert res.status_code == 200
    body = res.get_json()
    assert body["players"] == 1234
    assert body["metacritic"] == 88
    assert body["review"]["percent"] == 95


def test_store_extras_non_steam_is_empty_without_calling_fetcher(tmp_path):
    app = _app(tmp_path)
    called = []
    app.config["STORE_EXTRAS_FETCHER"] = lambda appid: called.append(appid) or {}
    _add(app, "epic", "abc", "Pocket Comet")
    res = app.test_client().get("/api/games/1/store-extras")
    assert res.status_code == 200
    assert res.get_json() == {}
    assert called == []


def test_store_extras_unknown_game_404(tmp_path):
    app = _app(tmp_path)
    assert app.test_client().get("/api/games/999/store-extras").status_code == 404


def test_store_extras_failsoft(tmp_path):
    app = _app(tmp_path)

    def boom(appid):
        raise RuntimeError("steam down")

    app.config["STORE_EXTRAS_FETCHER"] = boom
    _add(app, "steam", "620", "Portal 2")
    res = app.test_client().get("/api/games/1/store-extras")
    assert res.status_code == 200          # never a 500 — fail-soft
    assert res.get_json() == {}


def test_dlc_from_igdb(tmp_path):
    app = _app(tmp_path)
    _add(app, "epic", "x", "Game")
    conn = db.connect(app.config["DB_PATH"])
    conn.execute("UPDATE games SET dlcs=? WHERE id=1", (json.dumps(
        [{"igdb_id": 9, "name": "Big DLC", "cover_url": "https://c/9.jpg"}]),))
    conn.commit()
    conn.close()
    out = app.test_client().get("/api/games/1/dlc").get_json()
    assert out[0]["name"] == "Big DLC"
    assert out[0]["cover"] == "https://c/9.jpg"
    assert "store.steampowered.com/search" in out[0]["url"]


def test_dlc_from_steam_resolver(tmp_path):
    app = _app(tmp_path)
    app.config["STORE_EXTRAS_FETCHER"] = lambda appid: {"dlc_appids": [101, 202]}
    app.config["DLC_RESOLVER"] = lambda appids: [
        {"appid": a, "name": f"DLC {a}", "image": f"i{a}", "store_url": f"u{a}"}
        for a in appids]
    _add(app, "steam", "620", "Portal 2")
    out = app.test_client().get("/api/games/1/dlc").get_json()
    assert [d["name"] for d in out] == ["DLC 101", "DLC 202"]
    assert out[0]["cover"] == "i101" and out[0]["url"] == "u101"


def test_a_dlc_card_says_what_shape_its_picture_is(tmp_path):
    """IGDB gives a DLC a portrait cover; Steam gives it its landscape header
    (460x215). Both went into the same 140x210 portrait tile, which cut a
    Steam header down to its middle third ("ADE NAL SOUNDT" for "Hades II
    Original Soundtrack"). The reply says which it is, so the card can be
    drawn the shape of its picture."""
    app = _app(tmp_path)
    app.config["STORE_EXTRAS_FETCHER"] = lambda appid: {"dlc_appids": [101]}
    app.config["DLC_RESOLVER"] = lambda appids: [
        {"appid": 101, "name": "OST", "image": "header.jpg", "store_url": "u"}]
    _add(app, "steam", "620", "Portal 2")
    _add(app, "epic", "x", "Game")
    conn = db.connect(app.config["DB_PATH"])
    conn.execute("UPDATE games SET dlcs=? WHERE id=2", (json.dumps(
        [{"igdb_id": 9, "name": "Big DLC", "cover_url": "https://c/9.jpg"}]),))
    conn.commit()
    conn.close()
    client = app.test_client()
    assert client.get("/api/games/1/dlc").get_json()[0]["shape"] == "wide"
    assert client.get("/api/games/2/dlc").get_json()[0]["shape"] == "poster"


def test_dlc_non_steam_without_igdb_is_empty(tmp_path):
    app = _app(tmp_path)
    _add(app, "epic", "x", "Game")
    assert app.test_client().get("/api/games/1/dlc").get_json() == []


def test_dlc_unknown_game_404(tmp_path):
    app = _app(tmp_path)
    assert app.test_client().get("/api/games/999/dlc").status_code == 404


def test_dlc_failsoft(tmp_path):
    app = _app(tmp_path)

    def boom(appid):
        raise RuntimeError("down")

    app.config["STORE_EXTRAS_FETCHER"] = boom
    _add(app, "steam", "620", "Portal 2")
    assert app.test_client().get("/api/games/1/dlc").get_json() == []
