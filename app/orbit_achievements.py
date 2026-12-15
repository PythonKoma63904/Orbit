"""orbit's own achievements — the source that works with the network unplugged.

The other two sources need something outside orbit: `steam` needs the Web API
and a public profile, `manual` needs the user to tick a box. These need
neither. They are computed from what orbit already tracks, so they work for a
GOG copy burned to a CD exactly as well as for a Steam game.

The rules are DATA, not code: one list of dicts, each carrying a predicate over
a plain `facts` mapping. That keeps `evaluate()` pure — the whole rule set is
testable without a database and without the clock — and adding a rule is one
entry, not a new branch somewhere.

Icons are names from `app/web/js/icons.js`. A Windows emoji is never allowed
and `test_orbit_achievements.py` fails if a rule names an icon
that module doesn't define.
"""
from __future__ import annotations

import json
import pathlib
from datetime import datetime
from sqlite3 import Connection

ICONS_JS = (pathlib.Path(__file__).resolve().parent
            / "web" / "js" / "icons.js")

# A session that ENDS in these local hours counts as late-night. Local, not
# UTC — the same reason games_repo._local_day exists: a 01:00 CEST finish
# is 23:00 UTC the day before, and filing it under Greenwich's clock is wrong
# about the user's evening.
LATE_HOURS = range(0, 5)

HOUR = 3600


def _facts_get(facts, key):
    return facts.get(key) or 0


DEFINITIONS = [
    {"api_name": "first_hour", "icon": "clock",
     "name": "One hour in",
     "desc": "Play for an hour, all told.",
     "test": lambda f: _facts_get(f, "playtime_secs") >= HOUR},
    {"api_name": "hundred_hours", "icon": "clock",
     "name": "A hundred hours",
     "desc": "Play for a hundred hours across your whole library.",
     "test": lambda f: _facts_get(f, "playtime_secs") >= 100 * HOUR},
    {"api_name": "centurion", "icon": "play",
     "name": "A hundred sittings",
     "desc": "Start a game a hundred separate times.",
     "test": lambda f: _facts_get(f, "sessions") >= 100},
    {"api_name": "week_streak", "icon": "check",
     "name": "Seven days running",
     "desc": "Play something every day for a week.",
     "test": lambda f: _facts_get(f, "longest_streak") >= 7},
    {"api_name": "finisher", "icon": "star",
     "name": "Finished one",
     "desc": "Mark a game as beaten or completed.",
     "test": lambda f: _facts_get(f, "finished") >= 1},
    {"api_name": "ten_finished", "icon": "trophy",
     "name": "Ten off the pile",
     "desc": "Finish ten games.",
     "test": lambda f: _facts_get(f, "finished") >= 10},
    {"api_name": "collector", "icon": "library",
     "name": "A hundred games",
     "desc": "Own a hundred games.",
     "test": lambda f: _facts_get(f, "owned") >= 100},
    {"api_name": "omnivore", "icon": "layers",
     "name": "Ten genres",
     "desc": "Own games from ten different genres.",
     "test": lambda f: _facts_get(f, "genres") >= 10},
    {"api_name": "night_owl", "icon": "droplet",
     "name": "Night owl",
     "desc": "Finish ten sessions after midnight.",
     "test": lambda f: _facts_get(f, "late_night_sessions") >= 10},
]

ICONS_USED = {d["icon"] for d in DEFINITIONS}

BY_NAME = {d["api_name"]: d for d in DEFINITIONS}


def evaluate(facts: dict) -> set[str]:
    """The api_names unlocked by these facts. Pure; safe on a partial dict."""
    return {d["api_name"] for d in DEFINITIONS if d["test"](facts)}


def _local_hour(ended_at: str) -> int | None:
    try:
        moment = datetime.fromisoformat(ended_at)
    except (TypeError, ValueError):
        return None
    return (moment.astimezone() if moment.tzinfo else moment).hour


def gather_facts(conn: Connection) -> dict:
    """The one impure half: read the library into the shape `evaluate` wants.

    Deliberately NOT games_repo.compute_stats — that feeds the Stats deck and
    is shaped for it. This asks for exactly nine numbers and nothing else.
    """
    from app.db.games_repo import (PLAYTIME_SQL, _local_day, _longest_streak,
                                   effective_playtime, is_play)

    # every column the one playtime definition reads (imported hours, the user's
    # per-game pick), so a badge counts what the Stats deck counts
    games = [dict(r) for r in conn.execute(
        f"SELECT owned, genres, completion_status, {PLAYTIME_SQL} FROM games")]
    genres: set[str] = set()
    for g in games:
        if not g["owned"]:
            continue
        try:
            genres.update(str(x).lower() for x in json.loads(g["genres"] or "[]"))
        except (TypeError, ValueError):
            pass

    sessions = conn.execute(
        "SELECT ended_at, duration_secs FROM counted_sessions").fetchall()
    by_day: dict[str, int] = {}
    late = 0
    for s in sessions:
        # "Start a game a hundred separate times" counts every launch, so
        # `sessions` below stays len(sessions). These three don't: a day, a
        # streak and a late night are things the user PLAYED through, and a launcher
        # hand-off that ended the instant it began is none of them. Same
        # predicate the Stats deck files by (games_repo.is_play) — two rules
        # over one table is how a badge fires on an evening the grid says was
        # empty.
        if not is_play(s):
            continue
        by_day[_local_day(s["ended_at"])] = 1
        hour = _local_hour(s["ended_at"])
        if hour is not None and hour in LATE_HOURS:
            late += 1

    return {
        # THE total the Stats deck prints (`compute_stats.totals.playtime_secs`):
        # per game the one definition (`effective_playtime`: every launcher
        # added up, each once, or the source the user picked), over
        # every game the user owns, hidden ones included. This used to sum
        # `play_sessions` alone — a fraction of the deck's total, so
        # "A hundred hours" stayed locked beside a deck that
        # said many times that. One question, one derivation.
        "playtime_secs": sum(effective_playtime(g) for g in games),
        "sessions": len(sessions),
        "active_days": len(by_day),
        "longest_streak": _longest_streak(sorted(by_day)),
        "finished": sum(1 for g in games
                        if g["completion_status"] in ("beaten", "completed")),
        "genres": len(genres),
        "owned": sum(1 for g in games if g["owned"]),
        "late_night_sessions": late,
    }
