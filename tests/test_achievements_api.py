"""The three achievement sources, end to end over the API.

The case that matters most here is the one that has no storefront: a GOG copy
burned to a CD. Its achievement LIST is still public (Steam's schema endpoint
takes a key + an appid and needs no ownership), and IGDB bridges the library
row to that appid — so the user gets the real names, descriptions and icons,
and ticks them by hand.
"""
import json

from app import achievements, db as _db, orbit_achievements as oa
from app.db import games_repo as _gr
from app.providers.base import DetectedGame
from app.server import create_app

SCHEMA_ITEMS = [
    {"api_name": "ACH1", "name": "First Blood", "desc": "Win once",
     "icon": "https://cdn/i1.jpg", "unlocked": False, "unlocked_at": None},
    {"api_name": "ACH2", "name": "Veteran", "desc": "Win 100",
     "icon": "https://cdn/i2.jpg", "unlocked": False, "unlocked_at": None},
]


def _snapshot(**over):
    return {"total": 2, "unlocked": 0,
            "items": [dict(i) for i in SCHEMA_ITEMS], **over}


def _steam_game(tmp_path, app):
    conn = _db.connect(app.config["DB_PATH"])
    _gr.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    gid = _gr.list_games(conn)[0]["id"]
    conn.close()
    return gid


def _gog_game(tmp_path, app, igdb_id=1234):
    conn = _db.connect(app.config["DB_PATH"])
    _gr.upsert_detected(conn, "gog", [DetectedGame("g1", "Cuphead", "D:\\X")])
    gid = _gr.list_games(conn)[0]["id"]
    conn.execute("UPDATE games SET igdb_id = ? WHERE id = ?", (igdb_id, gid))
    conn.commit()
    conn.close()
    return gid


# ------------------------------------------------------- the DRM-free case

def test_a_non_steam_game_still_gets_its_official_list(tmp_path):
    """The whole point. A GOG/CD copy is bridged to a Steam appid by IGDB, and
    the schema endpoint needs no ownership — so the list is real."""
    app = create_app(tmp_path)
    asked = {}

    class FakeIGDB:
        def steam_appid_by_game_id(self, igdb_id):
            asked["igdb_id"] = igdb_id
            return "620"

    def fetch(appid, key, sid):
        asked["appid"] = appid
        return _snapshot()

    app.config["IGDB_FACTORY"] = lambda: FakeIGDB()
    app.config["ACHIEVEMENTS_FETCHER"] = fetch
    gid = _gog_game(tmp_path, app)

    body = app.test_client().get(f"/api/games/{gid}/achievements").get_json()
    assert asked["igdb_id"] == 1234
    assert asked["appid"] == "620", "the IGDB bridge must supply the appid"
    assert body["total"] == 2
    assert [i["api_name"] for i in body["items"]] == ["ACH1", "ACH2"]


def test_ticking_one_by_hand_unlocks_it_and_survives(tmp_path):
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a: _snapshot()
    gid = _steam_game(tmp_path, app)
    c = app.test_client()

    r = c.post(f"/api/games/{gid}/achievements/ACH2", json={"unlocked": True})
    assert r.status_code == 200 and r.get_json()["unlocked"] is True

    body = c.get(f"/api/games/{gid}/achievements").get_json()
    got = {i["api_name"]: i for i in body["items"]}
    assert got["ACH2"]["unlocked"] is True
    assert got["ACH2"]["source"] == "manual"
    assert got["ACH1"]["unlocked"] is False
    assert body["unlocked"] == 1, "the header count must follow the ticks"


def test_a_hand_tick_can_be_taken_back(tmp_path):
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a: _snapshot()
    gid = _steam_game(tmp_path, app)
    c = app.test_client()
    on = c.post(f"/api/games/{gid}/achievements/ACH2", json={"unlocked": True})
    assert on.status_code == 200 and on.get_json()["unlocked"] is True
    mid = c.get(f"/api/games/{gid}/achievements").get_json()
    assert {i["api_name"]: i["unlocked"] for i in mid["items"]}["ACH2"] is True
    off = c.post(f"/api/games/{gid}/achievements/ACH2", json={"unlocked": False})
    assert off.status_code == 200 and off.get_json()["unlocked"] is False
    body = c.get(f"/api/games/{gid}/achievements").get_json()
    assert {i["api_name"]: i["unlocked"] for i in body["items"]}["ACH2"] is False


def test_steam_beats_manual_and_is_never_double_counted(tmp_path):
    """If Steam reports it too, the row stays one row and reads as steam."""
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a: _snapshot(
        unlocked=1, items=[{**SCHEMA_ITEMS[0], "unlocked": True},
                           dict(SCHEMA_ITEMS[1])])
    gid = _steam_game(tmp_path, app)
    c = app.test_client()
    r = c.post(f"/api/games/{gid}/achievements/ACH1", json={"unlocked": True})
    assert r.status_code == 200
    body = c.get(f"/api/games/{gid}/achievements").get_json()
    got = {i["api_name"]: i for i in body["items"]}
    assert got["ACH1"]["unlocked"] is True
    assert got["ACH1"]["source"] == "steam", (
        "Steam reported it too — the authoritative source wins the label")
    assert body["unlocked"] == 1, "one unlock, not two"
    conn = _db.connect(app.config["DB_PATH"])
    n = conn.execute("SELECT COUNT(*) c FROM achievement_unlocks"
                     " WHERE game_id = ? AND api_name = 'ACH1'",
                     (gid,)).fetchone()["c"]
    conn.close()
    assert n == 1, "the (game_id, api_name) key must keep it to one row"


# ------------------------------------------------------------ honest empty

def test_no_key_says_so_instead_of_showing_nothing(tmp_path):
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a: {}
    app.config["IGDB_FACTORY"] = lambda: None
    gid = _steam_game(tmp_path, app)
    body = app.test_client().get(f"/api/games/{gid}/achievements").get_json()
    assert body.get("items") in (None, [])
    assert body.get("reason"), (
        "an empty achievements panel must say WHY — no Steam key, a private "
        "profile or a game with no achievements are three different answers")


def test_a_game_with_no_steam_counterpart_is_not_an_error(tmp_path):
    app = create_app(tmp_path)
    app.config["IGDB_FACTORY"] = lambda: None
    conn = _db.connect(app.config["DB_PATH"])
    _gr.add_manual_game(conn, "Homebrew", str(tmp_path / "h.exe"))
    gid = _gr.list_games(conn)[0]["id"]
    conn.close()
    r = app.test_client().get(f"/api/games/{gid}/achievements")
    assert r.status_code == 200 and r.get_json().get("reason")


# ------------------------------------------------------------ orbit's own

def test_orbit_achievements_are_listed_with_their_state(tmp_path):
    app = create_app(tmp_path)
    conn = _db.connect(app.config["DB_PATH"])
    _gr.add_manual_game(conn, "A", str(tmp_path / "a.exe"))
    gid = _gr.list_games(conn)[0]["id"]
    _gr.record_session(conn, gid, "2026-01-01T10:00:00+00:00",
                       "2026-01-01T12:00:00+00:00", 7200)
    conn.close()
    body = app.test_client().get("/api/achievements/orbit").get_json()
    assert len(body["items"]) == len(oa.DEFINITIONS)
    got = {i["api_name"]: i for i in body["items"]}
    assert got["first_hour"]["unlocked"] is True, "2 h played is one hour in"
    assert got["collector"]["unlocked"] is False
    assert got["first_hour"]["name"] and got["first_hour"]["desc"]
    assert got["first_hour"]["icon"] in oa.ICONS_USED


def test_orbit_achievements_work_with_no_network_at_all(tmp_path):
    """No fetcher, no IGDB, no key — orbit's own source must still answer."""
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = None
    app.config["IGDB_FACTORY"] = lambda: None
    r = app.test_client().get("/api/achievements/orbit")
    assert r.status_code == 200 and r.get_json()["items"]


def test_an_orbit_unlock_is_stored_once_and_becomes_one_notice(tmp_path):
    app = create_app(tmp_path)
    conn = _db.connect(app.config["DB_PATH"])
    _gr.add_manual_game(conn, "A", str(tmp_path / "a.exe"))
    gid = _gr.list_games(conn)[0]["id"]
    _gr.record_session(conn, gid, "2026-01-01T10:00:00+00:00",
                       "2026-01-01T12:00:00+00:00", 7200)
    conn.close()
    c = app.test_client()
    c.get("/api/achievements/orbit")
    c.get("/api/achievements/orbit")          # a second look is not a second unlock
    conn = _db.connect(app.config["DB_PATH"])
    rows = conn.execute(
        "SELECT * FROM achievement_unlocks WHERE game_id = 0").fetchall()
    notices = conn.execute(
        "SELECT * FROM notices WHERE kind = 'achievement'").fetchall()
    conn.close()
    names = [r["api_name"] for r in rows]
    assert names.count("first_hour") == 1
    assert all(r["source"] == "orbit" for r in rows)
    assert len([n for n in notices if n["ref"] == "0:first_hour"]) == 1
