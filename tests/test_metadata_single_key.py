"""Each metadata key works on its own.

`HAS_KEYS` used to be true only when IGDB AND SteamGridDB were both set, and
the worker dropped every job unless it had both clients — so someone who
pasted only one key got nothing at all, with no word anywhere about why.
Now: IGDB alone matches the game and fills the details with IGDB's own
cover/screenshots/artwork; SteamGridDB alone fetches the art it can find; and
both together behave exactly as before.
"""
from app import db
from app.db import games_repo
from app.metadata.igdb import image_url
from app.metadata.queue import MetadataWorker, process_game
from app.server import create_app
from tests.test_metadata_queue import (FakeIGDB, FakeSGDB, fake_media, no_ctrl,
                                       setup_game)


class RecordingMedia:
    """fake_media that remembers which art URLs it was asked to download."""

    def __init__(self):
        self.assets = None
        self.shots = None

    def __call__(self, data_dir, game_id, assets, screenshot_urls, **kw):
        self.assets, self.shots = dict(assets), list(screenshot_urls)
        return {"cover_path": f"covers/{game_id}.png" if assets.get("cover") else None,
                "background_path": (f"backgrounds/{game_id}.jpg"
                                    if assets.get("hero") else None),
                "logo_path": (f"logos/{game_id}.png"
                              if assets.get("logo") else None),
                "icon_path": None, "screenshots": []}


class NoNetworkSGDB:
    def __getattr__(self, name):
        raise AssertionError(f"SteamGridDB.{name} called — nothing to learn")


def _worker(tmp_path, igdb=None, sgdb=None, media=fake_media):
    return MetadataWorker(tmp_path / "t.db", tmp_path,
                          igdb_factory=lambda: igdb, sgdb_factory=lambda: sgdb,
                          media=media, min_interval=0, controller_fetch=no_ctrl)


def _game(tmp_path, gid=1):
    conn = db.connect(tmp_path / "t.db")
    try:
        return games_repo.get_game(conn, gid)
    finally:
        conn.close()


# ---- IGDB alone ------------------------------------------------------------

def test_igdb_alone_matches_and_uses_igdb_art(tmp_path):
    conn = setup_game(tmp_path)
    media = RecordingMedia()
    report = process_game(conn, tmp_path, games_repo.get_game(conn, 1),
                          FakeIGDB(), None, media, controller_fetch=no_ctrl)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "auto" and g["igdb_id"] == 72
    assert g["summary"].startswith("Sequel")
    assert media.assets["cover"] == image_url("co1rs4", "cover_big_2x")
    assert media.assets["hero"] == image_url("ar1", "1080p")
    assert media.shots == [image_url("sc1", "screenshot_big"),
                           image_url("sc2", "screenshot_big")]
    assert g["cover_path"] == "covers/1.png"
    assert report["source"] == ["IGDB"]


def test_igdb_alone_keeps_a_steamgriddb_id_found_earlier(tmp_path):
    conn = setup_game(tmp_path)
    conn.execute("UPDATE games SET sgdb_id = 33 WHERE id = 1")
    conn.commit()
    process_game(conn, tmp_path, games_repo.get_game(conn, 1),
                 FakeIGDB(), None, RecordingMedia(), controller_fetch=no_ctrl)
    assert games_repo.get_game(conn, 1)["sgdb_id"] == 33


def test_worker_runs_a_full_job_with_only_igdb(tmp_path):
    setup_game(tmp_path).close()
    worker = _worker(tmp_path, igdb=FakeIGDB())
    assert worker._run_one(1, None) is True
    g = _game(tmp_path)
    assert g["match_status"] == "auto" and g["genres"]


# ---- SteamGridDB alone -----------------------------------------------------

def test_worker_fetches_art_with_only_steamgriddb(tmp_path):
    setup_game(tmp_path).close()
    worker = _worker(tmp_path, sgdb=FakeSGDB())
    assert worker._run_one(1, None) is True, "SteamGridDB was asked: throttle"
    g = _game(tmp_path)
    assert g["cover_path"] == "covers/1.png" and g["sgdb_id"] == 33
    # nothing IGDB would have said is invented
    assert g["igdb_id"] is None and g["summary"] is None
    assert g["match_status"] in (None, "unmatched")
    report = worker.queue_state()["history"][0]["report"]
    assert report["source"] == ["SteamGridDB"] and report["outcome"] == "art"


def test_steamgriddb_alone_finds_a_folder_game_by_name(tmp_path):
    setup_game(tmp_path, provider="manual", title="Portal 2").close()
    asked = []

    class NameOnly(FakeSGDB):
        def search(self, term):
            asked.append(term)
            return [(33, "Portal 2")]

    _worker(tmp_path, sgdb=NameOnly())._run_one(1, None)
    assert asked == ["Portal 2"]
    assert _game(tmp_path)["sgdb_id"] == 33


def test_steamgriddb_alone_leaves_a_game_that_already_has_its_art(tmp_path):
    """Automatic passes re-queue every unmatched game, and with no IGDB key
    every game stays unmatched — so a game whose art is already here must cost
    no request at all, or each scan cycle re-asks SteamGridDB for the library."""
    conn = setup_game(tmp_path)
    conn.execute("UPDATE games SET sgdb_id = 33, cover_path = 'covers/1.png'"
                 " WHERE id = 1")
    conn.commit()
    conn.close()
    worker = _worker(tmp_path, sgdb=NoNetworkSGDB())
    assert worker._run_one(1, None) is False, "nothing asked, nothing to throttle"
    assert worker.queue_state()["history"][0]["status"] == "done"


def test_steamgriddb_alone_benches_a_game_it_cannot_find(tmp_path):
    setup_game(tmp_path, provider="manual", title="Nowhere Game").close()

    class Empty(FakeSGDB):
        def search(self, term): return []

    worker = _worker(tmp_path, sgdb=Empty())
    for n in range(1, games_repo.STRIKE_LIMIT + 1):
        worker.enqueue([1])
        worker.run_pending_for_tests()
        assert _game(tmp_path)["match_strikes"] == n
    assert worker.enqueue_unmatched(respect_strikes=True) == 0


def test_steamgriddb_art_never_replaces_art_the_user_picked(tmp_path):
    conn = setup_game(tmp_path)
    conn.execute("UPDATE games SET cover_path = 'covers/1-custom.png' WHERE id = 1")
    conn.commit()
    games_repo.lock_fields(conn, 1, ["cover_path"])
    conn.close()
    _worker(tmp_path, sgdb=FakeSGDB())._run_one(1, None)
    assert _game(tmp_path)["cover_path"] == "covers/1-custom.png"


# ---- both keys: nothing changes -------------------------------------------

def test_both_keys_behave_as_before(tmp_path):
    conn = setup_game(tmp_path)
    media = RecordingMedia()
    report = process_game(conn, tmp_path, games_repo.get_game(conn, 1),
                          FakeIGDB(), FakeSGDB(), media, controller_fetch=no_ctrl)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "auto" and g["igdb_id"] == 72
    assert g["sgdb_id"] == 33
    # SteamGridDB's cover wins; IGDB only fills what SteamGridDB lacked
    assert media.assets["cover"] == "https://x/c.png"
    assert media.assets["hero"] == image_url("ar1", "1080p")
    assert report["source"] == ["IGDB", "SteamGridDB"]
    assert report["outcome"] == "matched"


def test_no_keys_still_drops_the_job(tmp_path):
    setup_game(tmp_path).close()
    assert _worker(tmp_path)._run_one(1, None) is False
    assert _game(tmp_path)["cover_path"] is None


# ---- the app: which key unlocks what --------------------------------------

def _app(tmp_path, **keys):
    app = create_app(tmp_path)
    app.config["PROVIDERS"] = []
    client = app.test_client()
    if keys:
        assert client.put("/api/settings", json=keys).status_code == 200
    return app, client


IGDB_KEYS = {"igdb_client_id": "cid", "igdb_client_secret": "secret"}
SGDB_KEY = {"sgdb_api_key": "sgdb"}


def test_either_key_turns_the_worker_on(tmp_path):
    for keys, expect in (({}, False), (IGDB_KEYS, True), (SGDB_KEY, True),
                         ({**IGDB_KEYS, **SGDB_KEY}, True),
                         ({"igdb_client_id": "cid"}, False)):   # half a pair
        sub = tmp_path / str(len(list(tmp_path.iterdir())))
        sub.mkdir()
        app, client = _app(sub, **keys)
        assert app.config["HAS_KEYS"]() is expect, keys
        status = client.get("/api/metadata/status").get_json()
        assert status["keys_configured"] is expect
        assert status["keys"] == {
            "igdb": bool(keys.get("igdb_client_id") and keys.get("igdb_client_secret")),
            "sgdb": bool(keys.get("sgdb_api_key"))}


def test_refresh_runs_with_only_steamgriddb(tmp_path):
    app, client = _app(tmp_path, **SGDB_KEY)
    res = client.post("/api/metadata/refresh", json={"missing": True})
    assert res.status_code == 200


def test_fix_match_needs_igdb_and_says_so(tmp_path):
    app, client = _app(tmp_path, **SGDB_KEY)
    exe = tmp_path / "g.exe"
    exe.write_text("x")
    gid = client.post("/api/games/manual", json={
        "title": "Hades", "exe_path": str(exe)}).get_json()["id"]
    for res in (client.get("/api/metadata/search?q=hades"),
                client.post(f"/api/games/{gid}/match", json={"igdb_id": 72})):
        assert res.status_code == 409
        assert "IGDB" in res.get_json()["error"]


def test_fix_match_search_works_with_only_igdb(tmp_path):
    app, client = _app(tmp_path, **IGDB_KEYS)

    class Searchable(FakeIGDB):
        def search(self, name, limit=10):
            return [{"id": 72, "name": "Portal 2"}]

    app.config["IGDB_FACTORY"] = lambda: Searchable()
    res = client.get("/api/metadata/search?q=portal")
    assert res.status_code == 200
    assert res.get_json()[0]["igdb_id"] == 72
