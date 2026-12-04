import json
import os
import shutil
import zipfile
from unittest import mock

import pytest

from app import backup, config, db
from app.db import games_repo
from app.providers.base import DetectedGame


def _seed(base):
    config.ensure_data_layout(base)
    conn = db.connect(base / "library.db")
    db.migrate(conn)
    games_repo.add_detected_games(conn, "steam", [
        DetectedGame("620", "Portal 2", "C:\\X", exe_path="C:\\X\\p.exe")])
    conn.close()
    config.save_settings(base, {**config.DEFAULT_SETTINGS,
                                "igdb_client_id": "SECRET", "sgdb_api_key": "KEY"})
    (base / "media" / "covers").mkdir(parents=True, exist_ok=True)
    (base / "media" / "covers" / "1.jpg").write_bytes(b"img")


def test_export_then_import_round_trip(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    zip_path = backup.export_backup(src, tmp_path / "out")
    assert zip_path.exists()
    with zipfile.ZipFile(zip_path) as z:
        s = json.loads(z.read("settings.json"))
        assert s["igdb_client_id"] == "" and s["sgdb_api_key"] == ""   # secrets stripped
        assert "media/covers/1.jpg" in z.namelist()

    dst = tmp_path / "dst"
    config.ensure_data_layout(dst)
    res = backup.import_backup(dst, zip_path)
    assert res["games"] == 1
    conn = db.connect(dst / "library.db")
    assert conn.execute("SELECT title FROM games").fetchone()["title"] == "Portal 2"
    conn.close()
    assert (dst / "media" / "covers" / "1.jpg").read_bytes() == b"img"


def test_export_includes_secrets_when_asked(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    zip_path = backup.export_backup(src, tmp_path / "out", include_secrets=True)
    with zipfile.ZipFile(zip_path) as z:
        assert json.loads(z.read("settings.json"))["igdb_client_id"] == "SECRET"


def test_a_failed_media_restore_leaves_the_live_library_alone(tmp_path,
                                                              monkeypatch):
    """The DB used to be swapped in first, so a media failure half-way through
    left the user with the restored library already in place AND the message
    'import failed — the file may be corrupt.'"""
    src = tmp_path / "src"
    _seed(src)
    zip_path = backup.export_backup(src, tmp_path / "out")

    live = tmp_path / "live"
    config.ensure_data_layout(live)
    conn = db.connect(live / "library.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "The Live Library", "C:\\live.exe")
    conn.close()

    monkeypatch.setattr(backup.shutil, "rmtree",
                        lambda *a, **k: (_ for _ in ()).throw(OSError("locked")))
    with pytest.raises(OSError):
        backup.import_backup(live, zip_path)

    conn = db.connect(live / "library.db")
    titles = [r["title"] for r in conn.execute("SELECT title FROM games")]
    conn.close()
    assert titles == ["The Live Library"]
    assert not (live / "library.db.incoming").exists()


def test_import_refuses_newer_schema(tmp_path):
    base = tmp_path / "dst"
    config.ensure_data_layout(base)
    zip_path = tmp_path / "future.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("library.db", b"")
        z.writestr("manifest.json", json.dumps({"app": "orbit", "schema_version": 999}))
    with pytest.raises(backup.BackupError, match="newer version"):
        backup.import_backup(base, zip_path)


def test_import_rejects_non_backup(tmp_path):
    base = tmp_path / "dst"
    config.ensure_data_layout(base)
    zip_path = tmp_path / "random.zip"
    with zipfile.ZipFile(zip_path, "w") as z:
        z.writestr("hello.txt", "hi")
    with pytest.raises(backup.BackupError):
        backup.import_backup(base, zip_path)


def test_import_never_writes_outside_the_data_dir(tmp_path):
    """A media entry with '..' (or an absolute path) must not escape the data
    dir — zip names are attacker-controlled if a backup ever comes from
    someone else. Hostile entries are skipped; the rest imports normally."""
    src = tmp_path / "src"
    _seed(src)
    zip_path = backup.export_backup(src, tmp_path / "out")
    with zipfile.ZipFile(zip_path, "a") as z:
        z.writestr("media/../../escaped.txt", "outside!")
        z.writestr("media/covers/../../../escaped2.txt", "outside!")

    dst = tmp_path / "importbase" / "dst"
    config.ensure_data_layout(dst)
    res = backup.import_backup(dst, zip_path)
    assert res["games"] == 1                                  # import still works
    assert (dst / "media" / "covers" / "1.jpg").exists()      # good file restored
    escaped = [p for p in tmp_path.rglob("escaped*.txt")]
    assert escaped == []                                      # nothing escaped


def test_an_interrupted_export_leaves_nothing_that_looks_valid(tmp_path, monkeypatch):
    """A truncated backup must not pass inspection.

    `manifest.json` used to be written third, before the thousands of media
    entries, straight into the final filename. An export interrupted part-way
    (window closed, disk full) therefore left a file sitting among the good
    backups whose manifest read perfectly, so `read_manifest` and
    /api/backup/inspect both called it healthy — 2.4 MB with the database and
    almost none of the art (measured, round 23). It is the one a user restores
    from a year later.
    """
    base = tmp_path / "data"
    (base / "media").mkdir(parents=True)
    conn = db.connect(base / "library.db")
    db.migrate(conn)
    conn.close()
    for i in range(6):
        (base / "media" / f"cover{i}.jpg").write_bytes(b"art" * 100)
    dest = tmp_path / "out"

    real_write = zipfile.ZipFile.write
    calls = {"n": 0}

    def die_partway(self, filename, arcname=None, **kw):
        calls["n"] += 1
        if calls["n"] > 3:
            raise OSError("There is not enough space on the disk")
        return real_write(self, filename, arcname, **kw)

    monkeypatch.setattr(zipfile.ZipFile, "write", die_partway)
    with pytest.raises(OSError):
        backup.export_backup(base, dest)

    leftovers = sorted(p.name for p in dest.iterdir())
    assert not [p for p in leftovers if p.endswith(".zip")], (
        f"an interrupted export left a .zip behind: {leftovers}")
    assert not [p for p in leftovers if p.endswith(".part")], (
        f"the part-file was not cleaned up: {leftovers}")


def test_an_unreadable_manifest_says_so(tmp_path):
    """A bad manifest is a bad backup, not a server error.

    `schema_version: null` and `"abc"` escaped as TypeError/ValueError and
    surfaced as the route's generic "the file may be corrupt", which is true and
    useless. A MISSING key still means 0 — that is a legacy backup, not an error.
    """
    base = tmp_path / "data"
    base.mkdir()
    for payload in ('{"schema_version": null}', '{"schema_version": "abc"}',
                    "not json at all"):
        z = tmp_path / "b.zip"
        with zipfile.ZipFile(z, "w") as zf:
            zf.writestr("library.db", b"")
            zf.writestr("manifest.json", payload)
        with pytest.raises(backup.BackupError) as exc:
            backup.import_backup(base, z)
        assert "manifest" in str(exc.value).lower(), str(exc.value)


def test_a_failed_restore_leaves_the_library_and_its_art_matched(tmp_path):
    """The DB and the media tree are only meaningful together.

    Media files are named by game id, so "old library + backup's artwork" means
    every cover, hero and logo belongs to a different game. The old order wiped
    `media/` first and swapped the DB last: measured in round 23, a media
    extraction that failed part-way kept the 296-game DB intact and left the
    media tree at 6 files, five of them the donor backup's bytes under the old
    library's ids. Both halves are staged and swapped together now.
    """
    base = tmp_path / "data"
    (base / "media").mkdir(parents=True)
    conn = db.connect(base / "library.db")
    db.migrate(conn)
    conn.execute("INSERT INTO games (title, sort_title, provider, added_at,"
                 " updated_at) VALUES ('MINE', 'mine', 'steam', 'x', 'x')")
    conn.commit()
    conn.close()
    mine = base / "media" / "1.jpg"
    mine.write_bytes(b"my own art")

    # a backup whose media entry cannot be written (a directory is in the way)
    z = tmp_path / "b.zip"
    other = tmp_path / "other.db"
    oconn = db.connect(other)
    db.migrate(oconn)
    oconn.execute("INSERT INTO games (title, sort_title, provider, added_at,"
                  " updated_at) VALUES ('THEIRS', 'theirs', 'steam', 'x', 'x')")
    oconn.commit()
    oconn.close()
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(other, "library.db")
        zf.writestr("manifest.json", json.dumps(
            {"app": "orbit", "schema_version": db.latest_schema_version()}))
        zf.writestr("media/1.jpg", b"their art")
        zf.writestr("media/blocked/x.jpg", b"their art")

    real_copy = shutil.copyfileobj
    seen = {"n": 0}

    def die_on_the_second_file(src, dst, *a, **kw):
        seen["n"] += 1
        if seen["n"] > 2:                     # the DB, one cover, then fail
            raise OSError("There is not enough space on the disk")
        return real_copy(src, dst, *a, **kw)

    with mock.patch.object(shutil, "copyfileobj", die_on_the_second_file):
        with pytest.raises(OSError):
            backup.import_backup(base, z)

    conn = db.connect(base / "library.db")
    titles = [r["title"] for r in conn.execute("SELECT title FROM games")]
    conn.close()
    assert titles == ["MINE"], f"the live library was replaced anyway: {titles}"
    assert mine.read_bytes() == b"my own art", (
        "the live library kept its own database but got the BACKUP's artwork — "
        "every cover would belong to a different game")
    assert not (base / "library.db.incoming").exists(), "orphaned incoming DB"
    assert not (base / "media.incoming").exists(), "orphaned incoming media"


def test_a_restore_clears_the_wal_sidecars(tmp_path):
    """`library.db-wal` belongs to the database it was written for.

    With WAL enabled (round 23) the sidecars sit next to `library.db`. After the
    swap they describe a database that is no longer there; left in place they are
    at best stale and at worst applied to the restored file.
    """
    base = tmp_path / "data"
    (base / "media").mkdir(parents=True)
    conn = db.connect(base / "library.db")       # WAL: creates the sidecars
    db.migrate(conn)
    conn.execute("INSERT INTO games (title, sort_title, provider, added_at,"
                 " updated_at) VALUES ('OLD', 'old', 'steam', 'x', 'x')")
    conn.commit()
    conn.close()
    # after a clean close SQLite checkpoints and removes its own sidecars, so
    # stand in the ones a crash (or a still-running app) would have left
    (base / "library.db-wal").write_bytes(b"stale wal from the old database")
    (base / "library.db-shm").write_bytes(b"stale shm")

    other = tmp_path / "other.db"
    oconn = db.connect(other)
    db.migrate(oconn)
    oconn.close()
    z = tmp_path / "b.zip"
    with zipfile.ZipFile(z, "w") as zf:
        zf.write(other, "library.db")
        zf.writestr("manifest.json", json.dumps(
            {"app": "orbit", "schema_version": db.latest_schema_version()}))

    backup.import_backup(base, z)
    assert not (base / "library.db-wal").exists(), "stale -wal survived the swap"
    assert not (base / "library.db-shm").exists(), "stale -shm survived the swap"


# ---------------------------------------------------------------------------
# "What changed since your last backup" (idea-backup-diff)
#
# The card was written on the premise that the manifest can answer this. It
# could not: it recorded the app name, the schema number, a date and whether
# secrets rode along — nothing about what was IN the library. So the manifest
# records counts now, and the status call compares them with today's.
# ---------------------------------------------------------------------------


def _add_game(base, title, added_at=None):
    conn = db.connect(base / "library.db")
    conn.execute("INSERT INTO games (title, sort_title, provider, added_at,"
                 " updated_at) VALUES (?, ?, 'steam', ?, ?)",
                 (title, title.lower(), added_at or "2030-01-01T00:00:00+00:00",
                  "2030-01-01T00:00:00+00:00"))
    conn.commit()
    conn.close()


def test_the_manifest_records_what_was_in_the_library(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    zip_path = backup.export_backup(src, src / "exports")
    m = backup.read_manifest(zip_path)
    assert m["games"] == 1
    assert m["collections"] == 0
    assert m["settings_fingerprint"]


def test_the_fingerprint_ignores_whether_secrets_rode_along(tmp_path):
    """Otherwise every backup taken with the checkbox in the other position
    would report 'settings changed' when nothing had."""
    src = tmp_path / "src"
    _seed(src)
    with_secrets = backup.read_manifest(
        backup.export_backup(src, src / "a", include_secrets=True))
    without = backup.read_manifest(backup.export_backup(src, src / "b"))
    assert with_secrets["settings_fingerprint"] == without["settings_fingerprint"]


def test_status_says_plainly_when_there_is_no_backup_at_all(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    status = backup.backup_status(src)
    assert status["backup"] is None
    assert status["now"]["games"] == 1
    assert status["added_since"] is None


def test_status_counts_the_games_added_since_the_last_zip(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    backup.export_backup(src, src / "exports")
    _add_game(src, "Later One")
    _add_game(src, "Later Two")
    status = backup.backup_status(src)
    assert status["backup"]["games"] == 1        # what the zip holds
    assert status["now"]["games"] == 3           # what is here now
    assert status["added_since"] == 2


def test_status_notices_a_settings_change(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    backup.export_backup(src, src / "exports")
    same = backup.backup_status(src)
    assert same["backup"]["settings"] == same["now"]["settings"]
    settings = config.load_settings(src)
    settings["display"] = {**settings.get("display", {}), "show_titles": True}
    config.save_settings(src, settings)
    status = backup.backup_status(src)
    assert status["backup"]["settings"] != status["now"]["settings"]


def test_status_reads_the_newest_zip_when_there_are_several(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    old = backup.export_backup(src, src / "exports")
    _add_game(src, "Between")
    backup.export_backup(src, src / "exports")
    os.utime(old, (1, 1))                        # unmistakably older
    assert backup.backup_status(src)["backup"]["games"] == 2


def test_a_backup_from_before_this_feature_still_reports_its_date(tmp_path):
    """A legacy manifest has no counts. That is not an error and it is not
    'nothing changed' — the new-games number is still answerable from the
    games' own dates, and the rest reports as unknown."""
    src = tmp_path / "src"
    _seed(src)
    (src / "exports").mkdir(parents=True, exist_ok=True)
    legacy = src / "exports" / "universal-library-backup-2026-01-01-0000.zip"
    with zipfile.ZipFile(legacy, "w") as z:
        z.writestr("manifest.json", json.dumps(
            {"app": "orbit", "schema_version": 1,
             "created_at": "2026-01-01T00:00:00+00:00"}))
    _add_game(src, "Old One", added_at="2020-06-01T00:00:00+00:00")
    _add_game(src, "New One", added_at="2026-06-01T00:00:00+00:00")
    status = backup.backup_status(src)
    assert status["backup"]["games"] is None
    assert status["backup"]["settings"] is None
    # counted from the games' own dates: "New One" and the seeded game (added
    # at test time) post-date the zip, "Old One" does not
    assert status["added_since"] == 2


def test_status_survives_an_unreadable_zip_in_the_folder(tmp_path):
    src = tmp_path / "src"
    _seed(src)
    (src / "exports").mkdir(parents=True, exist_ok=True)
    (src / "exports" / "universal-library-backup-junk.zip").write_bytes(b"not a zip")
    status = backup.backup_status(src)
    assert status["backup"]["created_at"] is None      # nothing to read
    assert status["added_since"] is None
    assert status["now"]["games"] == 1


# --- restoring settings (2026-09-08) ----------------------------------------

def test_a_restore_brings_the_users_settings_back(tmp_path):
    """The requirement: a restore that cannot bring the old settings back the
    way they were is a problem.

    Nothing covered `restore_settings` at all before this — the flag, the route
    and the button all existed and no test ever asked whether the settings
    actually came back.
    """
    from app import backup, config
    src = tmp_path / "src"
    config.ensure_data_layout(src)
    s = config.load_settings(src)
    s["auto_scan"]["interval_hours"] = 12
    s["display"]["theme"] = "nebula"
    config.save_settings(src, s)
    zip_path = backup.export_backup(src, tmp_path / "out")

    # now wreck the live settings, exactly as a reinstall or a bad day would
    ruined = config.load_settings(src)
    ruined["auto_scan"]["interval_hours"] = 0
    ruined["display"]["theme"] = "light"
    config.save_settings(src, ruined)
    assert config.load_settings(src)["auto_scan"]["interval_hours"] == 0

    backup.import_backup(src, zip_path, restore_settings=True)
    back = config.load_settings(src)
    assert back["auto_scan"]["interval_hours"] == 12, (
        "the restored scan interval did not come back")
    assert back["display"]["theme"] == "nebula", "the restored theme did not come back"


def test_a_restore_is_not_hidden_by_the_settings_memo(tmp_path, monkeypatch):
    """`import_backup` writes settings.json directly, NOT through
    `save_settings()` — so it goes behind the process-wide memo that
    `load_settings` keeps. The memo is keyed on (mtime_ns, size), which
    normally notices; this pins the case where it cannot, by freezing the
    stamp so a stale answer is the only possible failure.
    """
    from app import backup, config
    src = tmp_path / "src"
    config.ensure_data_layout(src)
    s = config.load_settings(src)
    s["display"]["theme"] = "nebula"
    config.save_settings(src, s)
    zip_path = backup.export_backup(src, tmp_path / "out")
    ruined = config.load_settings(src)
    ruined["display"]["theme"] = "light"
    config.save_settings(src, ruined)
    config.load_settings(src)                       # prime the memo

    frozen = config._stamp(config.settings_path(src))
    monkeypatch.setattr(config, "_stamp", lambda _p: frozen)
    backup.import_backup(src, zip_path, restore_settings=True)
    assert config.load_settings(src)["display"]["theme"] == "nebula", (
        "the memo served pre-restore settings; import_backup must clear it")


def test_a_restore_told_to_leave_settings_alone_does(tmp_path):
    """Restoring settings is the default now, but unticking "Also restore my
    settings" is still a real choice: the library comes back and every setting
    on this PC stays exactly as it is."""
    from app import backup, config
    src = tmp_path / "src"
    config.ensure_data_layout(src)
    s = config.load_settings(src); s["display"]["theme"] = "nebula"
    config.save_settings(src, s)
    zip_path = backup.export_backup(src, tmp_path / "out")
    keep = config.load_settings(src); keep["display"]["theme"] = "light"
    config.save_settings(src, keep)

    res = backup.import_backup(src, zip_path, restore_settings=False)
    assert config.load_settings(src)["display"]["theme"] == "light"
    assert res["settings_restored"] is False


# --- a restore brings the user's settings back, and only theirs (2026-10-27) -
#
# The requirement for settings: a restore that cannot bring the old settings
# back the way they were is a problem. The Restore button always asked for
# settings, and `import_backup` wrote the backup's settings.json BYTE FOR BYTE:
# every export made with "Include my API keys" unticked (the default) carries
# the keys blank, so restoring one's own backup wiped the IGDB and SteamGridDB
# keys (audit PERS-06); a backup that predates a setting dropped the current
# value of it; the port and the Start-with-Windows mirror of THIS PC were
# overwritten with another moment's; and a damaged settings file in a backup
# was written over the good one after the library had already been replaced.


def _settings(base, change):
    s = config.load_settings(base)
    change(s)
    config.save_settings(base, s)


def _zip_settings(zip_path):
    with zipfile.ZipFile(zip_path) as z:
        return json.loads(z.read("settings.json"))


def _titles(base):
    conn = db.connect(base / "library.db")
    try:
        return [r["title"] for r in conn.execute("SELECT title FROM games")]
    finally:
        conn.close()


def _old_schema_db(path, upto, title="Old Friend"):
    """A database exactly as an older orbit left it: migrations 1..`upto`."""
    conn = db.connect(path)
    conn.execute("CREATE TABLE schema_meta (version INTEGER NOT NULL)")
    conn.execute("INSERT INTO schema_meta (version) VALUES (0)")
    for sql in sorted(db.MIGRATIONS_DIR.glob("*.sql")):
        number = int(sql.name.split("_")[0])
        if number <= upto:
            conn.executescript(sql.read_text(encoding="utf-8"))
            conn.execute("UPDATE schema_meta SET version = ?", (number,))
    if title:
        conn.execute("INSERT INTO games (title, sort_title, provider, added_at,"
                     " updated_at) VALUES (?, ?, 'steam',"
                     " '2025-01-01T00:00:00+00:00', '2025-01-01T00:00:00+00:00')",
                     (title, title.lower()))
    conn.commit()
    conn.close()


def _hand_made_backup(zip_path, db_path, *, settings=None, schema=None,
                      extra=None):
    with zipfile.ZipFile(zip_path, "w") as z:
        z.write(db_path, "library.db")
        if settings is not None:
            z.writestr("settings.json", settings if isinstance(settings, str)
                       else json.dumps(settings))
        for name, data in (extra or {}).items():
            z.writestr(name, data)
        z.writestr("manifest.json", json.dumps(
            {"app": "orbit",
             "schema_version": db.latest_schema_version() if schema is None
             else schema}))


def _leftovers(base):
    return sorted(p.name for p in base.iterdir()
                  if p.name.endswith((".incoming", ".replaced")))


@pytest.fixture
def quick_swap(monkeypatch):
    """A refused rename is retried for ~3 s in the app; a test needn't wait."""
    monkeypatch.setattr(backup, "_SWAP_TRIES", 2)
    monkeypatch.setattr(backup, "_SWAP_WAIT", 0.01)


def test_a_restore_puts_every_setting_back_as_the_backup_had_it(tmp_path):
    base = tmp_path / "data"
    _seed(base)

    def evening_one(s):
        s["display"]["theme"] = "nebula"
        s["display"]["accent"] = "#ff8800"
        s["display"]["nav"]["stats"] = False
        s["display"]["couch"]["sounds"] = True
        s["display"]["sidebar_w"] = 312
        s["display"]["home_order"] = ["favorites", "continue_playing"]
        s["game_art"] = {"1": {"hero": "backgrounds/1.jpg"}}
        s["scan_roots"] = [{"id": "folder-abc", "path": "D:\\Games",
                            "name": "Games", "enabled": True}]
        s["hotkeys"]["summon"] = "ctrl+alt+k"
        s["save_backup"] = {"keep": 9, "dest": ""}
    _settings(base, evening_one)
    zip_path = backup.export_backup(base, tmp_path / "out")
    in_backup = _zip_settings(zip_path)

    def evening_two(s):                       # every one of those moved again
        s["display"]["theme"] = "light"
        s["display"]["accent"] = ""
        s["display"]["nav"]["stats"] = True
        s["display"]["couch"]["sounds"] = False
        s["display"]["sidebar_w"] = 200
        s["display"]["home_order"] = None
        # "7" is art for a game of the library the restore is about to replace
        s["game_art"] = {"1": {"hero": "x.jpg"}, "7": {"home": "y.jpg"}}
        s["scan_roots"] = []
        s["hotkeys"]["summon"] = "ctrl+alt+o"
        s["save_backup"] = {"keep": 5, "dest": ""}
    _settings(base, evening_two)

    res = backup.import_backup(base, zip_path)        # no flag: the default
    back = config.load_settings(base)
    # The API keys (blank in this zip) and the port are this PC's — both have
    # their own tests below. Every other setting is the backup's, exactly.
    differ = sorted(k for k in in_backup
                    if k not in backup.SECRET_KEYS and k != "port"
                    and back[k] != in_backup[k])
    assert differ == [], f"not as the backup had them: {differ}"
    assert back["game_art"] == {"1": {"hero": "backgrounds/1.jpg"}}, (
        "per-game art is keyed by game id — it must be the backup's map, "
        "not the current one with the backup's laid over it")
    assert res["settings_restored"] is True
    assert res["restart_needed"] is True, (
        "the hotkeys changed, and orbit only reads them when it starts")


def test_a_backup_made_without_api_keys_never_blanks_the_ones_the_user_has(tmp_path):
    """PERS-06, the audit's repro: a user's own default backup, restored the
    way the Restore button does it, wiped the IGDB and SteamGridDB keys."""
    base = tmp_path / "data"
    _seed(base)
    zip_path = backup.export_backup(base, tmp_path / "out")    # box unticked
    _settings(base, lambda s: s.update(
        igdb_client_id="NEW-ID", igdb_client_secret="NEW-SECRET",
        sgdb_api_key="NEW-SGDB", itad_api_key="NEW-ITAD"))

    backup.import_backup(base, zip_path, restore_settings=True)
    back = config.load_settings(base)
    assert [back[k] for k in ("igdb_client_id", "igdb_client_secret",
                              "sgdb_api_key", "itad_api_key")] == [
        "NEW-ID", "NEW-SECRET", "NEW-SGDB", "NEW-ITAD"], (
        "a restore blanked API keys the backup never contained")


def test_a_backup_made_with_api_keys_brings_those_keys_back(tmp_path):
    base = tmp_path / "data"
    _seed(base)
    _settings(base, lambda s: s.update(itad_api_key="OLD-ITAD"))
    zip_path = backup.export_backup(base, tmp_path / "out", include_secrets=True)
    _settings(base, lambda s: s.update(igdb_client_id="", sgdb_api_key="",
                                       itad_api_key=""))

    backup.import_backup(base, zip_path)
    back = config.load_settings(base)
    assert (back["igdb_client_id"], back["sgdb_api_key"],
            back["itad_api_key"]) == ("SECRET", "KEY", "OLD-ITAD")


def test_the_itad_key_stays_out_of_a_backup_made_without_api_keys(tmp_path):
    """PERS-07. The box says "Include my API keys". The IsThereAnyDeal key is
    one, and it rode along in every backup whichever way the box was set."""
    base = tmp_path / "data"
    _seed(base)
    _settings(base, lambda s: s.update(itad_api_key="ITAD"))
    assert _zip_settings(backup.export_backup(base, tmp_path / "out")
                         )["itad_api_key"] == ""
    assert _zip_settings(backup.export_backup(
        base, tmp_path / "out2", include_secrets=True))["itad_api_key"] == "ITAD"


def test_a_restore_keeps_this_pcs_port_and_start_with_windows(tmp_path):
    """Two values describe the install, not a choice: the port THIS orbit is
    serving on (changing it under a running app breaks the one-window check
    and orbit:// links until a restart), and `autostart.enabled`, which only
    mirrors the Windows startup entry that a restore never touches."""
    base = tmp_path / "data"
    _seed(base)

    def then(s):
        s["port"] = 4711
        s["autostart"] = {"enabled": True, "boot_to_couch": True}
    _settings(base, then)
    zip_path = backup.export_backup(base, tmp_path / "out")

    def now(s):
        s["port"] = 8756
        s["autostart"] = {"enabled": False, "boot_to_couch": False}
    _settings(base, now)

    backup.import_backup(base, zip_path)
    back = config.load_settings(base)
    assert back["port"] == 8756
    assert back["autostart"] == {"enabled": False, "boot_to_couch": True}, (
        "boot-to-couch is a preference and comes back; whether Windows starts "
        "orbit is this PC's registry, which the restore did not change")


def test_an_old_backup_restores_and_keeps_what_it_never_knew(tmp_path):
    """A backup from an older orbit: an older schema, a settings file that
    predates newer settings, carries ones orbit has since deleted, and one
    value of the wrong shape."""
    base = tmp_path / "data"
    _seed(base)

    def mine(s):
        s["game_art"] = {"1": {"hero": "backgrounds/1.jpg"}}
        s["display"]["logo_titles"] = True
        s["display"]["couch"]["sounds"] = True
    _settings(base, mine)
    nav_now = config.load_settings(base)["display"]["nav"]

    old_db = tmp_path / "old.db"
    _old_schema_db(old_db, upto=20)
    legacy = {"port": 8756, "scan_roots": [],
              "display": {"theme": "nebula", "poster_size": "l",
                          "cover_achievements": True,          # deleted since
                          "home_rows": {"patch_notes": True,   # deleted since
                                        "deals": False},
                          "nav": "all"}}                       # wrong shape
    z = tmp_path / "legacy.zip"
    _hand_made_backup(z, old_db, settings=legacy, schema=20)

    res = backup.import_backup(base, z)
    assert res["schema_version"] == db.latest_schema_version()
    assert _titles(base) == ["Old Friend"]
    back = config.load_settings(base)
    assert back["display"]["theme"] == "nebula"
    assert back["display"]["poster_size"] == "l"
    assert back["display"]["home_rows"]["deals"] is False
    # settings the backup never had keep their current values…
    assert back["game_art"] == {"1": {"hero": "backgrounds/1.jpg"}}
    assert back["display"]["logo_titles"] is True
    assert back["display"]["couch"]["sounds"] is True
    # …settings orbit no longer knows are not written back…
    raw = json.loads((base / "settings.json").read_text(encoding="utf-8"))
    assert "cover_achievements" not in raw["display"]
    assert "patch_notes" not in raw["display"]["home_rows"]
    # …and a value of the wrong shape is ignored, not allowed to break the app
    assert back["display"]["nav"] == nav_now


def test_damaged_settings_in_a_backup_stop_the_restore_before_anything_changes(
        tmp_path):
    base = tmp_path / "data"
    _seed(base)
    _settings(base, lambda s: s["display"].update(theme="oled"))
    other = tmp_path / "other.db"
    _old_schema_db(other, upto=db.latest_schema_version())
    for damaged in ("{ this is not json", "[1, 2, 3]"):
        z = tmp_path / "damaged.zip"
        _hand_made_backup(z, other, settings=damaged)
        with pytest.raises(backup.BackupError, match="settings"):
            backup.import_backup(base, z)
        assert _titles(base) == ["Portal 2"], "the library was replaced anyway"
        assert (base / "media" / "covers" / "1.jpg").read_bytes() == b"img"
        assert config.load_settings(base)["display"]["theme"] == "oled"
        assert config.load_settings(base)["igdb_client_id"] == "SECRET"
        assert _leftovers(base) == []

    # unticking "Also restore my settings" restores the library without them
    res = backup.import_backup(base, z, restore_settings=False)
    assert _titles(base) == ["Old Friend"] and res["settings_restored"] is False
    assert config.load_settings(base)["display"]["theme"] == "oled"


def test_a_backup_with_no_settings_in_it_restores_the_library_and_says_so(
        tmp_path):
    base = tmp_path / "data"
    _seed(base)
    other = tmp_path / "other.db"
    _old_schema_db(other, upto=db.latest_schema_version())
    z = tmp_path / "bare.zip"
    _hand_made_backup(z, other)

    res = backup.import_backup(base, z)
    assert _titles(base) == ["Old Friend"]
    assert res["settings_restored"] is False
    assert config.load_settings(base)["igdb_client_id"] == "SECRET"


def test_the_restore_route_brings_settings_back_unless_told_not_to(tmp_path):
    from app.server import create_app
    base = tmp_path / "data"
    _seed(base)
    _settings(base, lambda s: s["display"].update(theme="nebula"))
    zip_path = backup.export_backup(base, tmp_path / "out")
    _settings(base, lambda s: s["display"].update(theme="light"))
    client = create_app(base).test_client()

    r = client.post("/api/backup/import", json={"path": str(zip_path)})
    assert r.status_code == 200, r.get_json()
    assert r.get_json()["settings_restored"] is True
    assert config.load_settings(base)["display"]["theme"] == "nebula"

    _settings(base, lambda s: s["display"].update(theme="light"))
    r = client.post("/api/backup/import",
                    json={"path": str(zip_path), "restore_settings": False})
    assert r.status_code == 200 and r.get_json()["settings_restored"] is False
    assert config.load_settings(base)["display"]["theme"] == "light"


# --- the swap is all-or-nothing (PERS-01, PERS-13) ----------------------------


def test_a_backup_whose_database_cannot_be_opened_leaves_the_library_alone(
        tmp_path):
    """PERS-13. The DB used to be migrated AFTER it had replaced the live one:
    a backup whose library.db was not a database swapped the library AND the
    artwork for it, and only then failed — reported as "import failed"."""
    base = tmp_path / "data"
    _seed(base)
    junk = tmp_path / "junk.db"
    junk.write_bytes(b"this is not a database at all " * 200)
    z = tmp_path / "junk.zip"
    _hand_made_backup(z, junk)

    with pytest.raises(backup.BackupError, match="damaged"):
        backup.import_backup(base, z)
    assert _titles(base) == ["Portal 2"], "the library was replaced by junk"
    assert (base / "media" / "covers" / "1.jpg").read_bytes() == b"img"
    assert _leftovers(base) == []


def test_a_backup_whose_migration_fails_leaves_the_library_alone(tmp_path):
    """An older backup is brought up to date BEFORE it replaces anything, so
    a migration that cannot run on it costs nothing."""
    base = tmp_path / "data"
    _seed(base)
    broken = tmp_path / "broken.db"
    conn = db.connect(broken)                  # says schema 3, has no tables
    conn.execute("CREATE TABLE schema_meta (version INTEGER NOT NULL)")
    conn.execute("INSERT INTO schema_meta (version) VALUES (3)")
    conn.commit()
    conn.close()
    z = tmp_path / "broken.zip"
    _hand_made_backup(z, broken, schema=3)

    with pytest.raises(backup.BackupError):
        backup.import_backup(base, z)
    assert _titles(base) == ["Portal 2"]
    assert (base / "media" / "covers" / "1.jpg").read_bytes() == b"img"
    assert _leftovers(base) == []


def _their_backup(tmp_path):
    src = tmp_path / "theirs"
    config.ensure_data_layout(src)
    _old_schema_db(src / "library.db", upto=db.latest_schema_version(),
                   title="Their Game")
    (src / "media" / "covers" / "1.jpg").write_bytes(b"their art")
    _settings(src, lambda s: s["display"].update(theme="nebula"))
    return backup.export_backup(src, tmp_path / "out")


def test_an_art_swap_that_fails_puts_both_halves_back(tmp_path, monkeypatch,
                                                      quick_swap):
    """PERS-01, the audit's case 2. The last step renames the restored art
    into place. When it failed, `except` deleted the restored art and
    `finally` deleted the LIVE art — no media folder at all — under a
    library that had already been replaced."""
    base = tmp_path / "data"
    _seed(base)
    _settings(base, lambda s: s["display"].update(theme="oled"))
    zip_path = _their_backup(tmp_path)

    real_replace = os.replace

    def restored_art_will_not_move(a, b):
        if str(a).endswith("media.incoming"):
            raise PermissionError(32, "being used by another process")
        return real_replace(a, b)
    monkeypatch.setattr(backup.os, "replace", restored_art_will_not_move)

    with pytest.raises(backup.BackupError):
        backup.import_backup(base, zip_path)
    assert (base / "media" / "covers" / "1.jpg").read_bytes() == b"img", (
        "the user's own artwork is gone")
    assert _titles(base) == ["Portal 2"], (
        "the art went back but the library did not — every cover now belongs "
        "to a different game")
    assert config.load_settings(base)["display"]["theme"] == "oled"
    assert _leftovers(base) == []


@pytest.mark.skipif(os.name != "nt", reason="Windows refuses to rename a "
                    "folder while a file inside it is open; POSIX does not")
def test_a_picture_in_use_stops_the_restore_cleanly(tmp_path, quick_swap):
    """PERS-01, the audit's case 1, with a REAL handle: a cover being streamed
    (or thumbnailed) while the restore renames the live media folder."""
    base = tmp_path / "data"
    _seed(base)
    zip_path = _their_backup(tmp_path)

    with open(base / "media" / "covers" / "1.jpg", "rb"):
        with pytest.raises(backup.BackupError, match="in use"):
            backup.import_backup(base, zip_path)
    assert _titles(base) == ["Portal 2"]
    assert (base / "media" / "covers" / "1.jpg").read_bytes() == b"img"
    assert _leftovers(base) == []


def test_settings_that_cannot_be_written_put_the_library_back_too(
        tmp_path, monkeypatch, quick_swap):
    base = tmp_path / "data"
    _seed(base)
    zip_path = _their_backup(tmp_path)

    def disk_full(*_a, **_k):
        raise OSError(28, "There is not enough space on the disk")
    monkeypatch.setattr(backup.config, "save_settings", disk_full)

    with pytest.raises(OSError):
        backup.import_backup(base, zip_path)
    assert _titles(base) == ["Portal 2"]
    assert (base / "media" / "covers" / "1.jpg").read_bytes() == b"img"
    assert _leftovers(base) == []


def test_a_successful_restore_leaves_nothing_behind(tmp_path):
    base = tmp_path / "data"
    _seed(base)
    backup.import_backup(base, _their_backup(tmp_path))
    assert _titles(base) == ["Their Game"]
    assert (base / "media" / "covers" / "1.jpg").read_bytes() == b"their art"
    assert _leftovers(base) == []


# --- save-game snapshots ride along (PERS-14) ---------------------------------


def test_save_snapshots_ride_along_and_come_back_beside_newer_ones(tmp_path):
    """Save-game snapshots were not in the zip at all. They come back by
    MERGING: a snapshot made after the backup is newer than anything the
    backup can offer, so a restore never removes one."""
    base = tmp_path / "data"
    _seed(base)
    old = base / "save-backups" / "1" / "2026-01-01-0000.zip"
    old.parent.mkdir(parents=True)
    old.write_bytes(b"january save")
    zip_path = backup.export_backup(base, tmp_path / "out")
    with zipfile.ZipFile(zip_path) as z:
        assert "save-backups/1/2026-01-01-0000.zip" in z.namelist()

    old.unlink()                                       # lost…
    newer = old.with_name("2026-02-01-0000.zip")
    newer.write_bytes(b"february save")                # …and one made since

    res = backup.import_backup(base, zip_path)
    assert old.read_bytes() == b"january save"
    assert newer.read_bytes() == b"february save"
    assert res["save_snapshots"] == 1


def test_snapshots_kept_in_the_users_own_folder_are_backed_up_from_there(tmp_path):
    base = tmp_path / "data"
    _seed(base)
    elsewhere = tmp_path / "D-Saves"
    _settings(base, lambda s: s.update(save_backup={"keep": 5,
                                                    "dest": str(elsewhere)}))
    snap = elsewhere / "save-backups" / "1" / "2026-01-01-0000.zip"
    snap.parent.mkdir(parents=True)
    snap.write_bytes(b"save")
    zip_path = backup.export_backup(base, tmp_path / "out")
    with zipfile.ZipFile(zip_path) as z:
        assert "save-backups/1/2026-01-01-0000.zip" in z.namelist()

    snap.unlink()
    backup.import_backup(base, zip_path)
    assert snap.read_bytes() == b"save", (
        "the snapshot went back somewhere orbit doesn't look")


# --- export (PERS-15, PERS-16, PERS-19, PERS-21) ------------------------------


def test_two_exports_at_once_both_finish(tmp_path, monkeypatch):
    """PERS-15. A double-click on Export ran two exports in the same minute,
    and they shared `.backup-<minute>.db` and `<zip>.part` — both failed."""
    base = tmp_path / "data"
    _seed(base)
    out = tmp_path / "out"
    real_write = zipfile.ZipFile.write
    second = {}

    def second_click_lands_mid_export(self, filename, arcname=None, **kw):
        if not second and str(arcname).startswith("media/"):
            second["clicked"] = True              # once, not on its own writes
            second["zip"] = backup.export_backup(base, out)
        return real_write(self, filename, arcname, **kw)
    monkeypatch.setattr(zipfile.ZipFile, "write", second_click_lands_mid_export)

    first = backup.export_backup(base, out)
    for zp in (first, second["zip"]):
        with zipfile.ZipFile(zp) as z:
            assert z.testzip() is None and "library.db" in z.namelist()
    assert not [p for p in out.iterdir() if not p.name.endswith(".zip")]


def test_a_new_setting_in_an_update_is_not_a_settings_change(tmp_path,
                                                            monkeypatch):
    """PERS-16. The fingerprint hashed settings MERGED with the defaults, so
    the first release to add a setting made every older backup report
    "settings changed" when nothing had been changed."""
    base = tmp_path / "data"
    _seed(base)
    backup.export_backup(base, base / "exports")
    display = {**config.DEFAULT_SETTINGS["display"], "brand_new_dial": "m"}
    monkeypatch.setitem(config.DEFAULT_SETTINGS, "display", display)
    config.forget_cached_settings()
    status = backup.backup_status(base)
    assert status["backup"]["settings"] == status["now"]["settings"]


def test_a_backup_from_before_the_new_fingerprint_does_not_cry_wolf(tmp_path):
    """Older manifests hashed the merged settings; comparing that with the new
    hash would say "settings changed" for every one of them. They report
    "unknown" instead, which the Backup screen already words honestly."""
    base = tmp_path / "data"
    _seed(base)
    (base / "exports").mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(base / "exports" /
                         "universal-library-backup-2026-01-01-0000.zip", "w") as z:
        z.writestr("manifest.json", json.dumps(
            {"app": "orbit", "schema_version": 1, "games": 1, "collections": 0,
             "created_at": "2026-01-01T00:00:00+00:00",
             "settings_fingerprint": "0123456789abcdef"}))
    assert backup.backup_status(base)["backup"]["settings"] is None


def test_only_the_connection_factory_opens_sqlite():
    """PERS-19. The export opened the live library with a bare
    sqlite3.connect — no busy_timeout, no WAL — the one place in the app that
    did. `db.connect` is the factory every other reader uses."""
    import re
    from pathlib import Path
    root = Path(__file__).resolve().parent.parent / "app"
    raw = [str(p.relative_to(root)) for p in root.rglob("*.py")
           if p != root / "db" / "__init__.py"
           and re.search(r"\bsqlite3\.connect\(", p.read_text(encoding="utf-8"))]
    assert raw == [], f"opens SQLite without db.connect: {raw}"


def test_the_thumbnail_cache_and_half_written_files_stay_out(tmp_path):
    """PERS-21. The export carried the thumbnail cache (tens of MB on a real
    library, rebuilt on demand anyway) and temp files a crash left behind."""
    base = tmp_path / "data"
    _seed(base)
    thumb = base / "media" / ".thumbs" / "300" / "covers" / "1.jpg"
    thumb.parent.mkdir(parents=True)
    thumb.write_bytes(b"derived")
    (base / "media" / "covers" / "2.jpg.123.tmp").write_bytes(b"half")
    with zipfile.ZipFile(backup.export_backup(base, tmp_path / "out")) as z:
        names = z.namelist()
    assert "media/covers/1.jpg" in names
    assert not [n for n in names if ".thumbs" in n or n.endswith(".tmp")], names
