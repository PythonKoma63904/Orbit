"""The Backlog's Co-op mood means REAL co-op (IGDB's co-operative / split-screen
verdict), stored in games.coop and filled by the metadata worker."""
from app import db
from app.db import games_repo
from app.metadata.igdb import derive_coop, parse_game
from app.metadata.queue import MetadataWorker
from app.providers.base import DetectedGame
from tests.test_metadata_queue import FakeIGDB, FakeSGDB, fake_media

APEX = {"id": 5, "name": "Comet", "game_modes": [2, 6],
        "multiplayer_modes": [{"onlinemax": 60}]}
HOLLOW = {"id": 6, "name": "Hollow", "game_modes": [1]}


def test_online_multiplayer_is_not_co_op():
    assert derive_coop([2, 6], [{"onlinemax": 60, "onlinecoop": False}]) == 0
    assert derive_coop([1], []) == 0
    assert derive_coop([], []) == 0          # IGDB says nothing -> missed, not retried


def test_cooperative_and_split_screen_modes_are_co_op():
    assert derive_coop([1, 3], []) == 1
    assert derive_coop([1, 4], []) == 1
    assert derive_coop([2], [{"onlinecoop": True}]) == 1
    assert derive_coop([1], [{"offlinecoop": True}]) == 1
    assert derive_coop([1], [{"campaigncoop": True}]) == 1
    assert derive_coop([1], [{"splitscreen": True}]) == 1
    assert derive_coop([2], [{"lancoop": True}]) == 1


def test_parse_game_carries_coop():
    assert parse_game(APEX)["coop"] == 0
    assert parse_game({"id": 1, "name": "X", "game_modes": [3]})["coop"] == 1


def test_the_coop_backfill_asks_igdb_once_per_matched_game(tmp_path):
    db_path = tmp_path / "t.db"
    conn = db.connect(db_path)
    db.migrate(conn)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Comet", "C:/a"), DetectedGame("2", "Hollow", "C:/b"),
        DetectedGame("3", "Unmatched", "C:/c")])
    conn.execute("UPDATE games SET igdb_id = 5 WHERE id = 1")
    conn.execute("UPDATE games SET igdb_id = 6 WHERE id = 2")
    conn.commit()
    conn.close()

    class IGDB(FakeIGDB):
        def game_by_id(self, i):
            return {5: APEX, 6: {**HOLLOW, "game_modes": [1, 3]}}[i]
    worker = MetadataWorker(db_path, tmp_path, igdb_factory=lambda: IGDB(),
                            sgdb_factory=lambda: FakeSGDB(), media=fake_media,
                            min_interval=0)
    assert worker.enqueue_coop_missing() == 2     # the unmatched game isn't asked
    worker.run_pending_for_tests()
    conn = db.connect(db_path)
    got = {g["id"]: g["coop"] for g in map(dict, conn.execute("SELECT id, coop FROM games"))}
    assert got == {1: 0, 2: 1, 3: None}
    assert worker.enqueue_coop_missing() == 0     # answered games are not re-asked
