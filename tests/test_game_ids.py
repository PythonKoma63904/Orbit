"""A game's id is never handed to another game, and a deleted game takes what
was filed under its id with it (audit PERS-05, id_reuse.py).

`games.id` had no AUTOINCREMENT, so after the newest game was deleted the next
one added got its id — and with it the deleted game's art (which the metadata
worker REUSES when it finds a file), hand-ticked achievements, save snapshots
and per-game settings. A real library already had a deleted id's cover,
hero, logo and screenshots on disk."""
import json
import re
from pathlib import Path

from app import config, db, game_files
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app
from app.sync.base import OwnedGame


def _conn(base):
    config.ensure_data_layout(base)
    conn = db.connect(base / "library.db")
    db.migrate(conn)
    return conn


def _manual(conn, title):
    return games_repo.add_manual_game(conn, title, f"C:\\G\\{title}.exe")["id"]


def test_a_new_game_never_gets_the_id_of_a_deleted_one(tmp_path):
    conn = _conn(tmp_path)
    a = _manual(conn, "A")
    b = _manual(conn, "B")
    games_repo.delete_game(conn, b)                  # the NEWEST one goes
    seen = {a, b}
    new = [
        _manual(conn, "C"),
        games_repo.add_detected_games(conn, "folder-x", [DetectedGame(
            provider_game_id="d", title="D", install_dir="C:\\D")])["new_ids"][0],
        games_repo.upsert_owned(conn, "steam", [OwnedGame(
            provider_game_id="10", title="E")])["new_ids"][0],
    ]
    games_repo.upsert_detected(conn, "epic", [DetectedGame(
        provider_game_id="f", title="F", install_dir="C:\\F")])
    new.append(conn.execute("SELECT id FROM games WHERE title = 'F'").fetchone()[0])
    for i in new:
        assert i not in seen, f"a new game inherited id {i}"
        seen.add(i)
        games_repo.delete_game(conn, i)              # always the newest again


def test_the_migration_seeds_the_floor_from_what_the_database_holds(tmp_path,
                                                                    monkeypatch):
    conn = _conn(tmp_path)
    # re-run 0030 alone: a later migration need not be re-runnable over the
    # schema it already made (0032 adds a column)
    import shutil
    upto30 = tmp_path / "migrations-30"
    upto30.mkdir()
    for p in db.MIGRATIONS_DIR.glob("*.sql"):
        if int(p.name.split("_")[0]) <= 30:
            shutil.copy(p, upto30 / p.name)
    monkeypatch.setattr(db, "MIGRATIONS_DIR", upto30)
    for t in "ABC":
        _manual(conn, t)
    conn.execute("INSERT INTO achievement_unlocks VALUES (40, 'x', 'manual', 'now')")
    conn.execute("DELETE FROM game_id_floor")
    conn.execute("UPDATE schema_meta SET version = 29")
    conn.commit()
    conn.execute("DROP TRIGGER game_id_floor_follows_inserts")
    conn.execute("DROP TRIGGER a_deleted_game_takes_its_unlocks")
    conn.execute("DROP TABLE game_id_floor")
    conn.execute("ALTER TABLE games DROP COLUMN coop")    # 0031, replayed below
    conn.commit()
    db.migrate(conn)
    assert conn.execute("SELECT id FROM game_id_floor").fetchone()[0] == 40
    assert _manual(conn, "D") == 41


def test_every_insert_into_games_names_its_id():
    """The floor only works if no insert lets SQLite pick max(id) + 1."""
    root = Path(__file__).resolve().parents[1] / "app"
    for p in root.rglob("*.py"):
        src = p.read_text(encoding="utf-8")
        for m in re.finditer(r"INSERT\s+(?:OR\s+\w+\s+)?INTO\s+games\s*\(", src, re.I):
            tail = src[m.end():m.end() + 600]
            assert tail.lstrip().startswith("id,") and "NEXT_GAME_ID" in tail, (
                f"{p.name}: an INSERT INTO games that lets SQLite choose the id")


def _plant(base, gid):
    """Everything orbit files under `gid`, the way the app names it."""
    media = base / "media"
    files = [media / "covers" / f"{gid}.png", media / "covers" / f"{gid}.igdb.jpg",
             media / "covers" / f"{gid}-custom.png", media / "covers" / f"{gid}-card.jpg",
             media / "backgrounds" / f"{gid}.png", media / "backgrounds" / f"{gid}-hero.jpg",
             media / "logos" / f"{gid}.png", media / "icons" / f"{gid}.png",
             media / "screenshots" / str(gid) / "1.jpg",
             media / "shortcut-icons" / f"{gid}.ico",
             media / ".thumbs" / "300" / "covers" / f"{gid}.webp",
             media / ".thumbs" / "640" / "covers" / f"{gid}-custom.webp",
             media / ".thumbs" / "1600" / "screenshots" / str(gid) / "1.webp",
             base / "save-backups" / str(gid) / "2026-01-01-000000.zip"]
    for f in files:
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"x")
    return files


def _settings_naming(base, *ids):
    def mutate(s):
        for i in ids:
            s["game_art"][str(i)] = {"hero": f"backgrounds/{i}-hero.jpg"}
        s["junk_reviewed"] = sorted(set(s["junk_reviewed"]) | set(ids))
        s["display"]["home_excluded"] = list(ids)
    config.update_settings(base, mutate)


def test_deleting_a_game_takes_everything_filed_under_its_id(tmp_path):
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    gid = _manual(conn, "Doomed")
    neighbour = _manual(conn, "Neighbour")
    # ids that share digits with the doomed one must survive: 5 vs 55 / 15
    gone = _plant(tmp_path, gid)
    kept = _plant(tmp_path, neighbour)
    wish = tmp_path / "media" / "wishlist" / f"{gid}.jpg"        # a WISHLIST id
    wish.write_bytes(b"w")
    conn.executemany("INSERT INTO achievement_unlocks VALUES (?, ?, 'manual', 'now')",
                     [(gid, "a"), (neighbour, "a"), (0, "orbit")])
    conn.commit()
    _settings_naming(tmp_path, gid, neighbour)

    assert app.test_client().delete(f"/api/games/{gid}").status_code == 200

    assert [f for f in gone if f.exists()] == []
    assert not (tmp_path / "media" / "screenshots" / str(gid)).exists()
    assert not (tmp_path / "save-backups" / str(gid)).exists()
    assert all(f.exists() for f in kept) and wish.exists()
    assert sorted(tuple(r) for r in conn.execute(
        "SELECT game_id, api_name FROM achievement_unlocks")) == [
        (0, "orbit"), (neighbour, "a")]
    s = config.load_settings(tmp_path)
    assert list(s["game_art"]) == [str(neighbour)]
    assert s["junk_reviewed"] == [neighbour]
    assert s["display"]["home_excluded"] == [neighbour]
    conn.close()


def test_save_snapshots_go_from_the_folder_the_user_chose(tmp_path):
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    gid = _manual(conn, "Doomed")
    elsewhere = tmp_path / "MySnaps"
    config.update_settings(tmp_path, lambda s: s["save_backup"].update(
        dest=str(elsewhere)))
    snap = elsewhere / "save-backups" / str(gid) / "2026-01-01-000000.zip"
    snap.parent.mkdir(parents=True)
    snap.write_bytes(b"z")
    assert app.test_client().delete(f"/api/games/{gid}").status_code == 200
    assert not snap.parent.exists()
    conn.close()


def test_bulk_delete_and_removing_a_folder_forget_their_games(tmp_path):
    app = create_app(tmp_path)
    client = app.test_client()
    conn = db.connect(tmp_path / "library.db")
    a, b = _manual(conn, "A"), _manual(conn, "B")
    folder_game = games_repo.add_detected_games(conn, "folder-abc", [DetectedGame(
        provider_game_id="x", title="X", install_dir="C:\\X")])["new_ids"][0]
    config.update_settings(tmp_path, lambda s: s.update(
        scan_roots=[{"id": "folder-abc", "path": "C:\\X", "name": "X"}]))
    files = [f for i in (a, b, folder_game) for f in _plant(tmp_path, i)]
    assert client.post("/api/games/bulk", json={
        "op": "delete", "game_ids": [a, b]}).status_code == 200
    r = client.delete("/api/folders/folder-abc")
    assert r.status_code == 200, r.get_json()
    assert [f for f in files if f.exists()] == []
    conn.close()


def test_the_sweep_clears_only_what_belongs_to_no_game(tmp_path):
    """The one-time tidy for what deletes before this fix left behind (and,
    every start, for a row the scan folded away). Save snapshots are the USER's
    saves — the sweep keeps them, and raises the floor past them instead."""
    conn = _conn(tmp_path)
    live = _manual(conn, "Live")
    gone = _plant(tmp_path, 261)
    kept = _plant(tmp_path, live)
    snap = tmp_path / "save-backups" / "261" / "2026-01-01-000000.zip"
    lone_snap = tmp_path / "save-backups" / "900" / "s.zip"
    lone_snap.parent.mkdir(parents=True)
    lone_snap.write_bytes(b"s")
    conn.executemany("INSERT INTO achievement_unlocks VALUES (?, ?, 'manual', 'now')",
                     [(261, "a"), (live, "a"), (0, "orbit")])
    conn.commit()
    _settings_naming(tmp_path, 261, live)
    wish = tmp_path / "media" / "wishlist" / "261.jpg"
    wish.write_bytes(b"w")

    out = game_files.sweep_orphans(tmp_path, conn)

    assert out["orphans"] == [261]
    assert out["snapshots_kept"] == [261, 900]
    assert [f for f in gone if f.exists() and f != snap] == []
    assert snap.exists() and lone_snap.exists() and wish.exists()
    assert all(f.exists() for f in kept)
    assert sorted(r[0] for r in conn.execute(
        "SELECT game_id FROM achievement_unlocks")) == [0, live]
    s = config.load_settings(tmp_path)
    assert list(s["game_art"]) == [str(live)]
    assert out["floor"] == 900
    assert _manual(conn, "Next") == 901
    assert game_files.sweep_orphans(tmp_path, conn)["orphans"] == []   # idempotent


def test_whatever_deletes_a_row_takes_its_achievement_ticks(tmp_path):
    """achievement_unlocks has no foreign key, so a row the scan folds away
    (scan_service.fold_renamed_ids deletes with raw SQL) kept its ticks."""
    conn = _conn(tmp_path)
    gid = _manual(conn, "A")
    conn.executemany("INSERT INTO achievement_unlocks VALUES (?, ?, 'steam', 'now')",
                     [(gid, "x"), (0, "orbit")])
    conn.execute("DELETE FROM games WHERE id = ?", (gid,))
    conn.commit()
    assert [r[0] for r in conn.execute("SELECT game_id FROM achievement_unlocks")] == [0]


def test_orbit_sweeps_at_start_and_a_second_launch_does_not(tmp_path, monkeypatch):
    from tests.test_playtime_integrity import _run_main
    conn = _conn(tmp_path)
    _manual(conn, "Live")
    conn.close()
    gone = _plant(tmp_path, 261)
    _run_main(tmp_path, monkeypatch, [], busy_port=True)
    assert all(f.exists() for f in gone)            # not the running orbit's job
    _run_main(tmp_path, monkeypatch, [])
    snap = tmp_path / "save-backups" / "261" / "2026-01-01-000000.zip"
    assert [f for f in gone if f.exists()] == [snap]


def test_an_empty_library_is_never_swept(tmp_path):
    """A library that failed to load reads as zero games — that must not cost
    the user every picture orbit has."""
    conn = _conn(tmp_path)
    files = _plant(tmp_path, 7)
    out = game_files.sweep_orphans(tmp_path, conn)
    assert out["orphans"] == [] and all(f.exists() for f in files)
    assert out["floor"] == 7
