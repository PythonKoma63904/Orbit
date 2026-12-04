"""League of Legends' CLIENT time (lobby, queue, champ select, post-game) is
recorded beside its MATCH time, and one switch decides which counts.

The decision (round 26, "both"): orbit records both; League's page
shows them apart; a switch picks which one is League's playtime everywhere —
default matches only, so nothing changes until the user flips it.

The definitions these tests pin:
- a `game` session is the match program running (`…\\League of Legends\\Game`);
- a `client` session is League being OPEN at all — any process under
  `…\\League of Legends\\`, the match included (the client can be set to
  close during a match, so "the client process" alone would have holes);
- "in the client" on League's page = client time MINUS the matches inside it,
  so "12 h in matches · 3 h in the client" never counts a minute twice;
- with the switch on, League's playtime is its client sessions plus any match
  no client session covers (every match before this feature existed).
"""
from app import db
from app.db import games_repo
from app.providers.base import DetectedGame

T = "2026-11-20T{}:00+00:00"


def _conn(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    games_repo.upsert_detected(conn, "manual", [
        DetectedGame("lol", "League of Legends", "C:\\Riot\\League of Legends\\Game"),
        DetectedGame("p2", "Portal 2", "C:\\Games\\Portal 2")])
    return conn


def _game(conn, gid=1):
    return games_repo.get_game(conn, gid)


def _evening(conn):
    """19:00-22:00 League open; two matches inside (19:20-19:50, 20:30-21:10)."""
    games_repo.record_session(conn, 1, T.format("19:20"), T.format("19:50"), 1800)
    games_repo.record_session(conn, 1, T.format("20:30"), T.format("21:10"), 2400)
    games_repo.record_session(conn, 1, T.format("19:00"), T.format("22:00"),
                              3 * 3600, kind="client")


def test_client_time_is_recorded_but_counts_for_nothing_by_default(tmp_path):
    conn = _conn(tmp_path)
    _evening(conn)
    g = _game(conn)
    assert g["total_playtime_secs"] == 1800 + 2400
    assert g["last_played_at"] == T.format("21:10")
    stats = games_repo.compute_stats(conn)
    assert stats["totals"]["sessions"] == 2
    assert sorted(s["secs"] for s in stats["session_lengths"]) == [1800, 2400]
    assert games_repo.session_summary(conn, 1) == {"count": 2, "longest_secs": 2400}
    assert [s["duration_secs"] for s in games_repo.list_sessions(conn, 1)] == [2400, 1800]
    from app.orbit_achievements import gather_facts
    assert gather_facts(conn)["sessions"] == 2


def test_the_split_never_counts_a_minute_twice(tmp_path):
    conn = _conn(tmp_path)
    _evening(conn)
    assert games_repo.playtime_split(conn, 1) == {
        "match_secs": 4200, "client_secs": 3 * 3600 - 4200}
    # a game with no client stream has no split at all
    games_repo.record_session(conn, 2, T.format("10:00"), T.format("11:00"), 3600)
    assert games_repo.playtime_split(conn, 2) is None


def test_switching_on_counts_the_whole_evening_once_everywhere(tmp_path):
    conn = _conn(tmp_path)
    # a match from before this feature: no client session covers it
    games_repo.record_session(conn, 1, "2026-06-20T21:00:00+00:00",
                              "2026-06-20T21:30:00+00:00", 1800)
    _evening(conn)
    games_repo.set_counts_client_time(conn, True)
    assert games_repo.counts_client_time(conn) is True
    g = _game(conn)
    assert g["total_playtime_secs"] == 1800 + 3 * 3600
    assert g["last_played_at"] == T.format("22:00")
    stats = games_repo.compute_stats(conn)
    assert stats["totals"]["sessions"] == 2      # the old match + the evening
    assert sorted(s["secs"] for s in stats["session_lengths"]) == [1800, 10800]
    assert stats["totals"]["playtime_secs"] == 1800 + 3 * 3600
    assert games_repo.session_summary(conn, 1) == {"count": 2, "longest_secs": 10800}
    from app.orbit_achievements import gather_facts
    facts = gather_facts(conn)
    assert facts["sessions"] == 2 and facts["playtime_secs"] == 1800 + 10800
    # the split reads the same either way
    assert games_repo.playtime_split(conn, 1)["client_secs"] == 10800 - 4200


def test_switching_back_puts_everything_back_exactly(tmp_path):
    conn = _conn(tmp_path)
    _evening(conn)
    games_repo.record_session(conn, 2, T.format("10:00"), T.format("11:00"), 3600)
    before = [dict(_game(conn, i)) for i in (1, 2)]
    stats_before = games_repo.compute_stats(conn)
    games_repo.set_counts_client_time(conn, True)
    games_repo.set_counts_client_time(conn, True)      # twice is once
    games_repo.set_counts_client_time(conn, False)
    assert [dict(_game(conn, i)) for i in (1, 2)] == before
    assert games_repo.compute_stats(conn) == stats_before


def test_a_session_filed_while_switched_on_lands_once(tmp_path):
    """The real order: each match is filed when it ends, the client session
    when League closes (or its heartbeat, at the next start). The total may
    grow by the lobby part only — never by the matches a second time."""
    conn = _conn(tmp_path)
    games_repo.set_counts_client_time(conn, True)
    games_repo.record_session(conn, 1, T.format("19:20"), T.format("19:50"), 1800)
    assert _game(conn)["total_playtime_secs"] == 1800
    # the client's heartbeat filed at boot, then the real end: grow-only
    games_repo.record_session(conn, 1, T.format("19:00"), T.format("20:00"),
                              3600, kind="client")
    assert _game(conn)["total_playtime_secs"] == 3600
    games_repo.record_session(conn, 1, T.format("19:00"), T.format("20:00"),
                              3600, kind="client")
    assert _game(conn)["total_playtime_secs"] == 3600
    games_repo.record_session(conn, 1, T.format("20:30"), T.format("21:10"), 2400)
    games_repo.record_session(conn, 1, T.format("19:00"), T.format("22:00"),
                              3 * 3600, kind="client")
    assert _game(conn)["total_playtime_secs"] == 3 * 3600
    # and the switch back gives the matches alone
    games_repo.set_counts_client_time(conn, False)
    assert _game(conn)["total_playtime_secs"] == 4200
    assert _game(conn)["last_played_at"] == T.format("21:10")


def test_a_match_and_the_client_seen_in_the_same_tick_are_two_sessions(tmp_path):
    """orbit launched with League already in a match: the first tick sees the
    match and the client at once, so both start at the same instant. A session
    is its (game, KIND, start) — the old (game, start) key swallowed one."""
    conn = _conn(tmp_path)
    games_repo.record_session(conn, 1, T.format("19:00"), T.format("19:30"), 1800)
    games_repo.record_session(conn, 1, T.format("19:00"), T.format("19:40"), 2400,
                              kind="client")
    kinds = sorted(r[0] for r in conn.execute(
        "SELECT kind FROM play_sessions WHERE game_id = 1"))
    assert kinds == ["client", "game"]
    assert _game(conn)["total_playtime_secs"] == 1800


def test_a_client_session_survives_a_killed_orbit(tmp_path):
    conn = _conn(tmp_path)
    games_repo.save_open_sessions(conn, [
        (1, T.format("19:20"), T.format("19:40"), 1200),
        (1, T.format("19:00"), T.format("19:40"), 2400, "client")])
    assert games_repo.close_open_sessions(conn) == 2
    rows = sorted(tuple(r) for r in conn.execute(
        "SELECT kind, started_at, duration_secs FROM play_sessions"))
    assert rows == [("client", T.format("19:00"), 2400),
                    ("game", T.format("19:20"), 1200)]
    assert conn.execute("SELECT COUNT(*) FROM open_sessions").fetchone()[0] == 0
    assert _game(conn)["total_playtime_secs"] == 1200


def test_migration_0032_keeps_every_session_and_the_evening_in_progress(
        tmp_path, monkeypatch):
    from tests.test_db import _db_at_version
    conn = _db_at_version(tmp_path, monkeypatch, 30)
    conn.execute("INSERT INTO games (id, title, sort_title, provider, added_at,"
                 " updated_at, total_playtime_secs) VALUES"
                 " (1, 'League of Legends', 'league', 'manual', 'x', 'x', 1800)")
    conn.execute("INSERT INTO play_sessions (game_id, started_at, ended_at,"
                 " duration_secs) VALUES (1, ?, ?, 1800)",
                 (T.format("19:00"), T.format("19:30")))
    conn.execute("INSERT INTO open_sessions VALUES (1, ?, ?, 600)",
                 (T.format("20:00"), T.format("20:10")))
    conn.commit()
    assert db.migrate(conn) == db.latest_schema_version()
    assert [tuple(r) for r in conn.execute(
        "SELECT kind, duration_secs FROM play_sessions")] == [("game", 1800)]
    assert [tuple(r) for r in conn.execute(
        "SELECT game_id, kind, started_at, duration_secs FROM open_sessions")] == [
        (1, "game", T.format("20:00"), 600)]
    assert games_repo.counts_client_time(conn) is False
    assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
    assert games_repo.close_open_sessions(conn) == 1
    assert games_repo.get_game(conn, 1)["total_playtime_secs"] == 2400


def test_nothing_reads_the_raw_session_table_but_the_writers():
    """ONE definition of "a session that is play": `counted_sessions`. A reader
    that went to `play_sessions` directly would count League's client time on
    top of its matches (switch off) or count a match twice (switch on) — the
    Stats deck and a library card disagreeing is exactly how that shows."""
    import ast
    import re
    from pathlib import Path
    allowed = {"record_session", "playtime_split", "games_with_client_time"}
    reads = re.compile(r"\b(?:FROM|JOIN)\s+play_sessions\b", re.I)
    root = Path(__file__).resolve().parents[1] / "app"
    offenders = []
    for p in root.rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if (not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                    or fn.name in allowed):
                continue
            first = fn.body[0] if fn.body else None
            doc = first.value if isinstance(first, ast.Expr) else None
            offenders += [f"{p.name}:{fn.name}" for c in ast.walk(fn)
                          if isinstance(c, ast.Constant) and c is not doc
                          and isinstance(c.value, str) and reads.search(c.value)]
    assert offenders == [], offenders


# --- where League's two streams are watched, and the wiring -----------------

def _league_on_disk(root):
    """A League install as Riot lays it out (Riot's own antivirus-exception
    list: LeagueClient.exe, LeagueClientUx.exe, LeagueClientUxRender.exe in
    the League folder, League of Legends.exe in its Game folder)."""
    lol = root / "Riot Games" / "League of Legends"
    (lol / "Game").mkdir(parents=True)
    for name in ("LeagueClient.exe", "LeagueClientUx.exe", "Game/League of Legends.exe"):
        (lol / name).write_bytes(b"MZ")
    client = root / "Riot Games" / "Riot Client"
    client.mkdir()
    (client / "RiotClientServices.exe").write_bytes(b"MZ")
    return lol


def test_league_is_watched_as_its_matches_and_its_client(tmp_path):
    from app import riot
    lol = _league_on_disk(tmp_path)
    match = str(lol / "Game" / "League of Legends.exe")
    assert riot.watch_folders(match, str(lol / "Game")) == (
        str(lol / "Game"), str(lol))
    # added by its client exe: the match is still the Game folder, never the lobby
    assert riot.watch_folders(str(lol / "LeagueClient.exe"), str(lol)) == (
        str(lol / "Game"), str(lol))


def test_every_other_game_is_watched_as_before(tmp_path):
    from app import riot
    exe = tmp_path / "Portal 2" / "portal2.exe"
    assert riot.watch_folders(str(exe), str(exe.parent)) == (str(exe.parent), None)
    assert riot.watch_folders(None, "C:\\G") == ("C:\\G", None)
    # VALORANT has no lobby program apart from its game
    v = tmp_path / "VALORANT" / "live" / "VALORANT.exe"
    assert riot.watch_folders(str(v), str(v.parent)) == (str(v.parent), None)


def test_launching_league_watches_both(tmp_path, monkeypatch):
    from app.server import create_app
    lol = _league_on_disk(tmp_path)
    app = create_app(tmp_path / "data")
    client = app.test_client()
    gid = client.post("/api/games/manual", json={
        "title": "League of Legends",
        "exe_path": str(lol / "Game" / "League of Legends.exe")}).get_json()["id"]
    monkeypatch.setattr("app.launcher.subprocess.Popen", lambda cmd, cwd: None)
    tracked = []
    monkeypatch.setattr(app.config["WATCHER"], "track",
                        lambda *a, **kw: tracked.append((a, kw)))
    assert client.post(f"/api/games/{gid}/launch").status_code == 200
    assert tracked == [((gid, str(lol / "Game")), {"client_dir": str(lol)})]


def test_the_server_files_client_time_without_the_after_game_chores(tmp_path,
                                                                   monkeypatch):
    """A client session is filed and that is all: the save backup and the
    sidekick close belong to the end of a MATCH (the game's own session)."""
    from app import launcher, save_backup
    from app.server import create_app
    app = create_app(tmp_path)
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, "manual", [
        DetectedGame("lol", "League of Legends", "C:\\Riot\\League of Legends\\Game")])
    conn.close()
    chores = []
    monkeypatch.setattr(save_backup, "backup_on_session_end",
                        lambda *a, **kw: chores.append("backup"))
    monkeypatch.setattr(launcher, "close_sidekicks", lambda gid: chores.append("close"))
    hook = app.config["WATCHER"]._on_session_end
    hook(1, T.format("19:00"), T.format("22:00"), 10800, "client")
    assert chores == []
    hook(1, T.format("19:20"), T.format("19:50"), 1800)
    assert chores == ["backup", "close"]
    app.config["WATCHER"]._on_heartbeat([(1, T.format("23:00"), T.format("23:05"),
                                          300, "client")])
    conn = db.connect(app.config["DB_PATH"])
    assert games_repo.playtime_split(conn, 1) == {"match_secs": 1800,
                                                 "client_secs": 9000}
    assert [tuple(r) for r in conn.execute(
        "SELECT kind, duration_secs FROM open_sessions")] == [("client", 300)]
    conn.close()


def test_the_switch_and_the_split_over_the_api(tmp_path):
    from app.server import create_app
    app = create_app(tmp_path)
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, "manual", [
        DetectedGame("lol", "League of Legends", "C:\\Riot\\League of Legends\\Game"),
        DetectedGame("p2", "Portal 2", "C:\\Games\\Portal 2")])
    _evening(conn)
    conn.close()
    client = app.test_client()
    assert client.get("/api/playtime/client-time").get_json() == {
        "counts": False, "games": ["League of Legends"]}
    lol = client.get("/api/games/1").get_json()
    assert lol["playtime_split"] == {"match_secs": 4200, "client_secs": 6600,
                                     "counts_client": False}
    assert lol["total_playtime_secs"] == 4200
    assert client.get("/api/games/2").get_json()["playtime_split"] is None
    res = client.put("/api/playtime/client-time", json={"counts": True})
    assert res.get_json() == {"counts": True, "games": ["League of Legends"]}
    lol = client.get("/api/games/1").get_json()
    assert lol["total_playtime_secs"] == 10800
    assert lol["playtime_split"]["counts_client"] is True
    assert client.put("/api/playtime/client-time",
                      json={"counts": "yes"}).status_code == 400
