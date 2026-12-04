"""Steam trailers instead of YouTube embeds.

YouTube answers an embed in a fresh WebView with no Google login with "Sign in
to confirm you're not a bot" (seen 2026-11-30). Steam serves its
trailers as HLS from its own CDN, which WebView2 plays natively — so a game's
trailer comes from Steam when it has one, and the YouTube id is the fallback.
Fetchers are injected: nothing here touches the network.
"""
from app import db, store_meta
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app

HLS = "https://video.akamai.steamstatic.com/store_trailers/1/2/x/3/hls_264_master.m3u8"


def _payload(appid, movies):
    return {str(appid): {"success": True, "data": {"movies": movies}}}


def test_the_highlighted_trailer_is_the_one_played():
    first = {"id": 1, "hls_h264": HLS + "?a", "thumbnail": "t1"}
    main = {"id": 2, "hls_h264": HLS + "?b", "thumbnail": "t2", "highlight": True}
    assert store_meta.parse_trailer(_payload(620, [first, main]), 620) == {
        "hls": HLS + "?b", "thumb": "t2"}
    assert store_meta.parse_trailer(_payload(620, [first]), 620)["hls"] == HLS + "?a"


def test_a_game_without_a_streamable_trailer_has_none():
    assert store_meta.parse_trailer(_payload(620, []), 620) == {}
    assert store_meta.parse_trailer(_payload(620, [{"id": 1, "mp4": {}}]), 620) == {}
    assert store_meta.parse_trailer({"620": {"success": False}}, 620) == {}
    assert store_meta.parse_trailer({}, 620) == {}


def test_an_answer_is_remembered_and_a_failure_is_not():
    store_meta.reset_cache()
    calls = []

    def down(appid):
        calls.append(appid)
        raise OSError("offline")

    assert store_meta.fetch_trailer(620, get=down) == {}
    assert store_meta.fetch_trailer(620, get=down) == {}
    assert len(calls) == 2, "a failed request must not pin 'no trailer'"

    def up(appid):
        calls.append(appid)
        return _payload(appid, [{"hls_h264": HLS, "thumbnail": "t"}])

    assert store_meta.fetch_trailer(620, get=up)["hls"] == HLS
    assert store_meta.fetch_trailer(620, get=up)["hls"] == HLS
    assert len(calls) == 3, "an answer is cached"
    store_meta.reset_cache()


def test_steam_saying_no_trailer_is_an_answer_too():
    store_meta.reset_cache()
    calls = []
    get = lambda appid: calls.append(appid) or _payload(appid, [])  # noqa: E731
    assert store_meta.fetch_trailer(7, get=get) == {}
    assert store_meta.fetch_trailer(7, get=get) == {}
    assert len(calls) == 1
    store_meta.reset_cache()


def _app(tmp_path):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = []
    app.config["IGDB_FACTORY"] = lambda: None
    return app


def _add(app, provider, pgid, title):
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, provider, [DetectedGame(pgid, title, "C:\\X")])
    conn.close()


def test_a_steam_game_gets_its_steam_trailer(tmp_path):
    app = _app(tmp_path)
    asked = []
    app.config["TRAILER_FETCHER"] = lambda appid: asked.append(appid) or {"hls": HLS}
    _add(app, "steam", "620", "Portal 2")
    res = app.test_client().get("/api/games/1/trailer")
    assert res.status_code == 200 and res.get_json() == {"hls": HLS}
    assert asked == ["620"]


def test_a_game_steam_cannot_name_gets_nothing_and_no_request(tmp_path):
    app = _app(tmp_path)
    app.config["TRAILER_FETCHER"] = lambda appid: (_ for _ in ()).throw(AssertionError)
    _add(app, "epic", "abc", "Some Game")
    assert app.test_client().get("/api/games/1/trailer").get_json() == {}
    assert app.test_client().get("/api/games/99/trailer").status_code == 404


def test_a_fetcher_that_raises_never_breaks_the_page(tmp_path):
    app = _app(tmp_path)

    def boom(appid):
        raise RuntimeError("steam exploded")

    app.config["TRAILER_FETCHER"] = boom
    _add(app, "steam", "620", "Portal 2")
    res = app.test_client().get("/api/games/1/trailer")
    assert res.status_code == 200 and res.get_json() == {}


def test_a_wishlist_entry_is_found_by_its_steam_link(tmp_path):
    app = _app(tmp_path)
    asked = []
    app.config["TRAILER_FETCHER"] = lambda appid: asked.append(appid) or {"hls": HLS}
    c = app.test_client()
    steam = c.post("/api/wishlist", json={
        "title": "Hades II", "url": "https://store.steampowered.com/app/1145350/Hades_II/"})
    other = c.post("/api/wishlist", json={
        "title": "Elsewhere", "url": "https://www.gog.com/game/elsewhere"})
    assert c.get(f"/api/wishlist/{steam.get_json()['id']}/trailer").get_json() == {"hls": HLS}
    assert c.get(f"/api/wishlist/{other.get_json()['id']}/trailer").get_json() == {}
    assert asked == ["1145350"]


def test_every_trailer_goes_through_the_one_player():
    """Four surfaces each built their own YouTube <iframe>, so the bot wall had
    four places to show itself and no one place to fix it. trailer.js is the
    only file that may embed a player; a view asks it to play."""
    import pathlib
    import re
    web = pathlib.Path(__file__).resolve().parent.parent / "app" / "web"
    offenders = [str(f.relative_to(web)) for f in web.rglob("*.js")
                 if f.name != "trailer.js"
                 and re.search(r"youtube(-nocookie)?\.com/embed", f.read_text(encoding="utf-8"))]
    assert offenders == [], f"embeds a YouTube player itself: {offenders}"
