"""The wallpaper API — /api/wallpaper/screens, /api/wallpaper, /api/wallpaper/undo.

Every desktop here is tests/wallpaper_fake.FakeDesktop laid out like a real
desk (4K at 150% + 1440p at 100%). The real one is out of reach (conftest).
"""
import pytest

from app.server import create_app
from tests.wallpaper_fake import SIDE, BIG, FakeDesktop

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

ORIGIN = {"Origin": "http://localhost"}


def _game(data_dir, title, background=None, cover=None):
    from app import db
    conn = db.connect(data_dir / "library.db")
    cur = conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id, owned,"
        " installed, background_path, cover_path, added_at, updated_at)"
        " VALUES (?, ?, 'steam', ?, 1, 1, ?, ?, '2026-01-01', '2026-01-01')",
        (title, title.lower(), title, background, cover))
    conn.commit()
    gid = cur.lastrowid
    conn.close()
    return gid


@pytest.fixture()
def env(tmp_path):
    app = create_app(tmp_path)
    desk = FakeDesktop()
    app.config["WALLPAPER_DESKTOP"] = desk
    media = tmp_path / "media" / "backgrounds"
    media.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (1920, 620), (90, 60, 160)).save(media / "t.png")
    art = _game(tmp_path, "Terraria", background="backgrounds/t.png")
    bare = _game(tmp_path, "No Art Yet")
    return app.test_client(), desk, art, bare, tmp_path


def test_the_screens_come_back_to_scale(env):
    client, _desk, *_ = env
    res = client.get("/api/wallpaper/screens").get_json()
    by = {s["id"]: s for s in res["screens"]}
    assert by[BIG]["desk"] == [0, 0, 2560, 1440] and by[BIG]["primary"]
    assert by[SIDE]["desk"] == [2560, 0, 2560, 1440]
    assert by[SIDE]["name"] == "ACME 24G"
    assert res["art"] is None, "no game asked about, no art"


def test_a_games_picture_is_previewed_per_screen_and_across(env):
    client, _desk, art, *_ = env
    res = client.get(f"/api/wallpaper/screens?game={art}").get_json()
    assert res["art"] == {"w": 1920, "h": 620, "path": "backgrounds/t.png"}
    by = {s["id"]: s for s in res["screens"]}
    assert by[BIG]["fit"]["upscale"] == 3.48 and by[BIG]["fit"]["soft"], (
        "a 1920-wide banner on a 4K screen is the case the warning is for")
    assert by[BIG]["span"]["box"][2] == pytest.approx(by[SIDE]["span"]["box"][0],
                                                      abs=0.02)


def test_a_game_without_a_picture_says_so_instead_of_failing(env):
    client, _desk, _art, bare, _ = env
    res = client.get(f"/api/wallpaper/screens?game={bare}")
    assert res.status_code == 200
    body = res.get_json()
    assert body["art"] is None and "no picture" in body["art_error"]
    assert len(body["screens"]) == 2, "the screens are still listed"


def test_setting_one_screen_then_undo(env):
    client, desk, art, _bare, data = env
    res = client.post("/api/wallpaper", json={"game_id": art, "target": SIDE},
                      headers=ORIGIN)
    assert res.status_code == 200, res.get_json()
    body = res.get_json()
    assert body["title"] == "Terraria"
    assert body["set"] == [{"id": SIDE, "name": "ACME 24G", "upscale": 2.32,
                            "soft": True}]
    assert desk.walls[SIDE].startswith(str(data / "wallpapers"))
    assert desk.walls[BIG] == r"C:\Windows\Web\old.jpg", "the other is untouched"
    # undo puts the old one back — but only if it is a file that exists
    old = data / "old.jpg"
    Image.new("RGB", (4, 4)).save(old)
    client.application.config["WALLPAPER_UNDO"] = {SIDE: str(old)}
    assert client.post("/api/wallpaper/undo", headers=ORIGIN).status_code == 200
    assert desk.walls[SIDE] == str(old)
    again = client.post("/api/wallpaper/undo", headers=ORIGIN)
    assert again.status_code == 409 and "nothing to undo" in again.get_json()["error"]


def test_across_both_screens(env):
    client, desk, art, *_ = env
    res = client.post("/api/wallpaper", json={"game_id": art, "target": "span"},
                      headers=ORIGIN)
    assert res.status_code == 200
    assert {c[0] for c in desk.calls} == {BIG, SIDE}


@pytest.mark.parametrize("body, status, words", [
    ({"target": "span"}, 400, "Pick a game"),
    ({"game_id": 99999, "target": "span"}, 404, "unknown game"),
    ({"game_id": "BARE", "target": "span"}, 409, "no picture"),
    ({"game_id": "ART", "target": "gone"}, 409, "isn't connected"),
])
def test_refusals_are_plain_sentences(env, body, status, words):
    client, desk, art, bare, _ = env
    body = {k: {"ART": art, "BARE": bare}.get(v, v) for k, v in body.items()}
    res = client.post("/api/wallpaper", json=body, headers=ORIGIN)
    assert res.status_code == status
    assert words in res.get_json()["error"]
    assert desk.calls == [], "nothing was set"


def test_windows_refusing_is_honest_and_leaves_the_desk(env):
    client, desk, art, *_ = env
    desk.fail_on = SIDE
    res = client.post("/api/wallpaper", json={"game_id": art, "target": "span"},
                      headers=ORIGIN)
    assert res.status_code == 409
    assert "left as it was" in res.get_json()["error"]
    assert desk.walls[BIG] == r"C:\Windows\Web\old.jpg"


def test_screens_unreadable_is_a_sentence_not_a_500(env):
    from app import wallpaper

    client, desk, *_ = env

    def broken():
        raise wallpaper.WallpaperError("orbit couldn't ask Windows about your screens.")
    desk.screens = broken
    res = client.get("/api/wallpaper/screens")
    assert res.status_code == 503
    assert "couldn't ask Windows" in res.get_json()["error"]


def test_a_page_in_the_users_browser_cannot_change_the_users_wallpaper(env):
    """The app-wide origin guard covers these routes too — no per-route check."""
    client, desk, art, *_ = env
    res = client.post("/api/wallpaper", json={"game_id": art, "target": "span"},
                      headers={"Origin": "https://evil.example"})
    assert res.status_code == 403
    assert desk.calls == []


def test_the_app_defaults_to_the_real_desktop(tmp_path):
    """The seam's default is the real desktop — which is why every test above
    injects a fake, and why conftest makes the real setter raise."""
    from app import wallpaper
    real = create_app(tmp_path).config["WALLPAPER_DESKTOP"]
    assert isinstance(real, wallpaper.WindowsDesktop)


# ---- the Wallpaper room (r25-wp-room) -------------------------------------

def test_a_screen_says_which_game_orbit_put_there(env):
    """The room shows what is on each screen right now — but only a picture
    orbit made. The user's own wallpaper is their business: no game, no file served."""
    client, desk, art, *_ = env
    before = {s["id"]: s for s in
              client.get("/api/wallpaper/screens").get_json()["screens"]}
    assert before[SIDE]["now"] is None and before[BIG]["now"] is None, (
        "the old.jpg in Windows' folder is the user's, not orbit's")
    client.post("/api/wallpaper", json={"game_id": art, "target": SIDE},
                headers=ORIGIN)
    after = {s["id"]: s for s in
             client.get("/api/wallpaper/screens").get_json()["screens"]}
    now = after[SIDE]["now"]
    assert now["game_id"] == art and now["title"] == "Terraria"
    assert after[BIG]["now"] is None, "only the screen that was set"
    res = client.get(f"/api/wallpaper/file/{now['file']}")
    assert res.status_code == 200 and res.mimetype == "image/jpeg"
    res.close()


def test_a_screen_showing_a_deleted_games_picture_names_no_game(env):
    client, desk, art, _bare, data = env
    client.post("/api/wallpaper", json={"game_id": art, "target": BIG},
                headers=ORIGIN)
    from app import db
    conn = db.connect(data / "library.db")
    conn.execute("DELETE FROM games WHERE id = ?", (art,))
    conn.commit()
    conn.close()
    by = {s["id"]: s for s in
          client.get("/api/wallpaper/screens").get_json()["screens"]}
    assert by[BIG]["now"]["game_id"] is None and by[BIG]["now"]["file"], (
        "the picture is still orbit's and still on screen; only the name is gone")


@pytest.mark.parametrize("name", [
    "..%2Flibrary.db", "x.jpg", "12-abc.jpg", "12-0123456789ab.png",
    "12-0123456789ab.jpg",                  # well-formed, but not there
])
def test_the_file_route_serves_only_orbits_finished_files(env, name):
    client, _desk, _art, _bare, data = env
    folder = data / "wallpapers"
    folder.mkdir(exist_ok=True)
    for stray in ("x.jpg", "12-abc.jpg", "12-0123456789ab.png"):
        Image.new("RGB", (4, 4)).save(folder / stray, "JPEG")
    assert client.get(f"/api/wallpaper/file/{name}").status_code == 404


def test_the_wall_lists_every_game_with_a_picture_on_this_pc(env):
    """Every game whose wallpaper COULD be made — the same choice
    `wallpaper.art_for` makes when it is set, so the wall never shows a
    picture that would come out as a different one."""
    client, _desk, art, bare, data = env
    import json as _json

    from app import config
    media = data / "media"
    Image.new("RGB", (600, 900), (10, 80, 40)).save(media / "backgrounds" / "c.png")
    Image.new("RGB", (1920, 620), (10, 10, 90)).save(media / "backgrounds" / "h.png")
    cover_only = _game(data, "Cover Only", cover="backgrounds/c.png")
    gone = _game(data, "File Gone", background="backgrounds/missing.png")
    chosen = _game(data, "Chosen Hero", background="backgrounds/t.png")
    remote = _game(data, "Remote Hero", background="backgrounds/t.png")
    hidden = _game(data, "Hidden", background="backgrounds/t.png")
    from app import db
    conn = db.connect(data / "library.db")
    conn.execute("UPDATE games SET hidden = 1 WHERE id = ?", (hidden,))
    conn.commit()
    conn.close()
    settings = config.load_settings(data)
    settings["game_art"] = {str(chosen): {"hero": "backgrounds/h.png"},
                            str(remote): {"hero": "https://x.example/a.png"}}
    config.save_settings(data, settings)
    wall = {g["id"]: g["path"] for g in
            client.get("/api/wallpaper/wall").get_json()["games"]}
    assert wall[art] == "backgrounds/t.png"
    assert wall[cover_only] == "backgrounds/c.png"
    assert wall[chosen] == "backgrounds/h.png", "the banner the user chose wins"
    assert wall[remote] == "backgrounds/t.png", "a remote choice is skipped"
    assert bare not in wall and gone not in wall, "no picture on disk, no tile"
    assert hidden not in wall, "a hidden game stays hidden here too"
    assert _json.dumps(wall)  # plain JSON
