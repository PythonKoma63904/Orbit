from app import db
from app.db import games_repo
from app.providers.base import DetectedGame
from app.sync.base import OwnedGame


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def test_upsert_adds_then_updates(tmp_path):
    conn = make_conn(tmp_path)
    result = games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    assert result == {"added": 1, "updated": 0, "missing": 0}

    result = games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "D:\\Y")])
    assert result == {"added": 0, "updated": 1, "missing": 0}
    game = games_repo.list_games(conn)[0]
    assert game["install_dir"] == "D:\\Y"
    assert game["installed"] == 1


def test_add_detected_games_inserts_without_vanishing_others(tmp_path):
    conn = make_conn(tmp_path)
    # one game already present in this folder source
    games_repo.add_detected_games(
        conn, "folder-x", [DetectedGame("c:\\g\\a", "Alpha", "C:\\G\\A",
                                        exe_path="C:\\G\\A\\a.exe")])
    # adding a different game must NOT mark Alpha as not-installed
    res = games_repo.add_detected_games(
        conn, "folder-x", [DetectedGame("c:\\g\\b", "Beta", "C:\\G\\B",
                                        exe_path="C:\\G\\B\\b.exe")])
    assert res["added"] == 1 and len(res["new_ids"]) == 1
    games = {g["title"]: g for g in games_repo.list_games(conn)}
    assert games["Alpha"]["installed"] == 1  # untouched
    assert games["Beta"]["installed"] == 1


def test_vanished_game_flagged_not_deleted(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    result = games_repo.upsert_detected(conn, "steam", [])
    assert result["missing"] == 1
    game = games_repo.list_games(conn)[0]
    assert game["installed"] == 0
    assert game["title"] == "Portal 2"


def test_upsert_owned_inserts_owned_not_installed(tmp_path):
    conn = make_conn(tmp_path)
    result = games_repo.upsert_owned(conn, "steam", [
        OwnedGame("400", "Portal", playtime_secs=7200,
                  store_url="steam://install/400")])
    assert result["added"] == 1 and len(result["new_ids"]) == 1
    g = games_repo.list_games(conn)[0]
    assert g["owned"] == 1
    assert g["installed"] == 0
    assert g["account_playtime_secs"] == 7200
    assert g["store_url"] == "steam://install/400"


def test_upsert_owned_merges_onto_installed_row_without_flipping_installed(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("400", "Portal", "C:\\P")])
    games_repo.upsert_owned(conn, "steam", [
        OwnedGame("400", "Portal", playtime_secs=3600)])
    g = games_repo.list_games(conn)[0]
    assert g["installed"] == 1          # detector still owns this flag
    assert g["owned"] == 1
    assert g["account_playtime_secs"] == 3600
    assert g["total_playtime_secs"] == 0   # local tracking untouched


def test_upsert_owned_keeps_account_and_local_playtime_separate(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "G", playtime_secs=999)])
    g = games_repo.list_games(conn)[0]
    assert g["account_playtime_secs"] == 999
    assert g["total_playtime_secs"] == 0


def test_missing_flag_only_touches_own_provider(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    games_repo.upsert_detected(
        conn, "epic", [DetectedGame("sk", "Skyward", "C:\\F")])
    games_repo.upsert_detected(conn, "epic", [])
    by_provider = {g["provider"]: g for g in games_repo.list_games(conn)}
    assert by_provider["steam"]["installed"] == 1
    assert by_provider["epic"]["installed"] == 0


def test_sort_title_strips_leading_the():
    assert games_repo.make_sort_title("The Witcher 3") == "witcher 3"
    assert games_repo.make_sort_title("Portal 2") == "portal 2"


def test_record_session_updates_totals(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    games_repo.record_session(conn, 1, "2026-06-12T12:00:00+00:00",
                              "2026-06-12T13:00:00+00:00", 3600)
    games_repo.record_session(conn, 1, "2026-06-13T12:00:00+00:00",
                              "2026-06-13T12:30:00+00:00", 1800)
    game = games_repo.get_game(conn, 1)
    assert game["total_playtime_secs"] == 5400
    assert game["last_played_at"] == "2026-06-13T12:30:00+00:00"


def test_get_game_unknown_id_returns_none(tmp_path):
    conn = make_conn(tmp_path)
    assert games_repo.get_game(conn, 42) is None


def test_migration_0002_adds_columns(tmp_path):
    conn = make_conn(tmp_path)
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(games)")}
    assert {"logo_path", "themes", "videos", "critics_rating"} <= cols


def test_apply_metadata_updates_fields_and_status(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    games_repo.apply_metadata(conn, 1, {
        "igdb_id": 72, "sgdb_id": 33, "summary": "A puzzle game.",
        "genres": ["Puzzle", "Shooter"], "themes": ["Science fiction"],
        "developer": "Valve", "publisher": "Valve",
        "release_date": "2011-04-18", "rating": 91.5, "critics_rating": 95.0,
        "multiplayer": "online", "videos": ["dVVZaZ8yO6o"],
    }, media={"cover_path": "covers/1.jpg", "background_path": "backgrounds/1.jpg",
              "logo_path": "logos/1.png", "icon_path": None},
       match_status="auto")
    g = games_repo.get_game(conn, 1)
    assert g["igdb_id"] == 72
    assert g["summary"] == "A puzzle game."
    assert g["genres"] == '["Puzzle", "Shooter"]'
    assert g["cover_path"] == "covers/1.jpg"
    assert g["match_status"] == "auto"
    assert g["multiplayer"] == "online"


def test_apply_metadata_persists_dlcs(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    assert games_repo.get_game(conn, 1)["dlcs"] == "[]"  # migration default
    dlcs = [{"igdb_id": 10, "name": "Story DLC", "cover_url": "https://x/d.jpg"}]
    games_repo.apply_metadata(conn, 1, {"dlcs": dlcs}, {}, "auto")
    import json
    assert json.loads(games_repo.get_game(conn, 1)["dlcs"]) == dlcs


def test_list_games_omits_dlcs_but_detail_keeps_it(tmp_path):
    # dlcs (a heavy per-game blob ~9% of the list payload) is only read on the
    # game detail page, which fetches get_game — so the polled/list endpoint
    # drops it to slim /api/games. Detail must still carry it.
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    dlcs = [{"igdb_id": 10, "name": "Story DLC"}]
    games_repo.apply_metadata(conn, 1, {"dlcs": dlcs}, {}, "auto")
    listed = games_repo.list_games(conn)[0]
    assert "dlcs" not in listed                       # trimmed from the list
    import json
    assert json.loads(games_repo.get_game(conn, 1)["dlcs"]) == dlcs   # kept on detail


def test_apply_metadata_respects_user_set_multiplayer(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    games_repo.set_multiplayer(conn, 1, "lan")
    games_repo.apply_metadata(conn, 1, {"multiplayer": "online"}, {}, "auto")
    g = games_repo.get_game(conn, 1)
    assert g["multiplayer"] == "lan"          # user choice survives refetch
    assert games_repo.locked_set(conn, 1) == {"multiplayer"}


def test_list_sessions_newest_first(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    games_repo.record_session(conn, 1, "2026-06-10T10:00:00+00:00",
                              "2026-06-10T11:00:00+00:00", 3600)
    games_repo.record_session(conn, 1, "2026-06-11T10:00:00+00:00",
                              "2026-06-11T10:30:00+00:00", 1800)
    sessions = games_repo.list_sessions(conn, 1)
    assert [s["duration_secs"] for s in sessions] == [1800, 3600]


def test_timestamps_are_utc(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    g = games_repo.get_game(conn, 1)
    assert g["added_at"].endswith("+00:00")


def test_set_user_rating_and_clear(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    games_repo.set_user_rating(conn, 1, 4)
    assert games_repo.get_game(conn, 1)["user_rating"] == 4
    games_repo.set_user_rating(conn, 1, None)
    assert games_repo.get_game(conn, 1)["user_rating"] is None


def test_hidden_games_listed_separately(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X"),
                        DetectedGame("400", "Portal", "C:\\Y")])
    games_repo.set_hidden(conn, 1, True)
    visible = games_repo.list_games(conn)
    assert [g["id"] for g in visible] == [2]
    hidden = games_repo.list_games(conn, hidden=True)
    assert [g["id"] for g in hidden] == [1]
    games_repo.set_hidden(conn, 1, False)
    assert len(games_repo.list_games(conn)) == 2


def test_add_manual_game_defaults_install_dir(tmp_path):
    conn = make_conn(tmp_path)
    game = games_repo.add_manual_game(
        conn, "Cool Indie", "C:\\Games\\Cool\\cool.exe")
    assert game["provider"] == "manual"
    assert game["installed"] == 1
    assert game["install_dir"] == "C:\\Games\\Cool"
    assert game["sort_title"] == "cool indie"
    second = games_repo.add_manual_game(
        conn, "Another", "D:\\a\\b.exe", install_dir="D:\\custom")
    assert second["install_dir"] == "D:\\custom"  # two NULL pgids coexist


def test_delete_game_removes_row_and_sessions(tmp_path):
    conn = make_conn(tmp_path)
    game = games_repo.add_manual_game(conn, "Gone Soon", "C:\\g\\g.exe")
    games_repo.record_session(conn, game["id"], "2026-06-13T10:00:00+00:00",
                              "2026-06-13T11:00:00+00:00", 3600)
    assert games_repo.delete_game(conn, game["id"]) is True
    assert games_repo.get_game(conn, game["id"]) is None
    assert games_repo.list_sessions(conn, game["id"]) == []
    assert games_repo.delete_game(conn, 999) is False


def test_migration_folds_multiplayer_flag_into_user_locked(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    assert games_repo.locked_set(conn, 1) == set()
    games_repo.set_multiplayer(conn, 1, "online")
    assert games_repo.locked_set(conn, 1) == {"multiplayer"}


def test_locked_fields_survive_metadata_and_scans(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    games_repo.lock_fields(conn, 1, ["title", "cover_path", "multiplayer"])
    games_repo.apply_metadata(
        conn, 1,
        {"summary": "s", "multiplayer": "lan"},
        {"cover_path": "covers/1.png"}, "auto")
    game = games_repo.get_game(conn, 1)
    assert game["summary"] == "s"            # unlocked field applied
    assert game["multiplayer"] == "unknown"  # locked: untouched
    assert game["cover_path"] is None        # locked media: untouched

    conn.execute("UPDATE games SET title = 'My Name', sort_title = 'my name'"
                 " WHERE id = 1")
    conn.commit()
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    assert games_repo.get_game(conn, 1)["title"] == "My Name"

    games_repo.unlock_all(conn, 1)
    assert games_repo.locked_set(conn, 1) == set()


def test_update_user_fields_writes_and_locks(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    game = games_repo.update_user_fields(conn, 1, {
        "title": "The Portal Two", "developer": "Valve",
        "genres": ["Puzzle", "Co-op"]})
    assert game["title"] == "The Portal Two"
    assert game["sort_title"] == "portal two"
    assert game["developer"] == "Valve"
    import json
    assert json.loads(game["genres"]) == ["Puzzle", "Co-op"]
    assert games_repo.locked_set(conn, 1) == {"developer", "genres", "title"}


def test_upsert_persists_provider_updated_at(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam",
        [DetectedGame("620", "Portal 2", "C:\\X",
                      updated_at="2026-06-01T00:00:00+00:00")])
    assert games_repo.get_game(conn, 1)["updated_at_provider"] == \
        "2026-06-01T00:00:00+00:00"
    games_repo.upsert_detected(
        conn, "steam",
        [DetectedGame("620", "Portal 2", "C:\\X",
                      updated_at="2026-06-10T00:00:00+00:00")])
    assert games_repo.get_game(conn, 1)["updated_at_provider"] == \
        "2026-06-10T00:00:00+00:00"


def _set_franchises(conn, gid, franchises):
    import json
    conn.execute("UPDATE games SET franchises = ? WHERE id = ?",
                 (json.dumps(franchises), gid))
    conn.commit()


def test_list_collections_threshold_and_hidden(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Brickworks Galaxy", "C:\\A"),
        DetectedGame("2", "Brickworks City", "C:\\B"),
        DetectedGame("3", "Portal 2", "C:\\C")])
    shared = [{"id": 1, "name": "Brickworks", "kind": "franchise"}]
    _set_franchises(conn, 1, shared)
    _set_franchises(conn, 2, shared)
    _set_franchises(conn, 3, [{"id": 7, "name": "Portal", "kind": "franchise"}])
    cols = games_repo.list_collections(conn)
    # only Brickworks qualifies (>=2); Portal has a single owned game. A normal
    # (non-merged) collection carries a single-element `keys` list plus the
    # back-compat kind/id of that one key.
    assert cols == [{"keys": [{"kind": "franchise", "id": 1}],
                     "kind": "franchise", "id": 1, "name": "Brickworks", "count": 2}]
    # hiding one Brickworks game drops it below threshold
    games_repo.set_hidden(conn, 2, True)
    assert games_repo.list_collections(conn) == []


def test_sessions_are_bucketed_by_the_users_local_day_not_utc(tmp_path):
    """A session that ends after local midnight was filed under the previous
    UTC day: on a real history that swallowed a whole active day and cut a
    streak short."""
    import os
    import time as _time
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "A", "C:\\A")])
    # 00:23 local on the 2nd == 22:23 UTC on the 1st (UTC+2)
    for started, ended in [("2026-07-31T20:00:00+00:00", "2026-07-31T22:23:00+00:00"),
                           ("2026-08-01T09:00:00+00:00", "2026-08-01T10:00:00+00:00")]:
        games_repo.record_session(conn, 1, started, ended, 3600)
    os.environ["TZ"] = "Europe/Berlin"
    if hasattr(_time, "tzset"):                     # POSIX only
        _time.tzset()
    days = [d["date"] for d in games_repo.compute_stats(conn)["daily"]]
    local_first = games_repo._local_day("2026-07-31T22:23:00+00:00")
    assert local_first in days
    # whatever the local offset is, the two sessions must land on the days the
    # local clock showed — never on a day computed from the UTC prefix by accident
    assert days == sorted({local_first,
                           games_repo._local_day("2026-08-01T10:00:00+00:00")})


def test_local_day_handles_a_late_evening_session():
    """The exact case: UTC prefix says 31 Jul, a UTC+2 clock says 1 Aug."""
    from datetime import datetime, timedelta
    from datetime import timezone as tz
    stamp = datetime(2026, 7, 31, 22, 23, tzinfo=tz.utc)
    as_local = stamp.astimezone(tz(timedelta(hours=2))).date().isoformat()
    assert as_local == "2026-08-01"
    assert games_repo._local_day(stamp.isoformat()) == \
        stamp.astimezone().date().isoformat()


def test_one_game_owned_twice_is_not_a_collection(tmp_path):
    """Membership counted ROWS: owning only Fallout 4, on Steam and on Epic,
    passed the '>=2 games share a franchise' rule and invented a
    "Fallout · 2 games" collection that then listed the same game twice."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Fallout 4", "C:\\A")])
    games_repo.upsert_detected(conn, "epic", [
        DetectedGame("f4", "Fallout 4", "D:\\A")])
    fallout = [{"id": 3, "name": "Fallout", "kind": "franchise"}]
    for gid in (1, 2):
        _set_franchises(conn, gid, fallout)
        conn.execute("UPDATE games SET igdb_id = 620 WHERE id = ?", (gid,))
    conn.commit()
    assert games_repo.list_collections(conn) == []

    # and when a REAL second game joins, the collection counts 2, not 3
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("2", "Fallout 76", "C:\\B")])
    _set_franchises(conn, 3, fallout)
    cols = games_repo.list_collections(conn)
    assert [c["count"] for c in cols] == [2]
    members = games_repo.games_in_collection(conn, cols[0]["keys"])
    assert [g["title"] for g in members] == ["Fallout 4", "Fallout 76"]


def test_identical_franchises_merge_into_one(tmp_path):
    """Two games each in BOTH 'Starfall' and 'Iron Vanguard' → ONE merged
    collection (the same game set), not two duplicate ones (screenshot 1)."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "epic", [
        DetectedGame("1", "Starfall: IRON VANGUARD", "C:\\A"),
        DetectedGame("2", "Starfall: IRON VANGUARD III", "C:\\B")])
    both = [{"id": 10, "name": "Starfall", "kind": "franchise"},
            {"id": 20, "name": "Iron Vanguard", "kind": "franchise"}]
    _set_franchises(conn, 1, both)
    _set_franchises(conn, 2, both)
    cols = games_repo.list_collections(conn)
    assert len(cols) == 1
    c = cols[0]
    assert c["count"] == 2
    assert sorted((k["kind"], k["id"]) for k in c["keys"]) == \
        [("franchise", 10), ("franchise", 20)]
    # combined, human-readable label carries both franchise names
    assert c["name"] == "Iron Vanguard · Starfall"


def test_subset_collections_do_not_merge(tmp_path):
    """A 3-game franchise and a 2-game franchise that is a subset stay separate
    — only EXACTLY-equal member sets collapse (predictable)."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "A", "C:\\A"),
        DetectedGame("2", "B", "C:\\B"),
        DetectedGame("3", "C", "C:\\C")])
    big = [{"id": 1, "name": "Big", "kind": "franchise"}]
    small = [{"id": 2, "name": "Small", "kind": "franchise"}]
    _set_franchises(conn, 1, big + small)
    _set_franchises(conn, 2, big + small)
    _set_franchises(conn, 3, big)  # only Big has the third game
    names = sorted(c["name"] for c in games_repo.list_collections(conn))
    assert names == ["Big", "Small"]  # not merged


def test_games_in_collection_single_key(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Brickworks Galaxy", "C:\\A"),
        DetectedGame("2", "Brickworks City", "C:\\B")])
    shared = [{"id": 1, "name": "Brickworks", "kind": "franchise"}]
    _set_franchises(conn, 1, shared)
    _set_franchises(conn, 2, shared)
    got = games_repo.games_in_collection(conn, [{"kind": "franchise", "id": 1}])
    assert sorted(g["title"] for g in got) == ["Brickworks City", "Brickworks Galaxy"]


def test_games_in_collection_union_of_keys(tmp_path):
    """A merged collection's detail returns the union of all its keys, deduped."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "epic", [
        DetectedGame("1", "Starfall: IRON VANGUARD", "C:\\A"),
        DetectedGame("2", "Starfall: IRON VANGUARD III", "C:\\B")])
    _set_franchises(conn, 1, [{"id": 10, "name": "Starfall", "kind": "franchise"}])
    _set_franchises(conn, 2, [{"id": 20, "name": "Iron Vanguard", "kind": "franchise"}])
    got = games_repo.games_in_collection(
        conn, [{"kind": "franchise", "id": 10}, {"kind": "franchise", "id": 20}])
    assert sorted(g["title"] for g in got) == \
        ["Starfall: IRON VANGUARD", "Starfall: IRON VANGUARD III"]


def test_compute_stats_empty(tmp_path):
    conn = make_conn(tmp_path)
    s = games_repo.compute_stats(conn)
    assert s["totals"] == {"games": 0, "installed": 0, "playtime_secs": 0,
                           "sessions": 0, "busiest_day": {"date": None, "secs": 0},
                           "active_days": 0, "longest_streak": 0}
    assert s["daily"] == [] and s["top_games"] == []
    assert s["by_provider"] == [] and s["by_genre"] == []


def test_compute_stats_counts_the_library_the_user_sees_but_keeps_the_users_history(tmp_path):
    """A hidden game is out of the LIBRARY, not out of the user's past.

    The Stats deck said "120 worlds collected" and "120 games · 7 stores" over a
    sidebar reading 118, and its own store split added up to 118 — two of the
    rows were hidden (a stray "Battle.net title 1300000042" and a game the user
    put away). How many games there are is a display question and answers with
    the games the user can see; when and how long they played stays whole,
    because the hours happened.
    """
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Kept", "C:\\A"), DetectedGame("2", "Put away", "C:\\B")])
    conn.execute("UPDATE games SET genres = '[\"Strategy\"]'")
    conn.commit()
    games_repo.record_session(conn, 2, "2026-06-10T10:00:00+00:00",
                              "2026-06-10T11:00:00+00:00", 3600)
    games_repo.set_hidden(conn, 2, True)
    s = games_repo.compute_stats(conn)
    assert s["totals"]["games"] == 1
    assert s["by_provider"] == [{"provider": "steam", "count": 1}]
    assert s["by_genre"] == [{"genre": "Strategy", "count": 1}]
    assert [g["title"] for g in s["top_games"]] == []      # only a hidden game has hours
    # …and the evening spent on it still counts
    assert s["totals"]["playtime_secs"] == 3600
    assert s["totals"]["sessions"] == 1
    assert s["daily"] == [{"date": "2026-06-10", "secs": 3600}]


def test_compute_stats_streak_and_active_days(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "Game", "C:\\A")])
    # play Jun 1-2-3 (a 3-day streak), skip, then Jun 6-7 (a 2-day streak)
    for day in ("01", "02", "03", "06", "07"):
        games_repo.record_session(conn, 1, f"2026-06-{day}T10:00:00+00:00",
                                  f"2026-06-{day}T11:00:00+00:00", 3600)
    s = games_repo.compute_stats(conn)
    assert s["totals"]["active_days"] == 5
    assert s["totals"]["longest_streak"] == 3


def test_compute_stats_top_six(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam",
        [DetectedGame(str(i), f"G{i}", f"C:\\{i}") for i in range(1, 9)])
    for i in range(1, 9):
        games_repo.record_session(conn, i, "2026-06-01T10:00:00+00:00",
                                  "2026-06-01T11:00:00+00:00", i * 100)
    s = games_repo.compute_stats(conn)
    assert len(s["top_games"]) == 6  # top 6 for the podium+list, not all 8


def test_compute_stats_with_sessions(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Portal 2", "C:\\A"),
        DetectedGame("2", "Factorio", "C:\\B")])
    import json
    conn.execute("UPDATE games SET genres = ? WHERE id = 1",
                 (json.dumps(["Puzzle", "Shooter"]),))
    conn.execute("UPDATE games SET genres = ? WHERE id = 2",
                 (json.dumps(["Strategy"]),))
    conn.commit()
    games_repo.record_session(conn, 1, "2026-06-10T10:00:00+00:00",
                              "2026-06-10T12:00:00+00:00", 7200)
    games_repo.record_session(conn, 1, "2026-06-11T10:00:00+00:00",
                              "2026-06-11T10:30:00+00:00", 1800)
    games_repo.record_session(conn, 2, "2026-06-11T20:00:00+00:00",
                              "2026-06-11T21:00:00+00:00", 3600)
    s = games_repo.compute_stats(conn)
    assert s["totals"]["games"] == 2
    assert s["totals"]["playtime_secs"] == 12600
    assert s["totals"]["sessions"] == 3
    assert s["totals"]["busiest_day"] == {"date": "2026-06-10", "secs": 7200}
    assert s["daily"] == [{"date": "2026-06-10", "secs": 7200},
                          {"date": "2026-06-11", "secs": 5400}]
    assert s["top_games"][0]["title"] == "Portal 2"  # 9000s > Factorio 3600s
    assert s["top_games"][0]["playtime_secs"] == 9000
    # the Stats hero needs art for the most-played game
    assert {"background_path", "logo_path"} <= s["top_games"][0].keys()
    assert {"provider": "steam", "count": 2} in s["by_provider"]
    assert {"genre": "Puzzle", "count": 1} in s["by_genre"]
    # w3-session-shape: the Stats deck needs each SITTING's length (the daily
    # totals above can't tell one four-hour evening from four one-hour ones),
    # and the game so the chapter can paint the longest one's cover.
    assert s["session_lengths"] == [
        {"secs": 7200, "game_id": 1, "day": "2026-06-10"},
        {"secs": 1800, "game_id": 1, "day": "2026-06-11"},
        {"secs": 3600, "game_id": 2, "day": "2026-06-11"}]


def test_compute_stats_skips_zero_length_sessions(tmp_path):
    """A launch that was closed before the timer had anything to say is not a
    sitting — it would pile up in the shortest band and say nothing."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "G", "C:\\A")])
    games_repo.record_session(conn, 1, "2026-06-10T10:00:00+00:00",
                              "2026-06-10T10:00:00+00:00", 0)
    games_repo.record_session(conn, 1, "2026-06-10T11:00:00+00:00",
                              "2026-06-10T11:20:00+00:00", 1200)
    s = games_repo.compute_stats(conn)
    assert s["totals"]["sessions"] == 2                # history is history
    assert s["session_lengths"] == [
        {"secs": 1200, "game_id": 1, "day": "2026-06-10"}]


def test_a_zero_second_launch_is_not_a_day_you_played(tmp_path):
    """A launcher hand-off is a launch, not an evening played.

    Riot/Ubisoft/Epic take the process over and orbit's watcher sees its own
    child die instantly, writing a row whose start and end are the same moment.
    Counting that row as a day made the Stats deck contradict itself one chapter
    apart: "Your rhythm" printed `t.active_days` — "14 days you've played on" —
    and "A year of playing", the very next chapter, drew `yearGrid`'s own count
    of the same days as 12, because the grid drops a 0-second day and this
    didn't. Such rows turned up in a real library (2026-09-08).
    """
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "G", "C:\\A")])
    games_repo.record_session(conn, 1, "2026-06-01T10:00:00+00:00",
                              "2026-06-01T10:00:00+00:00", 0)     # a launch
    games_repo.record_session(conn, 1, "2026-06-03T10:00:00+00:00",
                              "2026-06-03T11:00:00+00:00", 3600)  # a sitting
    s = games_repo.compute_stats(conn)
    assert s["totals"]["active_days"] == 1
    assert [d["date"] for d in s["daily"]] == ["2026-06-03"]
    assert s["totals"]["busiest_day"] == {"date": "2026-06-03", "secs": 3600}
    assert s["totals"]["sessions"] == 2      # history is still history


def test_a_zero_second_launch_cannot_bridge_a_streak(tmp_path):
    """Opening a launcher on the middle day does not make it three in a row."""
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "G", "C:\\A")])
    for day, secs in (("01", 3600), ("02", 0), ("03", 3600)):
        games_repo.record_session(conn, 1, f"2026-06-{day}T10:00:00+00:00",
                                  f"2026-06-{day}T11:00:00+00:00", secs)
    assert games_repo.compute_stats(conn)["totals"]["longest_streak"] == 1


def test_the_grid_and_the_bands_are_built_from_one_list(tmp_path):
    """Every sitting the bands count is a sitting the grid can show.

    `session_lengths` filtered on duration alone while `daily` also required an
    `ended_at`, so a row missing its end reached the Stats deck as `day: ""` —
    a sitting in no month, on no square, in the band totals but in none of the
    day totals. Two rules over one table is exactly how the grid and the bands
    end up counting different evenings.
    """
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "G", "C:\\A")])
    games_repo.record_session(conn, 1, "2026-06-10T10:00:00+00:00",
                              "2026-06-10T11:00:00+00:00", 3600)
    conn.execute("INSERT INTO play_sessions (game_id, started_at, ended_at,"
                 " duration_secs) VALUES (1, '2026-06-12T10:00:00+00:00',"
                 " NULL, 1800)")
    conn.commit()
    s = games_repo.compute_stats(conn)
    assert all(x["day"] for x in s["session_lengths"]), \
        "a sitting with no day is a sitting no square and no month can show"
    assert (sum(x["secs"] for x in s["session_lengths"])
            == sum(d["secs"] for d in s["daily"])), \
        "the bands and the grid must add up to the same hours"


def test_every_session_carries_the_same_local_day_the_grid_uses(tmp_path):
    """A sitting knows WHEN it was, filed by the same local-day rule as `daily`.

    `session_lengths` used to be {secs, game_id} — enough to say "you play in
    two-hour stretches", and nothing at all about *which month* those stretches
    landed in, so nothing client-side could name a busiest month or the game
    that made it. The day comes from `_local_day`, not `ended_at[:10]`: a 23:30
    CEST finish is 21:30 UTC the same day, but a 00:23 CEST one is 22:23 UTC on
    the day BEFORE, and filing that under the wrong month is exactly the bug
    `_local_day` was written for.
    """
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "G", "C:\\A")])
    # 00:20 on 1 July in UTC+2 == 22:20 on 30 June UTC: the last night of June.
    games_repo.record_session(conn, 1, "2026-06-30T21:20:00+00:00",
                              "2026-06-30T22:20:00+00:00", 3600)
    s = games_repo.compute_stats(conn)
    day = s["session_lengths"][0]["day"]
    assert [d["date"] for d in s["daily"]] == [day], (
        "a session's day must agree with the daily grid's day")


def test_compute_stats_counts_account_playtime_without_double_counting(tmp_path):
    conn = make_conn(tmp_path)
    # game 1: tracked locally (1h) AND synced from the account (5h). The account
    # total already includes the local hour, so effective playtime is 5h, not 6h.
    games_repo.upsert_detected(conn, "steam", [DetectedGame("1", "Both", "C:\\A")])
    games_repo.record_session(conn, 1, "2026-06-10T10:00:00+00:00",
                              "2026-06-10T11:00:00+00:00", 3600)
    games_repo.upsert_owned(conn, "steam", [OwnedGame("1", "Both", playtime_secs=5 * 3600)])
    # game 2: only ever played on the account (10h), never launched via orbit.
    games_repo.upsert_owned(conn, "steam", [OwnedGame("2", "Account Only", playtime_secs=10 * 3600)])

    s = games_repo.compute_stats(conn)
    assert s["totals"]["playtime_secs"] == 5 * 3600 + 10 * 3600   # MAX per game, no sum
    titles = [t["title"] for t in s["top_games"]]
    assert titles[:2] == ["Account Only", "Both"]                 # 10h then 5h
    both = next(t for t in s["top_games"] if t["title"] == "Both")
    assert both["playtime_secs"] == 5 * 3600                      # not 6h


def test_effective_playtime_and_last_played_helpers():
    assert games_repo.effective_playtime(
        {"total_playtime_secs": 100, "account_playtime_secs": 250}) == 250
    assert games_repo.effective_playtime(
        {"total_playtime_secs": 900, "account_playtime_secs": None}) == 900
    assert games_repo.effective_playtime({}) == 0
    assert games_repo.effective_last_played(
        {"last_played_at": "2026-06-10T00:00:00+00:00",
         "account_last_played_at": "2026-06-12T00:00:00+00:00"}) == "2026-06-12T00:00:00+00:00"
    assert games_repo.effective_last_played(
        {"last_played_at": None, "account_last_played_at": None}) is None


def test_apply_metadata_writes_controller_support(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("1145350", "Hades II", "C:/H")])
    gid = games_repo.list_games(conn)[0]["id"]
    games_repo.apply_metadata(conn, gid, {"controller_support": "full"}, {}, "auto")
    assert games_repo.get_game(conn, gid)["controller_support"] == "full"


def test_set_controller_support_locks_against_refetch(tmp_path):
    conn = make_conn(tmp_path)
    gid = games_repo.add_manual_game(conn, "X", "C:/x/x.exe")["id"]
    games_repo.set_controller_support(conn, gid, "none")
    assert games_repo.get_game(conn, gid)["controller_support"] == "none"
    assert "controller_support" in games_repo.locked_set(conn, gid)
    # a later auto value must NOT overwrite the manual choice
    games_repo.apply_metadata(conn, gid, {"controller_support": "full"}, {}, "auto")
    assert games_repo.get_game(conn, gid)["controller_support"] == "none"


def test_set_controller_support_unknown_clears_to_null(tmp_path):
    conn = make_conn(tmp_path)
    gid = games_repo.add_manual_game(conn, "Y", "C:/y/y.exe")["id"]
    games_repo.set_controller_support(conn, gid, "full")
    games_repo.set_controller_support(conn, gid, "unknown")
    assert games_repo.get_game(conn, gid)["controller_support"] is None


def test_match_strikes_add_and_reset(tmp_path):
    conn = make_conn(tmp_path)
    gid = games_repo.add_manual_game(conn, "Z", "C:/z/z.exe")["id"]
    assert games_repo.get_game(conn, gid)["match_strikes"] == 0
    games_repo.add_match_strike(conn, gid)
    games_repo.add_match_strike(conn, gid)
    assert games_repo.get_game(conn, gid)["match_strikes"] == 2
    games_repo.reset_match_strikes(conn, gid)
    assert games_repo.get_game(conn, gid)["match_strikes"] == 0


def test_list_benched_only_visible_unmatched_at_limit(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [
        DetectedGame("1", "Benched One", "C:\\A"),   # will hit the limit
        DetectedGame("2", "Few Strikes", "C:\\B"),   # below the limit
        DetectedGame("3", "Now Matched", "C:\\C")])  # at limit but matched
    by_title = {g["title"]: g["id"] for g in games_repo.list_games(conn)}
    for _ in range(games_repo.STRIKE_LIMIT):
        games_repo.add_match_strike(conn, by_title["Benched One"])
        games_repo.add_match_strike(conn, by_title["Now Matched"])
    games_repo.add_match_strike(conn, by_title["Few Strikes"])  # one short
    games_repo.set_match_status(conn, by_title["Now Matched"], "confirmed")

    benched = games_repo.list_benched(conn)
    assert [b["title"] for b in benched] == ["Benched One"]

    # 'Retry all' clears every benched game's strikes and reports their ids
    cleared = games_repo.reset_benched_strikes(conn)
    assert cleared == [by_title["Benched One"]]
    assert games_repo.list_benched(conn) == []


# --- playtime integrity (RT-03 / RT-07 / RT-08 / PERS-18) ----------------------

S, E = "2026-06-12T12:00:00+00:00", "2026-06-12T13:00:00+00:00"


def _one_game(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    return conn


def _sessions(conn):
    return [tuple(r) for r in conn.execute(
        "SELECT game_id, started_at, ended_at, duration_secs FROM play_sessions"
        " ORDER BY id")]


def test_recording_the_same_session_twice_counts_it_once(tmp_path):
    """RT-07 / PERS-09. The session-end hook committed the session and THEN
    raised (a malformed save-backup setting), the watcher retried the raising
    writer, and the same session was inserted again every 5 seconds — a one-hour
    session became six. One session is one (game, start)."""
    conn = _one_game(tmp_path)
    for _ in range(3):
        games_repo.record_session(conn, 1, S, E, 3600)
    assert _sessions(conn) == [(1, S, E, 3600)]
    assert games_repo.get_game(conn, 1)["total_playtime_secs"] == 3600


def test_a_longer_copy_of_a_recorded_session_extends_it_by_the_difference(tmp_path):
    """The same session can arrive twice with different lengths — a heartbeat
    closed at boot and the real end. It can only ever grow, and the total grows
    by the difference, never by the whole thing again."""
    conn = _one_game(tmp_path)
    games_repo.record_session(conn, 1, S, "2026-06-12T12:10:00+00:00", 600)
    games_repo.record_session(conn, 1, S, E, 3600)
    games_repo.record_session(conn, 1, S, "2026-06-12T12:10:00+00:00", 600)
    assert _sessions(conn) == [(1, S, E, 3600)]
    assert games_repo.get_game(conn, 1)["total_playtime_secs"] == 3600


def test_a_negative_duration_never_lowers_the_total(tmp_path):
    """RT-08. A clock set back mid-session produced a negative duration, and
    `total_playtime_secs + ?` subtracted it from the game's playtime."""
    conn = _one_game(tmp_path)
    games_repo.record_session(conn, 1, S, E, 3600)
    games_repo.record_session(conn, 1, "2026-06-13T12:00:00+00:00",
                              "2026-06-13T11:30:00+00:00", -1800)
    assert games_repo.get_game(conn, 1)["total_playtime_secs"] == 3600
    assert min(s[3] for s in _sessions(conn)) == 0


def test_last_played_never_moves_backwards(tmp_path):
    """A retried older session can now land after a newer one."""
    conn = _one_game(tmp_path)
    games_repo.record_session(conn, 1, "2026-06-13T12:00:00+00:00",
                              "2026-06-13T13:00:00+00:00", 3600)
    games_repo.record_session(conn, 1, S, E, 3600)
    assert games_repo.get_game(conn, 1)["last_played_at"] == \
        "2026-06-13T13:00:00+00:00"


def test_an_open_session_survives_a_crash_and_closes_at_its_last_sighting(tmp_path):
    """RT-03. A running session lived only in memory: a killed orbit, a Windows
    shutdown or the installer's taskkill lost all of it. The watcher writes it
    to `open_sessions` once a minute; the next start files whatever was left
    there, ending at the last sighting with the duration measured so far."""
    conn = _one_game(tmp_path)
    games_repo.save_open_sessions(
        conn, [(1, S, "2026-06-12T12:25:00+00:00", 1500)])
    conn.close()                                     # orbit dies here

    conn = db.connect(tmp_path / "t.db")
    assert games_repo.close_open_sessions(conn) == 1
    assert _sessions(conn) == [(1, S, "2026-06-12T12:25:00+00:00", 1500)]
    assert games_repo.get_game(conn, 1)["total_playtime_secs"] == 1500
    assert conn.execute("SELECT COUNT(*) FROM open_sessions").fetchone()[0] == 0
    assert games_repo.close_open_sessions(conn) == 0  # nothing twice


def test_a_heartbeat_is_one_row_per_game_and_saving_the_session_clears_it(tmp_path):
    conn = _one_game(tmp_path)
    games_repo.save_open_sessions(conn, [(1, S, S, 0)])
    games_repo.save_open_sessions(
        conn, [(1, S, "2026-06-12T12:01:00+00:00", 60)])
    assert conn.execute("SELECT COUNT(*) FROM open_sessions").fetchone()[0] == 1
    games_repo.record_session(conn, 1, S, E, 3600)
    assert conn.execute("SELECT COUNT(*) FROM open_sessions").fetchone()[0] == 0


def test_saving_an_older_session_keeps_the_newer_heartbeat(tmp_path):
    """A retried save of session A must not delete the live heartbeat of
    session B of the same game."""
    conn = _one_game(tmp_path)
    later = "2026-06-12T14:00:00+00:00"
    games_repo.save_open_sessions(conn, [(1, later, later, 0)])
    games_repo.record_session(conn, 1, S, E, 3600)
    assert [tuple(r) for r in conn.execute(
        "SELECT game_id, started_at FROM open_sessions")] == [(1, later)]


def test_a_heartbeat_for_a_deleted_game_is_skipped_not_an_error(tmp_path):
    conn = _one_game(tmp_path)
    games_repo.save_open_sessions(conn, [(999, S, S, 0), (1, S, S, 0)])
    assert [r[0] for r in conn.execute(
        "SELECT game_id FROM open_sessions")] == [1]


def test_the_session_count_is_not_capped_at_the_fifty_newest(tmp_path):
    """PERS-18. The game page counted `sessions.length` of a list fetched with
    LIMIT 50, so a game played 51 times said "50 sessions" forever — and its
    "longest sitting" was the longest of the newest fifty."""
    conn = _one_game(tmp_path)
    for day in range(1, 31):
        for hour in (10, 20):
            games_repo.record_session(
                conn, 1, f"2026-06-{day:02d}T{hour}:00:00+00:00",
                f"2026-06-{day:02d}T{hour}:30:00+00:00", 1800)
    games_repo.record_session(conn, 1, "2026-05-01T10:00:00+00:00",
                              "2026-05-01T15:00:00+00:00", 5 * 3600)
    assert len(games_repo.list_sessions(conn, 1)) == 50
    assert games_repo.session_summary(conn, 1) == {
        "count": 61, "longest_secs": 5 * 3600}


def test_a_session_for_a_deleted_game_raises_the_permanent_error(tmp_path):
    """INSERT OR IGNORE does not ignore a FOREIGN KEY failure — which is what
    lets the watcher tell "the game's row is gone" (an IntegrityError: drop it,
    one log line) from "the database is busy" (retry with back-off)."""
    import sqlite3
    import pytest
    conn = _one_game(tmp_path)
    with pytest.raises(sqlite3.IntegrityError):
        games_repo.record_session(conn, 999, S, E, 3600)
