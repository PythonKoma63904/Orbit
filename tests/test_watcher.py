import logging
import sqlite3
from datetime import datetime, timedelta, timezone

import pytest

from app.playtime.watcher import (FIRST_SIGHT_TIMEOUT_SECS, GRACE_SECS,
                                  MAX_SAVE_ATTEMPTS, POLL_INTERVAL_SECS,
                                  PlaytimeWatcher)

GAME = "C:\\Games\\Foo"
EXE = "C:\\Games\\Foo\\foo.exe"


class FakeClock:
    """The watcher reads two clocks: the wall clock only LABELS a session
    (started_at / ended_at), the monotonic one MEASURES it. `advance` moves both,
    the way real time passes; a test that changes the system time or sleeps the
    PC moves `t` and `m` by hand."""

    def __init__(self):
        self.t = datetime(2026, 6, 12, 12, 0, 0, tzinfo=timezone.utc)
        self.m = 5000.0

    def now(self):
        return self.t

    def mono(self):
        return self.m

    def advance(self, secs):
        self.t += timedelta(seconds=secs)
        self.m += secs


def make_watcher(procs, clock, ended, **kw):
    return PlaytimeWatcher(
        on_session_end=lambda *args: ended.append(args),
        process_paths=lambda: list(procs),
        now=clock.now, mono=clock.mono, **kw)


def run(watcher, clock, secs, step=POLL_INTERVAL_SECS):
    """`secs` of real time with the watcher's thread ticking every `step`, as
    it does in the app. A clock that jumps WITHOUT ticks is what a sleeping PC
    looks like to the watcher, so tests that mean "time passes" tick through it."""
    for _ in range(int(secs // step)):
        clock.advance(step)
        watcher.tick()


def test_full_session_lifecycle():
    clock, ended, procs = FakeClock(), [], []
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, "C:\\Games\\Portal 2")

    watcher.tick()  # game process not up yet
    assert watcher.active_game_ids() == []

    procs.append("C:\\Games\\Portal 2\\portal2.exe")
    watcher.tick()  # first sighting -> session starts
    assert watcher.active_game_ids() == [1]

    run(watcher, clock, 600)  # still running after 10 minutes
    assert watcher.active_game_ids() == [1]

    procs.clear()
    run(watcher, clock, 30)  # gone for more than ABSENCE_TIMEOUT_SECS
    assert watcher.active_game_ids() == []
    assert len(ended) == 1
    game_id, started_at, ended_at, duration = ended[0]
    assert game_id == 1
    assert duration == 600
    assert started_at == "2026-06-12T12:00:00+00:00"
    assert ended_at == "2026-06-12T12:10:00+00:00"


def test_subprocess_in_install_dir_counts():
    clock, ended = FakeClock(), []
    procs = ["C:\\Games\\Portal 2\\bin\\helper.exe"]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, "c:\\games\\portal 2")  # case-insensitive match
    watcher.tick()
    assert watcher.active_game_ids() == [1]


def test_sibling_folder_does_not_count():
    clock, ended = FakeClock(), []
    procs = ["C:\\Games\\Portal 2 Mods\\tool.exe"]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, "C:\\Games\\Portal 2")
    watcher.tick()
    assert watcher.active_game_ids() == []


def test_never_started_times_out_silently():
    clock, ended, procs = FakeClock(), [], []
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    run(watcher, clock, FIRST_SIGHT_TIMEOUT_SECS + 10)
    assert watcher.active_game_ids() == []
    assert ended == []  # no session recorded for a failed launch
    procs.append(EXE)
    watcher.tick()
    assert watcher.active_game_ids() == []  # tracking was abandoned


def test_brief_absence_does_not_end_session():
    clock, ended, procs = FakeClock(), [], []
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    procs.append(EXE)
    watcher.tick()
    procs.clear()
    clock.advance(10)  # below ABSENCE_TIMEOUT_SECS
    watcher.tick()
    assert watcher.active_game_ids() == [1]
    procs.append(EXE)
    clock.advance(5)
    watcher.tick()
    assert watcher.active_game_ids() == [1]
    assert ended == []


def test_flush_all_closes_running_sessions():
    clock, ended, procs = FakeClock(), [], []
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    procs.append(EXE)
    watcher.tick()
    run(watcher, clock, 300)
    watcher.flush_all()
    assert len(ended) == 1
    assert ended[0][3] == 300
    assert watcher.active_game_ids() == []


def test_pressing_play_again_keeps_the_running_session():
    """Steam just focuses a game that is already running — orbit used to throw
    the session away and start counting from zero, so a four-hour evening was
    filed as twenty minutes."""
    clock, ended, procs = FakeClock(), [], []
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    procs.append(EXE)
    watcher.tick()                       # session starts at 12:00
    run(watcher, clock, 3 * 3600)
    watcher.track(1, GAME)               # Play is pressed again mid-session
    procs.clear()
    run(watcher, clock, 30)
    assert len(ended) == 1, ended
    assert ended[0][1] == "2026-06-12T12:00:00+00:00"   # the ORIGINAL start
    assert ended[0][3] == 3 * 3600


def test_a_failed_session_write_is_retried_not_lost():
    """The session is deleted from tracking before it is persisted; if the
    write throws (a locked DB), those hours used to vanish with only a log
    line. It must survive to a later tick."""
    clock, procs = FakeClock(), []
    calls = []

    def flaky(*args):
        calls.append(args)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")

    watcher = PlaytimeWatcher(on_session_end=flaky,
                              process_paths=lambda: list(procs),
                              now=clock.now, mono=clock.mono)
    watcher.track(1, GAME)
    procs.append(EXE)
    watcher.tick()
    run(watcher, clock, 600)
    procs.clear()
    run(watcher, clock, 30)              # ends -> write raises
    assert len(calls) == 1
    run(watcher, clock, 60)              # retried (after a back-off)
    assert len(calls) == 2
    assert calls[1] == calls[0]          # same session, same duration
    assert calls[1][3] == 600
    run(watcher, clock, 3600)            # written now -> gone for good
    assert len(calls) == 2


def test_flush_all_writes_every_session_even_if_one_fails():
    """Shutdown: one bad write must not swallow the other games' minutes, and
    must not escape into main()'s finally (which stops the other workers)."""
    clock, procs = FakeClock(), []
    done = []

    def flaky(game_id, *rest):
        if game_id == 1:
            raise RuntimeError("nope")
        done.append(game_id)

    watcher = PlaytimeWatcher(on_session_end=flaky,
                              process_paths=lambda: list(procs),
                              now=clock.now, mono=clock.mono)
    for gid, path in [(1, "C:\\Games\\A"), (2, "C:\\Games\\B")]:
        watcher.track(gid, path)
        procs.append(f"{path}\\game.exe")
    watcher.tick()
    run(watcher, clock, 120)
    watcher.flush_all()                  # must not raise
    assert done == [2]


def test_posix_install_dir_matches_posix_processes():
    """Linux install dirs use forward slashes — the normalizer must not force a
    Windows backslash onto them or Linux playtime silently never records."""
    clock, ended = FakeClock(), []
    procs = ["/home/me/Games/Celeste/Celeste.bin.x86_64"]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, "/home/me/Games/Celeste")
    watcher.tick()
    assert watcher.active_game_ids() == [1]


def test_posix_sibling_folder_does_not_match():
    """/games/foo must not swallow /games/foobar's processes."""
    clock, ended = FakeClock(), []
    procs = ["/home/me/Games/Celeste2/game"]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, "/home/me/Games/Celeste")
    watcher.tick()
    assert watcher.active_game_ids() == []


# --- RT-01: a launcher hand-off, or a game that comes late ---------------------

def test_a_launcher_handoff_records_the_evening_not_a_zero_second_stub():
    """Riot, Ubisoft, EA: the game's own exe starts, hands the launch to its
    store client and exits within a tick, and the client takes longer than the
    20-second absence window to start the real exe. orbit filed a 0-second
    session and stopped watching, so the evening itself was never recorded —
    a real library showed League of Legends with exactly one session: 0 seconds.

    The stub is held instead, and the session starts when the GAME appears:
    the store client's login and patch time is never counted as play."""
    clock, ended, procs = FakeClock(), [], [EXE]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    watcher.tick()                       # the stub, seen once at 12:00:00
    procs.clear()
    run(watcher, clock, 40)              # the store client logs in
    assert watcher.active_game_ids() == [], "a vanished stub is not playing"
    procs.append(EXE)
    watcher.tick()                       # the real game, 12:00:40
    run(watcher, clock, 3 * 3600)        # the real three-hour evening
    procs.clear()
    run(watcher, clock, 60)
    assert ended == [(1, "2026-06-12T12:00:40+00:00",
                      "2026-06-12T15:00:40+00:00", 3 * 3600)]


def test_a_game_that_appears_minutes_after_play_is_still_recorded():
    """A Steam patch, a store login, League's lobby before its first match: the
    game's process can appear long after Play. The old two-minute first-sight
    window abandoned the launch without a word and the evening went unrecorded."""
    clock, ended, procs = FakeClock(), [], []
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    run(watcher, clock, 15 * 60)         # Steam downloads an update first
    procs.append(EXE)
    watcher.tick()
    run(watcher, clock, 2 * 3600)
    procs.clear()
    run(watcher, clock, 60)
    assert [(e[1], e[3]) for e in ended] == [
        ("2026-06-12T12:15:00+00:00", 2 * 3600)]


def test_the_game_coming_back_after_a_session_is_recorded_too():
    """A game that restarts itself to apply an update, or League's next match
    after the post-game lobby: tracking used to end with the first session, so
    everything after it went unrecorded. The game stays watched for a grace
    window — and the gap between the two is never counted as play."""
    clock, ended, procs = FakeClock(), [], [EXE]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 3600)
    procs.clear()
    run(watcher, clock, 5 * 60)          # restarting / back in the lobby
    assert [e[3] for e in ended] == [3600], "the first session is filed at once"
    procs.append(EXE)
    watcher.tick()
    run(watcher, clock, 30 * 60)
    procs.clear()
    run(watcher, clock, 60)
    assert [(e[1], e[2], e[3]) for e in ended] == [
        ("2026-06-12T12:00:00+00:00", "2026-06-12T13:00:00+00:00", 3600),
        ("2026-06-12T13:05:00+00:00", "2026-06-12T13:35:00+00:00", 1800)]


def test_a_stub_whose_game_never_arrives_is_filed_once_as_a_launch():
    """When the real game never shows up, the hand-off is filed as what it was
    — one 0-second launch at the stub's own sighting — and the watcher stops
    enumerating processes."""
    clock, ended, procs = FakeClock(), [], [EXE]
    scans = []
    watcher = PlaytimeWatcher(
        on_session_end=lambda *a: ended.append(a),
        process_paths=lambda: scans.append(1) or list(procs),
        now=clock.now, mono=clock.mono)
    watcher.track(1, GAME)
    watcher.tick()
    procs.clear()
    run(watcher, clock, FIRST_SIGHT_TIMEOUT_SECS + GRACE_SECS)
    assert ended == [(1, "2026-06-12T12:00:00+00:00",
                      "2026-06-12T12:00:00+00:00", 0)]
    scans.clear()
    run(watcher, clock, 60)
    assert scans == [], "nothing left to look for, so nothing to enumerate"


def test_watching_stops_after_the_grace_window():
    """Keeping a finished game watched is bounded: once the grace window is
    over the 5-second process scan stops, as it did before."""
    clock, ended, procs = FakeClock(), [], [EXE]
    scans = []
    watcher = PlaytimeWatcher(
        on_session_end=lambda *a: ended.append(a),
        process_paths=lambda: scans.append(1) or list(procs),
        now=clock.now, mono=clock.mono)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 600)
    procs.clear()
    run(watcher, clock, GRACE_SECS + 60)
    assert [e[3] for e in ended] == [600]
    scans.clear()
    run(watcher, clock, 60)
    assert scans == []


# --- RT-02: a sleeping PC is not play -----------------------------------------

@pytest.mark.parametrize("mono_counts_the_sleep", [True, False])
def test_a_sleeping_pc_is_not_play(mono_counts_the_sleep):
    """30 minutes of play, the PC sleeps 8 hours with the game still open, 10
    more minutes after waking: this was filed as ONE 8.67-hour session. Ticks
    stop while the PC sleeps, so a gap between ticks means nothing was seen —
    the session ends at its last sighting and a new one starts on waking.

    Parametrised because whether Windows' QueryPerformanceCounter keeps
    counting through a suspend is not something this code may depend on."""
    clock, ended, procs = FakeClock(), [], [EXE]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 30 * 60)
    clock.t += timedelta(hours=8)        # asleep: no ticks at all
    if mono_counts_the_sleep:
        clock.m += 8 * 3600
    watcher.tick()                       # awake — the game is still open
    run(watcher, clock, 10 * 60)
    procs.clear()
    run(watcher, clock, 60)
    assert [(e[1], e[2], e[3]) for e in ended] == [
        ("2026-06-12T12:00:00+00:00", "2026-06-12T12:30:00+00:00", 1800),
        ("2026-06-12T20:30:00+00:00", "2026-06-12T20:40:00+00:00", 600)]


def test_a_slow_tick_is_not_mistaken_for_sleep():
    """The session-end hook runs on the watcher's thread (it copies a save
    backup), so one tick can take a while. That is the app working, not the PC
    sleeping: another game's session must not be split by it."""
    clock, procs = FakeClock(), ["C:\\Games\\A\\a.exe", "C:\\Games\\B\\b.exe"]
    ended = []

    def slow_backup(*args):
        ended.append(args)
        clock.advance(40)                # a 40-second save-backup copy

    watcher = PlaytimeWatcher(on_session_end=slow_backup,
                              process_paths=lambda: list(procs),
                              now=clock.now, mono=clock.mono)
    watcher.track(1, "C:\\Games\\A")
    watcher.track(2, "C:\\Games\\B")
    watcher.tick()
    run(watcher, clock, 600)
    procs.remove("C:\\Games\\A\\a.exe")
    run(watcher, clock, 60)              # A ends; its hook takes 40 s
    run(watcher, clock, 600)
    procs.clear()
    run(watcher, clock, 60)
    assert [e[0] for e in ended] == [1, 2], "B must be ONE session"


# --- RT-08: the wall clock is a label, never a ruler ----------------------------

def test_setting_the_clock_back_never_writes_a_negative_session():
    """20 minutes in, the clock is set back an hour (by hand, or a bad time
    sync), 10 more minutes: this wrote a -30-minute session, which
    record_session then SUBTRACTED from the game's total playtime."""
    clock, ended, procs = FakeClock(), [], [EXE]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 20 * 60)
    clock.t -= timedelta(hours=1)
    run(watcher, clock, 10 * 60)
    procs.clear()
    run(watcher, clock, 60)
    assert [e[3] for e in ended] == [30 * 60]


# --- RT-03: a running session lives on disk, not only in memory ---------------

def test_an_open_session_is_written_to_disk_every_minute():
    """A killed or crashed orbit, a Windows shutdown or the installer's taskkill
    lost the whole running session: it lived only in memory. It is now written
    out once a minute — here the first write is the first sighting, since no
    other session had beaten in the last minute."""
    clock, ended, procs, beats = FakeClock(), [], [EXE], []
    watcher = make_watcher(procs, clock, ended, on_heartbeat=beats.append)
    watcher.track(1, GAME)
    watcher.tick()
    assert beats == [[(1, "2026-06-12T12:00:00+00:00",
                       "2026-06-12T12:00:00+00:00", 0)]]
    run(watcher, clock, 5 * 60)
    assert len(beats) == 6, "one write a minute, not one a tick"
    assert beats[-1] == [(1, "2026-06-12T12:00:00+00:00",
                          "2026-06-12T12:05:00+00:00", 300)]


def test_a_failing_heartbeat_never_stops_the_tracking():
    clock, ended, procs = FakeClock(), [], [EXE]

    def broken(rows):
        raise sqlite3.OperationalError("disk I/O error")

    watcher = make_watcher(procs, clock, ended, on_heartbeat=broken)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 300)
    procs.clear()
    run(watcher, clock, 30)
    assert [e[3] for e in ended] == [300]


def test_shutdown_closes_a_session_at_its_last_sighting():
    """flush_all stamped the moment of shutdown as the end, so the minutes
    between the last sighting and the app going away were invented."""
    clock, ended, procs = FakeClock(), [], [EXE]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 600)
    clock.advance(180)                   # the thread is stopped; nothing seen
    watcher.flush_all()
    assert ended == [(1, "2026-06-12T12:00:00+00:00",
                      "2026-06-12T12:10:00+00:00", 600)]


# --- RT-06: a save that can never succeed ---------------------------------------

def test_a_session_that_can_never_be_saved_is_dropped_after_one_try(caplog):
    """The game's row deleted mid-session: FOREIGN KEY failed on every attempt
    and the watcher retried every tick forever — 716 attempts an hour, each
    with a traceback. An IntegrityError is permanent: one line, then drop it."""
    clock, procs = FakeClock(), [EXE]
    calls = []

    def gone(*args):
        calls.append(args)
        raise sqlite3.IntegrityError("FOREIGN KEY constraint failed")

    watcher = PlaytimeWatcher(on_session_end=gone,
                              process_paths=lambda: list(procs),
                              now=clock.now, mono=clock.mono)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 60)
    procs.clear()
    with caplog.at_level(logging.WARNING, logger="app.playtime.watcher"):
        run(watcher, clock, 3600)
    assert len(calls) == 1
    lines = [r for r in caplog.records if r.name == "app.playtime.watcher"]
    assert len(lines) == 1 and lines[0].exc_info is None, \
        "one log line, no traceback"


def test_a_failing_save_backs_off_and_then_gives_up():
    """A transient failure is retried — further apart each time, and not
    forever."""
    clock, procs = FakeClock(), [EXE]
    tries = []

    def locked(*args):
        tries.append(clock.m)
        raise sqlite3.OperationalError("database is locked")

    watcher = PlaytimeWatcher(on_session_end=locked,
                              process_paths=lambda: list(procs),
                              now=clock.now, mono=clock.mono)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 60)
    procs.clear()
    run(watcher, clock, 3 * 3600)
    assert len(tries) == MAX_SAVE_ATTEMPTS
    gaps = [b - a for a, b in zip(tries, tries[1:])]
    assert gaps == sorted(gaps) and gaps[-1] > gaps[0], gaps


# --- RT-07: a hook that commits and THEN raises ---------------------------------

def test_a_write_that_raised_after_saving_is_not_counted_twice_by_the_watcher():
    """The watcher retries a raising writer by design, so the writer must be
    idempotent: this test pins that a retry re-sends the SAME session (same
    start), which is what lets record_session's unique (game, start) key
    recognise it. tests/test_playtime_integrity.py drives the real hook."""
    clock, procs = FakeClock(), [EXE]
    sent = []

    def commit_then_raise(*args):
        sent.append(args)
        if len(sent) == 1:
            raise OSError("settings.json momentarily locked")

    watcher = PlaytimeWatcher(on_session_end=commit_then_raise,
                              process_paths=lambda: list(procs),
                              now=clock.now, mono=clock.mono)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 3600)
    procs.clear()
    run(watcher, clock, 120)
    assert len(sent) == 2 and sent[0] == sent[1]


# --- League's client time (round 26) -----------------------------------------
# League's MATCH program lives in <root>\Game; its client (lobby, queue, champ
# select, post-game) in <root>. A game tracked with a client_dir yields two
# streams: its own sessions as always, and "client" sessions — the time ANY
# process under the client folder ran, the match included.

LOL = r"C:\Riot Games\League of Legends"
GAMEDIR = LOL + r"\Game"
MATCH = GAMEDIR + r"\League of Legends.exe"
LOBBY = LOL + r"\LeagueClientUx.exe"


def _league(clock, ended, procs, **kw):
    watcher = make_watcher(procs, clock, ended, **kw)
    watcher.track(1, GAMEDIR, client_dir=LOL)
    return watcher


def _client(ended):
    return [e for e in ended if e[4:] == ("client",)]


def _matches(ended):
    return [e for e in ended if len(e) == 4]


def test_league_records_its_client_time_beside_its_matches():
    clock, ended, procs = FakeClock(), [], [LOBBY]
    watcher = _league(clock, ended, procs)
    watcher.tick()                                  # the lobby opens
    run(watcher, clock, 600)
    assert watcher.active_game_ids() == []          # a lobby is not "playing"
    procs.append(MATCH)
    run(watcher, clock, 1800)                       # a 30-minute match
    assert watcher.active_game_ids() == [1]
    procs.remove(MATCH)
    run(watcher, clock, 300)                        # post-game, back in the lobby
    procs.clear()
    run(watcher, clock, 60)
    # a match first seen one tick into its run(): 1800 - 5
    assert [e[3] for e in _matches(ended)] == [1795]
    assert len(_client(ended)) == 1
    gid, started, ended_at, secs, kind = _client(ended)[0]
    assert (gid, secs) == (1, 600 + 1800 + 300)
    assert started == "2026-06-12T12:00:00+00:00"


def test_the_next_match_after_a_long_lobby_is_still_recorded():
    """Queue + champ select can outlast the 10-minute grace after a match —
    and League's lobby before the FIRST match the 30-minute first-sight
    window. While the client is open the match stream stays watched."""
    clock, ended, procs = FakeClock(), [], [LOBBY]
    watcher = _league(clock, ended, procs)
    watcher.tick()
    run(watcher, clock, 40 * 60)                    # a long first lobby
    for _ in range(2):
        procs.append(MATCH)
        run(watcher, clock, 1200)
        procs.remove(MATCH)
        run(watcher, clock, GRACE_SECS + 5 * 60)    # a lobby longer than grace
    assert [e[3] for e in _matches(ended)] == [1195, 1195]


def test_a_client_closed_during_the_match_is_still_one_client_session():
    """League can close its client while a match runs; the match is inside
    the client folder, so "League open" has no hole."""
    clock, ended, procs = FakeClock(), [], [LOBBY]
    watcher = _league(clock, ended, procs)
    watcher.tick()
    run(watcher, clock, 300)
    procs[:] = [MATCH]
    run(watcher, clock, 1800)
    procs[:] = [LOBBY]
    run(watcher, clock, 300)
    procs.clear()
    run(watcher, clock, 60)
    assert [e[3] for e in _client(ended)] == [300 + 1800 + 300]


def test_client_time_is_in_the_heartbeat_and_the_shutdown():
    clock, ended, procs, beats = FakeClock(), [], [LOBBY, MATCH], []
    watcher = _league(clock, ended, procs, on_heartbeat=beats.append)
    watcher.tick()
    assert sorted(len(r) for r in beats[0]) == [4, 5]
    assert [r[4] for r in beats[0] if len(r) == 5] == ["client"]
    run(watcher, clock, 600)
    watcher.flush_all()
    assert sorted(len(e) for e in ended) == [4, 5]


def test_league_stops_being_watched_after_it_closes():
    clock, ended, procs, scans = FakeClock(), [], [LOBBY], []

    def paths():
        scans.append(1)
        return list(procs)

    watcher = PlaytimeWatcher(on_session_end=lambda *a: ended.append(a),
                              process_paths=paths, now=clock.now, mono=clock.mono)
    watcher.track(1, GAMEDIR, client_dir=LOL)
    watcher.tick()
    run(watcher, clock, 600)
    procs.clear()
    # the launch's own first-sight window, then the grace after the client
    run(watcher, clock, FIRST_SIGHT_TIMEOUT_SECS + GRACE_SECS)
    scans.clear()
    run(watcher, clock, 60)
    assert scans == []


def test_a_game_without_a_client_files_only_its_own_sessions():
    clock, ended, procs = FakeClock(), [], [EXE]
    watcher = make_watcher(procs, clock, ended)
    watcher.track(1, GAME)
    watcher.tick()
    run(watcher, clock, 600)
    procs.clear()
    run(watcher, clock, 60)
    assert [len(e) for e in ended] == [4]
