"""Hours from GOG Galaxy: the numbers are ADDED, one launcher once, and each
launcher's reading is listed beside the game.

The fake Galaxy file below has the columns the real `galaxy-2.0.db` has (read
off a real copy) and a realistic shape of data: Lanternfall with 760 h
on Xbox and 66 h on Epic that orbit shows as 0 h, Xbox-only games (Roblox,
Minecraft) orbit has no row for, a Steam game orbit already knows.
"""
import json
import sqlite3
from pathlib import Path

import pytest

from app import db, galaxy_hours
from app.db import games_repo
from app.providers.base import DetectedGame
from app.sync.base import OwnedGame
from tests.lock_probe import WriteProbe

USER = 48213590127440001
H = 3600


def make_galaxy(path: Path, games) -> Path:
    """games: [(release key, minutes, title, last played, [other releases])]."""
    c = sqlite3.connect(path)
    c.executescript("""
        CREATE TABLE GamePieceTypes (id INTEGER PRIMARY KEY, type TEXT UNIQUE);
        CREATE TABLE GamePieces (releaseKey TEXT, gamePieceTypeId INTEGER,
                                 userId INT64, value TEXT, languageId INTEGER);
        CREATE TABLE GameTimes (userId INT64, releaseKey TEXT, minutesInGame INTEGER);
        CREATE TABLE LastPlayedDates (userId INT64, gameReleaseKey TEXT,
                                      lastPlayedDate TEXT);
        INSERT INTO GamePieceTypes VALUES (57, 'allGameReleases'),
            (63, 'originalTitle'), (417, 'title'), (21, 'myRating');
    """)
    for key, minutes, title, last, others in games:
        c.execute("INSERT INTO GameTimes VALUES (?, ?, ?)", (USER, key, minutes))
        if title is not None:
            c.execute("INSERT INTO GamePieces VALUES (?, 417, NULL, ?, NULL)",
                      (key, json.dumps({"title": title})))
        c.execute("INSERT INTO GamePieces VALUES (?, 57, NULL, ?, NULL)",
                  (key, json.dumps({"releases": [key, *others]})))
        if last:
            c.execute("INSERT INTO LastPlayedDates VALUES (?, ?, ?)", (USER, key, last))
    c.commit()
    c.close()
    return path


USER_GALAXY = [
    ("xboxone_267695549", 45611, "Lanternfall", "2023-12-28 07:21:25",
     ["psn_CUSA07669_00", "epic_Lanternfall", "epic_LanternfallDevPlaytestI"]),
    ("epic_Lanternfall", 3997, "Lanternfall", None, ["xboxone_267695549"]),
    ("xboxone_342226876", 16277, "Roblox", "2022-12-24 11:14:37", []),
    ("xboxone_1828326430", 10016, "Minecraft", "2023-06-11 11:42:16", []),
    ("steam_381215", 34149, "Terraria", "2026-06-13 17:27:35", []),
    ("xboxone_1717113201", 36218, "Sea of Thieves", "2026-04-11 16:59:20", []),
    ("generic_56002199757530822", 5, "Dwarves: Glory, Death and Loot", None, []),
    ("gog_1207658924", 0, "Never played", None, []),     # 0 minutes: not a source
]


def conn_with_user_library(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    games_repo.upsert_owned(conn, "epic", [OwnedGame("Lanternfall", "Lanternfall")])
    games_repo.upsert_owned(conn, "steam", [OwnedGame("381215", "Terraria",
                                                      playtime_secs=34458 * 60)])
    # the user's Sea of Thieves is a Battle.net row Galaxy has no key for: by title
    games_repo.upsert_detected(conn, "battlenet", [DetectedGame(
        "Sea of Thieves", "Sea of Thieves", None)])
    return conn


def ids(conn):
    return {r["title"]: r["id"] for r in conn.execute("SELECT id, title FROM games")}


def sources(conn, gid):
    return {s["source"]: s["secs"] for s in games_repo.playtime_sources_for(conn, gid)}


@pytest.fixture
def galaxy(tmp_path):
    return make_galaxy(tmp_path / "galaxy-2.0.db", USER_GALAXY)


# --- reading -----------------------------------------------------------------

def test_reading_galaxy_gives_every_played_release_with_its_hours(galaxy):
    played = {p.key: p for p in galaxy_hours.read_galaxy(galaxy)}
    assert "gog_1207658924" not in played               # 0 minutes is no time
    f = played["xboxone_267695549"]
    assert (f.title, f.secs) == ("Lanternfall", 45611 * 60)
    assert f.last_played_at == "2023-12-28T07:21:25+00:00"   # Galaxy writes UTC
    assert "epic_Lanternfall" in f.releases
    assert played["epic_Lanternfall"].last_played_at is None


def test_galaxys_own_file_is_never_opened_only_a_copy(galaxy, monkeypatch):
    """Galaxy keeps its file open: SQLite is only ever pointed at a COPY, and
    the original's folder and bytes are exactly as they were."""
    opened = []
    real = sqlite3.connect

    def spy(database, *a, **k):
        opened.append(str(database))
        return real(database, *a, **k)
    monkeypatch.setattr(galaxy_hours.sqlite3, "connect", spy)
    before = sorted(p.name for p in galaxy.parent.iterdir())
    data = galaxy.read_bytes()
    assert galaxy_hours.read_galaxy(galaxy)
    assert opened and all(Path(p).resolve() != galaxy.resolve() and
                          str(galaxy) not in p for p in opened), opened
    assert sorted(p.name for p in galaxy.parent.iterdir()) == before
    assert galaxy.read_bytes() == data


def test_galaxy_not_installed_says_so_quietly(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    missing = tmp_path / "nope" / "galaxy-2.0.db"
    assert galaxy_hours.status(conn, missing) == {"installed": False, "last": None}
    assert galaxy_hours.file_stamp(missing) is None
    with pytest.raises(FileNotFoundError):
        galaxy_hours.read_galaxy(missing)


def test_a_file_that_is_not_galaxys_is_one_plain_error(tmp_path):
    bad = tmp_path / "galaxy-2.0.db"
    sqlite3.connect(bad).execute("CREATE TABLE x (y)").connection.close()
    with pytest.raises(galaxy_hours.GalaxyError):
        galaxy_hours.read_galaxy(bad)


def _user_galaxy_copy(tmp_path, galaxy, edit_sql):
    """A Galaxy file as a later GOG Galaxy would write it: `edit_sql` changes its
    tables or columns."""
    changed = make_galaxy(tmp_path / "changed-galaxy.db", USER_GALAXY)
    c = sqlite3.connect(changed)
    c.executescript(edit_sql)
    c.commit()
    c.close()
    return changed


CHANGED = "GOG Galaxy changed how it stores your hours, so orbit couldn't read them. Nothing was changed."


def test_a_galaxy_missing_a_table_orbit_reads_is_told_so_and_nothing_changes(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    before = [dict(r) for r in conn.execute("SELECT * FROM playtime_sources ORDER BY 1, 2")]
    games = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    stamp = [dict(r) for r in conn.execute("SELECT * FROM playtime_imports")]
    changed = _user_galaxy_copy(tmp_path, galaxy, "DROP TABLE LastPlayedDates;")
    with pytest.raises(galaxy_hours.GalaxyError) as exc:
        galaxy_hours.run(conn, changed)
    assert str(exc.value) == CHANGED
    assert [dict(r) for r in conn.execute("SELECT * FROM playtime_sources ORDER BY 1, 2")] == before
    assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == games
    assert [dict(r) for r in conn.execute("SELECT * FROM playtime_imports")] == stamp


def test_a_galaxy_missing_a_column_orbit_reads_is_told_so_and_nothing_changes(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    before = [dict(r) for r in conn.execute("SELECT * FROM playtime_sources ORDER BY 1, 2")]
    games = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    changed = _user_galaxy_copy(
        tmp_path, galaxy,
        "ALTER TABLE GameTimes RENAME COLUMN minutesInGame TO minutesPlayed;")
    with pytest.raises(galaxy_hours.GalaxyError) as exc:
        galaxy_hours.run(conn, changed)
    assert str(exc.value) == CHANGED
    assert [dict(r) for r in conn.execute("SELECT * FROM playtime_sources ORDER BY 1, 2")] == before
    assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == games


def test_the_schema_check_names_every_table_and_column_the_queries_use(tmp_path):
    """One list (galaxy_hours.REQUIRED) is the preflight; this keeps it honest
    against the SQL, so a new query column cannot be missed by the check."""
    import re
    sql = galaxy_hours._PLAYED_SQL + galaxy_hours._PIECES_SQL
    names = set(re.findall(r"[A-Za-z_]+", sql))
    for table, columns in galaxy_hours.REQUIRED.items():
        assert table in names, table
        assert set(columns) <= names, (table, set(columns) - names)


# --- matching and filing ---------------------------------------------------------

def test_hours_land_on_user_games_by_key_by_galaxys_same_game_list_and_by_title(
        tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    g = ids(conn)
    # Lanternfall is an Epic row in orbit; Galaxy's Xbox release lists epic_Lanternfall
    assert sources(conn, g["Lanternfall"]) == {"galaxy:xbox": 45611 * 60,
                                            "galaxy:epic": 3997 * 60}
    assert sources(conn, g["Terraria"]) == {"galaxy:steam": 34149 * 60}
    assert sources(conn, g["Sea of Thieves"]) == {"galaxy:xbox": 36218 * 60}


def test_lanternfall_is_no_longer_zero_hours_anywhere(tmp_path, galaxy):
    """The user's example: 0 h in orbit, 827 h in Galaxy (760 on Xbox + 66 on Epic).
    Two launchers, so both count — 827 h — and the Stats deck sees it too."""
    conn = conn_with_user_library(tmp_path)
    before = games_repo.compute_stats(conn)["totals"]["playtime_secs"]
    galaxy_hours.run(conn, galaxy)
    lanternfall = games_repo.get_game(conn, ids(conn)["Lanternfall"])
    assert games_repo.effective_playtime(lanternfall) == (45611 + 3997) * 60
    assert lanternfall["imported_last_played_at"] == "2023-12-28T07:21:25+00:00"
    after = games_repo.compute_stats(conn)["totals"]["playtime_secs"]
    assert after > before + 45611 * 60


def test_games_only_galaxy_knows_join_the_wall_under_their_platform(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    res = galaxy_hours.run(conn, galaxy)
    roblox = dict(conn.execute("SELECT * FROM games WHERE title = 'Roblox'").fetchone())
    # keyed exactly as orbit's own Xbox sync keys it (the titleId), so
    # connecting Xbox later folds onto this row instead of adding a twin
    assert (roblox["provider"], roblox["provider_game_id"]) == ("xbox", "342226876")
    assert (roblox["owned"], roblox["installed"], roblox["hidden"]) == (1, 0, 0)
    assert games_repo.effective_playtime(roblox) == 16277 * 60
    dwarves = conn.execute("SELECT provider, provider_game_id FROM games"
                           " WHERE title LIKE 'Dwarves%'").fetchone()
    assert tuple(dwarves) == ("galaxy", "generic_56002199757530822")
    assert res["added"] == 3 and sorted(res["new_ids"]) == res["new_ids"]
    assert "Never played" not in ids(conn)
    # and they are on the wall the library draws
    assert {"Roblox", "Minecraft"} <= {g["title"] for g in games_repo.list_games(conn)}


def test_a_space_less_folder_name_is_matched_the_way_the_matcher_reads_it(tmp_path):
    """The user's folder game is "HarrowKeep"; Galaxy's Xbox release is
    "Harrow Keep". The metadata matcher reads a space-less name as its
    words, and so does this — or the game would be on the wall twice."""
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    games_repo.upsert_detected(conn, "folder-abc", [DetectedGame(
        "d:\\games\\harrowkeep", "HarrowKeep", "D:\\Games\\HarrowKeep")])
    g = make_galaxy(tmp_path / "g.db", [
        ("xboxone_2093419399", 82, "Harrow Keep", None, [])])
    res = galaxy_hours.run(conn, g)
    assert res["added"] == 0
    assert sources(conn, 1) == {"galaxy:xbox": 82 * 60}


def test_a_steam_game_it_adds_can_be_installed(tmp_path):
    """The Steam sync's own install link; an Xbox game has none (Galaxy gives
    no store product id), and its Install button says to connect Xbox."""
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    g = make_galaxy(tmp_path / "g.db", [
        ("steam_1426210", 713, "It Takes Two", None, []),
        ("xboxone_342226876", 16277, "Roblox", None, [])])
    galaxy_hours.run(conn, g)
    urls = dict(conn.execute("SELECT title, store_url FROM games").fetchall())
    assert urls == {"It Takes Two": "steam://install/1426210", "Roblox": None}


def test_running_it_again_changes_nothing_and_adds_nothing(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    first = [dict(r) for r in conn.execute("SELECT * FROM playtime_sources ORDER BY 1, 2")]
    count = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]
    again = galaxy_hours.run(conn, galaxy)
    assert again["added"] == 0 and again["new_ids"] == []
    assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == count
    assert [dict(r) for r in conn.execute(
        "SELECT * FROM playtime_sources ORDER BY 1, 2")] == first


def test_a_game_galaxy_stops_reporting_loses_only_that_source(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    roblox = ids(conn)["Roblox"]
    conn.execute("INSERT INTO playtime_sources VALUES (?, 'other:xbox', 60, NULL)",
                 (roblox,))
    conn.commit()
    smaller = make_galaxy(tmp_path / "g2.db",
                          [r for r in USER_GALAXY if r[2] != "Roblox"])
    galaxy_hours.run(conn, smaller)
    assert sources(conn, roblox) == {"other:xbox": 60}      # never another importer's
    assert games_repo.get_game(conn, roblox) is not None     # never deleted (D8)
    assert games_repo.effective_playtime(games_repo.get_game(conn, roblox)) == 60


# --- what it must never do -----------------------------------------------------

def test_it_never_overwrites_hours_user_typed_or_orbit_timed(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    f = ids(conn)["Lanternfall"]
    games_repo.record_session(conn, f, "2026-01-01T10:00:00+00:00",
                              "2026-01-01T11:00:00+00:00", 3600)
    conn.execute("UPDATE games SET manual_playtime_secs = 7200 WHERE id = ?", (f,))
    conn.commit()
    galaxy_hours.run(conn, galaxy)
    g = games_repo.get_game(conn, f)
    assert (g["total_playtime_secs"], g["manual_playtime_secs"],
            g["account_playtime_secs"]) == (3600, 7200, None)
    t = games_repo.get_game(conn, ids(conn)["Terraria"])
    assert t["account_playtime_secs"] == 34458 * 60


def test_user_pick_user_title_and_user_hiding_survive_a_reimport(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    f, r = ids(conn)["Lanternfall"], ids(conn)["Roblox"]
    games_repo.set_playtime_pick(conn, f, "galaxy:epic")
    games_repo.update_user_fields(conn, r, {"title": "ROBLOX (kids)"})
    games_repo.set_hidden(conn, r, True)
    galaxy_hours.run(conn, galaxy)
    lanternfall = games_repo.get_game(conn, f)
    assert lanternfall["playtime_pick"] == "galaxy:epic"
    assert games_repo.effective_playtime(lanternfall) == 3997 * 60
    roblox = games_repo.get_game(conn, r)
    assert (roblox["title"], roblox["hidden"]) == ("ROBLOX (kids)", 1)
    assert conn.execute("SELECT COUNT(*) FROM games WHERE provider = 'xbox'"
                        " AND provider_game_id = '342226876'").fetchone()[0] == 1


def test_a_scan_and_a_sync_keep_the_games_it_added(tmp_path, galaxy):
    """New games from Galaxy-only platforms must survive scans: the Xbox
    detector's sweep only touches rows it marked installed, and orbit's own
    Xbox sync (keyed by titleId too) folds onto the same row."""
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    roblox = ids(conn)["Roblox"]
    games_repo.upsert_detected(conn, "xbox", [])
    games_repo.upsert_detected(conn, "steam", [])
    assert games_repo.get_game(conn, roblox)["owned"] == 1
    games_repo.upsert_owned(conn, "xbox", [OwnedGame(
        "342226876", "Roblox", store_url="ms-windows-store://pdp/?productid=X")])
    assert conn.execute("SELECT COUNT(*) FROM games WHERE title = 'Roblox'"
                        ).fetchone()[0] == 1
    g = games_repo.get_game(conn, roblox)
    assert g["store_url"] and games_repo.effective_playtime(g) == 16277 * 60


def test_no_write_lock_is_held_while_galaxys_file_is_read(tmp_path, galaxy):
    """The copy and parse of a 40 MB file happen before orbit's database is
    written; the playtime watcher's `record_session` can always get in."""
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)                 # the second run has rows to replace
    probe = WriteProbe(tmp_path / "library.db")

    def reading(path):
        probe("while reading Galaxy")
        return galaxy_hours.read_galaxy(path)
    galaxy_hours.run(conn, galaxy, read=reading)
    assert probe.attempts == 1 and probe.locked == []
    assert not conn.in_transaction


def test_a_failed_import_changes_nothing(tmp_path, galaxy, monkeypatch):
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    before = [dict(r) for r in conn.execute("SELECT * FROM playtime_sources")]
    count = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]

    def boom(*a, **k):
        raise sqlite3.OperationalError("disk I/O error")
    monkeypatch.setattr(games_repo, "replace_imported_hours", boom)
    extra = make_galaxy(tmp_path / "g3.db", USER_GALAXY + [
        ("xboxone_1", 600, "Brand New", None, [])])
    with pytest.raises(sqlite3.OperationalError):
        galaxy_hours.run(conn, extra)
    assert [dict(r) for r in conn.execute("SELECT * FROM playtime_sources")] == before
    assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == count


# --- the scheduled scan's refresh ------------------------------------------------

def test_the_schedule_never_imports_until_user_has_pressed_the_button(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    read = []
    assert galaxy_hours.refresh_if_changed(
        conn, galaxy, read=lambda p: read.append(p) or []) is None
    assert read == []


def test_the_schedule_rereads_galaxy_only_when_its_file_changed(tmp_path, galaxy):
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, galaxy)
    reads = []

    def counting(path):
        reads.append(path)
        return galaxy_hours.read_galaxy(path)
    assert galaxy_hours.refresh_if_changed(conn, galaxy, read=counting) is None
    assert reads == []
    c = sqlite3.connect(galaxy)
    c.execute("UPDATE GameTimes SET minutesInGame = minutesInGame + 60"
              " WHERE releaseKey = 'xboxone_342226876'")
    c.commit()
    c.close()
    res = galaxy_hours.refresh_if_changed(conn, galaxy, read=counting)
    assert len(reads) == 1 and res["added"] == 0
    assert sources(conn, ids(conn)["Roblox"]) == {"galaxy:xbox": (16277 + 60) * 60}


def test_the_scheduled_cycle_runs_the_refresh_and_queues_new_games_for_art(tmp_path, galaxy):
    from app.scheduler import ScanScheduler
    conn = conn_with_user_library(tmp_path)
    galaxy_hours.run(conn, smaller := make_galaxy(
        tmp_path / "old.db", [r for r in USER_GALAXY if r[2] != "Roblox"]))
    conn.execute("UPDATE playtime_imports SET file_stamp = 'older'")
    conn.commit()
    conn.close()
    queued = []

    class Worker:
        def enqueue(self, ids):
            queued.extend(ids)

        def enqueue_unmatched(self, **kw):
            pass

        def enqueue_coop_missing(self):
            pass
    s = ScanScheduler(tmp_path / "library.db", tmp_path, [], [], Worker(),
                      has_keys=lambda: True, settings_loader=lambda: {},
                      galaxy_db=lambda: galaxy)
    out = s.run_once()
    assert out["galaxy_hours"] == {"games": 6, "added": 1}
    check = db.connect(tmp_path / "library.db")
    assert queued == [ids(check)["Roblox"]]
    assert smaller.exists()


# --- the Settings row and the game page, over HTTP ------------------------------

@pytest.fixture
def client(tmp_path, galaxy):
    from app.server import create_app
    app = create_app(tmp_path / "data")
    app.config["GALAXY_DB"] = galaxy
    app.config["HAS_KEYS"] = lambda: False
    conn = db.connect(tmp_path / "data" / "library.db")
    games_repo.upsert_owned(conn, "epic", [OwnedGame("Lanternfall", "Lanternfall")])
    conn.close()
    return app.test_client()


def test_the_settings_row_brings_the_hours_in_and_reports_it(client):
    assert client.get("/api/playtime/galaxy").get_json() == {
        "installed": True, "last": None}
    res = client.post("/api/playtime/galaxy").get_json()
    # Lanternfall is the user's; Roblox, Minecraft, Terraria, Sea of Thieves and the
    # Galaxy-only Dwarves are not in this library yet
    assert res["added"] == 5 and res["games"] == 6
    assert "new_ids" not in res
    last = client.get("/api/playtime/galaxy").get_json()["last"]
    assert (last["games"], last["added"]) == (6, 5) and last["imported_at"]


def test_the_settings_row_without_galaxy(client, tmp_path):
    client.application.config["GALAXY_DB"] = tmp_path / "gone" / "galaxy-2.0.db"
    assert client.get("/api/playtime/galaxy").get_json()["installed"] is False
    r = client.post("/api/playtime/galaxy")
    assert r.status_code == 404 and "isn't installed" in r.get_json()["error"]


def test_the_settings_row_says_a_changed_galaxy_plainly(client, tmp_path, galaxy):
    """The message the Settings status line shows (its err.message)."""
    client.application.config["GALAXY_DB"] = _user_galaxy_copy(
        tmp_path, galaxy, "DROP TABLE GameTimes;")
    r = client.post("/api/playtime/galaxy")
    assert r.status_code == 503 and r.get_json()["error"] == CHANGED
    assert client.get("/api/playtime/galaxy").get_json()["last"] is None

def test_the_game_page_lists_every_source_and_takes_user_pick(client):
    client.post("/api/playtime/galaxy")
    lanternfall = next(g for g in client.get("/api/games").get_json()
                    if g["title"] == "Lanternfall")
    assert lanternfall["imported_playtime_secs"] == 45611 * 60
    detail = client.get(f"/api/games/{lanternfall['id']}").get_json()
    assert [s["source"] for s in detail["playtime_sources"]] == [
        "galaxy:xbox", "galaxy:epic"]
    r = client.patch(f"/api/games/{lanternfall['id']}",
                     json={"playtime_pick": "galaxy:epic"})
    assert r.status_code == 200
    assert (r.get_json()["playtime_pick"], r.get_json()["picked_import_secs"]) == (
        "galaxy:epic", 3997 * 60)
    for bad in ("galaxy:psn", "steam", 7, ""):
        assert client.patch(f"/api/games/{lanternfall['id']}",
                            json={"playtime_pick": bad}).status_code == 400
    # the hours the user typed are a source the user can pick, too
    assert client.patch(f"/api/games/{lanternfall['id']}",
                        json={"playtime_pick": "manual"}).status_code == 200
    back = client.patch(f"/api/games/{lanternfall['id']}",
                        json={"playtime_pick": None}).get_json()
    assert back["playtime_pick"] is None and back["picked_import_secs"] is None


def test_a_fold_never_deletes_a_row_that_holds_only_user_pick(tmp_path):
    """Which number counts is the user's choice (`playtime_pick`), so a provider's id
    fold (scan_service._USER_DATA) treats it like a note or a favourite: the row the user
    picked on survives, keyed the new way, pick and all."""
    from app import scan_service
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    for pid, owned in (("hs_beta", 0), ("wtcg", 1)):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id, owned,"
            " account_playtime_secs, added_at, updated_at) VALUES ('Brightwick',"
            " 'brightwick', 'battlenet', ?, ?, 3600, '2026-01-01', '2026-01-01')",
            (pid, owned))
    conn.commit()
    games_repo.set_playtime_pick(conn, 1, "orbit")
    scan_service.fold_renamed_ids(conn, "battlenet", {"hs_beta": "wtcg"})
    (only,) = [dict(r) for r in conn.execute("SELECT * FROM games")]
    assert (only["id"], only["provider_game_id"], only["playtime_pick"]) == (
        1, "wtcg", "orbit")


def test_the_game_page_view_lists_each_launcher_and_adds_up_to_the_total(
        client, tmp_path):
    """Each launcher's hours sit beside the game, one row per launcher. Terraria: Steam's own number
    and Galaxy's reading of Steam are one launcher (counted once, both shown);
    Lanternfall: Xbox and Epic are two (both counted)."""
    conn = db.connect(tmp_path / "data" / "library.db")
    games_repo.upsert_owned(conn, "steam", [OwnedGame("381215", "Terraria",
                                                      playtime_secs=34458 * 60)])
    conn.close()
    client.post("/api/playtime/galaxy")
    games = {g["title"]: g for g in client.get("/api/games").get_json()}
    terraria = client.get(f"/api/games/{games['Terraria']['id']}").get_json()
    view = terraria["hours_by_launcher"]
    assert [(r["key"], r["secs"]) for r in view["launchers"]] == [("steam", 34458 * 60)]
    assert [r["source"] for r in view["launchers"][0]["readings"]] == [
        "account", "galaxy:steam"]
    assert view["total"] == 34458 * 60 == games_repo.effective_playtime(terraria)
    lanternfall = client.get(f"/api/games/{games['Lanternfall']['id']}").get_json()
    view = lanternfall["hours_by_launcher"]
    assert [(r["key"], r["secs"]) for r in view["launchers"]] == [
        ("xbox", 45611 * 60), ("epic", 3997 * 60)]
    assert view["total"] == (45611 + 3997) * 60 == sum(
        r["counted_secs"] for r in view["launchers"])
