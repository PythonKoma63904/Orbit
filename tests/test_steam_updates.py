"""'Update waiting' — Steam's own content log, read.

The card the user approved: a quiet "Update waiting · 9.1 GB" beside Play for a
Steam game whose update is queued but not downloaded. The manifests were not shown
to hold the state; `<Steam>\\logs\\content_log.txt` was. Measured
read-only on a real PC: 499 waits in ten
months, every one of them ended by a LOGGED state line (470 Update Running, 29
Uninstalling); not one of 611 `update started` or 604 commits happened while
the app's latest line still read "waiting"; a Steam restart re-logs nothing
and resets nothing.

Every line below is copied from the user's log, the appids and folder names replaced.
No test here touches the user's real Steam: each builds its own folder in tmp_path,
and conftest points the module's real-Steam finder at nothing.
"""
import os
import time
from datetime import datetime
from pathlib import Path

import pytest

from app.providers import steam_updates
from app.providers.steam_updates import SteamUpdates, parse

# --- real line shapes (the user's log, 2026-12-02 → 12-05, appids anonymised) -------

WAIT = (
    "[2026-12-02 19:05:26] AppID 1000010 state changed : Update Required,Fully Installed,Prefetching Info, (Update delayed for 1155015 secs)\n"
    "[2026-12-02 19:05:27] AppID 1000010 state changed : Update Required,Fully Installed, (Update delayed for 1155014 secs)\n"
    "[2026-12-02 19:05:27] AppID 1000010 update prefetch finished : 9147224864 bytes to download, 0 bytes to stage\n"
)
WAIT_AT = "2026-12-02 19:05:27"

RUN = (
    "[2026-12-05 14:32:01] AppID 1000010 scheduler update : Priority First, not played for 16914972 seconds, update disabled for 0 seconds\n"
    "[2026-12-05 14:32:01] AppID 1000010 state changed : Update Required,Fully Installed,Update Queued, (Update delayed for 912220 secs)\n"
    "[2026-12-05 14:32:01] AppID 1000010 state changed : Update Required,Fully Installed,Update Queued,Update Running,\n"
    "[2026-12-05 14:32:01] AppID 1000010 App update changed : Running Update,\n"
    "[2026-12-05 14:32:15] AppID 1000010 update started : download 0/9150151840, store 0/0, reuse 0/6852546772, delta 0/933500772, stage 0/17559710154 \n"
    "[2026-12-05 14:32:15] AppID 1000010 state changed : Update Required,Fully Installed,Update Queued,Update Running,Update Started,\n"
)
DONE = (
    "[2026-12-05 14:44:29] AppID 1000010 starting commit from \"C:\\Steam\\steamapps\\downloading\\1000010\" to \"C:\\Steam\\steamapps\\common\\SomeGame\" : 142 updated, 0 moved, 7 deleted files\n"
    "[2026-12-05 14:44:30] AppID 1000010 state changed : Fully Installed,Update Queued,Update Running,\n"
    "[2026-12-05 14:44:30] AppID 1000010 finished update, 1 mounted depots (BuildID 26960618) : 1000011 (6471386297337806214),\n"
    "[2026-12-05 14:44:30] AppID 1000010 state changed : Fully Installed,Update Queued,\n"
    "[2026-12-05 14:44:30] AppID 1000010 state changed : Fully Installed,\n"
    "[2026-12-05 14:44:30] AppID 1000010 scheduler finished : removed from schedule (result No Error, state 0xc) \n"
)
DONE_AT = "2026-12-05 14:44:30"

RESTART = (
    "\n\n"
    "[2026-12-08 13:50:12] Client version: 1794536281\n"
    "[2026-12-08 13:50:12] Loaded Steam library folders configuration: C:\\Steam\\steamapps\\libraryfolders.vdf\n"
    "[2026-12-08 13:50:12] Loaded 10 apps from install folder \"C:\\Steam\\steamapps\\appmanifest_*.acf\".\n"
)


def at(stamp):
    """A log stamp is the PC's local wall clock — what os.utime is given."""
    return datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").timestamp()


def steam_dir(tmp_path, current="", previous=None, installed=(), mtime=None):
    """A Steam folder of our own: logs + one library + manifests."""
    root = tmp_path / "Steam"
    (root / "logs").mkdir(parents=True)
    apps = root / "steamapps"
    apps.mkdir()
    (apps / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n'
        % str(root).replace("\\", "\\\\"), encoding="utf-8")
    (root / "logs" / "content_log.txt").write_bytes(current.encode())
    if previous is not None:
        (root / "logs" / "content_log.previous.txt").write_bytes(previous.encode())
    for appid in installed:
        m = apps / f"appmanifest_{appid}.acf"
        m.write_text('"AppState"\n{\n\t"appid"\t\t"%s"\n\t"StateFlags"\t\t"4"\n}\n'
                     % appid, encoding="utf-8")
        if mtime is not None:
            os.utime(m, (at(mtime), at(mtime)))
    return root


# --- the parser ---------------------------------------------------------------

def test_a_delayed_update_is_waiting_with_its_size():
    got = parse(WAIT.encode())
    assert got["1000010"]["waiting"] is True
    assert got["1000010"]["bytes"] == 9147224864
    assert got["1000010"]["at"] == at(WAIT_AT)


def test_an_update_downloading_right_now_is_not_waiting():
    # Update Running is "updating", not "waiting" — the chip would lie the
    # whole time Steam's own bar is moving
    assert parse((WAIT + RUN).encode())["1000010"]["waiting"] is False


def test_a_finished_update_is_not_waiting():
    got = parse((WAIT + RUN + DONE).encode())["1000010"]
    assert got["waiting"] is False and got["at"] == at(DONE_AT)


def test_a_steam_restart_neither_clears_nor_repeats_the_state():
    # the user's log: a game waited 2 Dec 19:05 → 6 Dec 05:31 across three
    # restarts, and not one restart wrote a line for it
    got = parse((WAIT + RESTART).encode())["1000010"]
    assert got["waiting"] is True and got["at"] == at(WAIT_AT)


def test_an_uninstalled_game_is_not_waiting():
    log = WAIT + (
        "[2026-12-05 14:03:06] AppID 1000010 state changed : Update Required,Fully Installed,Files Missing,Uninstalling, (Update delayed for 996954 secs)\n"
        "[2026-12-05 14:03:06] AppID 1000010 state changed : Uninstalled, (Update delayed for 996954 secs)\n"
        "[2026-12-05 14:03:06] AppID 1000010 finished uninstall (No Error)\n")
    assert parse(log.encode())["1000010"]["waiting"] is False
    # and mid-uninstall is not waiting either
    assert parse((WAIT + log.splitlines(True)[3]).encode())["1000010"]["waiting"] is False


def test_a_new_install_still_downloading_is_not_an_update_waiting():
    # no Fully Installed: a first download, not an update of an installed game
    log = ("[2026-03-15 12:11:40] AppID 1000020 state changed : Update Required,\n"
           "[2026-02-15 16:00:29] AppID 1000030 state changed : Update Required,Update Queued,\n")
    got = parse(log.encode())
    assert got["1000020"]["waiting"] is False and got["1000030"]["waiting"] is False


def test_a_queued_update_is_waiting():
    # several games queue behind one download; each is still not downloaded
    log = ("[2026-11-30 15:15:45] AppID 1000040 state changed : Update Required,Fully Installed,Update Queued,\n")
    assert parse(log.encode())["1000040"]["waiting"] is True


def test_a_suspended_half_download_is_waiting_but_names_no_size():
    # "Update Started" without "Running": some of it is on disk, so the
    # prefetch size would overstate what is left — no number beats a wrong one
    log = WAIT + (
        "[2026-10-28 14:33:11] AppID 1000010 update canceled : Priority (Suspended)\n"
        "[2026-10-28 14:33:13] AppID 1000010 state changed : Update Required,Fully Installed,Update Queued,Update Started, (Suspended)\n")
    got = parse(log.encode())["1000010"]
    assert got["waiting"] is True and got["bytes"] is None


def test_a_flag_never_seen_beside_a_wait_is_not_waiting():
    # Update Optional, Shared Only, Files Corrupt... — Steam's words we never
    # watched end; unsure means no chip
    for extra in ("Update Optional", "Shared Only", "Files Corrupt", "Files Missing",
                  "Some Flag Valve Adds Next Year"):
        log = f"[2026-12-01 10:00:00] AppID 1000050 state changed : Update Required,Fully Installed,{extra},\n"
        assert parse(log.encode())["1000050"]["waiting"] is False, extra


def test_a_size_from_an_earlier_update_is_never_carried_into_a_new_wait():
    log = WAIT + RUN + DONE + (
        "[2026-12-07 09:00:00] AppID 1000010 state changed : Update Required,Fully Installed, (Update delayed for 5000 secs)\n")
    got = parse(log.encode())["1000010"]
    assert got["waiting"] is True and got["bytes"] is None


def test_a_zero_byte_update_names_no_size():
    log = ("[2026-11-30 15:17:56] AppID 1000060 state changed : Update Required,Fully Installed, (Update delayed for 52837 secs)\n"
           "[2026-11-30 15:17:56] AppID 1000060 update prefetch finished : 0 bytes to download, 176 bytes to stage\n")
    got = parse(log.encode())["1000060"]
    assert got["waiting"] is True and got["bytes"] is None


def test_a_torn_first_line_and_other_apps_do_not_confuse_it():
    log = ("ed : Update Required,Fully Installed,\n"          # a tail cut mid-line
           "[2026-12-08 16:12:22] AppID 1000070 state changed : Fully Installed,App Running,\n"
           + WAIT)
    got = parse(log.encode())
    assert set(got) == {"1000070", "1000010"}
    assert got["1000070"]["waiting"] is False


# --- the reader: unknown is never waiting -------------------------------------

def test_waiting_needs_the_game_installed_and_its_manifest_no_newer(tmp_path):
    root = steam_dir(tmp_path, WAIT, installed=["1000010"], mtime=WAIT_AT)
    upd = SteamUpdates(lambda: root)
    assert upd.waiting("1000010") == {"waiting": True, "bytes": 9147224864}
    assert upd.all() == {"1000010": {"waiting": True, "bytes": 9147224864}}


def test_no_manifest_means_not_installed_means_no_chip(tmp_path):
    root = steam_dir(tmp_path, WAIT, installed=[])
    assert SteamUpdates(lambda: root).waiting("1000010") is None


def test_a_manifest_rewritten_after_the_line_is_unknown(tmp_path):
    # Steam rewrites a manifest when the state changes, to the second (the user's PC:
    # every .acf mtime matched a `state changed` line). A manifest much newer
    # than the waiting line means something happened the log did not say.
    root = steam_dir(tmp_path, WAIT, installed=["1000010"], mtime="2026-12-03 08:00:00")
    assert SteamUpdates(lambda: root).waiting("1000010") is None
    # a few seconds' drift is Steam's own (BG3: log 15:23:41, file 15:23:44)
    root2 = steam_dir(tmp_path / "b", WAIT, installed=["1000010"], mtime="2026-12-02 19:05:30")
    assert SteamUpdates(lambda: root2).waiting("1000010") == {"waiting": True, "bytes": 9147224864}


def test_a_wait_logged_before_rotation_is_still_read(tmp_path):
    # Steam keeps ONE previous file (4 MiB each on the user's PC); a wait that began
    # before the rotation is still the latest word on that app
    root = steam_dir(tmp_path, RESTART, previous=WAIT,
                     installed=["1000010"], mtime=WAIT_AT)
    assert SteamUpdates(lambda: root).waiting("1000010") == {"waiting": True, "bytes": 9147224864}


def test_the_current_file_overrides_the_previous_one(tmp_path):
    root = steam_dir(tmp_path, RUN + DONE, previous=WAIT,
                     installed=["1000010"], mtime=DONE_AT)
    assert SteamUpdates(lambda: root).waiting("1000010") is None


def test_an_app_whose_last_line_rotated_away_is_unknown(tmp_path):
    # older than both logs: we do not know, and unknown is never waiting
    root = steam_dir(tmp_path, RESTART, previous=RESTART,
                     installed=["1000010"], mtime=WAIT_AT)
    assert SteamUpdates(lambda: root).waiting("1000010") is None


def test_no_steam_no_logs_no_answer(tmp_path):
    assert SteamUpdates(lambda: None).waiting("1000010") is None
    empty = tmp_path / "NoLogs"
    (empty / "steamapps").mkdir(parents=True)
    assert SteamUpdates(lambda: empty).waiting("1000010") is None
    assert SteamUpdates(lambda: empty).all() == {}


def test_a_read_that_fails_is_not_remembered_as_nothing(tmp_path):
    root = steam_dir(tmp_path, WAIT, installed=["1000010"], mtime=WAIT_AT)
    calls = {"n": 0}

    def flaky(path, limit):
        calls["n"] += 1
        if calls["n"] == 1:
            raise PermissionError("Steam is rotating it")
        return steam_updates.read_tail(path, limit)
    upd = SteamUpdates(lambda: root, read=flaky)
    assert upd.waiting("1000010") is None           # no answer this time...
    assert upd.waiting("1000010") == {"waiting": True, "bytes": 9147224864}  # ...the next asks again


# --- the cache ----------------------------------------------------------------

def test_the_log_is_read_again_only_when_it_changes(tmp_path):
    root = steam_dir(tmp_path, WAIT, installed=["1000010"], mtime=WAIT_AT)
    reads = []

    def counting(path, limit):
        reads.append(Path(path).name)
        return steam_updates.read_tail(path, limit)
    upd = SteamUpdates(lambda: root, read=counting)
    for _ in range(5):
        assert upd.waiting("1000010")["waiting"] is True
    assert reads == ["content_log.txt"]               # once, not five times
    # Steam appends: the size moves, so it is read again — and the answer moves
    log = root / "logs" / "content_log.txt"
    with open(log, "ab") as f:
        f.write(RUN.encode())
    assert upd.waiting("1000010") is None
    assert reads == ["content_log.txt", "content_log.txt"]


def test_a_huge_log_is_read_from_its_tail_only(tmp_path):
    root = steam_dir(tmp_path, "", installed=["1000010"], mtime=WAIT_AT)
    noise = "[2026-12-01 00:00:00] Created download interface of type 'SteamCache' (7) to host cache\n"
    (root / "logs" / "content_log.txt").write_bytes((noise * 3000 + WAIT).encode())
    seen = []

    def spy(path, limit):
        data = steam_updates.read_tail(path, limit)
        seen.append(len(data))
        return data
    upd = SteamUpdates(lambda: root, read=spy, max_bytes=4096)
    assert upd.waiting("1000010") == {"waiting": True, "bytes": 9147224864}
    assert seen == [4096]


def test_parsing_cost_grows_with_the_log_not_faster():
    """Linear, not quadratic: a log 8x longer may cost about 8x, never 64x.
    Asserts the GROWTH (the growth, never a millisecond count)."""
    body = (WAIT + RUN + DONE + RESTART) * 200

    def best(data):
        times = []
        for _ in range(5):
            t = time.perf_counter()
            parse(data)
            times.append(time.perf_counter() - t)
        return min(times)
    small = best(body.encode())
    big = best((body * 8).encode())
    assert big / small < 24, f"8x the log cost {big / small:.1f}x"


def test_it_never_opens_steams_files_for_writing(tmp_path, monkeypatch):
    root = steam_dir(tmp_path, WAIT, installed=["1000010"], mtime=WAIT_AT)
    import builtins
    real_open = builtins.open
    modes = []

    def watching(file, mode="r", *a, **k):
        if str(root) in str(file):
            modes.append(mode)
        return real_open(file, mode, *a, **k)
    monkeypatch.setattr(builtins, "open", watching)
    SteamUpdates(lambda: root).waiting("1000010")
    assert modes and all(m in ("r", "rb") for m in modes), modes


# --- the route ------------------------------------------------------------------

@pytest.fixture
def app(tmp_path):
    from app import db
    from app.db import games_repo
    from app.providers.base import DetectedGame
    from app.server import create_app
    app = create_app(tmp_path / "data")
    app.config["OPENED"] = []
    app.config["URI_OPENER"] = app.config["OPENED"].append
    root = steam_dir(tmp_path, WAIT, installed=["1000010", "1000080"], mtime=WAIT_AT)
    app.config["STEAM_UPDATES"] = SteamUpdates(lambda: root)
    conn = db.connect(tmp_path / "data" / "library.db")
    games_repo.add_detected_games(conn, "steam", [
        DetectedGame("1000010", "Waiting Game", "C:\\Games\\W"),
        DetectedGame("1000080", "Quiet Game", "C:\\Games\\Q")])
    games_repo.add_detected_games(conn, "gog", [
        DetectedGame("1000010", "Same Id On GOG", "C:\\Games\\G")])
    conn.close()
    return app


def _id(client, title):
    return next(g["id"] for g in client.get("/api/games").get_json()
                if g["title"] == title)


def test_the_route_answers_only_for_a_waiting_steam_game(app):
    c = app.test_client()
    r = c.get(f"/api/games/{_id(c, 'Waiting Game')}/steam-update")
    assert r.get_json() == {"waiting": True, "bytes": 9147224864}
    assert c.get(f"/api/games/{_id(c, 'Quiet Game')}/steam-update").get_json() == {}
    # the same number on another store is not a Steam game
    assert c.get(f"/api/games/{_id(c, 'Same Id On GOG')}/steam-update").get_json() == {}
    assert c.get("/api/games/99999/steam-update").status_code == 404


def test_the_chip_hands_off_to_steams_downloads_page(app):
    r = app.test_client().post("/api/steam/downloads", json={})
    assert r.status_code == 200
    assert app.config["OPENED"] == ["steam://open/downloads"]


def test_the_suite_never_reads_the_real_steam(tmp_path):
    """conftest points the module's real-Steam finder at nothing, so a server a
    test builds can never paint a chip from the user's real log."""
    from app.server import create_app
    app = create_app(tmp_path)
    assert app.config["STEAM_UPDATES"].all() == {}
    assert steam_updates.steam_root() is None
