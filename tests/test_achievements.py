import json

from app import achievements, db
from app.db import games_repo

SCHEMA = {"game": {"availableGameStats": {"achievements": [
    {"name": "ACH1", "displayName": "First Blood", "description": "Win once",
     "icon": "i1.jpg", "icongray": "g1.jpg"},
    {"name": "ACH2", "displayName": "Veteran", "description": "Win 100",
     "icon": "i2.jpg", "icongray": "g2.jpg"},
]}}}
PLAYER = {"playerstats": {"achievements": [
    {"apiname": "ACH1", "achieved": 1, "unlocktime": 1700000000},
    {"apiname": "ACH2", "achieved": 0, "unlocktime": 0},
]}}


def test_parse_achievements():
    r = achievements.parse_achievements(SCHEMA, PLAYER)
    assert r["total"] == 2 and r["unlocked"] == 1
    assert r["items"][0]["name"] == "First Blood"
    assert r["items"][0]["unlocked"] and r["items"][0]["icon"] == "i1.jpg"
    assert not r["items"][1]["unlocked"] and r["items"][1]["icon"] == "g2.jpg"  # gray when locked


def test_parse_empty():
    assert achievements.parse_achievements({"game": {}}, {}) == {}


def test_fetch_failsoft():
    assert achievements.fetch_achievements(620, "", "", opener=lambda u: None) == {}
    def boom(u):
        raise OSError("down")
    # a failure is NOT an empty answer (A-4): the caller decides what to do
    import pytest
    with pytest.raises(achievements.AchievementFetchError):
        achievements.fetch_achievements(620, "k", "s", opener=boom)


def test_fetch_parses():
    responses = iter([SCHEMA, PLAYER])
    class R:
        def __init__(self, d):
            self._d = d
        def read(self):
            return json.dumps(self._d).encode()
    r = achievements.fetch_achievements(620, "k", "s", opener=lambda url: R(next(responses)))
    assert r["total"] == 2 and r["unlocked"] == 1


def test_cache_roundtrip(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "G", str(tmp_path / "g.exe"))
    gid = games_repo.list_games(conn)[0]["id"]
    assert achievements.get_cached(conn, gid) is None
    achievements.set_cached(conn, gid, {"total": 5, "unlocked": 2})
    assert achievements.get_cached(conn, gid) == {"total": 5, "unlocked": 2}
    conn.close()


def test_cached_percentages_reads_only_the_cache(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "A", str(tmp_path / "a.exe"))
    games_repo.add_manual_game(conn, "B", str(tmp_path / "b.exe"))
    games_repo.add_manual_game(conn, "C", str(tmp_path / "c.exe"))
    a, b, c = [g["id"] for g in games_repo.list_games(conn)]
    achievements.set_cached(conn, a, {"total": 20, "unlocked": 19})
    achievements.set_cached(conn, b, {"total": 10, "unlocked": 2})
    conn.execute("INSERT INTO achievements_cache (game_id, json, fetched_at)"
                 " VALUES (?, 'not json', '2026-01-01')", (c,))  # corrupt: skipped
    conn.commit()
    assert achievements.cached_percentages(conn) == {a: 95, b: 20}
    conn.close()


def test_achievements_summary_route(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path)
    client = app.test_client()
    assert client.get("/api/achievements/summary").get_json() == {"pct": {},
                                                                 "games": {}}
    conn = db.connect(app.config["DB_PATH"])
    games_repo.add_manual_game(conn, "A", str(tmp_path / "a.exe"))
    gid = games_repo.list_games(conn)[0]["id"]
    achievements.set_cached(conn, gid, {"total": 4, "unlocked": 4})
    conn.close()
    assert client.get("/api/achievements/summary").get_json() == {
        "pct": {str(gid): 100},
        "games": {str(gid): {"unlocked": 4, "total": 4}}}


def test_a_stale_list_is_still_the_users_list(tmp_path):
    """An old cache + no network must show the list the user already has.

    The whole point of caching the list is that "once it has been fetched ONCE
    the names, descriptions and pictures live on the user's disk and the
    checklist works with the network unplugged" (docs/playtime.md) — that is
    the entire answer for a CD copy. The route asked for a list no older than
    24 hours and, when the refetch came back empty, reported "Connect Steam in
    Settings" and dropped a perfectly good list. Found by opening a real game
    on a copy of a real library: the wall said 30 of 41, the game page said
    connect Steam.
    """
    from app.server import create_app
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a, **k: {}   # offline
    conn = db.connect(app.config["DB_PATH"])
    conn.execute("INSERT INTO games (title, sort_title, provider,"
                 " provider_game_id, added_at, updated_at) VALUES"
                 " ('Disc', 'disc', 'steam', '620', '2026-01-01', '2026-01-01')")
    gid = conn.execute("SELECT id FROM games").fetchone()["id"]
    conn.execute("INSERT INTO achievements_cache (game_id, json, fetched_at)"
                 " VALUES (?, ?, '2020-01-01T00:00:00+00:00')",   # ancient
                 (gid, json.dumps(items(("A", False), ("B", False)))))
    achievements.record_unlocks(conn, gid, ["A"], "manual")
    conn.close()

    got = app.test_client().get(f"/api/games/{gid}/achievements").get_json()
    assert got["total"] == 2, got
    assert got["unlocked"] == 1, "the hand tick survives an offline refetch"
    assert not got.get("reason")


def items(*pairs):
    return {"total": len(pairs), "unlocked": sum(1 for _, u in pairs if u),
            "items": [{"api_name": n, "unlocked": u} for n, u in pairs]}


def test_progress_counts_the_hand_ticked_ones_too(tmp_path):
    """A CD copy's progress comes from the unlocks table, not the snapshot.

    r10-cd-shape: a game with no store behind it gets the percentage and the
    bar too. Its Steam snapshot says 0 unlocked — every tick the user made is a
    row in achievement_unlocks, and reading only the snapshot reported a
    hand-ticked disc game as 0%.
    """
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "Disc", str(tmp_path / "d.exe"))
    gid = games_repo.list_games(conn)[0]["id"]
    achievements.set_cached(conn, gid, items(("A", False), ("B", False),
                                             ("C", False), ("D", False)))
    achievements.record_unlocks(conn, gid, ["A", "C"], "manual")
    assert achievements.progress_by_game(conn) == {gid: {"unlocked": 2,
                                                         "total": 4}}
    assert achievements.cached_percentages(conn) == {gid: 50}
    conn.close()


def test_progress_never_double_counts_and_never_exceeds_the_list(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "G", str(tmp_path / "g.exe"))
    gid = games_repo.list_games(conn)[0]["id"]
    achievements.set_cached(conn, gid, items(("A", True), ("B", False)))
    # the poller records every unlocked one, so A is in BOTH places; and a
    # stale row for an achievement the game has since dropped must not push
    # the count past the list's length
    achievements.record_unlocks(conn, gid, ["A", "GONE"], "steam")
    assert achievements.progress_by_game(conn) == {gid: {"unlocked": 1,
                                                         "total": 2}}
    conn.close()


def test_progress_ignores_orbits_own_achievements(tmp_path):
    """game_id 0 is orbit's own row — it is about the library, not a game, and
    it has no cached list, so it must never appear as a game's progress."""
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    achievements.record_unlocks(conn, 0, ["first_hour"], "orbit")
    assert achievements.progress_by_game(conn) == {}
    conn.close()


# ---------------------------------------------------------- the unlocks table

def test_migration_25_adds_the_unlocks_table(tmp_path):
    conn = db.connect(tmp_path / "l.db")
    assert db.migrate(conn) >= 25
    cols = {r["name"] for r in conn.execute(
        "PRAGMA table_info(achievement_unlocks)")}
    assert cols == {"game_id", "api_name", "source", "unlocked_at"}
    # the PK IS the uniqueness constraint: a re-poll cannot double-record, and
    # a manual tick cannot duplicate a Steam unlock
    conn.execute("INSERT INTO achievement_unlocks VALUES (1,'A','steam','x')")
    conn.execute("INSERT OR IGNORE INTO achievement_unlocks"
                 " VALUES (1,'A','manual','y')")
    assert conn.execute(
        "SELECT COUNT(*) c FROM achievement_unlocks").fetchone()["c"] == 1
    conn.close()


# ------------------------------------------------------- the snapshot diff

def snap(*pairs):
    return {"items": [{"api_name": n, "unlocked": u} for n, u in pairs]}


def test_newly_unlocked_reports_only_the_new_ones():
    assert achievements.newly_unlocked(
        snap(("A", True), ("B", False)),
        snap(("A", True), ("B", True))) == ["B"]


def test_no_previous_snapshot_is_never_a_flood():
    """First sight of a game must not toast an entire back-catalogue."""
    assert achievements.newly_unlocked(None, snap(("A", True), ("B", True))) == []
    assert achievements.newly_unlocked({}, snap(("A", True))) == []


def test_still_locked_and_still_unlocked_are_not_events():
    same = snap(("A", True), ("B", False))
    assert achievements.newly_unlocked(same, same) == []


def test_an_achievement_that_vanishes_from_the_schema_is_not_an_event():
    assert achievements.newly_unlocked(
        snap(("A", True), ("B", False)), snap(("A", True))) == []


def test_an_achievement_that_appears_already_unlocked_counts_once():
    assert achievements.newly_unlocked(
        snap(("A", True)), snap(("A", True), ("NEW", True))) == ["NEW"]


# ------------------------------------------------------- storing an unlock

def test_record_unlocks_is_idempotent_and_reports_only_what_it_wrote(tmp_path):
    conn = db.connect(tmp_path / "l.db")
    db.migrate(conn)
    assert achievements.record_unlocks(conn, 7, ["A", "B"], "steam") == ["A", "B"]
    assert achievements.record_unlocks(conn, 7, ["A", "C"], "steam") == ["C"]
    got = achievements.unlocks_for(conn, 7)
    assert set(got) == {"A", "B", "C"}
    assert got["A"]["source"] == "steam" and got["A"]["unlocked_at"]
    conn.close()


def test_a_manual_tick_can_be_taken_back(tmp_path):
    conn = db.connect(tmp_path / "l.db")
    db.migrate(conn)
    achievements.record_unlocks(conn, 7, ["A"], "manual")
    assert achievements.forget_unlock(conn, 7, "A") is True
    assert achievements.unlocks_for(conn, 7) == {}
    assert achievements.forget_unlock(conn, 7, "A") is False
    conn.close()


def test_the_icon_cache_reuses_a_file_it_already_has(tmp_path):
    calls = []

    def opener(url):
        calls.append(url)

        class R:
            def read(self):
                return b"\x89PNG\r\n\x1a\n-ish"
        return R()

    rel = achievements.cache_icon(tmp_path, 7, "A", "https://x/a.jpg",
                                  opener=opener)
    assert (tmp_path / rel).read_bytes() == b"\x89PNG\r\n\x1a\n-ish"
    again = achievements.cache_icon(tmp_path, 7, "A", "https://x/a.jpg",
                                    opener=opener)
    assert again == rel and len(calls) == 1, "a cached icon must not refetch"


def test_the_icon_cache_is_failsoft(tmp_path):
    def boom(url):
        raise OSError("offline")
    assert achievements.cache_icon(tmp_path, 7, "A", "https://x/a.jpg",
                                   opener=boom) is None


# --- rarity: "how many other players have this" (round 13) -----------------

GLOBAL = {"achievementpercentages": {"achievements": [
    {"name": "ACH1", "percent": "74.1"},
    {"name": "ACH2", "percent": "9.9"},
    {"name": "JUNK", "percent": "not a number"},
]}}


def test_percentages_arrive_as_strings_and_are_stored_as_numbers():
    """Steam sends `"74.1"`, not `74.1`. Kept as text it sorts and compares
    wrong ("9.9" > "74.1") while looking perfectly correct on screen, so the
    conversion happens once, here. A row that cannot be read is skipped rather
    than stored as text."""
    got = achievements.parse_global_percentages(GLOBAL)
    assert got == {"ACH1": 74.1, "ACH2": 9.9}
    assert all(isinstance(v, float) for v in got.values())
    assert got["ACH1"] > got["ACH2"], "compared as numbers, not as strings"


def test_percentages_survive_every_shape_of_nonsense():
    for junk in ({}, None, {"achievementpercentages": None},
                 {"achievementpercentages": {"achievements": None}},
                 {"achievementpercentages": {"achievements": [{}]}}):
        assert achievements.parse_global_percentages(junk) == {}


def test_rarity_is_failsoft_and_needs_no_key():
    """No API key and no steamid — the endpoint is open, which is what makes
    this work for a GOG or disc copy. A failure is a missing line on the hover
    card, never an error and never an empty row."""
    def boom(url):
        raise OSError("down")
    assert achievements.fetch_rarity(620, opener=boom) == {}
    assert achievements.fetch_rarity(None, opener=boom) == {}

    class R:
        def read(self):
            return json.dumps(GLOBAL).encode()
    seen = []

    def spy(url):
        seen.append(url)
        return R()
    assert achievements.fetch_rarity(620, opener=spy)["ACH1"] == 74.1
    assert "key=" not in seen[0] and "steamid=" not in seen[0], seen


def test_rarity_joins_the_list_on_api_name():
    r = achievements.parse_achievements(SCHEMA, PLAYER, {"ACH1": 74.1})
    assert r["items"][0]["rarity"] == 74.1
    # absent means ABSENT: no key at all, so the card drops the line rather
    # than printing "0% of players have this", which reads as a real number.
    assert "rarity" not in r["items"][1]


def test_a_rarity_outage_never_costs_the_user_the_list():
    responses = iter([SCHEMA, PLAYER])

    class R:
        def __init__(self, d):
            self._d = d

        def read(self):
            return json.dumps(self._d).encode()

    def opener(url):
        if "GetGlobalAchievementPercentages" in url:
            raise OSError("rarity is down")
        return R(next(responses))
    got = achievements.fetch_achievements(620, "k", "s", opener=opener)
    assert got["total"] == 2 and "rarity" not in got["items"][0]


# --- the snapshot shape that silently broke every join --------------------

OLD_SHAPE = {"total": 2, "unlocked": 1, "items": [
    {"name": "First Blood", "desc": "Win once", "unlocked": True},
    {"name": "Veteran", "desc": "Win 100", "unlocked": False},
]}


def test_a_snapshot_without_api_names_is_refetched_not_served(tmp_path):
    """`api_name` is what EVERY join keys on — the stored unlocks, the hand
    tick, and now the rarity percentages. A snapshot from before that field
    existed renders a list on which nothing can show as unlocked and no tile
    can be ticked, and it does it silently.

    Measured on a real library: nearly every cached list was that shape.
    Returning None re-fetches once and the row heals.
    """
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "G", str(tmp_path / "g.exe"))
    gid = games_repo.list_games(conn)[0]["id"]
    achievements.set_cached(conn, gid, OLD_SHAPE)
    assert achievements.get_cached(conn, gid) is None
    # …but the last-resort fallback still hands it over: a list the user has
    # beats no list at all when the refresh fails (round 11's ruling).
    assert achievements.get_cached(conn, gid, joinable=False) == OLD_SHAPE
    conn.close()


def test_an_old_shaped_cache_heals_on_the_next_page_open(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a, **k: (
        achievements.parse_achievements(SCHEMA, PLAYER, {"ACH1": 74.1}))
    conn = db.connect(app.config["DB_PATH"])
    conn.execute("INSERT INTO games (title, sort_title, provider,"
                 " provider_game_id, added_at, updated_at) VALUES"
                 " ('G', 'g', 'steam', '620', '2026-01-01', '2026-01-01')")
    gid = conn.execute("SELECT id FROM games").fetchone()["id"]
    conn.execute("INSERT INTO achievements_cache (game_id, json, fetched_at)"
                 " VALUES (?, ?, ?)",
                 (gid, json.dumps(OLD_SHAPE),
                  __import__("datetime").datetime.now(
                      __import__("datetime").timezone.utc).isoformat()))
    conn.commit()
    conn.close()

    got = app.test_client().get(f"/api/games/{gid}/achievements").get_json()
    assert [i["api_name"] for i in got["items"]] == ["ACH1", "ACH2"], got
    assert got["items"][0]["rarity"] == 74.1


def test_a_snapshot_from_before_rarity_refetches_itself(tmp_path):
    """The shape check is a VERSION, not a list of fields (round 14).

    Round 13 shipped `api_name` and checked for that field by name. Round 14
    shipped `rarity` — and a list cached hours earlier had `api_name` but no
    percentages, so the field-by-name check passed, the 24-hour window kept
    serving it, and "N% of players have this" showed on exactly one game.
    It was reported as "No % on Achievement".

    A per-field check has to be rewritten for the next field. The version is
    written once and every stored row re-fetches itself when it moves.
    """
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "G", str(tmp_path / "g.exe"))
    gid = games_repo.list_games(conn)[0]["id"]

    v2_shaped = {"total": 1, "unlocked": 0, "items": [
        {"api_name": "ACH1", "name": "First", "desc": "d", "unlocked": False}]}
    achievements.set_cached(conn, gid, v2_shaped)
    assert achievements.get_cached(conn, gid) is None, (
        "a snapshot with api_name but no rarity must still be refetched")
    assert achievements.get_cached(conn, gid, joinable=False) == v2_shaped

    fresh = achievements.parse_achievements(SCHEMA, PLAYER, {"ACH1": 74.1})
    assert fresh["v"] == achievements.CACHE_VERSION
    achievements.set_cached(conn, gid, fresh)
    assert achievements.get_cached(conn, gid) is not None, "today's shape stays"
    conn.close()
