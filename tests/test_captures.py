"""Captures gallery: read-only discovery of the user's own screenshots
(Steam F12 per-appid folders + Game Bar title-prefix matches), served by index
so no client-supplied path ever touches the filesystem."""
import time

import pytest

from app import captures
from app.server import create_app


def _steam_tree(tmp_path, appid="620", account="123", names=("a.jpg", "b.png")):
    d = tmp_path / "steam" / "userdata" / account / "760" / "remote" / appid / "screenshots"
    d.mkdir(parents=True)
    for i, n in enumerate(names):
        f = d / n
        f.write_bytes(b"img")
        ts = time.time() - 100 + i          # later names are newer
        import os
        os.utime(f, (ts, ts))
    return tmp_path / "steam"


def test_find_captures_steam_folder_newest_first(tmp_path):
    root = _steam_tree(tmp_path, names=("old.jpg", "new.png"))
    game = {"provider": "steam", "provider_game_id": "620", "title": "Portal 2"}
    got = captures.find_captures(game, steam_root=root, captures_dir=None)
    assert [c["name"] for c in got] == ["new.png", "old.jpg"]
    assert got[0]["taken_at"]


def test_find_captures_ignores_non_images_and_other_appids(tmp_path):
    root = _steam_tree(tmp_path, appid="620", names=("shot.jpg",))
    _steam_tree(tmp_path, appid="999", names=("other.jpg",))
    thumb = (root / "userdata" / "123" / "760" / "remote" / "620"
             / "screenshots" / "notes.txt")
    thumb.write_text("x")
    game = {"provider": "steam", "provider_game_id": "620", "title": "Portal 2"}
    got = captures.find_captures(game, steam_root=root)
    assert [c["name"] for c in got] == ["shot.jpg"]


def _caps(tmp_path, names):
    cap = tmp_path / "Captures"
    cap.mkdir(exist_ok=True)
    for n in names:
        (cap / n).write_bytes(b"img")
    return cap


def _names(title, cap):
    return {c["name"] for c in captures.find_captures(
        {"provider": "manual", "title": title}, captures_dir=cap)}


def test_gamebar_matches_the_title_before_the_time_stamp(tmp_path):
    """A capture is "<title> <date> <time>" — the title is the part before
    the stamp, and it must BE the game's title. "Dead as Driftwood Deluxe" is
    another game (this test used to assert it matched, as a prefix)."""
    cap = _caps(tmp_path, ["Dead as Driftwood 2026-06-28 17-00-01.png",
                           "Dead as Driftwood Deluxe 2026-06-28 17-00-02.png",
                           "Balatro 2026-06-28 17-00-03.png"])
    assert _names("Dead as Driftwood", cap) == {"Dead as Driftwood 2026-06-28 17-00-01.png"}


def test_a_sequel_never_takes_its_predecessors_captures(tmp_path):
    """Audit RT-15: matched by PREFIX, "Hades" claimed every "Hades II" shot
    and Fallout claimed Fallout 2, 3, 76, Shelter and New Vegas — dozens of
    colliding pairs in a real library — and hide/delete then acted on the other game's
    file. Both Game Bar's names and orbit's own."""
    cap = _caps(tmp_path, [
        "Hades 2026-06-28 17-00-01.png", "Hades II 2026-06-28 17-00-02.png",
        "Hades orbit 28.06.2026 17_00_03.png",
        "Hades II orbit clip 28.06.2026 17_00_04.mp4",
        "Fallout 2026-06-28 17-00-05.png", "Fallout 2 2026-06-28 17-00-06.png",
        "Fallout 76 orbit 28.06.2026 17_00_07.png",
        "Fallout New Vegas 2026-06-28 17-00-08.png",
        "Fallout Shelter orbit clip 28.06.2026 17_00_09.mp4"])
    assert _names("Hades", cap) == {"Hades 2026-06-28 17-00-01.png",
                                    "Hades orbit 28.06.2026 17_00_03.png"}
    assert _names("Hades II", cap) == {"Hades II 2026-06-28 17-00-02.png",
                                       "Hades II orbit clip 28.06.2026 17_00_04.mp4"}
    assert _names("Fallout", cap) == {"Fallout 2026-06-28 17-00-05.png"}
    assert _names("Fallout 2", cap) == {"Fallout 2 2026-06-28 17-00-06.png"}
    assert _names("Fallout 76", cap) == {"Fallout 76 orbit 28.06.2026 17_00_07.png"}
    assert _names("Fallout: New Vegas", cap) == {
        "Fallout New Vegas 2026-06-28 17-00-08.png"}


def test_a_title_in_another_script_matches_its_own_captures_only(tmp_path):
    """The old normaliser kept [a-z0-9]: "ペルソナ５" became "5", and every
    Japanese title without digits became "" — nothing, or everything with a 5."""
    cap = _caps(tmp_path, ["ペルソナ５ ザ・ロイヤル 2026-06-28 17-00-01.png",
                           "龍が如く０ 2026-06-28 17-00-02.png",
                           "Persona 5 2026-06-28 17-00-03.png"])
    assert _names("ペルソナ５ ザ・ロイヤル", cap) == {
        "ペルソナ５ ザ・ロイヤル 2026-06-28 17-00-01.png"}
    assert _names("龍が如く０", cap) == {"龍が如く０ 2026-06-28 17-00-02.png"}


def test_other_stamp_shapes_and_a_second_shot_in_the_same_second(tmp_path):
    cap = _caps(tmp_path, ["Portal 2 6_28_2026 5_00_01 PM.png",
                           "Portal 2 orbit 28.06.2026 17_00_01 (2).png",
                           "Portal 2.png",                       # renamed by hand
                           "Portal 2 Mods 2026-06-28 17-00-01.png"])
    assert _names("Portal 2", cap) == {"Portal 2 6_28_2026 5_00_01 PM.png",
                                       "Portal 2 orbit 28.06.2026 17_00_01 (2).png",
                                       "Portal 2.png"}


def test_a_game_whose_title_ends_in_orbit_still_matches(tmp_path):
    """orbit's own marker is stripped only as an alternative reading."""
    cap = _caps(tmp_path, ["Kerbal Orbit 2026-06-28 17-00-01.png",
                           "Kerbal Orbit orbit 28.06.2026 17_00_02.png"])
    assert _names("Kerbal Orbit", cap) == {
        "Kerbal Orbit 2026-06-28 17-00-01.png",
        "Kerbal Orbit orbit 28.06.2026 17_00_02.png"}


def test_a_half_written_hidden_file_is_never_a_capture(tmp_path):
    cap = _caps(tmp_path, [".Hades orbit 28.06.2026 17_00_01.wgc.png",
                           "Hades orbit 28.06.2026 17_00_01.png"])
    assert _names("Hades", cap) == {"Hades orbit 28.06.2026 17_00_01.png"}


def test_missing_roots_are_empty_not_errors(tmp_path):
    game = {"provider": "steam", "provider_game_id": "620", "title": "X"}
    assert captures.find_captures(game, steam_root=None, captures_dir=None) == []
    assert captures.find_captures(
        game, steam_root=tmp_path / "nope", captures_dir=tmp_path / "nada") == []


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path / "data")
    root = _steam_tree(tmp_path, appid="620", names=("one.jpg", "two.jpg"))
    app.config["CAPTURES_STEAM_ROOT"] = lambda: root
    app.config["CAPTURES_DIR"] = lambda: None
    return app.test_client()


def _steam_game(client):
    # a detected steam game with appid 620
    from app import db as _db
    from app.db import games_repo
    from app.providers.base import DetectedGame
    conn = _db.connect(client.application.config["DB_PATH"])
    games_repo.upsert_detected(conn, "steam",
                               [DetectedGame("620", "Portal 2", "C:\\X")])
    gid = games_repo.list_games(conn)[0]["id"]
    conn.close()
    return gid


def test_fs_name_strips_windows_illegal_chars():
    from app.captures import fs_name
    assert fs_name('Half-Life 2: Episode "Two"?') == "Half-Life 2 Episode Two"
    assert fs_name("plain title") == "plain title"
    assert fs_name('\\/:*?"<>|') == "game"       # nothing left → a stable stub
    assert fs_name(None) == "game"


def test_screenshot_filename_survives_special_title_chars(client, tmp_path):
    """':' (and ?"<>|*) are illegal in Windows filenames — a colon-titled game
    (very common) must still screenshot, not 500 on the save."""
    from pathlib import Path

    from app import db as _db
    from app.db import games_repo
    from app.providers.base import DetectedGame
    conn = _db.connect(client.application.config["DB_PATH"])
    games_repo.upsert_detected(
        conn, "steam",
        [DetectedGame("220", 'Half-Life 2: Episode "Two"?', "C:\\Y")])
    gid = next(g["id"] for g in games_repo.list_games(conn)
               if g["provider_game_id"] == "220")
    conn.close()
    caps = tmp_path / "caps"
    client.application.config["CAPTURES_DIR"] = lambda: caps

    class Img:
        def save(self, dest):
            Path(dest).write_bytes(b"png")

    client.application.config["SCREEN_GRABBER"] = lambda: Img()
    r = client.post("/api/captures/screenshot", json={"game_id": gid})
    assert r.status_code == 200, r.get_json()
    saved = r.get_json()["saved"]
    assert not any(c in saved for c in ':?"<>|*')
    assert saved.startswith("Half-Life 2 Episode Two orbit ")
    # …and the sanitized name still auto-imports into the gallery
    lst = client.get(f"/api/games/{gid}/captures").get_json()
    assert any(c["name"] == saved for c in lst["captures"])


def test_two_shots_in_the_same_second_are_two_files(client, tmp_path):
    """The name carries a 1-second stamp, so a second shot inside the same
    second overwrote the first (audit RT-17)."""
    from datetime import datetime
    from pathlib import Path

    gid = _steam_game(client)
    caps = tmp_path / "caps2"
    app = client.application
    app.config["CAPTURES_DIR"] = lambda: caps
    app.config["CAPTURE_NOW"] = lambda: datetime(2026, 6, 28, 17, 0, 1)
    shots = iter([b"first", b"second"])

    class Img:
        def save(self, dest):
            Path(dest).write_bytes(next(shots))

    app.config["SCREEN_GRABBER"] = lambda: Img()
    a = client.post("/api/captures/screenshot", json={"game_id": gid}).get_json()
    b = client.post("/api/captures/screenshot", json={"game_id": gid}).get_json()
    assert a["saved"] != b["saved"], "the second shot took the first one's name"
    assert (caps / a["saved"]).read_bytes() == b"first"
    assert (caps / b["saved"]).read_bytes() == b"second"
    names = {c["name"] for c in
             client.get(f"/api/games/{gid}/captures").get_json()["captures"]}
    assert {a["saved"], b["saved"]} <= names, "the second shot left the gallery"


def test_a_failed_shot_leaves_no_empty_file_behind(client, tmp_path):
    gid = _steam_game(client)
    caps = tmp_path / "caps3"
    app = client.application
    app.config["CAPTURES_DIR"] = lambda: caps

    class Broken:
        def save(self, dest):
            raise OSError("no space left on device")

    app.config["SCREEN_GRABBER"] = lambda: Broken()
    r = client.post("/api/captures/screenshot", json={"game_id": gid})
    assert r.status_code == 500
    assert list(caps.iterdir()) == []


def test_captures_routes_list_and_serve(client):
    gid = _steam_game(client)
    lst = client.get(f"/api/games/{gid}/captures").get_json()
    assert lst["total"] == 2
    assert [c["name"] for c in lst["captures"]] == ["two.jpg", "one.jpg"]
    img = client.get(f"/api/games/{gid}/captures/0")
    assert img.status_code == 200 and img.data == b"img"
    assert client.get(f"/api/games/{gid}/captures/99").status_code == 404
    assert client.get("/api/games/999/captures").status_code == 404


def test_capture_hide_and_delete(client):
    """S15: hide keeps the file but drops it from orbit; delete
    removes it from disk. Both pick by index, never by client path."""
    gid = _steam_game(client)
    r = client.post(f"/api/games/{gid}/captures/hide", json={"i": 0})
    assert r.get_json()["hidden"] == "two.jpg"
    lst = client.get(f"/api/games/{gid}/captures").get_json()
    assert [c["name"] for c in lst["captures"]] == ["one.jpg"]

    r = client.post(f"/api/games/{gid}/captures/delete", json={"i": 0})
    assert r.get_json()["deleted"] == "one.jpg"
    assert client.get(f"/api/games/{gid}/captures").get_json()["total"] == 0

    assert client.post(f"/api/games/{gid}/captures/hide",
                       json={"i": 5}).status_code == 404
    assert client.post("/api/games/999/captures/delete",
                       json={"i": 0}).status_code == 404


def test_capture_delete_refuses_when_the_list_shifted(client):
    """The gallery renders once; the server re-globs per request. A new
    screenshot (or a hide) moves every index by one, so "delete this file"
    deleted the neighbour named in the confirm dialog."""
    gid = _steam_game(client)
    lst = client.get(f"/api/games/{gid}/captures").get_json()["captures"]
    stale = lst[0]["name"]
    # index 0 now holds a DIFFERENT capture than the page showed
    client.post(f"/api/games/{gid}/captures/hide", json={"i": 0})
    r = client.post(f"/api/games/{gid}/captures/delete",
                    json={"i": 0, "name": stale})
    assert r.status_code == 404
    assert client.get(f"/api/games/{gid}/captures").get_json()["total"] == 1


def test_deleting_hades_first_capture_never_deletes_a_hades_ii_file(client,
                                                                  tmp_path):
    """The consequence that made RT-15 a data-loss bug: hide/delete pick by
    index into the list, and the list for Hades held Hades II's files."""
    import os

    from app import db as _db
    from app.db import games_repo
    from app.providers.base import DetectedGame
    caps = tmp_path / "gb"
    caps.mkdir()
    newest = caps / "Hades II 2026-06-28 17-00-09.png"
    older = caps / "Hades 2026-06-28 17-00-01.png"
    for i, f in enumerate((older, newest)):
        f.write_bytes(b"img")
        os.utime(f, (1_700_000_000 + i, 1_700_000_000 + i))
    client.application.config["CAPTURES_DIR"] = lambda: caps
    conn = _db.connect(client.application.config["DB_PATH"])
    games_repo.upsert_detected(conn, "manual",
                               [DetectedGame("h1", "Hades", "C:\\H1")])
    hades = next(g["id"] for g in games_repo.list_games(conn)
                 if g["title"] == "Hades")
    conn.close()
    lst = client.get(f"/api/games/{hades}/captures").get_json()["captures"]
    assert [c["name"] for c in lst] == [older.name]
    r = client.post(f"/api/games/{hades}/captures/delete",
                    json={"i": 0, "name": lst[0]["name"]})
    assert r.get_json() == {"deleted": older.name}
    assert newest.exists(), "Hades' delete removed a Hades II capture"


class _FakeRecorder:
    def __init__(self):
        self.dest = None

    def is_recording(self):
        return self.dest is not None

    def start(self, dest, monitor_index=None):
        if self.dest is not None:
            return False
        self.dest = dest
        return True

    def stop(self):
        d, self.dest = self.dest, None
        if d is not None:
            d.write_bytes(b"vid")
        return d


def test_record_route_start_stop(client, tmp_path):
    """Clip recording (S15, no Game Bar): start names the file after
    the game so it auto-imports; stop returns the saved name."""
    gid = _steam_game(client)
    app = client.application
    app.config["CLIP_RECORDER"] = _FakeRecorder()
    app.config["CAPTURES_DIR"] = lambda: tmp_path / "caps"

    assert client.get("/api/captures/record").get_json() == {"recording": False}
    r = client.post("/api/captures/record",
                    json={"action": "start", "game_id": gid})
    assert r.get_json() == {"recording": True}
    assert client.get("/api/captures/record").get_json() == {"recording": True}
    # double-start is refused while recording
    assert client.post("/api/captures/record",
                       json={"action": "start", "game_id": gid}).status_code == 409

    data = client.post("/api/captures/record",
                       json={"action": "stop"}).get_json()
    assert data["recording"] is False
    assert data["saved"].startswith("Portal 2 orbit clip")
    assert data["saved"].endswith(".mp4")
    # the clip is in the captures folder -> it auto-imports into the gallery
    lst = client.get(f"/api/games/{gid}/captures").get_json()
    assert any(c["name"] == data["saved"] and c["kind"] == "video"
               for c in lst["captures"])

    assert client.post("/api/captures/record",
                       json={"action": "stop"}).status_code == 409
    assert client.post("/api/captures/record",
                       json={"action": "junk"}).status_code == 400
    assert client.post("/api/captures/record",
                       json={"action": "start", "game_id": 999}).status_code == 404
