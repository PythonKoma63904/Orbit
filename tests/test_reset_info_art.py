"""Reset info: the art columns may not keep pointing at the files it deletes.

"Reset info" removes the user's `<id>-custom.<ext>` pictures and un-pins the fields. The
refetch it queues repoints the columns — but only with keys, and only if the
source has a picture. Without keys the cover still named a file that no longer
existed (the same shape as Fix match leaving `logo_path` on a deleted file).
"""
from app import db
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app


def _game_with_custom_art(tmp_path):
    app = create_app(tmp_path)
    app.config["HAS_KEYS"] = lambda: False
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    media = tmp_path / "media"
    for folder, name in (("covers", "1.png"), ("covers", "1-custom.jpg"),
                         ("backgrounds", "1-custom.jpg")):
        (media / folder).mkdir(parents=True, exist_ok=True)
        (media / folder / name).write_bytes(b"x")
    games_repo.update_art(conn, 1, "cover_path", "covers/1-custom.jpg")
    games_repo.update_art(conn, 1, "background_path", "backgrounds/1-custom.jpg")
    return app, conn, media


def test_reset_info_puts_the_stock_cover_back_and_empties_what_has_no_stock(tmp_path):
    app, conn, media = _game_with_custom_art(tmp_path)
    res = app.test_client().post("/api/games/1/reset-info")
    assert res.status_code == 200
    g = games_repo.get_game(conn, 1)
    assert g["cover_path"] == "covers/1.png", "the picture orbit downloaded, still on disk"
    assert g["background_path"] is None, "no stock hero exists: nothing to point at"
    assert not (media / "covers" / "1-custom.jpg").exists()
    assert not (media / "backgrounds" / "1-custom.jpg").exists()
    assert games_repo.locked_set(conn, 1) == set(), "and the columns are free again"


def test_reset_info_leaves_art_that_was_never_custom_alone(tmp_path):
    app, conn, media = _game_with_custom_art(tmp_path)
    games_repo.unlock_all(conn, 1)
    games_repo.set_art_path(conn, 1, "cover_path", "covers/1.png")
    games_repo.set_art_path(conn, 1, "background_path", "backgrounds/1.jpg")
    app.test_client().post("/api/games/1/reset-info")
    g = games_repo.get_game(conn, 1)
    assert g["cover_path"] == "covers/1.png"
    assert g["background_path"] == "backgrounds/1.jpg", (
        "a path that was not a custom file is not Reset info's to touch")


def test_set_art_path_does_not_pin_the_column(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "G", "C:\\X")])
    games_repo.set_art_path(conn, 1, "cover_path", "covers/1.png")
    assert games_repo.get_game(conn, 1)["cover_path"] == "covers/1.png"
    assert "cover_path" not in games_repo.locked_set(conn, 1), (
        "update_art records the USER's choice; this is a path orbit put back itself")
