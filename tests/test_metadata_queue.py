from app import db
from app.db import games_repo
from app.metadata.queue import MetadataWorker, process_game
from app.providers.base import DetectedGame
from tests.test_igdb import IGDB_GAME


class FakeIGDB:
    def __init__(self, steam_hit=True, search_results=None, gog_hit=True,
                 steam_appid=None):
        self._steam_hit = steam_hit
        self._gog_hit = gog_hit
        self._search = search_results or [IGDB_GAME]
        self._steam_appid = steam_appid
    def game_id_by_steam_appid(self, appid):
        return IGDB_GAME["id"] if self._steam_hit else None
    def game_id_by_gog_id(self, gog_id):
        return IGDB_GAME["id"] if self._gog_hit else None
    def steam_appid_by_game_id(self, game_id):
        return self._steam_appid
    def search(self, name, limit=10):
        return self._search
    def game_by_id(self, igdb_id):
        return IGDB_GAME
    def time_to_beat(self, igdb_id):
        return {}


def no_ctrl(appid):
    """Controller-fetch stub for tests — never touches the network."""
    return None


class FakeSGDB:
    def game_id_by_steam_appid(self, appid): return 33
    def game_id_by_gog_id(self, gog_id): return 33
    def search(self, term): return [(33, "Portal 2")]
    def assets(self, sgdb_id):
        return {"cover": "https://x/c.png", "hero": None,
                "logo": None, "icon": None}


def fake_media(data_dir, game_id, assets, screenshot_urls, **kw):
    return {"cover_path": f"covers/{game_id}.png", "background_path": None,
            "logo_path": None, "icon_path": None, "screenshots": []}


def setup_game(tmp_path, provider="steam", title="Portal 2"):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.upsert_detected(
        conn, provider, [DetectedGame("620", title, "C:\\X")])
    return conn


def test_process_game_steam_exact_match(tmp_path):
    conn = setup_game(tmp_path)
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                 controller_fetch=no_ctrl)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "auto"
    assert g["igdb_id"] == 72
    assert g["sgdb_id"] == 33
    assert g["cover_path"] == "covers/1.png"
    assert g["summary"].startswith("Sequel")


def test_fix_match_renames_the_game(tmp_path):
    """A match picked by hand also corrects the name (round 6): the launcher
    calls it "RH6", the match says "Rally Horizon 6"."""
    conn = setup_game(tmp_path, provider="manual", title="Prtl Deux")
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                 forced_igdb_id=72, controller_fetch=no_ctrl)
    g = games_repo.get_game(conn, 1)
    assert g["title"] == IGDB_GAME["name"]
    assert g["sort_title"] == games_repo.make_sort_title(IGDB_GAME["name"])


def test_an_automatic_match_never_renames(tmp_path):
    conn = setup_game(tmp_path, provider="steam", title="Portal Two (my copy)")
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                 controller_fetch=no_ctrl)
    assert games_repo.get_game(conn, 1)["title"] == "Portal Two (my copy)"


def test_fix_match_leaves_a_title_the_user_typed_alone(tmp_path):
    conn = setup_game(tmp_path, provider="manual", title="whatever")
    games_repo.update_user_fields(conn, 1, {"title": "My Own Name"})
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                 forced_igdb_id=72, controller_fetch=no_ctrl)
    assert games_repo.get_game(conn, 1)["title"] == "My Own Name"


def test_process_game_gog_exact_match(tmp_path):
    conn = setup_game(tmp_path, provider="gog")
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                 controller_fetch=no_ctrl)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "auto"   # exact id, not fuzzy
    assert g["igdb_id"] == 72
    assert g["sgdb_id"] == 33


def test_process_game_fuzzy_below_threshold_needs_review(tmp_path):
    conn = setup_game(tmp_path, provider="manual", title="Prtl Deux")
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game,
                 FakeIGDB(steam_hit=False), FakeSGDB(), fake_media)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "needs_review"
    assert g["igdb_id"] == 72   # best guess still applied


def test_process_game_no_results_unmatched(tmp_path):
    conn = setup_game(tmp_path, provider="manual", title="Zzz")
    game = games_repo.get_game(conn, 1)

    class EmptyIGDB(FakeIGDB):
        def search(self, name, limit=10): return []
    process_game(conn, tmp_path, game,
                 EmptyIGDB(steam_hit=False), FakeSGDB(), fake_media)
    assert games_repo.get_game(conn, 1)["match_status"] == "unmatched"


def test_process_game_forced_igdb_id_confirmed(tmp_path):
    conn = setup_game(tmp_path, provider="manual", title="Whatever")
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game, FakeIGDB(steam_hit=False), FakeSGDB(),
                 fake_media, forced_igdb_id=72)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "confirmed"
    assert g["igdb_id"] == 72


def test_process_game_fills_controller_support_for_steam(tmp_path):
    conn = setup_game(tmp_path)  # steam, provider_game_id "620"
    game = games_repo.get_game(conn, 1)
    calls = []
    def ctrl(appid):
        calls.append(appid)
        return "full"
    process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                 controller_fetch=ctrl)
    assert calls == ["620"]   # uses the Steam appid directly, no bridge
    assert games_repo.get_game(conn, 1)["controller_support"] == "full"


def test_process_game_bridges_controller_for_non_steam(tmp_path):
    conn = setup_game(tmp_path, provider="gog")
    game = games_repo.get_game(conn, 1)
    seen = []
    def ctrl(appid):
        seen.append(appid)
        return "partial"
    igdb = FakeIGDB(steam_appid="1091500")   # IGDB external bridge → Steam appid
    process_game(conn, tmp_path, game, igdb, FakeSGDB(), fake_media,
                 controller_fetch=ctrl)
    assert seen == ["1091500"]
    assert games_repo.get_game(conn, 1)["controller_support"] == "partial"


def test_controller_backfill_sets_support_without_igdb(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:/X")])
    conn.close()

    class BoomIGDB(FakeIGDB):   # controller mode must NOT touch IGDB
        def game_by_id(self, i): raise AssertionError("IGDB used in controller mode")
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: BoomIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0,
                            controller_fetch=lambda appid: "full")
    assert worker.enqueue_controller_all() == 1     # one Steam game, support NULL
    worker.run_pending_for_tests()
    conn = db.connect(tmp_path / "t.db")
    assert games_repo.get_game(conn, 1)["controller_support"] == "full"
    assert worker.enqueue_controller_all() == 0     # now filled → nothing to do


def test_enqueue_all_queues_every_visible_game(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "A", "C:\\A"), DetectedGame("2", "B", "C:\\B"),
        DetectedGame("3", "C", "C:\\C")])
    conn.execute("UPDATE games SET hidden = 1 WHERE provider_game_id = '3'")
    conn.commit()
    conn.close()
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: FakeIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0)
    assert worker.enqueue_all() == 2          # the hidden one is skipped
    assert worker.status()["pending"] == 2


class NoMatchIGDB(FakeIGDB):
    """A stored match must be reused — these calls mean we re-matched needlessly."""
    def search(self, name, limit=10):
        raise AssertionError("search called despite a stored igdb_id")
    def game_id_by_steam_appid(self, appid):
        raise AssertionError("appid bridge called despite a stored igdb_id")
    def game_id_by_gog_id(self, gog_id):
        raise AssertionError("gog bridge called despite a stored igdb_id")


def test_process_game_reuses_stored_igdb_id(tmp_path):
    """A game we've already matched (confirmed/auto) keeps its id — a re-fetch
    skips the search + appid-bridge and goes straight to game_by_id."""
    conn = setup_game(tmp_path)
    conn.execute("UPDATE games SET igdb_id = 72, match_status = 'auto' WHERE id = 1")
    conn.commit()
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game, NoMatchIGDB(), FakeSGDB(), fake_media,
                 controller_fetch=no_ctrl)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "auto"
    assert g["igdb_id"] == 72
    assert g["summary"].startswith("Sequel")   # facts still refreshed via game_by_id


def test_process_game_rematches_when_status_not_trusted(tmp_path):
    """needs_review/unmatched are NOT reused — those still go through matching."""
    conn = setup_game(tmp_path, provider="manual", title="Prtl Deux")
    conn.execute("UPDATE games SET igdb_id = 99, match_status = 'needs_review' WHERE id = 1")
    conn.commit()
    game = games_repo.get_game(conn, 1)
    process_game(conn, tmp_path, game, FakeIGDB(steam_hit=False), FakeSGDB(),
                 fake_media)
    # search ran (FakeIGDB returns IGDB_GAME id 72), not the stored 99
    assert games_repo.get_game(conn, 1)["igdb_id"] == 72


def test_process_game_skips_controller_when_already_set(tmp_path):
    conn = setup_game(tmp_path)
    conn.execute("UPDATE games SET controller_support = 'full' WHERE id = 1")
    conn.commit()
    game = games_repo.get_game(conn, 1)
    def boom(appid):
        raise AssertionError("controller fetched despite an existing value")
    process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                 controller_fetch=boom)
    assert games_repo.get_game(conn, 1)["controller_support"] == "full"


def test_process_game_reuses_stored_sgdb_id(tmp_path):
    conn = setup_game(tmp_path)
    conn.execute("UPDATE games SET sgdb_id = 33 WHERE id = 1")
    conn.commit()
    game = games_repo.get_game(conn, 1)
    class NoSgdbLookup(FakeSGDB):
        def game_id_by_steam_appid(self, appid):
            raise AssertionError("sgdb bridge called despite a stored sgdb_id")
        def search(self, term):
            raise AssertionError("sgdb search called despite a stored sgdb_id")
    process_game(conn, tmp_path, game, FakeIGDB(), NoSgdbLookup(), fake_media,
                 controller_fetch=no_ctrl)
    assert games_repo.get_game(conn, 1)["sgdb_id"] == 33


def _seed_mixed_library(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Complete", "C:\\A"),
        DetectedGame("2", "NoCover", "C:\\B"),
        DetectedGame("3", "Unmatched", "C:\\C"),
        DetectedGame("4", "NoGenres", "C:\\D"),
        DetectedGame("5", "Hidden", "C:\\E")])
    conn.executescript(
        "UPDATE games SET match_status='auto', cover_path='c.png', genres='[\"X\"]'"
        "  WHERE provider_game_id='1';"
        "UPDATE games SET match_status='auto', cover_path=NULL, genres='[\"X\"]'"
        "  WHERE provider_game_id='2';"
        "UPDATE games SET match_status='unmatched' WHERE provider_game_id='3';"
        "UPDATE games SET match_status='auto', cover_path='c.png', genres=NULL"
        "  WHERE provider_game_id='4';"
        "UPDATE games SET match_status='auto', cover_path='c.png', genres='[\"X\"]',"
        "  hidden=1 WHERE provider_game_id='5';")
    conn.commit()
    conn.close()


def test_enqueue_missing_skips_complete_and_hidden_games(tmp_path):
    _seed_mixed_library(tmp_path)
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: FakeIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0)
    # 2 (no cover), 3 (unmatched), 4 (no genres) — 1 is complete, 5 is hidden
    assert worker.enqueue_missing() == 3
    assert worker.status()["pending"] == 3


def test_run_one_throttles_after_every_job_that_made_a_request(tmp_path):
    """`True` means "wait before the next one", and a controller job qualifies.

    It used to return False on the grounds that its Steam call is cached. The
    cache is per-appid, so on a backfill every appid is a miss and the mode
    fires one storefront request per Steam game with nothing between them —
    measured at 1.0 request/game, 20 games in 0.12s. Steam allows about 200 per
    5 minutes per IP, so past roughly game 200 of a few hundred the rest silently
    stayed blank and the IP block took the game page's Steam extras, the deals
    and price compare down with it (round 23).

    A non-Steam game still returns False: it asked nothing of anybody.
    """
    conn = setup_game(tmp_path)
    conn.close()
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: FakeIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0, controller_fetch=no_ctrl)
    assert worker._run_one(1, None, mode="full") is True
    assert worker._run_one(1, None, mode="controller") is True, (
        "a controller job on a Steam game hits a rate-limited API")

    conn = db.connect(tmp_path / "t.db")
    conn.execute("UPDATE games SET provider = 'gog' WHERE id = 1")
    conn.commit()
    conn.close()
    assert worker._run_one(1, None, mode="controller") is False, (
        "a non-Steam game makes no request, so nothing to throttle for")


def test_run_one_returns_false_when_keys_missing(tmp_path):
    conn = setup_game(tmp_path)
    conn.close()
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: None, sgdb_factory=lambda: None,
                            media=fake_media, min_interval=0)
    assert worker._run_one(1, None) is False


def test_worker_runs_jobs_and_reports_status(tmp_path):
    conn = setup_game(tmp_path)
    conn.close()
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: FakeIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0,
                            controller_fetch=no_ctrl)
    worker.enqueue([1])
    worker.run_pending_for_tests()
    status = worker.status()
    assert status["done"] == 1 and status["pending"] == 0
    conn = db.connect(tmp_path / "t.db")
    assert games_repo.get_game(conn, 1)["match_status"] == "auto"


def test_queue_state_tracks_queued_then_history(tmp_path):
    conn = setup_game(tmp_path)
    conn.close()
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: FakeIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0,
                            controller_fetch=no_ctrl)
    worker.enqueue([1])
    qs = worker.queue_state()
    assert qs["queued"] == [{"id": 1, "mode": "full"}]
    assert qs["queued_total"] == 1
    assert qs["active"] is None and qs["history"] == []
    worker.run_pending_for_tests()
    qs = worker.queue_state()
    assert qs["queued"] == []                       # drained
    assert qs["active"] is None                     # nothing running
    assert qs["history"][0]["id"] == 1              # newest-first; the finished job
    assert qs["history"][0]["status"] == "done"
    assert qs["history"][0]["title"] == "Portal 2"


def test_queue_state_records_errors(tmp_path):
    conn = setup_game(tmp_path)
    conn.close()

    class BoomIGDB(FakeIGDB):
        def game_by_id(self, i): raise RuntimeError("boom")
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: BoomIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0,
                            controller_fetch=no_ctrl)
    worker.enqueue([1])
    worker.run_pending_for_tests()
    qs = worker.queue_state()
    assert qs["errors"] == 1
    assert qs["history"][0]["status"] == "error"
    # orbit's words, never the exception's own text: that can quote a request
    # URL, and the Twitch secret rode in one into this list (RT-05)
    assert qs["history"][0]["error"]
    assert "boom" not in qs["history"][0]["error"]


def test_process_game_reports_stages(tmp_path):
    conn = setup_game(tmp_path)
    game = games_repo.get_game(conn, 1)
    stages = []
    process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                 controller_fetch=no_ctrl, on_stage=stages.append)
    assert stages == ["matching", "details", "artwork", "saving"]


def test_process_game_returns_a_report(tmp_path):
    conn = setup_game(tmp_path)
    game = games_repo.get_game(conn, 1)
    rep = process_game(conn, tmp_path, game, FakeIGDB(), FakeSGDB(), fake_media,
                       controller_fetch=no_ctrl)
    assert rep["outcome"] == "matched"                       # steam exact match
    assert rep["source"] == ["IGDB", "SteamGridDB"]
    assert rep["paths"]["cover"] == "covers/1.png"


def test_queue_history_carries_report_and_duration(tmp_path):
    conn = setup_game(tmp_path)
    conn.close()
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: FakeIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0,
                            controller_fetch=no_ctrl)
    worker.enqueue([1])
    worker.run_pending_for_tests()
    h = worker.queue_state()["history"][0]
    assert h["took"] is not None and h["took"] >= 0
    assert h["report"]["outcome"] in ("matched", "reused")
    assert "SteamGridDB" in h["report"]["source"]


class UnmatchableIGDB(FakeIGDB):
    """No catalogue match at all → the game stays unmatched (earns strikes)."""
    def game_id_by_steam_appid(self, appid): return None
    def search(self, name, limit=10): return []


def test_failed_fetch_adds_strikes_then_benches(tmp_path):
    """Each failed auto-fetch is one strike; at STRIKE_LIMIT the game is benched —
    the strike-respecting enqueue skips it while the manual one still includes it."""
    setup_game(tmp_path)   # steam, unmatched by default
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: UnmatchableIGDB(),
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0,
                            controller_fetch=no_ctrl)
    for n in range(1, games_repo.STRIKE_LIMIT + 1):
        worker.enqueue([1])
        worker.run_pending_for_tests()
        c = db.connect(tmp_path / "t.db")
        assert games_repo.get_game(c, 1)["match_strikes"] == n
        c.close()
    assert worker.enqueue_unmatched(respect_strikes=True) == 0   # benched → skipped
    assert worker.enqueue_unmatched() == 1                       # manual → still tries


def test_successful_fetch_resets_strikes(tmp_path):
    """A game that finally matches gets a clean slate, so it won't linger benched."""
    conn = setup_game(tmp_path)
    conn.execute("UPDATE games SET match_strikes = ? WHERE id = 1",
                 (games_repo.STRIKE_LIMIT,))
    conn.commit()
    conn.close()
    worker = MetadataWorker(tmp_path / "t.db", tmp_path,
                            igdb_factory=lambda: FakeIGDB(),   # steam exact match
                            sgdb_factory=lambda: FakeSGDB(),
                            media=fake_media, min_interval=0,
                            controller_fetch=no_ctrl)
    worker.enqueue([1])
    worker.run_pending_for_tests()
    c = db.connect(tmp_path / "t.db")
    g = games_repo.get_game(c, 1)
    assert g["match_status"] == "auto" and g["match_strikes"] == 0
    c.close()
