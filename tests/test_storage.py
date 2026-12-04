"""Wave 8: install-size measurement + the storage endpoints + manual
playtime + controller battery parse."""
from datetime import datetime, timezone

from app import db as _db
from app import storage
from app.server import create_app


def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


def _add(conn, title, installed=1, install_dir=None, size=None):
    # "measured just now" must be relative — a hardcoded date silently goes
    # stale past REMEASURE_DAYS and the fresh-row case stops being fresh.
    measured = datetime.now(timezone.utc).isoformat(timespec="seconds")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at, installed, install_dir, install_size_bytes,"
        " size_measured_at) VALUES (?, ?, 'steam', ?, '2026-01-01',"
        " '2026-01-01', ?, ?, ?, ?)",
        (title, title.lower(), title, installed, install_dir, size,
         measured if size is not None else None))
    conn.commit()
    return conn.execute("SELECT id FROM games WHERE title = ?",
                        (title,)).fetchone()[0]


def test_dir_size_real_and_missing(tmp_path):
    d = tmp_path / "g"
    (d / "sub").mkdir(parents=True)
    (d / "a.bin").write_bytes(b"x" * 10)
    (d / "sub" / "b.bin").write_bytes(b"y" * 5)
    assert storage.dir_size(str(d)) == 15
    assert storage.dir_size(str(tmp_path / "nope")) is None


def _junction(link, target):
    import subprocess
    import sys
    import pytest
    if sys.platform != "win32":
        pytest.skip("directory junctions are a Windows thing")
    r = subprocess.run(["cmd", "/c", "mklink", "/J", str(link), str(target)],
                       capture_output=True)
    if r.returncode:
        pytest.skip(f"could not make a junction: {r.stderr!r}")


def test_a_junction_is_not_walked_into(tmp_path):
    """A game folder holding a junction — to itself (a loop), or to another
    drive's folder — counted those bytes again and again: 96,000 bytes for a
    1,500-byte folder (audit PERS-17, storage_walk.py). Only what is really
    stored under the folder counts."""
    d = tmp_path / "game"
    (d / "data").mkdir(parents=True)
    (d / "data" / "a.bin").write_bytes(b"x" * 1000)
    (d / "b.bin").write_bytes(b"y" * 500)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "big.bin").write_bytes(b"z" * 5000)
    _junction(d / "data" / "loop", d)
    _junction(d / "linked", elsewhere)
    assert storage.dir_size(str(d)) == 1500


def test_one_file_vanishing_mid_walk_does_not_lose_the_whole_size(
        tmp_path, monkeypatch):
    """A launcher patching the game while orbit measures it deletes files under
    the walk. One FileNotFoundError used to make the whole game's size None —
    so it was walked again on every scan cycle, with a traceback in the log
    each time. What can still be read is counted."""
    import os
    from pathlib import Path
    d = tmp_path / "game"
    (d / "gone_dir").mkdir(parents=True)
    (d / "gone_dir" / "c.bin").write_bytes(b"c" * 70)
    (d / "a.bin").write_bytes(b"x" * 10)
    (d / "gone.bin").write_bytes(b"g" * 99)

    real_stat, real_scandir = Path.stat, os.scandir

    def stat(self, *a, **kw):
        if self.name == "gone.bin":
            raise FileNotFoundError(str(self))
        return real_stat(self, *a, **kw)

    def scandir(path="."):
        if Path(path).name == "gone_dir":
            raise FileNotFoundError(str(path))
        return real_scandir(path)

    monkeypatch.setattr(Path, "stat", stat)
    monkeypatch.setattr(os, "scandir", scandir)
    size = storage.dir_size(str(d))
    assert size is not None and 10 <= size <= 109


def test_measure_missing_only_touches_unmeasured(tmp_path):
    conn = _conn(tmp_path)
    a = _add(conn, "A", install_dir="C:\\G\\A")            # never measured
    _add(conn, "B", install_dir="C:\\G\\B", size=999)       # fresh
    _add(conn, "C", installed=0, install_dir="C:\\G\\C")    # not installed
    asked = []

    def sizer(path):
        asked.append(path)
        return 123

    assert storage.measure_missing(conn, sizer=sizer) == 1
    assert asked == ["C:\\G\\A"]
    row = conn.execute("SELECT install_size_bytes FROM games WHERE id = ?",
                       (a,)).fetchone()
    assert row[0] == 123


def test_measure_missing_never_holds_the_write_lock_across_a_walk(tmp_path):
    """The 6-hourly scan measures every install folder. Holding one deferred
    transaction across the whole rglob meant that for those minutes every UI
    write (favourite, note, journal) died on 'database is locked'."""
    conn = _conn(tmp_path)
    _add(conn, "A", install_dir="C:\\G\\A")
    _add(conn, "B", install_dir="C:\\G\\B")
    other = _db.connect(tmp_path / "library.db")
    other.execute("PRAGMA busy_timeout = 250")     # don't wait 5 s to fail
    blocked = []

    def sizer(path):                                # "a heart is clicked mid-walk"
        try:
            other.execute("UPDATE games SET updated_at = '2026-01-02'"
                          " WHERE title = 'A'")
            other.commit()
        except Exception as exc:                    # pragma: no cover - the bug
            blocked.append(f"{path}: {exc}")
        return 1

    storage.measure_missing(conn, sizer=sizer)
    assert blocked == []
    other.close()
    conn.close()


def test_storage_list_heaviest_first(tmp_path):
    conn = _conn(tmp_path)
    _add(conn, "Small", install_dir="x", size=5)
    _add(conn, "Big", install_dir="y", size=500)
    _add(conn, "Unmeasured", install_dir="z")
    out = storage.storage_list(conn)
    assert [g["title"] for g in out] == ["Big", "Small", "Unmeasured"]


def test_rows_sharing_one_folder_are_flagged_not_double_counted(tmp_path):
    """A game + its two GOG DLC rows (or a game + its free trial) all point
    at ONE folder and all carry its full size, so the page's total was double
    and triple counted and the DLC looked like the space hog."""
    conn = _conn(tmp_path)
    _add(conn, "Lantern Drift", install_dir="D:\\GOG\\Lantern Drift", size=98)
    _add(conn, "Lantern Drift Mod Kit", install_dir="D:\\GOG\\Lantern Drift\\", size=98)
    _add(conn, "Something Else", install_dir="D:\\Games\\Else", size=10)
    out = {g["title"]: g for g in storage.storage_list(conn)}
    assert "shares_folder_with" not in out["Lantern Drift"]
    assert out["Lantern Drift Mod Kit"]["shares_folder_with"] == "Lantern Drift"
    assert "shares_folder_with" not in out["Something Else"]


def test_storage_routes(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at, installed, install_dir, install_size_bytes)"
        " VALUES ('Big', 'big', 'steam', '1', '2026-01-01', '2026-01-01',"
        " 1, 'C:\\\\G', 500)")
    conn.commit()
    conn.close()
    c = app.test_client()
    out = c.get("/api/storage").get_json()["games"]
    assert out[0]["title"] == "Big"
    monkeypatch.setattr(storage, "measure_missing", lambda conn, **kw: 3)
    assert c.post("/api/storage/measure").get_json() == {"measured": 3}


def test_a_failed_measure_is_an_error_not_a_quiet_zero(tmp_path, monkeypatch):
    """The route answered `{"measured": 0}` with a 200 when the walk blew up —
    "nothing needed measuring" — and the page re-drew the same "Measure N
    missing" button as if nothing had happened (audit V2-12)."""
    app = create_app(tmp_path)

    def boom(conn, **kw):
        raise OSError("the disk went away")
    monkeypatch.setattr(storage, "measure_missing", boom)
    res = app.test_client().post("/api/storage/measure")
    assert res.status_code == 500
    body = res.get_json()
    assert "measured" not in body and body["error"]
    # …and it names no cause it cannot know
    assert "disk" not in body["error"].lower()


def test_manual_playtime_patch(tmp_path):
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at) VALUES ('E33', 'e33', 'manual', 'x',"
        " '2026-01-01', '2026-01-01')")
    conn.commit()
    gid = conn.execute("SELECT id FROM games").fetchone()[0]
    conn.close()
    c = app.test_client()
    res = c.patch(f"/api/games/{gid}", json={"manual_playtime_secs": 7200})
    assert res.get_json()["manual_playtime_secs"] == 7200
    assert c.patch(f"/api/games/{gid}",
                   json={"manual_playtime_secs": -5}).status_code == 400
    res = c.patch(f"/api/games/{gid}", json={"manual_playtime_secs": None})
    assert res.get_json()["manual_playtime_secs"] is None


def test_battery_parse():
    from app.controller_watch import parse_battery
    # XINPUT_BATTERY_INFORMATION: (type, level); type 2 = wired, 3 = alkaline
    assert parse_battery((3, 2)) == {"wired": False, "level": 2}
    assert parse_battery((2, 3)) == {"wired": True, "level": 3}
    assert parse_battery(None) is None
