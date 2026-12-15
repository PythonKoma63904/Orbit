"""How many of you tonight.

IGDB's `multiplayer_modes` has always been fetched, and until migration 0036
everything in it except "co-op: yes" was thrown away. Now the numbers stay:

* `players_online` — the most players IGDB says can play online,
* `players_local`  — the most on one PC,
* `same_screen`    — two or more can play on ONE screen (local co-op,
  split-screen, or local versus); NULL = never asked,
* `players_typed`  — the number the user typed on the game page where IGDB has none.
  No scan, fetch or backfill ever writes it.
"""
from app import db
from app.db import games_repo
from app.metadata.igdb import derive_players, parse_game
from app.metadata.queue import MetadataWorker, process_game
from app.providers.base import DetectedGame
from tests.test_metadata_queue import FakeIGDB, FakeSGDB, fake_media, no_ctrl

# Shapes IGDB really returns (multiplayer_modes is one row per platform).
DEEP_ROCK = {"id": 11, "name": "Deep Rock Galactic", "game_modes": [1, 2, 3],
             "multiplayer_modes": [{"onlinecoop": True, "onlinecoopmax": 4,
                                    "onlinemax": 4}]}
A_WAY_OUT = {"id": 12, "name": "Hollow Knight", "game_modes": [3, 4],
             "multiplayer_modes": [{"offlinecoop": True, "offlinecoopmax": 2,
                                    "onlinecoop": True, "onlinecoopmax": 2,
                                    "splitscreen": True}]}
BRAWL = {"id": 13, "name": "Stardew Valley", "game_modes": [1, 2],
         "multiplayer_modes": [{"onlinemax": 8, "offlinemax": 4},
                               {"onlinemax": 8, "offlinemax": 8}]}
SQ3 = {"id": 14, "name": "Sample Quest 3", "game_modes": [1, 2, 3]}
HOLLOW = {"id": 15, "name": "Hollow", "game_modes": [1]}


def test_the_numbers_igdb_sends_are_kept():
    assert derive_players(DEEP_ROCK["game_modes"], DEEP_ROCK["multiplayer_modes"]) == {
        "players_online": 4, "players_local": None, "same_screen": 0}
    assert derive_players(A_WAY_OUT["game_modes"], A_WAY_OUT["multiplayer_modes"]) == {
        "players_online": 2, "players_local": 2, "same_screen": 1}


def test_the_biggest_number_across_platform_rows_wins():
    # one row per platform; the PC row is not always the first one
    assert derive_players(BRAWL["game_modes"], BRAWL["multiplayer_modes"]) == {
        "players_online": 8, "players_local": 8, "same_screen": 1}


def test_no_number_is_none_not_zero_and_never_one():
    # Sample Quest 3: co-op, but IGDB carries no multiplayer_modes row at all
    assert derive_players(SQ3["game_modes"], []) == {
        "players_online": None, "players_local": None, "same_screen": 0}
    # a "max" of 1 is not a number of PLAYERS together
    assert derive_players([2], [{"onlinemax": 1, "offlinemax": 0}])["players_online"] is None


def test_split_screen_as_a_game_mode_is_the_same_screen():
    assert derive_players([1, 4], [])["same_screen"] == 1
    assert derive_players([1], [{"splitscreen": True}])["same_screen"] == 1
    assert derive_players([1], [{"offlinecoop": True}])["same_screen"] == 1
    # online co-op alone is not one screen
    assert derive_players([3], [{"onlinecoop": True}])["same_screen"] == 0


def test_parse_game_carries_the_numbers_and_never_user():
    g = parse_game(A_WAY_OUT)
    assert (g["players_online"], g["players_local"], g["same_screen"]) == (2, 2, 1)
    assert "players_typed" not in g, "a fetch must never carry the user's number"


def test_the_field_list_asks_igdb_for_every_number_it_uses():
    from app.metadata.igdb import GAME_FIELDS
    for f in ("onlinemax", "onlinecoopmax", "offlinemax", "offlinecoopmax",
              "offlinecoop", "splitscreen"):
        assert f"multiplayer_modes.{f}" in GAME_FIELDS, f


def _db(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def test_the_backfill_asks_games_whose_coop_is_already_known(tmp_path):
    """The light job already answered `coop` for the whole library before 0036
    existed. Those games must be asked ONCE more for their numbers, and never
    again after that."""
    db_path = tmp_path / "t.db"
    conn = _db(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Deep Rock", "C:/a"), DetectedGame("2", "Hollow Knight", "C:/b"),
        DetectedGame("3", "Unmatched", "C:/c")])
    conn.execute("UPDATE games SET igdb_id = 11, coop = 1 WHERE id = 1")  # asked pre-0036
    conn.execute("UPDATE games SET igdb_id = 12 WHERE id = 2")            # never asked
    conn.commit()
    conn.close()

    class IGDB(FakeIGDB):
        def game_by_id(self, i):
            return {11: DEEP_ROCK, 12: A_WAY_OUT}[i]
    worker = MetadataWorker(db_path, tmp_path, igdb_factory=lambda: IGDB(),
                            sgdb_factory=lambda: FakeSGDB(), media=fake_media,
                            min_interval=0)
    assert worker.enqueue_coop_missing() == 2
    worker.run_pending_for_tests()
    conn = db.connect(db_path)
    got = {r["id"]: (r["coop"], r["players_online"], r["players_local"], r["same_screen"])
           for r in conn.execute("SELECT * FROM games")}
    assert got == {1: (1, 4, None, 0), 2: (1, 2, 2, 1), 3: (None, None, None, None)}
    assert worker.enqueue_coop_missing() == 0


def test_no_fetch_ever_writes_user_number(tmp_path):
    """The user typed 4 for Sample Quest. A full refetch, the light backfill and a
    rescan all leave it alone — a scan that writes a column the user can edit is a
    second editor, and it always wins."""
    conn = _db(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Sample Quest 3", "C:/x")])
    games_repo.set_players_typed(conn, 1, 4)

    class IGDB(FakeIGDB):
        def search(self, name, limit=10):
            return [SQ3]
        def game_by_id(self, i):
            return {**SQ3, "multiplayer_modes": [{"onlinemax": 2}]}
        def game_id_by_steam_appid(self, appid):
            return SQ3["id"]
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), IGDB(), FakeSGDB(),
                 fake_media, controller_fetch=no_ctrl)
    games_repo.set_players_auto(conn, 1, {"players_online": 9, "players_local": 9,
                                          "same_screen": 1})
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Sample Quest 3", "C:/x")])
    g = games_repo.get_game(conn, 1)
    assert g["players_typed"] == 4
    assert g["players_online"] == 9          # IGDB's own number still refreshes


def test_user_number_reaches_every_copy_of_the_game(tmp_path):
    """The same game owned on Steam and Epic is two rows that the wall merges
    into one tile; couch mode lists either. A number typed on one copy is the
    game's number."""
    conn = _db(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "Dead Cells", "C:/a")])
    games_repo.upsert_detected(conn, "epic", [DetectedGame("e1", "Dead Cells", "C:/b")])
    games_repo.upsert_detected(conn, "steam", [DetectedGame("2", "Other", "C:/c")])
    conn.execute("UPDATE games SET igdb_id = 77 WHERE id IN (1, 2)")
    conn.execute("UPDATE games SET igdb_id = 88 WHERE id = 3")
    conn.commit()
    games_repo.set_players_typed(conn, 1, 4)
    got = {r["id"]: r["players_typed"] for r in conn.execute("SELECT id, players_typed FROM games")}
    assert got == {1: 4, 2: 4, 3: None}
    games_repo.set_players_typed(conn, 2, None)        # cleared from either copy
    got = {r["id"]: r["players_typed"] for r in conn.execute("SELECT id, players_typed FROM games")}
    assert got == {1: None, 2: None, 3: None}


def test_an_unmatched_game_keeps_its_number_to_itself(tmp_path):
    conn = _db(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "A", "C:/a"),
                                               DetectedGame("2", "B", "C:/b")])
    games_repo.set_players_typed(conn, 1, 3)
    got = {r["id"]: r["players_typed"] for r in conn.execute("SELECT id, players_typed FROM games")}
    assert got == {1: 3, 2: None}


def test_a_typed_number_is_user_data_a_rescan_never_deletes():
    from app.scan_service import _USER_DATA
    assert "players_typed" in _USER_DATA


# ---- the API -----------------------------------------------------------------

def _client(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "Dead Cells", "C:/a")])
    conn.close()
    return app.test_client()


def test_patch_takes_user_number_and_clears_it(tmp_path):
    c = _client(tmp_path)
    r = c.patch("/api/games/1", json={"players_typed": 4})
    assert r.status_code == 200 and r.get_json()["players_typed"] == 4
    r = c.patch("/api/games/1", json={"players_typed": None})
    assert r.status_code == 200 and r.get_json()["players_typed"] is None


def test_patch_refuses_a_number_that_is_not_a_player_count(tmp_path):
    c = _client(tmp_path)
    for bad in (0, -2, 1001, 2.5, "4", True):
        r = c.patch("/api/games/1", json={"players_typed": bad})
        assert r.status_code == 400, bad
    assert c.get("/api/games/1").get_json()["players_typed"] is None
