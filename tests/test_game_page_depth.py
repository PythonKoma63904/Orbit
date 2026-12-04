"""Wave 5 backend: per-game news history, PCGW route, capture videos +
set-as-background. All fetchers injected — no network."""
import json

from app import db as _db
from app import game_news
from app.server import create_app


def _payload(n):
    return {"appnews": {"newsitems": [
        {"title": f"Update {i}", "date": 1751000000 + i * 86400,
         "url": f"https://steam/{i}", "contents": f"<b>Notes</b> for [i]{i}[/i]"}
        for i in range(n)]}}


def test_parse_news_history_newest_first_cleaned():
    out = game_news.parse_news_history(_payload(3), count=2)
    assert [i["title"] for i in out] == ["Update 2", "Update 1"]
    assert out[0]["body"] == "Notes for 2"
    assert game_news.parse_news_history({}) == []


def test_news_history_cached_failsoft():
    game_news.reset_cache()
    calls = []

    def get(url):
        calls.append(url)
        return _payload(2)

    a = game_news.news_history("620", get=get)
    b = game_news.news_history("620", get=get)
    assert len(a) == 2 and b == a and len(calls) == 1
    game_news.reset_cache()
    assert game_news.news_history(
        "620", get=lambda u: (_ for _ in ()).throw(OSError)) == []


def _app_with_game(tmp_path, provider="steam", pgid="620"):
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at) VALUES ('Portal 2', 'portal 2', ?, ?,"
        " '2026-01-01', '2026-01-01')", (provider, pgid))
    conn.commit()
    gid = conn.execute("SELECT id FROM games").fetchone()[0]
    conn.close()
    return app, gid


def test_news_route_steam_only(tmp_path):
    app, gid = _app_with_game(tmp_path)
    app.config["NEWS_HISTORY_FETCHER"] = lambda appid: [
        {"title": "U", "date": 1, "url": "u", "body": "b"}]
    c = app.test_client()
    assert c.get(f"/api/games/{gid}/news").get_json()["news"][0]["title"] == "U"
    app2, gid2 = _app_with_game(tmp_path / "b", provider="gog", pgid="9")
    assert app2.test_client().get(
        f"/api/games/{gid2}/news").get_json() == {"news": []}


def test_pcgw_route_uses_appid(tmp_path):
    from app import pcgw
    pcgw.reset_cache()
    app, gid = _app_with_game(tmp_path)
    app.config["PCGW_GETTER"] = lambda url: {
        "cargoquery": [{"title": {"Page": "Portal 2"}}]}
    res = app.test_client().get(f"/api/games/{gid}/pcgw").get_json()
    assert res["url"].endswith("/wiki/Portal_2")


def test_captures_include_videos_and_set_background(tmp_path, monkeypatch):
    app, gid = _app_with_game(tmp_path)
    caps_dir = tmp_path / "caps"
    caps_dir.mkdir()
    shot = caps_dir / "Portal 2 2026-07-01.png"
    shot.write_bytes(b"\x89PNG fake")
    clip = caps_dir / "Portal 2 2026-07-02.mp4"
    clip.write_bytes(b"\x00mp4 fake")
    app.config["CAPTURES_STEAM_ROOT"] = lambda: None
    app.config["CAPTURES_DIR"] = lambda: caps_dir
    c = app.test_client()
    res = c.get(f"/api/games/{gid}/captures").get_json()
    kinds = {x["name"]: x["kind"] for x in res["captures"]}
    assert kinds[clip.name] == "video" and kinds[shot.name] == "image"
    # set the IMAGE as background -> copied + locked; the video is refused
    img_i = next(x["i"] for x in res["captures"] if x["kind"] == "image")
    vid_i = next(x["i"] for x in res["captures"] if x["kind"] == "video")
    out = c.post(f"/api/games/{gid}/captures/set-background",
                 json={"i": img_i}).get_json()
    assert out["background_path"] == f"backgrounds/{gid}-custom.png"
    assert (tmp_path / "media" / f"backgrounds/{gid}-custom.png").exists()
    assert "background_path" in json.loads(out["user_locked"])
    assert c.post(f"/api/games/{gid}/captures/set-background",
                  json={"i": vid_i}).status_code == 400
    assert c.post(f"/api/games/{gid}/captures/set-background",
                  json={"i": 99}).status_code == 404
