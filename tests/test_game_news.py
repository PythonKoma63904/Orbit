"""'What changed' shelf: keyless Steam news per owned/played game —
newest fresh item per appid, cached, fail-soft; the route maps appids back to
the user's games and never 500s."""
import time

import pytest

from app import db as _db
from app import game_news
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app

NOW = 1_800_000_000


def _payload(appid=427520, *, title="Version 2.0.61", age_days=2,
             extra=None):
    items = [{"gid": "1", "title": title, "url": "https://steamcommunity.com/x",
              "contents": "Fixed rail signals on curved ramps.",
              "feedlabel": "Community Announcements",
              "date": NOW - age_days * 86400, "appid": appid}]
    if extra:
        items += extra
    return {"appnews": {"appid": appid, "newsitems": items}}


def test_parse_news_picks_newest_fresh_item():
    payload = _payload(extra=[{
        "gid": "2", "title": "Newer patch", "url": "https://u2",
        "contents": "More fixes.", "feedlabel": "Product Update",
        "date": NOW - 86400}])
    item = game_news.parse_news(payload, now=lambda: NOW)
    assert item["headline"] == "Newer patch"
    assert item["feed"] == "Product Update"


def test_parse_news_strips_html_and_bbcode_from_snippets():
    payload = _payload()
    payload["appnews"]["newsitems"][0]["contents"] = (
        '<a href="https://x">link</a> [b]Bold[/b] fix [list][*]one[/list]')
    item = game_news.parse_news(payload, now=lambda: NOW)
    assert item["snippet"] == "link Bold fix one"


def test_news_url_requests_developer_announcements_only():
    assert "feeds=steam_community_announcements" in game_news.NEWS_URL


def test_parse_news_drops_stale_and_empty():
    assert game_news.parse_news(_payload(age_days=45), now=lambda: NOW) is None
    assert game_news.parse_news({}, now=lambda: NOW) is None
    assert game_news.parse_news({"appnews": {"newsitems": []}},
                                now=lambda: NOW) is None


def test_fetch_news_caches_and_remembers_misses():
    game_news.reset_cache()
    calls = []

    def get(url):
        calls.append(url)
        return _payload() if "427520" in url else _payload(age_days=99)

    got = game_news.fetch_news_for(["427520", "620"], get=get, now=lambda: NOW)
    assert set(got) == {"427520"}                      # 620's news is stale
    got2 = game_news.fetch_news_for(["427520", "620"], get=get, now=lambda: NOW)
    assert set(got2) == {"427520"}
    assert len(calls) == 2                             # both cached (hit AND miss)


def test_fetch_news_fail_soft_per_appid():
    game_news.reset_cache()

    def get(url):
        if "111" in url:
            raise OSError("down")
        return _payload(appid=222)

    got = game_news.fetch_news_for(["111", "222"], get=get, now=lambda: NOW)
    assert set(got) == {"222"}


def test_news_route_maps_games_and_is_failsoft(tmp_path):
    app = create_app(tmp_path)
    game_news.reset_cache()
    conn = _db.connect(tmp_path / "library.db")
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("427520", "Factorio", "C:\\F"),
        DetectedGame("620", "Portal 2", "C:\\P"),
    ])
    conn.close()
    app.config["NEWS_FETCHER"] = lambda appids: {
        "427520": {"headline": "Version 2.0.61", "url": "https://u",
                   "date": NOW - 86400, "snippet": "Fixes.", "feed": "Product Update"}}
    client = app.test_client()
    res = client.get("/api/store/news").get_json()
    assert len(res["news"]) == 1
    n = res["news"][0]
    assert n["title"] == "Factorio" and n["headline"] == "Version 2.0.61"
    assert n["game_id"] and n["url"] == "https://u"
    # raising fetcher -> honest empty, never a 500
    app.config["NEWS_FETCHER"] = lambda appids: (_ for _ in ()).throw(OSError)
    assert client.get("/api/store/news").get_json() == {"news": []}


# ---- stores audit S14 / S24 -------------------------------------------------

def test_snippets_drop_embedded_media_and_decode_entities():
    """Steam announcements embed `[img]{STEAM_CLAN_IMAGE}/<id>/<hash>.png[/img]`
    and `[previewyoutube=...]` blocks. Stripping only the TAGS left their
    payload in the sentence, and `&amp;` / `&quot;` arrived literally."""
    payload = _payload()
    payload["appnews"]["newsitems"][0]["contents"] = (
        "[img]{STEAM_CLAN_IMAGE}/39049601/abc123.png[/img] Patch 1.2 &amp; "
        "hotfix: the &quot;rail&quot; bug is gone [previewyoutube=abcDEF;full]"
        "[/previewyoutube] &#39;thanks&#39; <img src=\"{STEAM_CLAN_IMAGE}/1/x.png\">"
        "[img]https://cdn.example.com/shots/rails.png[/img]"
        "[url=https://example.com/changelog]full notes[/url]")
    item = game_news.parse_news(payload, now=lambda: NOW)
    assert item["snippet"] == (
        "Patch 1.2 & hotfix: the \"rail\" bug is gone 'thanks' full notes")


def test_a_media_block_cut_off_by_the_length_limit_does_not_leak_its_payload():
    """`maxlength=400` can end the text in the middle of an image block."""
    for cut in ("[img]{STEAM_CLAN_IMAGE}/39049601/abc12",
                "[img]https://clan.cloudflare.steamstatic.com/images/3904/abc12",
                "[previewyoutube=abcDE"):
        payload = _payload()
        payload["appnews"]["newsitems"][0]["contents"] = (
            "Fixed rail signals. " + cut)
        item = game_news.parse_news(payload, now=lambda: NOW)
        assert item["snippet"] == "Fixed rail signals.", cut


def test_the_history_panel_body_is_cleaned_the_same_way():
    payload = _payload()
    payload["appnews"]["newsitems"][0]["contents"] = (
        "[img]{STEAM_CLAN_IMAGE}/1/a.png[/img]Notes &lt;3 and &gt;_&lt; faces &amp; more")
    (row,) = game_news.parse_news_history(payload)
    # entities are decoded LAST: decoded first, "<3 and >" would read as a tag
    assert row["body"] == "Notes <3 and >_< faces & more"


def test_news_fetching_stops_when_the_requests_time_is_spent():
    game_news.reset_cache()
    t = {"v": 0.0}
    asked = []

    def get(url):
        asked.append(url)
        t["v"] += 4
        return _payload(age_days=99)

    got = game_news.fetch_news_for([str(i) for i in range(1, 11)], get=get,
                                   now=lambda: NOW, clock=lambda: t["v"],
                                   budget=10)
    assert len(asked) == 3 and got == {}, asked
    asked.clear()
    t["v"] = 0
    game_news.fetch_news_for([str(i) for i in range(1, 11)], get=get,
                             now=lambda: NOW, clock=lambda: t["v"], budget=10)
    assert len(asked) == 3 and not any("appid=1&" in u for u in asked), (
        "appids answered before the deadline are cached, so the next request "
        "carries on instead of starting again")
    game_news.reset_cache()
