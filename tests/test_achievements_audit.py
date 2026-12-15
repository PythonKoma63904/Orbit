"""The metadata audit (2026-11): achievements.

A-1  the "hundred hours" badge and the Stats deck must count the same hours
A-2  icons are cached on disk, so the offline checklist keeps its pictures
A-3  a toast is for an unlock that happened THIS session, judged by its own time
A-4  a failed fetch is not an empty one
A-5  one corrupt cache row stalls nothing
A-6  the poller's bookkeeping: a leaving game's last poll, real unlock times,
     and closing the connection it opens
A-7  a game orbit has learnt unlocks for gets its list, so it reaches the wall

Fakes only: no Steam, no network, no thread.
"""
import json
import logging
import sqlite3
import time

import pytest

from app import achievement_poll, achievements, db, notices
from app import orbit_achievements as oa
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"
HTML = b"<html>Just a moment...</html>"
NOW = 1_800_000_000          # an arbitrary "now" for the injected clock


# ------------------------------------------------------------------- helpers

def _snap(*pairs, when=None):
    """What the fetcher hands back. `when` is the unix second each UNLOCKED
    item carries (Steam's `unlocktime`); None when the fixture has no clock."""
    return {"v": achievements.CACHE_VERSION,
            "total": len(pairs), "unlocked": sum(1 for _, u in pairs if u),
            "items": [{"api_name": n, "name": n, "desc": "", "icon": "",
                       "unlocked": u,
                       "unlocked_at": (when.get(n) if when and u else None)}
                      for n, u in pairs]}


def _lib(tmp_path):
    path = tmp_path / "l.db"
    conn = db.connect(path)
    db.migrate(conn)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    return conn, games_repo.list_games(conn)[0]["id"], path


def _poller(path, active, fetcher, local=None, creds=None, **kw):
    """A poller whose connections are FRESH each call — `poll_once` closes the
    one it opens, so a fixture that handed it the test's own connection would be
    handing it something to close under the test."""
    kw.setdefault("clock", lambda: NOW)
    return achievement_poll.AchievementPoller(
        conn_factory=lambda: db.connect(path), active_ids=lambda: active,
        fetcher=fetcher,
        creds=lambda: creds if creds is not None else {"api_key": "k", "steam_id": "s"},
        local_reader=local, **kw)


def _opener(body=PNG, log=None):
    def opener(url):
        if log is not None:
            log.append(url)

        class R:
            def read(self):
                return body
        return R()
    return opener


# ======================================================================== A-1

def _games_with_hours(tmp_path, rows):
    conn = db.connect(tmp_path / "l.db")
    db.migrate(conn)
    for n, (total, account, hidden) in enumerate(rows):
        games_repo.add_manual_game(conn, f"G{n}", str(tmp_path / f"g{n}.exe"))
    for n, (total, account, hidden) in enumerate(rows, start=1):
        conn.execute("UPDATE games SET total_playtime_secs = ?,"
                     " account_playtime_secs = ?, hidden = ? WHERE id = ?",
                     (total, account, hidden, n))
    conn.commit()
    return conn


def test_the_hundred_hours_badge_counts_what_steam_says_the_user_played(tmp_path):
    """The badge summed `play_sessions` only — a few dozen hours on a real
    library — while the Stats deck's total, which counts the hours Steam reports
    for games never launched through orbit, said thousands. One question, two
    answers, and the badge stayed locked."""
    h = 3600
    conn = _games_with_hours(tmp_path, [(0, 120 * h, 0)])      # all of it Steam's
    facts = oa.gather_facts(conn)
    assert facts["playtime_secs"] == 120 * h
    assert "hundred_hours" in oa.evaluate(facts)
    conn.close()


def test_the_badge_and_the_stats_deck_agree_on_total_hours(tmp_path):
    h = 3600
    conn = _games_with_hours(tmp_path, [
        (50 * h, 80 * h, 0),     # both: ADDED together (the sum), 130 h
        (30 * h, 0, 0),          # only what orbit watched
        (0, 900 * h, 0),         # only what the account says
        (10 * h, 5 * h, 1)])     # a hidden game: still hours the user played (15 h)
    deck = games_repo.compute_stats(conn)["totals"]["playtime_secs"]
    assert oa.gather_facts(conn)["playtime_secs"] == deck == (130 + 30 + 900 + 15) * h
    conn.close()


# ======================================================================== A-2

def test_an_icon_is_cached_under_a_name_that_says_which_picture_it_is(tmp_path):
    """Steam gives an achievement TWO pictures — colour once unlocked, grey
    before. Both used to want `<api_name>.jpg`, so once the grey one was on disk
    the colour one was "already there" and the tile stayed grey after the
    unlock."""
    grey = achievements.cache_icon(tmp_path, 7, "ACH", "https://cdn/x/grey.jpg",
                                   opener=_opener(PNG + b"grey"))
    colour = achievements.cache_icon(tmp_path, 7, "ACH", "https://cdn/x/colour.jpg",
                                     opener=_opener(PNG + b"colour"))
    assert grey != colour
    assert (tmp_path / grey).read_bytes().endswith(b"grey")
    assert (tmp_path / colour).read_bytes().endswith(b"colour")


def test_an_icon_that_is_not_a_picture_is_not_cached(tmp_path):
    for body in (HTML, b""):
        assert achievements.cache_icon(tmp_path, 7, "A", "https://cdn/a.jpg",
                                       opener=_opener(body)) is None
    assert not (tmp_path / "achievements").exists() or not [
        p for p in (tmp_path / "achievements").rglob("*") if p.is_file()]


def test_a_broken_icon_on_disk_is_fetched_again(tmp_path):
    rel = achievements.cache_icon(tmp_path, 7, "A", "https://cdn/a.jpg",
                                  opener=_opener(PNG))
    (tmp_path / rel).write_bytes(HTML)
    calls = []
    assert achievements.cache_icon(tmp_path, 7, "A", "https://cdn/a.jpg",
                                   opener=_opener(PNG, calls)) == rel
    assert calls == ["https://cdn/a.jpg"]
    assert (tmp_path / rel).read_bytes() == PNG


def test_localise_icons_points_at_the_files_that_are_on_disk(tmp_path):
    data = {"total": 4, "unlocked": 0, "items": [
        {"api_name": "A", "icon": "https://cdn/a.jpg"},
        {"api_name": "B", "icon": "https://cdn/b.jpg"},
        {"api_name": "C", "icon": ""},
        {"api_name": "D"}]}
    rel = achievements.cache_icon(tmp_path, 7, "A", "https://cdn/a.jpg", opener=_opener())
    out, missing = achievements.localise_icons(tmp_path, 7, data)
    assert out["items"][0]["icon"] == f"/media/{rel}"
    assert out["items"][1]["icon"] == "https://cdn/b.jpg", "not cached yet: still the link"
    assert out["items"][2]["icon"] == "" and "icon" not in out["items"][3]
    assert missing == [("B", "https://cdn/b.jpg")], "what the poller still has to fetch"
    assert data["items"][0]["icon"] == "https://cdn/a.jpg", "the snapshot is not touched"


def test_cache_icons_saves_what_is_missing_and_gives_up_when_offline(tmp_path):
    pairs = [(f"A{n}", f"https://cdn/{n}.jpg") for n in range(10)]
    calls = []
    assert achievements.cache_icons(tmp_path, 7, pairs[:4], opener=_opener(PNG, calls)) == 4
    assert achievements.cache_icons(tmp_path, 7, pairs[:4], opener=_opener(PNG, calls)) == 0
    assert len(calls) == 4, "an icon already on disk is not fetched again"

    def offline(url):
        calls.append(url)
        raise OSError("unplugged")
    before = len(calls)
    assert achievements.cache_icons(tmp_path, 8, pairs, opener=offline) == 0
    assert len(calls) - before == 3, "three misses in a row means offline: stop"


def test_cache_icons_stops_at_its_time_budget(tmp_path):
    t = [0.0]

    def slow(url):
        t[0] += 2.0
        return _opener()(url)
    pairs = [(f"A{n}", f"https://cdn/{n}.jpg") for n in range(10)]
    got = achievements.cache_icons(tmp_path, 7, pairs, opener=slow,
                                   budget=5.0, clock=lambda: t[0])
    assert 2 <= got <= 4, "a hung CDN must not hold a thread for 10 x its timeout"


def test_the_poller_fetches_the_icons_it_is_asked_for_off_the_request_path(tmp_path):
    """The request that opens a game page must never wait on a CDN (a 641-icon
    game would hang it for a minute). It tells the poller's own thread, which
    drains the list between polls; nothing here starts a thread or a socket."""
    _conn, _gid, path = _lib(tmp_path)
    p = _poller(path, [], lambda *a: {})
    log = []
    p.icon_opener = _opener(PNG, log)
    media = tmp_path / "media"
    p.want_icons(media, 7, [("A", "https://cdn/a.jpg"), ("B", "https://cdn/b.jpg")])
    p.want_icons(media, 7, [("A", "https://cdn/a.jpg")])        # asked again: once
    assert p.drain_icons() == 2
    assert sorted(log) == ["https://cdn/a.jpg", "https://cdn/b.jpg"]
    assert p.drain_icons() == 0, "nothing left to do"
    out, missing = achievements.localise_icons(
        media, 7, {"items": [{"api_name": "A", "icon": "https://cdn/a.jpg"}]})
    assert out["items"][0]["icon"].startswith("/media/achievements/7/") and not missing


def test_a_poller_that_cannot_reach_the_cdn_still_does_not_raise(tmp_path):
    _conn, _gid, path = _lib(tmp_path)
    p = _poller(path, [], lambda *a: {})

    def boom(url):
        raise OSError("unplugged")
    p.icon_opener = boom
    p.want_icons(tmp_path / "media", 7, [("A", "https://cdn/a.jpg")])
    assert p.drain_icons() == 0


def _api_snapshot():
    return {"total": 2, "unlocked": 0, "items": [
        {"api_name": "ACH1", "name": "First Blood", "desc": "Win once",
         "icon": "https://cdn/i1.jpg", "unlocked": False, "unlocked_at": None},
        {"api_name": "ACH2", "name": "Veteran", "desc": "Win 100",
         "icon": "https://cdn/i2.jpg", "unlocked": False, "unlocked_at": None}]}


def _steam_game(app):
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    gid = games_repo.list_games(conn)[0]["id"]
    conn.close()
    return gid


def test_the_checklist_keeps_its_pictures_with_the_network_unplugged(tmp_path):
    """The whole point of caching CD games' lists: fetched once, the names,
    descriptions AND PICTURES live on the user's disk. `cache_icon` existed for
    exactly this and had no caller, so offline the checklist was a wall of
    broken images (no `media/achievements/` folder existed in a real data dir
    at all)."""
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a: _api_snapshot()
    gid = _steam_game(app)
    c = app.test_client()

    first = c.get(f"/api/games/{gid}/achievements").get_json()
    assert [i["icon"] for i in first["items"]] == ["https://cdn/i1.jpg",
                                                   "https://cdn/i2.jpg"], (
        "online and not cached yet: the link itself, nobody waits on the CDN")

    poller = app.config["ACHIEVEMENT_POLLER"]       # in the app, its thread does this
    poller.icon_opener = _opener(PNG + b"icon")
    assert poller.drain_icons() == 2

    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a: {}          # unplug
    conn = db.connect(app.config["DB_PATH"])
    conn.execute("UPDATE achievements_cache SET fetched_at = '2020-01-01T00:00:00+00:00'")
    conn.commit()
    conn.close()
    offline = c.get(f"/api/games/{gid}/achievements").get_json()
    assert offline["total"] == 2
    for item in offline["items"]:
        assert item["icon"].startswith("/media/achievements/"), item["icon"]
        served = c.get(item["icon"])
        assert served.status_code == 200 and served.data == PNG + b"icon"


def test_a_list_whose_icons_are_all_on_disk_asks_for_nothing(tmp_path):
    app = create_app(tmp_path)
    app.config["ACHIEVEMENTS_FETCHER"] = lambda *a: _api_snapshot()
    gid = _steam_game(app)
    asked = []

    class Poller:
        def want_icons(self, media, game_id, pairs):
            asked.append((game_id, pairs))
    app.config["ACHIEVEMENT_POLLER"] = Poller()
    c = app.test_client()
    c.get(f"/api/games/{gid}/achievements")
    assert asked == [(gid, [("ACH1", "https://cdn/i1.jpg"), ("ACH2", "https://cdn/i2.jpg")])]
    for n, url in (("ACH1", "https://cdn/i1.jpg"), ("ACH2", "https://cdn/i2.jpg")):
        achievements.cache_icon(tmp_path / "media", gid, n, url, opener=_opener())
    asked.clear()
    c.get(f"/api/games/{gid}/achievements")
    assert asked == [], "nothing missing, so nothing to ask for"


# ======================================================================== A-3

def test_the_first_unlock_in_a_new_game_is_announced(tmp_path):
    """A game with no recorded unlocks was treated as a BACK CATALOGUE, so the
    first achievement earned in it was learnt in silence."""
    conn, gid, path = _lib(tmp_path)
    times = {}
    p = _poller(path, [gid], lambda *a: _snap(), local=lambda appid: dict(times))
    assert p.poll_once() == {}
    times["FIRST_BLOOD"] = NOW + 5                      # earned just now
    assert p.poll_once() == {gid: ["FIRST_BLOOD"]}
    assert len(notices.unseen(conn)) == 1


def test_an_old_unlock_that_syncs_in_from_another_pc_is_learnt_not_announced(tmp_path):
    """Steam Cloud merges another machine's progress into the file: an
    achievement from 2023 appears, is NEW to orbit, and used to be toasted as if
    it had just been earned."""
    conn, gid, path = _lib(tmp_path)
    times = {"X": NOW - 90_000_000}
    p = _poller(path, [gid], lambda *a: _snap(), local=lambda appid: dict(times))
    p.poll_once()
    times["EARNED_ON_THE_LAPTOP"] = 1_700_000_000       # years ago
    assert p.poll_once() == {}
    assert notices.unseen(conn) == []
    assert "EARNED_ON_THE_LAPTOP" in achievements.unlocks_for(conn, gid), (
        "it is still RECORDED — just not news")


def test_a_back_catalogue_read_for_the_first_time_stays_silent(tmp_path):
    conn, gid, path = _lib(tmp_path)
    p = _poller(path, [gid], lambda *a: _snap(),
                local=lambda appid: {f"A{n}": 1_500_000_000 + n for n in range(50)})
    assert p.poll_once() == {}
    assert notices.unseen(conn) == []
    assert len(achievements.unlocks_for(conn, gid)) == 50


def test_an_unlock_just_before_the_first_poll_still_counts_as_this_session(tmp_path):
    """The poller sees a game up to one poll interval after it started, so the
    window opens that far back."""
    conn, gid, path = _lib(tmp_path)
    times = {}
    p = _poller(path, [gid], lambda *a: _snap(), local=lambda appid: dict(times),
                poll_secs=90)
    p.poll_once()
    times["EARLY"] = NOW - 60                           # inside the first interval
    times["LONG_BEFORE"] = NOW - 3600                   # an hour before
    assert p.poll_once() == {gid: ["EARLY"]}


def test_the_web_path_trusts_a_real_unlock_time_over_the_snapshot_diff(tmp_path):
    conn, gid, path = _lib(tmp_path)
    p = _poller(path, [gid], lambda *a: _snap(
        ("OLD", True), ("NEW", True), ("LOCKED", False),
        when={"OLD": 1_600_000_000, "NEW": NOW + 3}))
    # first sight of the game: no previous snapshot, yet NEW happened this session
    assert p.poll_once() == {gid: ["NEW"]}
    assert notices.unseen(conn)[0]["ref"] == f"{gid}:NEW"


def test_the_web_path_falls_back_to_the_diff_when_there_is_no_time(tmp_path):
    conn, gid, path = _lib(tmp_path)
    state = [_snap(("A", False))]
    p = _poller(path, [gid], lambda *a: state[0])
    p.poll_once()
    state[0] = _snap(("A", True))                       # no `unlocked_at` anywhere
    assert p.poll_once() == {gid: ["A"]}


# ======================================================================== A-4

def test_a_failed_fetch_is_an_error_not_an_empty_answer():
    """The production fetcher swallowed EVERYTHING into `{}`, so the poller's
    backoff was unreachable — its test passed only because its fake raised —
    and the poller asked again at full rate through an outage."""
    def boom(url):
        raise OSError("down")
    with pytest.raises(achievements.AchievementFetchError):
        achievements.fetch_achievements(620, "k", "s", opener=boom)


def test_an_honest_empty_answer_is_still_empty():
    assert achievements.fetch_achievements(620, "", "", opener=lambda u: None) == {}
    assert achievements.fetch_achievements(None, "k", "s", opener=lambda u: None) == {}


def test_a_game_with_no_achievements_is_empty_without_asking_for_progress():
    """Steam answers the PLAYER call for a game with no stats with an HTTP 400.
    That is the game having nothing, not a failure — and asking at all is a
    wasted request."""
    asked = []

    class R:
        def __init__(self, d):
            self._d = d

        def read(self):
            return json.dumps(self._d).encode()

    def opener(url):
        asked.append(url)
        if "GetSchemaForGame" in url:
            return R({"game": {"gameName": "No Achievements"}})
        raise OSError("HTTP Error 400: Bad Request")
    assert achievements.fetch_achievements(620, "k", "s", opener=opener) == {}
    assert len(asked) == 1 and "GetSchemaForGame" in asked[0]


def test_the_poller_really_backs_off_when_the_real_fetcher_fails(tmp_path, caplog):
    conn, gid, path = _lib(tmp_path)
    calls = []

    def boom(url):
        calls.append(url)
        raise OSError("steam is down")

    def fetcher(appid, key, steamid):
        return achievements.fetch_achievements(appid, key, steamid, opener=boom)
    p = _poller(path, [gid], fetcher, backoff_polls=2)
    with caplog.at_level(logging.WARNING):
        assert p.poll_once() == {}
        assert len(calls) == 1
        p.poll_once()
        p.poll_once()
        assert len(calls) == 1, "the backoff is reachable now"
        p.poll_once()
        assert len(calls) == 2
    assert not [r for r in caplog.records if r.exc_info], (
        "an outage is a one-line warning, not a stack trace every few minutes")


def test_the_game_page_falls_back_to_the_stored_list_when_the_fetch_fails(tmp_path, caplog):
    app = create_app(tmp_path)
    gid = _steam_game(app)
    conn = db.connect(app.config["DB_PATH"])
    achievements.set_cached(conn, gid, _snap(("A", False), ("B", True)))
    conn.execute("UPDATE achievements_cache SET fetched_at = '2020-01-01T00:00:00+00:00'")
    conn.commit()
    conn.close()

    def offline(*a):
        raise achievements.AchievementFetchError("offline")
    app.config["ACHIEVEMENTS_FETCHER"] = offline
    with caplog.at_level(logging.WARNING):
        body = app.test_client().get(f"/api/games/{gid}/achievements").get_json()
    assert body["total"] == 2 and body["unlocked"] == 1
    assert not [r for r in caplog.records if r.exc_info], "no traceback for an outage"


# ======================================================================== A-5

def test_a_corrupt_cache_row_is_a_miss_not_a_crash(tmp_path):
    conn, gid, _path = _lib(tmp_path)
    for junk in ("{broken", "[]", "null", '"text"', ""):
        conn.execute("DELETE FROM achievements_cache")
        conn.execute("INSERT INTO achievements_cache (game_id, json, fetched_at)"
                     " VALUES (?, ?, ?)", (gid, junk, "2099-01-01T00:00:00+00:00"))
        conn.commit()
        assert achievements.get_cached(conn, gid) is None, junk
        assert achievements.get_cached(conn, gid, joinable=False) is None, junk


def test_one_corrupt_row_does_not_stall_every_other_game(tmp_path):
    """`get_cached` raised on bad JSON, `poll_once` read that as "Steam is
    failing", backed off for six minutes and — because the loop breaks —
    never reached the game after it."""
    conn, g1, path = _lib(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("9000730", "Other", "C:\\Y")])
    g2 = [g["id"] for g in games_repo.list_games(conn) if g["id"] != g1][0]
    conn.execute("INSERT INTO achievements_cache (game_id, json, fetched_at)"
                 " VALUES (?, '{broken', ?)", (g1, "2099-01-01T00:00:00+00:00"))
    conn.commit()
    p = _poller(path, [g1, g2], lambda *a: _snap(("A", True), when={"A": 1_600_000_000}))
    p.poll_once()
    assert p._skip == 0, "no backoff: nothing failed"
    assert set(achievements.unlocks_for(conn, g2)) == {"A"}, "the next game WAS polled"
    assert achievements.get_cached(conn, g1) is not None, "and the bad row healed"


# ======================================================================== A-6

def test_a_game_that_stopped_is_still_owed_its_last_poll_after_an_earlier_one_fails(tmp_path):
    """`_seen` was reset BEFORE polling, so when an earlier target raised the
    loop broke and the game that had just quit — whose last-minute unlock is the
    one most worth catching — was forgotten for good."""
    conn, g1, path = _lib(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("9000730", "Other", "C:\\Y")])
    g2 = [g["id"] for g in games_repo.list_games(conn) if g["id"] != g1][0]
    active = [g1, g2]
    state = {"620": _snap(("A", False)), "9000730": _snap(("B", False))}
    down = {"on": False}

    def fetcher(appid, key, steamid):
        if down["on"] and appid == "9000730":
            raise OSError("steam down")
        return state[appid]
    p = _poller(path, active, fetcher, backoff_polls=0)
    p.poll_once()                                       # both learnt
    active[:] = [g2]                                    # the first game quits...
    state["620"] = _snap(("A", True))                   # ...with an unlock in its last minute
    down["on"] = True
    p.poll_once()                                       # g2 fails first, the loop breaks
    down["on"] = False
    assert p.poll_once().get(g1) == ["A"], "the last poll was owed, and is paid"
    assert p.poll_once() == {}, "once"


def test_a_web_unlock_is_dated_by_steam_not_by_the_moment_orbit_noticed(tmp_path):
    conn, gid, path = _lib(tmp_path)
    p = _poller(path, [gid], lambda *a: _snap(("A", True), when={"A": 1_616_442_973}))
    p.poll_once()
    assert achievements.unlocks_for(conn, gid)["A"]["unlocked_at"].startswith("2021-03-22")


def test_poll_once_closes_the_connection_it_opens(tmp_path):
    closed = []

    class Tracked(sqlite3.Connection):
        def close(self):
            closed.append(self)
            super().close()

    conn, gid, path = _lib(tmp_path)

    def factory():
        c = sqlite3.connect(str(path), factory=Tracked)
        c.row_factory = sqlite3.Row
        return c
    p = achievement_poll.AchievementPoller(
        conn_factory=factory, active_ids=lambda: [gid], fetcher=lambda *a: _snap(),
        creds=lambda: {"api_key": "k", "steam_id": "s"}, clock=lambda: NOW)
    p.poll_once()
    assert len(closed) == 1, "an unclosed connection per poll, for as long as the game runs"

    def boom(*a):
        raise OSError("down")
    p2 = achievement_poll.AchievementPoller(
        conn_factory=factory, active_ids=lambda: [gid], fetcher=boom,
        creds=lambda: {"api_key": "k", "steam_id": "s"}, clock=lambda: NOW)
    p2.poll_once()
    assert len(closed) == 2, "even when the poll fails"


# ======================================================================== A-7

def _two_games(tmp_path):
    conn, g1, path = _lib(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("9000730", "Other", "C:\\Y")])
    g2 = [g["id"] for g in games_repo.list_games(conn) if g["id"] != g1][0]
    return conn, g1, g2, path


def test_the_sweep_gives_a_game_it_learnt_unlocks_for_its_list(tmp_path):
    """Hundreds of unlock rows from Steam's own cache sat against a few dozen cached lists, and
    `progress_by_game` walks the LISTS — so every game orbit had learnt only
    from the disk was invisible to the Achievements wall and to Stats."""
    conn, g1, g2, path = _two_games(tmp_path)
    fetched = []

    def fetcher(appid, key, steamid):
        fetched.append(appid)
        return _snap(("A", True), ("B", False), when={"A": 1_600_000_000})
    p = _poller(path, [], fetcher, local=lambda appid: {"A": 1_600_000_000})
    assert p.sweep_local() == 2
    assert sorted(fetched) == ["620", "9000730"]
    progress = achievements.progress_by_game(conn)
    assert progress[g1] == {"unlocked": 1, "total": 2}
    assert progress[g2] == {"unlocked": 1, "total": 2}


def test_the_sweep_does_not_refetch_a_list_it_already_has(tmp_path):
    conn, g1, g2, path = _two_games(tmp_path)
    achievements.set_cached(conn, g1, _snap(("A", True)))
    fetched = []

    def fetcher(appid, key, steamid):
        fetched.append(appid)
        return _snap(("A", True))
    p = _poller(path, [], fetcher, local=lambda appid: {"A": 1_600_000_000})
    p.sweep_local()
    assert fetched == ["9000730"]


def test_the_sweep_seeds_nothing_without_a_key_and_asks_nobody(tmp_path):
    conn, g1, g2, path = _two_games(tmp_path)
    fetched = []
    p = _poller(path, [], lambda *a: fetched.append(a) or _snap(("A", True)),
                local=lambda appid: {"A": 1_600_000_000}, creds={})
    assert p.sweep_local() == 2, "the unlocks are still learnt"
    assert fetched == [] and achievements.progress_by_game(conn) == {}


def test_a_failing_fetch_stops_the_seeding_after_three_misses_in_a_row(tmp_path):
    conn, g1, path = _lib(tmp_path)
    for n in range(2, 7):
        games_repo.upsert_detected(conn, "steam",
                                   [DetectedGame(str(700 + n), f"G{n}", "C:\\Y")])
    asked = []

    def fetcher(appid, key, steamid):
        asked.append(appid)
        raise achievements.AchievementFetchError("offline")
    p = _poller(path, [], fetcher, local=lambda appid: {"A": 1_600_000_000})
    assert p.sweep_local() == 6, "learning from the disk never depended on the network"
    assert len(asked) == 3, "offline: stop asking, try again next launch"


def test_seeding_never_announces_anything(tmp_path):
    conn, g1, g2, path = _two_games(tmp_path)
    p = _poller(path, [], lambda *a: _snap(("A", True), when={"A": 1_600_000_000}),
                local=lambda appid: {"A": 1_600_000_000})
    p.sweep_local()
    assert notices.unseen(conn) == []
