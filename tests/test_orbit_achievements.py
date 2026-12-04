"""orbit's OWN achievements — the source that works with the network unplugged.

Pure over a `facts` dict, so the whole rule set is testable without a database
and without the clock. `gather_facts` is the only impure half and gets one
round-trip test of its own.
"""
import json
from datetime import datetime

import pytest

from app import db, orbit_achievements as oa
from app.db import games_repo

EMPTY = {"playtime_secs": 0, "sessions": 0, "active_days": 0,
         "longest_streak": 0, "finished": 0, "genres": 0, "owned": 0,
         "late_night_sessions": 0}


def facts(**over):
    return {**EMPTY, **over}


def test_an_empty_library_unlocks_nothing():
    assert oa.evaluate(EMPTY) == set()


def test_every_definition_is_well_formed():
    names = [d["api_name"] for d in oa.DEFINITIONS]
    assert len(names) == len(set(names)), f"duplicate api_name: {names}"
    for d in oa.DEFINITIONS:
        assert d["name"] and d["desc"], d
        assert d["icon"] in oa.ICONS_USED, (
            f"{d['api_name']} uses icon {d['icon']!r}, which must exist in "
            "app/web/js/icons.js — a Windows emoji is never allowed")
        assert callable(d["test"])


def test_icons_all_exist_in_the_icon_module():
    src = (oa.ICONS_JS).read_text(encoding="utf-8")
    for name in sorted(oa.ICONS_USED):
        assert f'"{name}"' in src or f"{name}:" in src, (
            f"icon {name!r} is not defined in js/icons.js")


@pytest.mark.parametrize("api_name,under,over", [
    ("first_hour", {"playtime_secs": 3599}, {"playtime_secs": 3600}),
    ("hundred_hours", {"playtime_secs": 100 * 3600 - 1},
     {"playtime_secs": 100 * 3600}),
    ("week_streak", {"longest_streak": 6}, {"longest_streak": 7}),
    ("finisher", {"finished": 0}, {"finished": 1}),
    ("ten_finished", {"finished": 9}, {"finished": 10}),
    ("collector", {"owned": 99}, {"owned": 100}),
    ("omnivore", {"genres": 9}, {"genres": 10}),
    ("night_owl", {"late_night_sessions": 9}, {"late_night_sessions": 10}),
    ("centurion", {"sessions": 99}, {"sessions": 100}),
])
def test_each_rule_unlocks_at_its_threshold_and_not_below(api_name, under, over):
    assert api_name not in oa.evaluate(facts(**under)), (
        f"{api_name} unlocked below its threshold")
    assert api_name in oa.evaluate(facts(**over)), (
        f"{api_name} did not unlock at its threshold")


def test_gather_facts_reads_a_real_library(tmp_path):
    conn = db.connect(tmp_path / "l.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "A", str(tmp_path / "a.exe"))
    games_repo.add_manual_game(conn, "B", str(tmp_path / "b.exe"))
    a, b = [g["id"] for g in games_repo.list_games(conn)]
    conn.execute("UPDATE games SET owned = 1, genres = ? WHERE id = ?",
                 (json.dumps(["RPG", "Indie"]), a))
    conn.execute("UPDATE games SET owned = 1, genres = ? WHERE id = ?",
                 (json.dumps(["Indie", "Shooter"]), b))
    games_repo.set_completion(conn, a, "completed")
    # Built in LOCAL time and stored with the local offset, so the assertion
    # holds in any timezone — 02:30 is late-night wherever the machine is.
    def stamp(h):
        return datetime(2026, 1, 1, h, 30).astimezone().isoformat()
    games_repo.record_session(conn, a, stamp(1), stamp(2), 3600)
    games_repo.record_session(conn, b, stamp(13), stamp(14), 3600)
    f = oa.gather_facts(conn)
    conn.close()
    assert f["owned"] == 2
    assert f["genres"] == 3               # RPG, Indie, Shooter — de-duplicated
    assert f["finished"] == 1
    assert f["sessions"] == 2
    assert f["playtime_secs"] == 7200
    assert f["late_night_sessions"] == 1
    assert "first_hour" in oa.evaluate(f)


def test_badges_and_the_stats_deck_agree_on_what_a_session_is(tmp_path):
    """A 0-second launcher hand-off is a launch, not a played day or a late night.

    `sessions` still counts it — "Start a game a hundred separate times" is
    about launches. `active_days`, `longest_streak` and `late_night_sessions`
    are about evenings actually played, and this file used to count the
    hand-off as all three, so a badge could fire on a day the Stats grid draws
    as empty. One predicate now: games_repo.is_play.
    """
    conn = db.connect(tmp_path / "l.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "A", str(tmp_path / "a.exe"))
    a = games_repo.list_games(conn)[0]["id"]

    def stamp(day, h):
        return datetime(2026, 1, day, h, 30).astimezone().isoformat()

    games_repo.record_session(conn, a, stamp(1, 20), stamp(1, 21), 3600)
    games_repo.record_session(conn, a, stamp(2, 2), stamp(2, 2), 0)   # hand-off
    games_repo.record_session(conn, a, stamp(3, 20), stamp(3, 21), 3600)
    f = oa.gather_facts(conn)
    conn.close()
    assert f["sessions"] == 3                 # every launch counts here
    assert f["active_days"] == 2              # ...but only two evenings
    assert f["longest_streak"] == 1           # the hand-off bridges nothing
    assert f["late_night_sessions"] == 0      # 02:30 of nothing is not a night


def test_a_bigger_library_unlocks_more_not_fewer():
    small = oa.evaluate(facts(playtime_secs=3600, sessions=1))
    big = oa.evaluate(facts(playtime_secs=200 * 3600, sessions=500,
                            longest_streak=30, finished=20, genres=20,
                            owned=300, late_night_sessions=50, active_days=200))
    assert small < big, "every rule must be monotonic in the library's size"
