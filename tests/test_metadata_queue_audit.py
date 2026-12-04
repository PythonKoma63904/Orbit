"""The metadata audit (2026-11): the worker's failure modes and the pipeline's
matching decisions, each pinned with the kind of case that showed it.

Fakes only — no IGDB, no SteamGridDB, no network.
"""
import logging
import threading
import time

import pytest
import requests

from app import db
from app.db import games_repo
from app.metadata import queue as mq
from app.metadata.igdb import IGDBAuthError, IGDBClient, TwitchAuth
from app.metadata.queue import MetadataWorker, choose_match, process_game
from app.metadata.sgdb import SGDBClient
from tests.test_igdb import IGDB_GAME
from tests.test_metadata_queue import (FakeIGDB, FakeSGDB, fake_media, no_ctrl,
                                       setup_game)


def _worker(tmp_path, igdb=None, sgdb=None, **kw):
    return MetadataWorker(tmp_path / "t.db", tmp_path,
                          igdb_factory=lambda: igdb if igdb is not None else FakeIGDB(),
                          sgdb_factory=lambda: sgdb if sgdb is not None else FakeSGDB(),
                          media=fake_media, min_interval=0,
                          controller_fetch=no_ctrl, **kw)


def _wait_idle(worker, timeout=10.0):
    end = time.time() + timeout
    while time.time() < end:
        st = worker.queue_state()
        if st["pending"] == 0 and st["active"] is None and not st["queued"]:
            return
        time.sleep(0.02)
    raise AssertionError(f"worker never went idle: {worker.queue_state()}")


# ----------------------------------------------------------------- Q-1: the thread

def test_a_job_that_cannot_open_the_database_costs_the_job_not_the_worker(tmp_path, monkeypatch):
    """`db.connect` sat before `_run_one`'s try and `_loop` had no handler, so
    one raise — a locked database, a full disk — killed the worker thread for
    the rest of the session: every later fetch queued and never ran, with no
    error anywhere."""
    setup_game(tmp_path).close()
    real_connect = db.connect
    calls = []

    def flaky_connect(path, *a, **k):
        calls.append(path)
        if len(calls) == 1:
            raise OSError("unable to open database file")
        return real_connect(path, *a, **k)
    monkeypatch.setattr(mq.db, "connect", flaky_connect)
    w = _worker(tmp_path)
    w.start()
    try:
        w.enqueue([1])
        _wait_idle(w)
        assert w._thread.is_alive(), "the worker thread must survive a failed job"
        st = w.queue_state()
        assert st["errors"] == 1 and st["pending"] == 0
        assert st["queued"] == [] and st["history"][0]["status"] == "error"
        w.enqueue([1])                               # the NEXT job still runs
        _wait_idle(w)
    finally:
        w.stop()
    conn = real_connect(tmp_path / "t.db")
    assert games_repo.get_game(conn, 1)["match_status"] == "auto"


def test_a_loop_that_meets_an_unexpected_raise_keeps_going(tmp_path, caplog):
    setup_game(tmp_path).close()
    w = _worker(tmp_path)
    real = w._run_one
    seen = []

    def explosive(gid, forced, mode="full"):
        seen.append(gid)
        if len(seen) == 1:
            raise RuntimeError("something nobody planned for")
        return real(gid, forced, mode)
    w._run_one = explosive
    w.start()
    try:
        with caplog.at_level(logging.ERROR):
            w.enqueue([1])
            deadline = time.time() + 5
            while len(seen) < 1 and time.time() < deadline:
                time.sleep(0.02)
            w.enqueue([1])
            deadline = time.time() + 5
            while len(seen) < 2 and time.time() < deadline:
                time.sleep(0.02)
        assert w._thread.is_alive()
        assert len(seen) == 2, "the second job was never picked up"
        assert any("something nobody planned for" in (r.exc_text or r.getMessage())
                   for r in caplog.records), "the escape must be logged"
    finally:
        w.stop()


def test_a_game_that_cannot_be_read_leaves_no_phantom_in_the_queue(tmp_path, monkeypatch):
    """`_dequeue` ran after `get_game`, so a `get_game` that raised left the job
    in `_queued` for ever — the Settings panel showed it waiting, and `pending`
    never returned to a state the UI could trust."""
    setup_game(tmp_path).close()
    w = _worker(tmp_path)

    def boom(conn, gid):
        raise RuntimeError("row unreadable")
    monkeypatch.setattr(mq.games_repo, "get_game", boom)
    w.enqueue([1])
    assert w.queue_state()["queued_total"] == 1
    w.run_pending_for_tests()
    st = w.queue_state()
    assert st["queued"] == [] and st["queued_total"] == 0, "a phantom job"
    assert st["active"] is None and st["pending"] == 0 and st["errors"] == 1


# ------------------------------------------------------------ Q-5: enqueue de-dupe

def test_asking_twice_for_the_same_job_queues_it_once(tmp_path):
    """The scan scheduler queues every NEW game twice — `enqueue(new_ids)` and
    then `enqueue_unmatched()` right behind it — and each copy was a full
    IGDB + SGDB fetch."""
    setup_game(tmp_path).close()
    w = _worker(tmp_path)
    w.enqueue([1])
    w.enqueue([1])
    w.enqueue([1, 1])
    st = w.queue_state()
    assert st["queued_total"] == 1 and st["pending"] == 1
    w.run_pending_for_tests()
    assert w.status()["done"] == 1


def test_a_fix_match_is_never_swallowed_by_the_job_already_waiting(tmp_path):
    """De-duping on the game id alone would drop a user's Fix match whenever an
    ordinary refresh of the same game was already queued — the one request
    that carries a choice."""
    setup_game(tmp_path, provider="manual", title="whatever").close()
    w = _worker(tmp_path)
    w.enqueue([1])
    w.enqueue([1], forced_igdb_id=72)
    w.enqueue([1], mode="controller")
    assert w.queue_state()["queued_total"] == 3


def test_a_job_that_is_running_now_is_not_queued_again(tmp_path):
    setup_game(tmp_path).close()
    holder = {}

    class ReentrantIGDB(FakeIGDB):
        def game_by_id(self, igdb_id):
            if "queued_during" not in holder:        # once: a run that is NOT
                holder["w"].enqueue([1])             # de-duped must fail, not loop
                holder["queued_during"] = holder["w"].queue_state()["queued_total"]
            return IGDB_GAME
    w = _worker(tmp_path, igdb=ReentrantIGDB())
    holder["w"] = w
    w.enqueue([1])
    w.run_pending_for_tests()
    assert holder["queued_during"] == 0
    assert w.status()["done"] == 1 and w.status()["pending"] == 0
    w.enqueue([1])                                   # and it can be asked for again
    assert w.queue_state()["queued_total"] == 1


def test_discarding_the_queue_lets_the_same_jobs_be_queued_again(tmp_path):
    setup_game(tmp_path).close()
    w = _worker(tmp_path)
    w.enqueue([1])
    assert w.discard_queued() == 1
    w.enqueue([1])
    assert w.queue_state()["queued_total"] == 1


# ------------------------------------------------------------ Q-2: SGDB is optional

def test_sgdb_being_unreachable_cannot_cost_the_user_a_good_igdb_match(tmp_path):
    """A DNS failure or a timeout from SteamGridDB raised out of `process_game`
    BEFORE `apply_metadata`, so a first-time game kept nothing — no summary, no
    genres, no match — and was retried on every cycle without earning a strike."""
    conn = setup_game(tmp_path)

    def down(url, headers=None, params=None, timeout=None):
        raise requests.exceptions.ConnectionError("dns failure")
    sgdb = SGDBClient("k", get=down)
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), FakeIGDB(), sgdb,
                 fake_media, controller_fetch=no_ctrl)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "auto" and g["igdb_id"] == 72
    assert g["summary"].startswith("Sequel"), "IGDB's facts were applied"


def test_every_sgdb_call_is_soft_on_a_transport_error():
    def down(url, headers=None, params=None, timeout=None):
        raise requests.exceptions.Timeout("slow")
    sgdb = SGDBClient("k", get=down)
    assert sgdb.search("Portal") == []
    assert sgdb.game_id_by_steam_appid("620") is None
    assert sgdb.game_id_by_gog_id("1") is None
    assert sgdb.grids(1) == [] and sgdb.heroes(1) == []
    assert sgdb.assets(1) == {"cover": None, "hero": None, "logo": None,
                              "icon": None}


# ------------------------------------------------- Q-3: Fix match forgets the old game

class _OtherGame(FakeIGDB):
    """What IGDB says about the game the user corrected the match TO."""
    def game_by_id(self, igdb_id):
        return {**IGDB_GAME, "id": 99, "name": "Other Game", "summary": "Other"}

    def time_to_beat(self, igdb_id):
        return {"main": 7200, "extra": None, "full": None}


def _matched_to_an_old_game(tmp_path, provider="manual"):
    """A row that carries a whole OLD game: time-to-beat, controller level, art
    (with the files on disk)."""
    conn = setup_game(tmp_path, provider=provider, title="Whatever")
    for folder, name in (("covers", "1.png"), ("backgrounds", "1.png"),
                         ("logos", "1.png")):
        (tmp_path / "media" / folder).mkdir(parents=True, exist_ok=True)
        (tmp_path / "media" / folder / name).write_bytes(b"old")
    conn.execute(
        "UPDATE games SET igdb_id = 72, match_status = 'auto',"
        " hltb_main_secs = 36000, hltb_full_secs = 90000,"
        " controller_support = 'full', cover_path = 'covers/1.png',"
        " background_path = 'backgrounds/1.png', logo_path = 'logos/1.png'"
        " WHERE id = 1")
    conn.commit()
    return conn


def _cover_only_media(data_dir, game_id, assets, shots, **kw):
    return {"cover_path": f"covers/{game_id}.png", "background_path": None,
            "logo_path": None, "icon_path": None, "screenshots": []}


def test_fix_match_forgets_the_old_games_time_to_beat_controller_and_art(tmp_path):
    """"Fix match - wrong game?" kept the OLD game's time-to-beat (the refetch
    was skipped because the column was already full), kept a non-Steam game's
    controller level, and — because the art FILES were deleted but never the
    columns — left `logo_path` pointing at a file that no longer exists."""
    conn = _matched_to_an_old_game(tmp_path)

    class Other(_OtherGame):
        def steam_appid_by_game_id(self, game_id):
            return "222"
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), Other(), FakeSGDB(),
                 _cover_only_media, forced_igdb_id=99,
                 controller_fetch=lambda appid: "none")
    g = games_repo.get_game(conn, 1)
    assert g["igdb_id"] == 99 and g["match_status"] == "confirmed"
    assert g["hltb_main_secs"] == 7200, "the new game's own time-to-beat"
    assert g["hltb_full_secs"] is None, "and none of the old game's"
    assert g["controller_support"] == "none", "the NEW game's controller level"
    assert g["cover_path"] == "covers/1.png"
    assert g["logo_path"] is None and g["background_path"] is None, (
        "the old files are gone, so the columns must not point at them")


def test_fix_match_to_a_game_with_no_time_to_beat_leaves_it_empty(tmp_path):
    conn = _matched_to_an_old_game(tmp_path)

    class Nothing(_OtherGame):
        def time_to_beat(self, igdb_id):
            return {}
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), Nothing(), FakeSGDB(),
                 _cover_only_media, forced_igdb_id=99, controller_fetch=no_ctrl)
    g = games_repo.get_game(conn, 1)
    assert g["hltb_main_secs"] is None and g["hltb_full_secs"] is None
    assert g["controller_support"] is None, "unknown, not the old game's 'full'"


def test_fix_match_keeps_what_the_user_pinned_by_hand(tmp_path):
    """A locked field survives every refetch — and a Fix match is
    a refetch. A hand-set controller level and hand-picked artwork stay."""
    conn = _matched_to_an_old_game(tmp_path)
    games_repo.set_controller_support(conn, 1, "partial")
    games_repo.update_art(conn, 1, "logo_path", "logos/1-custom.png")
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), _OtherGame(), FakeSGDB(),
                 _cover_only_media, forced_igdb_id=99, controller_fetch=lambda a: "none")
    g = games_repo.get_game(conn, 1)
    assert g["controller_support"] == "partial"
    assert g["logo_path"] == "logos/1-custom.png"


def test_fix_match_on_a_steam_game_keeps_its_exact_controller_level(tmp_path):
    """A Steam row's controller level comes from its own appid, which a wrong
    IGDB match does not change — clearing it would only trade a known value for
    a second Steam request that can fail."""
    conn = _matched_to_an_old_game(tmp_path, provider="steam")
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), _OtherGame(), FakeSGDB(),
                 _cover_only_media, forced_igdb_id=99,
                 controller_fetch=lambda appid: pytest.fail("refetched"))
    assert games_repo.get_game(conn, 1)["controller_support"] == "full"


# --------------------------------------------- Q-6: bad keys are one answer, not a storm

def _rejected_igdb():
    calls = []

    def post(url, data=None, params=None, timeout=None):
        calls.append(url)

        class R:
            status_code = 400
            def raise_for_status(self): raise requests.HTTPError("400")
        return R()
    return IGDBClient(TwitchAuth("id", "bad", post=post)), calls


def test_rejected_igdb_keys_stop_the_queue_quietly_and_say_so(tmp_path, caplog):
    """Bad keys cost a stack trace PER JOB, a request to Twitch per job, and the
    game was retried on every scan with no word anywhere that the keys were the
    problem."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    from app.providers.base import DetectedGame
    games_repo.upsert_detected(conn, "steam", [DetectedGame(str(n), f"G{n}", "C:\\X")
                                               for n in range(1, 5)])
    conn.close()
    igdb, calls = _rejected_igdb()
    w = _worker(tmp_path, igdb=igdb)
    assert w.status()["keys_rejected"] is False
    w.enqueue([1, 2, 3, 4])
    with caplog.at_level(logging.WARNING):
        w.run_pending_for_tests()
    assert calls == ["https://id.twitch.tv/oauth2/token"], "Twitch is asked ONCE"
    assert w.status()["keys_rejected"] is True
    assert w.status()["pending"] == 0, "the queue drains — the UI chip clears"
    assert not [r for r in caplog.records if r.exc_info], "no stack trace per job"
    h = w.queue_state()["history"]
    assert all(e["status"] == "error" and "rejected" in e["error"].lower() for e in h)
    c = db.connect(tmp_path / "t.db")
    assert all(games_repo.get_game(c, n)["match_strikes"] == 0 for n in range(1, 5)), (
        "a bad login is not the game's fault — no strikes, no benching")


def test_new_keys_clear_the_verdict(tmp_path):
    """The factory hands out a client built from the CURRENT settings, so
    saving new keys in Settings is what clears the state — nothing to reset."""
    setup_game(tmp_path).close()
    current = {"igdb": _rejected_igdb()[0]}
    w = MetadataWorker(tmp_path / "t.db", tmp_path,
                       igdb_factory=lambda: current["igdb"],
                       sgdb_factory=lambda: FakeSGDB(), media=fake_media,
                       min_interval=0, controller_fetch=no_ctrl)
    w.enqueue([1])
    w.run_pending_for_tests()
    assert w.status()["keys_rejected"] is True
    current["igdb"] = FakeIGDB()                      # working keys pasted in
    assert w.status()["keys_rejected"] is False
    w.enqueue([1])
    w.run_pending_for_tests()
    c = db.connect(tmp_path / "t.db")
    assert games_repo.get_game(c, 1)["match_status"] == "auto"


# ----------------------------------------------- M-1: which candidate, how sure

def _hit(i, name, game_type=0):
    return {"id": i, "name": name, "game_type": game_type}


def test_choose_match_prefers_the_game_to_its_bundle_and_says_auto():
    """A "Harbor Kings V", a "Starfall Legion II" and an "Anno 1800" each
    matched an add-on whose name normalises the same, because the add-on was
    listed first."""
    for order in ([_hit(990011, "Harbor Kings V", 3), _hit(990010, "Harbor Kings V")],
                  [_hit(990010, "Harbor Kings V"), _hit(990011, "Harbor Kings V", 3)]):
        m = choose_match("Harbor Kings V", order)
        assert m.igdb_id == 990010 and m.status == "auto"


def test_choose_match_calls_two_games_with_one_name_a_review():
    """"Doom" and "Doom", "Prey" and "Prey": two different ids tied at the top.
    That is not a match, it is a coin flip — the user picks."""
    m = choose_match("Prey", [_hit(1, "Prey"), _hit(2, "Prey")])
    assert m.status == "needs_review"
    assert m.igdb_id in (1, 2), "the best guess is still applied, flagged"


def test_choose_match_still_trusts_an_exact_hit_among_close_neighbours():
    m = choose_match("Dark Souls III", [_hit(1, "Dark Souls II"), _hit(2, "Dark Souls III")])
    assert (m.igdb_id, m.status) == (2, "auto")


def test_choose_match_edition_decides_between_an_edition_and_the_base_game():
    cands = [_hit(10, "Mafia"), _hit(11, "Mafia: Definitive Edition")]
    assert choose_match("Mafia: Definitive Edition", cands) \
        == choose_match("Mafia: Definitive Edition", cands[::-1])
    assert choose_match("Mafia: Definitive Edition", cands).igdb_id == 11
    assert choose_match("Mafia", cands).igdb_id == 10
    assert choose_match("Mafia", cands).status == "auto"


def test_choose_match_an_edition_decorated_title_is_still_an_exact_hit():
    """The first cut of the edition tie-break docked a point from a name whose
    edition word had been stripped, so "Clockwork Captain 2 - Definitive Edition"
    scored a hair under 1.0 against its own game, lost the exact-match exemption
    from the margin, and was flagged for review next to "Clockwork Captain".
    Replayed on a real library, a handful of edition-decorated titles fell from
    `auto` to `needs_review`. The edition may only separate names that already score the
    same; it must never lower a perfect score."""
    neighbours = [_hit(1, "Clockwork Captain"), _hit(2, "Clockwork Captain 2")]
    for decorated in ("Clockwork Captain 2 - Definitive Edition",
                      "Clockwork Captain 2 (Deluxe Edition)",
                      "Clockwork Captain 2 – Game of the Year Edition"):
        m = choose_match(decorated, neighbours)
        assert (m.igdb_id, m.status, m.score) == (2, "auto", 1.0), decorated


def test_choose_match_a_dlc_product_is_still_matched_by_its_own_name():
    m = choose_match("Lantern Drift: Ember Isles",
                     [_hit(1, "Lantern Drift"),
                      _hit(2, "Lantern Drift: Ember Isles", 2)])
    assert (m.igdb_id, m.status) == (2, "auto")


def test_choose_match_reports_nothing_below_the_floor():
    m = choose_match("Mudfrog", [_hit(1, "Mundaun")])
    assert m.status is None, "below the floor nothing is written"
    assert choose_match("Mudfrog", []).igdb_id is None


def test_process_game_never_picks_a_bundle_over_the_game(tmp_path):
    conn = setup_game(tmp_path, provider="epic", title="Harbor Kings V")

    class Search(FakeIGDB):
        def __init__(self):
            super().__init__(steam_hit=False)
            self.asked = []

        def search(self, name, limit=10):
            return [_hit(990011, "Harbor Kings V", 3), _hit(990010, "Harbor Kings V")]

        def game_by_id(self, igdb_id):
            self.asked.append(igdb_id)
            return {**IGDB_GAME, "id": igdb_id, "name": "Harbor Kings V"}
    igdb = Search()
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), igdb, FakeSGDB(), fake_media)
    g = games_repo.get_game(conn, 1)
    assert igdb.asked == [990010]
    assert g["igdb_id"] == 990010 and g["match_status"] == "auto"


# ------------------------------------------ M-2: an id bridge is not a blind stamp

def test_a_bridged_game_whose_name_is_nothing_like_the_title_is_a_review(tmp_path):
    """The Steam appid bridge was stamped `auto` with no look at the name it had
    bridged to; a "Skyward Realms Online" test server wore an expansion's art and
    summary as a confident match."""
    conn = setup_game(tmp_path, provider="steam", title="Portal 2")

    class WrongBridge(FakeIGDB):
        def game_by_id(self, igdb_id):
            return {**IGDB_GAME, "id": 5, "name": "Wholly Unrelated Expansion Pack"}
    rep = process_game(conn, tmp_path, games_repo.get_game(conn, 1), WrongBridge(),
                       FakeSGDB(), fake_media, controller_fetch=no_ctrl)
    assert games_repo.get_game(conn, 1)["match_status"] == "needs_review"
    assert rep["outcome"] == "review"


def test_a_bridged_game_with_a_decorated_store_title_is_still_auto(tmp_path):
    conn = setup_game(tmp_path, provider="steam",
                      title="Admiral Vane's Harbor Watch - Test Server")

    class Bridge(FakeIGDB):
        def game_by_id(self, igdb_id):
            return {**IGDB_GAME, "id": 7, "name": "Admiral Vane's Harbor Watch"}
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), Bridge(), FakeSGDB(),
                 fake_media, controller_fetch=no_ctrl)
    assert games_repo.get_game(conn, 1)["match_status"] == "auto"


# -------------------------------------- M-3: never say `unmatched` over another game's data

def _guess_row(tmp_path, status):
    conn = setup_game(tmp_path, provider="manual", title="RH6")
    conn.execute("UPDATE games SET igdb_id = 990020, match_status = ?,"
                 " cover_path = 'covers/1.png', summary = 'Rally Horizon 6'"
                 " WHERE id = 1", (status,))
    conn.commit()
    return conn


class _NoHits(FakeIGDB):
    def search(self, name, limit=10):
        return []


@pytest.mark.parametrize("status", ["needs_review", "unmatched"])
def test_a_below_floor_rerun_keeps_the_guess_it_is_showing_as_a_review(tmp_path, status):
    """An "RH6" wore Rally Horizon 6's cover, summary and time-to-beat while
    its status said `unmatched` — a row that claimed to know nothing and showed
    a game. The guess is usually right; it stays, honestly labelled."""
    conn = _guess_row(tmp_path, status)
    rep = process_game(conn, tmp_path, games_repo.get_game(conn, 1),
                       _NoHits(steam_hit=False), FakeSGDB(), fake_media)
    g = games_repo.get_game(conn, 1)
    assert g["match_status"] == "needs_review"
    assert g["igdb_id"] == 990020 and g["cover_path"] == "covers/1.png"
    assert rep["outcome"] == "review"


def test_a_below_floor_row_with_no_guess_is_unmatched(tmp_path):
    conn = setup_game(tmp_path, provider="manual", title="Zzz")
    rep = process_game(conn, tmp_path, games_repo.get_game(conn, 1),
                       _NoHits(steam_hit=False), FakeSGDB(), fake_media)
    assert games_repo.get_game(conn, 1)["match_status"] == "unmatched"
    assert rep["outcome"] == "unmatched"


def test_a_below_floor_rerun_still_earns_a_strike(tmp_path):
    _guess_row(tmp_path, "needs_review").close()
    w = _worker(tmp_path, igdb=_NoHits(steam_hit=False))
    w.enqueue([1])
    w.run_pending_for_tests()
    c = db.connect(tmp_path / "t.db")
    assert games_repo.get_game(c, 1)["match_strikes"] == 1


# ------------------------------------------- M-4: a run-together folder name is retried spaced

class _SpacedOnly(FakeIGDB):
    """IGDB's search finds the game for the words, not for the run-together
    folder name."""
    def __init__(self):
        super().__init__(steam_hit=False)
        self.asked = []

    def search(self, name, limit=10):
        self.asked.append(name)
        if "Dark Ages" in name:
            return [_hit(777, "MYTH: The Dark Ages")]
        return []

    def game_by_id(self, igdb_id):
        return {**IGDB_GAME, "id": igdb_id, "name": "MYTH: The Dark Ages"}


def test_a_space_less_title_is_searched_again_as_the_words_it_spells(tmp_path):
    conn = setup_game(tmp_path, provider="folder-x", title="MYTHTheDarkAges")
    igdb = _SpacedOnly()
    process_game(conn, tmp_path, games_repo.get_game(conn, 1), igdb, FakeSGDB(), fake_media)
    g = games_repo.get_game(conn, 1)
    assert igdb.asked == ["MYTHTheDarkAges", "MYTH The Dark Ages"]
    assert g["igdb_id"] == 777 and g["match_status"] == "auto"


def test_a_title_that_matches_the_first_time_is_not_searched_twice(tmp_path):
    conn = setup_game(tmp_path, provider="manual", title="Portal 2")

    class Counting(FakeIGDB):
        n = 0

        def search(self, name, limit=10):
            Counting.n += 1
            return [_hit(72, "Portal 2")]
    process_game(conn, tmp_path, games_repo.get_game(conn, 1),
                 Counting(steam_hit=False), FakeSGDB(), fake_media)
    assert Counting.n == 1


def test_a_title_with_nothing_to_split_is_not_searched_twice(tmp_path):
    conn = setup_game(tmp_path, provider="manual", title="Zzz")

    class Counting(_NoHits):
        n = 0

        def search(self, name, limit=10):
            Counting.n += 1
            return []
    process_game(conn, tmp_path, games_repo.get_game(conn, 1),
                 Counting(steam_hit=False), FakeSGDB(), fake_media)
    assert Counting.n == 1
