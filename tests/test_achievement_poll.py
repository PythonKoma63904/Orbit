"""The Steam poller: unlocks while you play, without a storefront overlay.

Everything is injected — the active-game set, the fetcher, the clock — so none
of this touches the network or a thread.
"""
import time

from app import achievement_poll, achievements, db as _db, notices
from app.db import games_repo as _gr
from app.providers.base import DetectedGame


def _library(tmp_path):
    conn = _db.connect(tmp_path / "l.db")
    _db.migrate(conn)
    _gr.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\X")])
    return conn, _gr.list_games(conn)[0]["id"]


def snap(*pairs):
    """What the fetcher hands back — including the shape stamp it really
    carries. `parse_achievements` stamps `v` so a stored snapshot can be told
    apart from one written by an older orbit; a fixture without it is not a
    payload this app can produce, and pretending otherwise hid the fact that
    the poller reads the same versioned cache the game page does."""
    return {"v": achievements.CACHE_VERSION,
            "total": len(pairs), "unlocked": sum(1 for _, u in pairs if u),
            "items": [{"api_name": n, "name": n, "desc": "", "icon": "",
                       "unlocked": u, "unlocked_at": None} for n, u in pairs]}


def _fresh(conn):
    """A factory of NEW connections to the same file: `poll_once` closes the one
    it opens, so it may not be handed the test's own."""
    path = conn.execute("PRAGMA database_list").fetchone()["file"]
    return lambda: _db.connect(path)


def _poller(conn, active, fetcher, **kw):
    return achievement_poll.AchievementPoller(
        conn_factory=_fresh(conn), active_ids=lambda: active,
        fetcher=fetcher, creds=lambda: {"api_key": "k", "steam_id": "s"}, **kw)


def test_nothing_runs_when_no_game_is_running(tmp_path):
    conn, gid = _library(tmp_path)
    calls = []
    p = _poller(conn, [], lambda *a: calls.append(a) or snap())
    assert p.poll_once() == {}
    assert calls == [], "the poller must not touch the network while idle"
    conn.close()


def test_the_first_poll_learns_the_state_without_toasting_it(tmp_path):
    """A back-catalogue is not tonight's news."""
    conn, gid = _library(tmp_path)
    p = _poller(conn, [gid], lambda *a: snap(("A", True), ("B", False)))
    assert p.poll_once() == {}
    assert notices.unseen(conn) == []
    assert set(achievements.unlocks_for(conn, gid)) == {"A"}, (
        "it should still be RECORDED — just not announced")
    conn.close()


def test_an_unlock_while_playing_becomes_one_notice(tmp_path):
    conn, gid = _library(tmp_path)
    state = [snap(("A", True), ("B", False))]
    p = _poller(conn, [gid], lambda *a: state[0])
    p.poll_once()                                   # learn
    state[0] = snap(("A", True), ("B", True))       # the player unlocks B
    assert p.poll_once() == {gid: ["B"]}
    feed = notices.unseen(conn)
    assert len(feed) == 1 and feed[0]["kind"] == "achievement"
    assert feed[0]["ref"] == f"{gid}:B"
    conn.close()


def test_polling_again_with_no_change_is_silent(tmp_path):
    conn, gid = _library(tmp_path)
    state = [snap(("A", False))]
    p = _poller(conn, [gid], lambda *a: state[0])
    p.poll_once()
    state[0] = snap(("A", True))
    p.poll_once()
    n_before = len(notices.unseen(conn))
    assert p.poll_once() == {}
    assert len(notices.unseen(conn)) == n_before, "no second toast, ever"
    conn.close()


def test_a_game_that_stopped_gets_one_last_poll(tmp_path):
    """The unlock you earn in the final minute still counts."""
    conn, gid = _library(tmp_path)
    state = [snap(("A", False))]
    active = [gid]
    p = _poller(conn, active, lambda *a: state[0])
    p.poll_once()
    state[0] = snap(("A", True))
    active.clear()                                   # the player quit the game
    assert p.poll_once() == {gid: ["A"]}
    assert p.poll_once() == {}, "and only one last poll, not forever"
    conn.close()


def test_a_failing_fetch_backs_off_and_never_raises(tmp_path):
    conn, gid = _library(tmp_path)
    calls = []

    def boom(*a):
        calls.append(a)
        raise OSError("steam is down")

    p = _poller(conn, [gid], boom, backoff_polls=2)
    assert p.poll_once() == {}
    assert len(calls) == 1
    p.poll_once()
    p.poll_once()
    assert len(calls) == 1, "a failed poll must back off, not hammer"
    p.poll_once()
    assert len(calls) == 2, "and must recover afterwards"
    conn.close()


def test_a_private_profile_is_not_an_error_and_not_a_wipe(tmp_path):
    """An empty answer must never look like 'the player locked everything
    again'."""
    conn, gid = _library(tmp_path)
    state = [snap(("A", True))]
    p = _poller(conn, [gid], lambda *a: state[0])
    p.poll_once()
    state[0] = {}
    assert p.poll_once() == {}
    assert set(achievements.unlocks_for(conn, gid)) == {"A"}
    conn.close()


# ----------------------------------------------- the local cache as a source
# The Steam client writes every unlock to <steam>\appcache\stats. Reading
# it needs no API key and works with a private profile — so it is tried FIRST,
# with the Web API as the fallback. It is a second SOURCE for this poller, not
# a second poller: everything downstream (the unlocks table, notices' unique
# key, the "no previous state means no events" rule) is reused as-is.

def _local_poller(conn, active, fetcher, local, creds=None, **kw):
    return achievement_poll.AchievementPoller(
        conn_factory=_fresh(conn), active_ids=lambda: active, fetcher=fetcher,
        creds=lambda: creds if creds is not None
        else {"api_key": "k", "steam_id": "s"},
        local_reader=local, **kw)


def test_the_local_cache_answers_and_the_web_api_is_not_called(tmp_path):
    conn, gid = _library(tmp_path)
    web = []
    p = _local_poller(conn, [gid], lambda *a: web.append(a) or snap(),
                      lambda appid: {"A": 1600012345})
    p.poll_once()
    assert web == [], "the disk answered — do not ask the network as well"
    got = achievements.unlocks_for(conn, gid)
    assert set(got) == {"A"}
    assert got["A"]["source"] == "steam_local"
    assert got["A"]["unlocked_at"].startswith("2020-09-13"), (
        "the file carries the REAL unlock time; storing 'now' would date a "
        "2020 achievement to tonight")
    conn.close()


def test_the_first_local_read_is_learnt_not_announced(tmp_path):
    """Same rule as the Web API path: a back-catalogue is not tonight's
    news. Hundreds of unlocks off the disk would otherwise be hundreds of
    toasts."""
    conn, gid = _library(tmp_path)
    p = _local_poller(conn, [gid], lambda *a: snap(),
                      lambda appid: {"A": 1600012345, "B": 1600014655})
    assert p.poll_once() == {}
    assert notices.unseen(conn) == []
    assert set(achievements.unlocks_for(conn, gid)) == {"A", "B"}
    conn.close()


def test_a_new_local_unlock_toasts_once(tmp_path):
    conn, gid = _library(tmp_path)
    times = {"A": 1600012345}
    p = _local_poller(conn, [gid], lambda *a: snap(), lambda appid: times)
    p.poll_once()                                  # learns A, says nothing
    times["B"] = int(time.time())          # earned just now, not in 2023
    assert p.poll_once() == {gid: ["B"]}
    assert len(notices.unseen(conn)) == 1
    assert p.poll_once() == {}, "and never again"
    conn.close()


def test_no_api_key_is_fine_when_the_disk_can_answer(tmp_path):
    """The whole point of the local cache: no key, and a private profile is
    irrelevant."""
    conn, gid = _library(tmp_path)
    web = []
    p = _local_poller(conn, [gid], lambda *a: web.append(a) or snap(),
                      lambda appid: {"A": 1}, creds={})
    p.poll_once()
    assert set(achievements.unlocks_for(conn, gid)) == {"A"}
    assert web == []
    conn.close()


def test_an_unreadable_local_file_falls_back_to_the_web_api(tmp_path):
    conn, gid = _library(tmp_path)
    p = _local_poller(conn, [gid], lambda *a: snap(("A", True)),
                      lambda appid: {})
    p.poll_once()
    assert set(achievements.unlocks_for(conn, gid)) == {"A"}
    assert achievements.unlocks_for(conn, gid)["A"]["source"] == "steam"
    conn.close()


def test_the_local_file_going_away_never_removes_an_unlock(tmp_path):
    """"A missing or unparseable file means 'no news', not 'the player
    re-locked everything'". With no key either, there is nothing to fall back
    to and the stored unlocks must simply stand."""
    conn, gid = _library(tmp_path)
    times = {"A": 1600012345}
    p = _local_poller(conn, [gid], lambda *a: snap(), lambda appid: times,
                      creds={})
    p.poll_once()
    times.clear()
    assert p.poll_once() == {}
    assert set(achievements.unlocks_for(conn, gid)) == {"A"}
    conn.close()


def test_a_local_reader_that_throws_never_takes_the_thread_with_it(tmp_path):
    conn, gid = _library(tmp_path)

    def boom(appid):
        raise OSError("the disk went away")

    p = _local_poller(conn, [gid], lambda *a: snap(("A", True)), boom)
    assert p.poll_once() == {}
    conn.close()
