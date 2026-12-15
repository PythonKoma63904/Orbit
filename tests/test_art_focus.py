"""Which part of a picture shows (migration 0038).

The user drags a point once in the art chooser and every crop of THAT picture uses it
(`js/game-art.js` `focusOf`). The point is the user's edit:

* it belongs to one PICTURE (keyed by media path), so a banner's point follows
  it everywhere and the cover keeps its own;
* no scan, refetch or art import may reset it — a refetch that REUSES the file
  on disk keeps it;
* a picture REPLACED under the same name (a new pick reuses `-custom`, a
  per-place pick reuses `<id>-<surface>`, Fix match refetches the stock name)
  drops it, because on the new picture it marks nothing;
* "Reset to fetched data" — "Forget all manual edits and chosen art" — forgets
  every point.
"""
import json

from app import config, db
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app
from app.sync.base import OwnedGame

PIC = b"\x89PNG\r\n\x1a\n" + b"\0" * 32


def _app(tmp_path):
    app = create_app(tmp_path)
    app.config["HAS_KEYS"] = lambda: False
    app.config["PROVIDERS"] = []
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1091500", "Cyberpunk 2077", "C:\\X")])
    for rel in ("covers/1.png", "backgrounds/1.jpg"):
        p = tmp_path / "media" / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(PIC)
    games_repo.set_art_path(conn, 1, "cover_path", "covers/1.png")
    games_repo.set_art_path(conn, 1, "background_path", "backgrounds/1.jpg")
    return app, conn


def _focus(conn, gid=1):
    return games_repo.focus_map(games_repo.get_game(conn, gid)["art_focus"])


def _put(app, body, gid=1):
    return app.test_client().put(f"/api/games/{gid}/focus", json=body)


def test_a_point_is_saved_for_one_picture_and_answered_on_the_game_row(tmp_path):
    app, conn = _app(tmp_path)
    res = _put(app, {"path": "backgrounds/1.jpg", "x": 72.54, "y": 30})
    assert res.status_code == 200
    assert json.loads(res.get_json()["art_focus"]) == {"backgrounds/1.jpg": [72.5, 30.0]}
    # and every game row carries it, so every surface can read it
    listed = app.test_client().get("/api/games").get_json()
    assert json.loads(listed[0]["art_focus"]) == {"backgrounds/1.jpg": [72.5, 30.0]}


def test_the_cover_keeps_its_own_point(tmp_path):
    app, conn = _app(tmp_path)
    _put(app, {"path": "backgrounds/1.jpg", "x": 80, "y": 20})
    _put(app, {"path": "covers/1.png", "x": 50, "y": 10})
    assert _focus(conn) == {"backgrounds/1.jpg": [80.0, 20.0], "covers/1.png": [50.0, 10.0]}


def test_the_middle_again_removes_the_point(tmp_path):
    app, conn = _app(tmp_path)
    _put(app, {"path": "backgrounds/1.jpg", "x": 80, "y": 20})
    res = _put(app, {"path": "backgrounds/1.jpg", "x": None})
    assert res.status_code == 200
    assert games_repo.get_game(conn, 1)["art_focus"] is None, (
        "an empty map is NULL, not '{}' — NULL is 'every picture centred'")


def test_only_this_games_own_pictures_take_a_point(tmp_path):
    app, conn = _app(tmp_path)
    for bad in ("covers/2.png", "../library.db", "https://cdn.example/x.jpg", ""):
        assert _put(app, {"path": bad, "x": 1, "y": 1}).status_code == 400, bad
    for x, y in ((-1, 5), (5, 101), ("a", 3), (float("nan"), 3)):
        assert _put(app, {"path": "covers/1.png", "x": x, "y": y}).status_code == 400
    assert _put(app, {"path": "covers/1.png", "x": 1, "y": 1}, gid=99).status_code == 404
    assert games_repo.get_game(conn, 1)["art_focus"] is None


def test_a_picture_chosen_for_one_place_takes_a_point_too(tmp_path):
    app, conn = _app(tmp_path)
    config.update_settings(tmp_path, lambda s: s.update(
        game_art={"1": {"hero": "backgrounds/1-hero.jpg"}}))
    assert _put(app, {"path": "backgrounds/1-hero.jpg", "x": 10, "y": 90}).status_code == 200
    assert _focus(conn) == {"backgrounds/1-hero.jpg": [10.0, 90.0]}


def test_no_scan_or_refetch_resets_it(tmp_path):
    app, conn = _app(tmp_path)
    _put(app, {"path": "backgrounds/1.jpg", "x": 72, "y": 30})
    # a launcher scan, an account sync, and a metadata refetch that REUSED the
    # files on disk (the same paths come back)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1091500", "Cyberpunk 2077", "C:\\X")])
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1091500", "Cyberpunk 2077", 3600)])
    games_repo.apply_metadata(conn, 1, {"summary": "x"},
                              {"cover_path": "covers/1.png",
                               "background_path": "backgrounds/1.jpg"}, "auto")
    assert _focus(conn) == {"backgrounds/1.jpg": [72.0, 30.0]}


def test_a_new_pick_under_the_same_name_drops_the_old_pictures_point(tmp_path):
    app, conn = _app(tmp_path)
    games_repo.update_art(conn, 1, "background_path", "backgrounds/1-custom.jpg")
    (tmp_path / "media" / "backgrounds" / "1-custom.jpg").write_bytes(PIC)
    _put(app, {"path": "backgrounds/1-custom.jpg", "x": 5, "y": 5})
    _put(app, {"path": "covers/1.png", "x": 50, "y": 10})
    # the user picks ANOTHER background: same `-custom` name, a different picture
    games_repo.update_art(conn, 1, "background_path", "backgrounds/1-custom.jpg")
    assert _focus(conn) == {"covers/1.png": [50.0, 10.0]}, (
        "the old picture's point goes; the cover's stays")


def test_a_new_per_place_pick_drops_that_places_old_point(tmp_path, monkeypatch):
    app, conn = _app(tmp_path)
    from app import art_surface

    def fake_choose(data_dir, gid, surface, url, **_):
        rel = f"backgrounds/{gid}-{surface}.jpg"
        config.update_settings(data_dir, lambda s: s.update(
            game_art={str(gid): {surface: rel}}))
        return rel
    monkeypatch.setattr(art_surface, "choose", fake_choose)
    config.update_settings(tmp_path, lambda s: s.update(
        game_art={"1": {"hero": "backgrounds/1-hero.jpg"}}))
    _put(app, {"path": "backgrounds/1-hero.jpg", "x": 10, "y": 90})
    res = app.test_client().post("/api/games/1/art-surface",
                                 json={"surface": "hero", "url": "https://x/y.jpg"})
    assert res.status_code == 200
    assert _focus(conn) == {}


def test_fix_match_drops_the_points_of_the_art_it_replaces_but_not_user_own(tmp_path):
    app, conn = _app(tmp_path)
    games_repo.update_art(conn, 1, "cover_path", "covers/1-custom.png")
    (tmp_path / "media" / "covers" / "1-custom.png").write_bytes(PIC)
    _put(app, {"path": "backgrounds/1.jpg", "x": 72, "y": 30})
    _put(app, {"path": "covers/1-custom.png", "x": 50, "y": 10})
    games_repo.forget_old_match(conn, 1)
    assert _focus(conn) == {"covers/1-custom.png": [50.0, 10.0]}, (
        "the wrong game's banner is refetched under the same name; the user's cover stays")


def test_reset_to_fetched_data_forgets_every_point(tmp_path):
    app, conn = _app(tmp_path)
    _put(app, {"path": "backgrounds/1.jpg", "x": 72, "y": 30})
    assert app.test_client().post("/api/games/1/reset-info").status_code == 200
    assert games_repo.get_game(conn, 1)["art_focus"] is None


def test_a_row_with_a_point_is_user_and_never_folded_away(tmp_path):
    from app import scan_service
    assert "art_focus" in scan_service._USER_DATA
