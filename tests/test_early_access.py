"""Out of Early Access — the day to come back (migration 0039).

orbit remembers which owned or played Steam games are Early Access (appdetails
genre 70) and notices the day one reaches 1.0: a quiet bell line and a week in
Home's banner. The rules these pin:

  * only a reply that carries Steam's genre list can move the flag — and a
    FAILED check (a raise, junk, a reply for another appid) writes nothing at
    all, not even the time, so it is retried and can never read as "left";
  * an Early Access game is asked again once a day, a released one never, and
    a never-answered one in batches (Steam's ~200-per-5-minutes budget);
  * nothing is held open across a request (the scan cycle shares this file
    with the playtime watcher), and the scan's wait-out-the-game runs before
    every request.
"""
from datetime import datetime, timedelta, timezone

import pytest

from app import db, early_access, notices
from tests.lock_probe import WriteProbe

T0 = datetime(2026, 12, 6, 12, 0, tzinfo=timezone.utc)


def _reply(appid, *genre_ids, success=True, genres=True):
    data = {"name": "x"}
    if genres:
        data["genres"] = [{"id": str(g), "description": "g"} for g in genre_ids]
    return {str(appid): {"success": success, "data": data}}


def _conn(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    return conn


def _add(conn, gid, appid, *, owned=1, hours=0, hidden=0, provider="steam",
         ea=None, checked=None, cover=None):
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        " owned, account_playtime_secs, hidden, early_access,"
        " early_access_checked_at, cover_path, added_at, updated_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'x', 'x')",
        (gid, f"Game {gid}", f"game {gid}", provider, str(appid), owned,
         hours * 3600, hidden, ea, checked, cover))
    conn.commit()


def _row(conn, gid):
    return dict(conn.execute(
        "SELECT early_access, early_access_checked_at, left_early_access_at"
        " FROM games WHERE id = ?", (gid,)).fetchone())


class Steam:
    """A fake appdetails: answers from a table, records what it was asked."""

    def __init__(self, table):
        self.table = table
        self.asked = []

    def __call__(self, appid):
        self.asked.append(appid)
        answer = self.table[appid]
        if isinstance(answer, Exception):
            raise answer
        return answer


def _check(conn, steam, *, at=T0, **kw):
    return early_access.check(conn, fetch=steam, now=lambda: at,
                              pause=lambda s: None, **kw)


# ---- the reply ----------------------------------------------------------------

def test_genre_70_is_early_access_and_its_absence_is_a_released_game():
    assert early_access.parse(_reply(1, 1, 70, 23), 1) == (True, True)
    assert early_access.parse(_reply(1, 1, 23), 1) == (True, False)


def test_a_reply_without_the_genre_list_is_an_answer_about_nothing():
    """Delisted / region-locked (`success: false`) or a page with no genres:
    Steam answered, but not about Early Access — it may not move the flag."""
    assert early_access.parse(_reply(1, success=False), 1) == (True, None)
    assert early_access.parse(_reply(1, genres=False), 1) == (True, None)
    assert early_access.parse({"1": {"success": True}}, 1) == (True, None)


@pytest.mark.parametrize("payload", [None, [], "<html>", {}, {"2": {"success": True}},
                                     {"1": "junk"}, {"1": {}}])
def test_anything_else_is_not_an_answer_at_all(payload):
    assert early_access.parse(payload, 1) == (False, None)


# ---- what it remembers -----------------------------------------------------------

def test_the_first_pass_learns_which_games_are_early_access(tmp_path):
    conn = _conn(tmp_path)
    _add(conn, 1, 100)
    _add(conn, 2, 200)
    steam = Steam({"100": _reply(100, 1, 70), "200": _reply(200, 1)})
    res = _check(conn, steam)
    assert res["asked"] == 2 and res["early_access"] == 1 and res["left"] == []
    assert _row(conn, 1)["early_access"] == 1
    assert _row(conn, 2)["early_access"] == 0
    assert _row(conn, 1)["early_access_checked_at"] == T0.isoformat(timespec="seconds")
    # learning that a game IS (or is not) Early Access is not news
    assert notices.history(conn) == []


def test_reaching_one_point_oh_is_remembered_and_said_once_in_the_bell(tmp_path):
    conn = _conn(tmp_path)
    _add(conn, 7, 1904527, ea=1, cover="covers/7.jpg",
         checked=(T0 - timedelta(days=2)).isoformat())
    steam = Steam({"1904527": _reply(1904527, 1, 25)})
    res = _check(conn, steam)
    assert res["left"] == [7]
    row = _row(conn, 7)
    assert row["early_access"] == 0
    assert row["left_early_access_at"] == T0.isoformat(timespec="seconds")
    [n] = notices.history(conn)
    assert n["kind"] == "early_access" and n["ref"] == "7"
    assert n["title"] == "Game 7 is out of Early Access"
    assert n["url"] == "#/game/7"                      # the page itself, in orbit
    assert n["image"] == "/media/thumb/96/covers/7.jpg"
    # a released game is never asked again, so it can never be said twice
    later = T0 + timedelta(days=3)
    assert _check(conn, steam, at=later)["asked"] == 0
    assert len(notices.history(conn)) == 1


@pytest.mark.parametrize("failure", [
    OSError("offline"), TimeoutError("slow"), ValueError("not json")])
def test_a_failed_check_is_never_remembered_as_left_early_access(tmp_path, failure):
    conn = _conn(tmp_path)
    old = (T0 - timedelta(days=2)).isoformat(timespec="seconds")
    _add(conn, 7, 700, ea=1, checked=old)
    res = _check(conn, Steam({"700": failure}))
    assert res["asked"] == 0 and res["left"] == []
    # nothing at all is written — not the flag, not even the time asked
    assert _row(conn, 7) == {"early_access": 1, "early_access_checked_at": old,
                             "left_early_access_at": None}
    assert notices.history(conn) == []


@pytest.mark.parametrize("junk", [None, {}, "<html>maintenance</html>",
                                  {"999": {"success": True, "data": {}}}])
def test_a_reply_that_is_not_steams_answer_writes_nothing(tmp_path, junk):
    conn = _conn(tmp_path)
    old = (T0 - timedelta(days=2)).isoformat(timespec="seconds")
    _add(conn, 7, 700, ea=1, checked=old)
    _check(conn, Steam({"700": junk}))
    assert _row(conn, 7)["early_access"] == 1
    assert _row(conn, 7)["early_access_checked_at"] == old
    assert notices.history(conn) == []


def test_an_early_access_game_whose_page_lost_its_genres_is_not_released(tmp_path):
    """`success: false` (the page went away) or no genre list: Steam answered,
    so the time is kept and tomorrow asks again — but the flag stays."""
    conn = _conn(tmp_path)
    _add(conn, 7, 700, ea=1, checked=(T0 - timedelta(days=2)).isoformat())
    _add(conn, 8, 800, ea=1, checked=(T0 - timedelta(days=2)).isoformat())
    _check(conn, Steam({"700": _reply(700, success=False),
                        "800": _reply(800, genres=False)}))
    for gid in (7, 8):
        row = _row(conn, gid)
        assert row["early_access"] == 1 and row["left_early_access_at"] is None
        assert row["early_access_checked_at"] == T0.isoformat(timespec="seconds")
    assert notices.history(conn) == []


def test_one_failure_ends_the_pass_and_keeps_what_was_learnt_before_it(tmp_path):
    conn = _conn(tmp_path)
    for gid in (1, 2, 3):
        _add(conn, gid, gid * 100)
    steam = Steam({"100": _reply(100, 70), "200": OSError("offline"),
                   "300": _reply(300, 70)})
    _check(conn, steam)
    assert steam.asked == ["100", "200"]            # stopped, did not hammer on
    assert _row(conn, 1)["early_access"] == 1
    assert _row(conn, 2)["early_access_checked_at"] is None
    assert _row(conn, 3)["early_access_checked_at"] is None


# ---- when it asks -----------------------------------------------------------------

def test_an_early_access_game_is_asked_once_a_day(tmp_path):
    conn = _conn(tmp_path)
    _add(conn, 7, 700, ea=1, checked=(T0 - timedelta(hours=6)).isoformat())
    steam = Steam({"700": _reply(700, 70)})
    assert _check(conn, steam)["asked"] == 0           # a scan 6 h later: not yet
    later = T0 + timedelta(hours=early_access.RECHECK_HOURS)
    assert _check(conn, steam, at=later)["asked"] == 1


def test_a_never_answered_library_is_learnt_a_batch_per_cycle(tmp_path):
    conn = _conn(tmp_path)
    for gid in range(1, 8):
        _add(conn, gid, gid)
    steam = Steam({str(g): _reply(g, 1) for g in range(1, 8)})
    _check(conn, steam, first_pass=3)
    assert steam.asked == ["1", "2", "3"]
    _check(conn, steam, first_pass=3)
    assert steam.asked[3:] == ["4", "5", "6"]


def test_early_access_rechecks_are_never_crowded_out_by_the_first_pass(tmp_path):
    conn = _conn(tmp_path)
    for gid in range(1, 6):
        _add(conn, gid, gid)
    _add(conn, 9, 9, ea=1, checked=(T0 - timedelta(days=2)).isoformat())
    steam = Steam({str(g): _reply(g, 1) for g in (1, 2, 3, 4, 5, 9)})
    _check(conn, steam, first_pass=2)
    assert steam.asked == ["9", "1", "2"]


def test_only_owned_or_played_visible_steam_games_are_asked(tmp_path):
    conn = _conn(tmp_path)
    _add(conn, 1, 100)                               # owned
    _add(conn, 2, 200, owned=0, hours=3)             # played, not owned
    _add(conn, 3, 300, owned=0)                      # neither
    _add(conn, 4, 400, hidden=1)                     # hidden by the user
    _add(conn, 5, 500, provider="epic")              # no Steam appid
    conn.execute("UPDATE games SET provider_game_id = 'C:/games/x' WHERE id = 1")
    _add(conn, 6, 600)
    conn.execute("UPDATE games SET provider_game_id = 'folder' WHERE id = 6")
    conn.commit()
    steam = Steam({"200": _reply(200, 1)})
    _check(conn, steam)
    assert steam.asked == ["200"]


def test_it_waits_out_a_game_before_every_request_and_paces_itself(tmp_path):
    conn = _conn(tmp_path)
    for gid in (1, 2, 3):
        _add(conn, gid, gid)
    order = []
    steam = Steam({str(g): _reply(g, 1) for g in (1, 2, 3)})

    def fetch(appid):
        order.append(f"fetch {appid}")
        return steam(appid)
    early_access.check(conn, fetch=fetch, now=lambda: T0,
                       hold=lambda: order.append("hold"),
                       pause=lambda s: order.append(f"pause {s}"))
    p = f"pause {early_access.PACE_SECS}"
    assert order == ["hold", "fetch 1", "hold", p, "fetch 2", "hold", p, "fetch 3"]


def test_no_write_lock_is_held_across_a_request(tmp_path):
    conn = _conn(tmp_path)
    for gid in (1, 2, 3):
        _add(conn, gid, gid, ea=1 if gid == 2 else None,
             checked=(T0 - timedelta(days=2)).isoformat() if gid == 2 else None)
    probe = WriteProbe(tmp_path / "library.db")
    steam = Steam({"1": _reply(1, 70), "2": _reply(2, 1), "3": _reply(3, 1)})

    def fetch(appid):
        probe(f"asking for {appid}")
        return steam(appid)
    _check(conn, fetch)
    assert probe.attempts == 3 and probe.locked == []


# ---- the scan cycle runs it -----------------------------------------------------

def test_the_scan_cycle_runs_the_check_and_waits_out_a_game_first(tmp_path):
    from app.scheduler import ScanScheduler

    class Worker:
        def enqueue(self, ids): pass
        def enqueue_unmatched(self, **kw): pass
        def enqueue_coop_missing(self): pass

    seen = []

    def ea_check(conn, hold):
        hold()
        seen.append(conn.execute("SELECT 1").fetchone()[0])
        return {"asked": 0}
    holds = []
    sched = ScanScheduler(tmp_path / "library.db", tmp_path, [], [], Worker(),
                          has_keys=lambda: False,
                          settings_loader=lambda: {"auto_scan": {}},
                          early_access_check=ea_check)
    sched._hold = lambda: holds.append(1)            # the cycle's hold
    res = sched.run_once(wait_for_play=True)
    assert seen == [1] and res["early_access"] == {"asked": 0}
    assert holds                                     # it was asked to wait


def test_create_app_wires_the_check_to_steams_appdetails(tmp_path, monkeypatch):
    """The app's scheduler runs the real check with store_meta's appdetails
    getter, read from app.config at each cycle (so a screenshot server's stub
    is the one it calls)."""
    from app.server import create_app
    app = create_app(tmp_path)
    sched = app.config["SCAN_SCHEDULER"]
    assert sched._early_access_check is not None
    conn = db.connect(tmp_path / "library.db")
    _add(conn, 1, 100)
    asked = []
    app.config["EARLY_ACCESS_FETCHER"] = lambda appid: asked.append(appid) or _reply(appid, 70)
    monkeypatch.setattr(early_access, "PACE_SECS", 0)
    sched._early_access_check(conn, lambda: None)
    assert asked == ["100"] and _row(conn, 1)["early_access"] == 1
    conn.close()
