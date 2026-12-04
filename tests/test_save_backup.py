from app import config, db, save_backup
from app.db import games_repo


def _setup(tmp_path):
    base = tmp_path / "data"
    config.ensure_data_layout(base)
    conn = db.connect(base / "library.db")
    db.migrate(conn)
    games_repo.add_manual_game(conn, "Game", str(tmp_path / "g.exe"))
    gid = games_repo.list_games(conn)[0]["id"]
    return base, conn, gid


def test_save_backup_roundtrip(tmp_path):
    base, conn, gid = _setup(tmp_path)
    save = tmp_path / "saves"
    save.mkdir()
    (save / "slot1.sav").write_bytes(b"DATA")
    save_backup.set_config(conn, gid, str(save))
    name = save_backup.backup_now(base, conn, gid)
    assert name and name.endswith(".zip")
    assert save_backup.list_snapshots(base, gid) == [name]
    (save / "slot1.sav").write_bytes(b"CHANGED")
    save_backup.restore(base, conn, gid, name)
    assert (save / "slot1.sav").read_bytes() == b"DATA"
    conn.close()


def test_backup_now_failsoft(tmp_path):
    base, conn, gid = _setup(tmp_path)
    assert save_backup.backup_now(base, conn, gid) is None          # no config
    save_backup.set_config(conn, gid, str(tmp_path / "missing"))
    assert save_backup.backup_now(base, conn, gid) is None          # missing folder
    conn.close()


def test_restoring_the_oldest_snapshot_does_not_delete_it(tmp_path):
    """Restore takes a safety snapshot first, and that snapshot's prune used to
    push the very file being restored out of the keep window — the restore then
    died with a raw FileNotFoundError and the backup was gone for good."""
    base, conn, gid = _setup(tmp_path)
    save = tmp_path / "saves"
    save.mkdir()
    save_backup.set_config(conn, gid, str(save))
    names = []
    for i in range(1, 6):                      # 5 snapshots = the keep limit
        (save / "slot1.sav").write_bytes(f"STATE{i}".encode())
        d = base / "save-backups" / str(gid)
        d.mkdir(parents=True, exist_ok=True)
        name = f"2026-01-0{i}-000000.zip"
        import zipfile
        with zipfile.ZipFile(d / name, "w") as z:
            z.writestr("slot1.sav", f"STATE{i}")
        names.append(name)
    oldest = names[0]
    (save / "slot1.sav").write_bytes(b"RUINED BUILD")

    save_backup.restore(base, conn, gid, oldest)

    assert (save / "slot1.sav").read_bytes() == b"STATE1"
    assert oldest in save_backup.list_snapshots(base, gid)
    conn.close()


def _snapshot_of(base, gid, name, files):
    import zipfile
    d = base / "save-backups" / str(gid)
    d.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(d / name, "w") as z:
        for rel, data in files.items():
            z.writestr(rel, data)
    return name


def test_a_locked_save_file_stops_the_restore_before_anything_changes(tmp_path):
    """The game (or OneDrive, or Steam Cloud) holds a save file locked. The
    safety snapshot could not read it and quietly returned None; the restore
    carried on, `extractall` overwrote file by file, truncated the locked one
    and then raised — a 40-hour profile became the 2-hour one, another file
    was left EMPTY, and there was no snapshot of what was there (audit PERS-02,
    save_restore_locked.py). The dialog had promised "Your current saves are
    backed up first"."""
    import sys
    import pytest
    if sys.platform != "win32":
        pytest.skip("byte-range locks are how Windows games hold a save")
    import msvcrt
    base, conn, gid = _setup(tmp_path)
    save = tmp_path / "saves"
    save.mkdir()
    (save / "profile.sav").write_bytes(b"FORTY HOURS" * 100)
    (save / "settings.ini").write_bytes(b"MINE")
    save_backup.set_config(conn, gid, str(save))
    snap = _snapshot_of(base, gid, "2026-01-01-000000.zip",
                        {"profile.sav": "TWO HOURS", "settings.ini": "OLD"})
    before = save_backup.list_snapshots(base, gid)
    f = open(save / "profile.sav", "r+b")
    try:
        msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1100)
        with pytest.raises(save_backup.RestoreError) as err:
            save_backup.restore(base, conn, gid, snap)
        f.seek(0)
        msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1100)
    finally:
        f.close()
    assert "Nothing was changed" in str(err.value)
    assert (save / "profile.sav").read_bytes() == b"FORTY HOURS" * 100
    assert (save / "settings.ini").read_bytes() == b"MINE"
    assert save_backup.list_snapshots(base, gid) == before
    assert sorted(p.name for p in save.iterdir()) == ["profile.sav", "settings.ini"]
    conn.close()


def test_a_file_that_cannot_be_replaced_puts_back_the_ones_already_done(
        tmp_path, monkeypatch):
    """Files are swapped in one by one, so a failure on the third must not
    leave the first two from the snapshot and the rest from today — a save
    set from two different evenings. Every file already swapped is put back."""
    import os
    import pytest
    base, conn, gid = _setup(tmp_path)
    save = tmp_path / "saves"
    (save / "sub").mkdir(parents=True)
    now = {"a.sav": b"A-NOW", "b.sav": b"B-NOW", "sub/c.sav": b"C-NOW"}
    for rel, data in now.items():
        (save / rel).write_bytes(data)
    save_backup.set_config(conn, gid, str(save))
    snap = _snapshot_of(base, gid, "2026-01-01-000000.zip",
                        {"a.sav": "A-OLD", "b.sav": "B-OLD", "sub/c.sav": "C-OLD",
                         "new.sav": "NEW-OLD"})
    real = os.replace

    def replace(src, dst):
        if os.path.basename(dst) == "c.sav" and "orbit-restore" in str(src):
            raise PermissionError("in use")
        return real(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(save_backup.RestoreError) as err:
        save_backup.restore(base, conn, gid, snap)
    monkeypatch.setattr(os, "replace", real)
    assert "put back" in str(err.value)
    for rel, data in now.items():
        assert (save / rel).read_bytes() == data, rel
    assert not (save / "new.sav").exists()
    assert sorted(p.name for p in save.iterdir()) == ["a.sav", "b.sav", "sub"]
    conn.close()


def test_restoring_into_an_empty_folder_needs_no_safety_snapshot(tmp_path):
    base, conn, gid = _setup(tmp_path)
    save = tmp_path / "saves"
    save.mkdir()
    save_backup.set_config(conn, gid, str(save))
    snap = _snapshot_of(base, gid, "2026-01-01-000000.zip", {"s/a.sav": "OLD"})
    save_backup.restore(base, conn, gid, snap)
    assert (save / "s" / "a.sav").read_bytes() == b"OLD"
    conn.close()


def test_a_damaged_snapshot_is_a_sentence_not_a_crash(tmp_path):
    import pytest
    base, conn, gid = _setup(tmp_path)
    save = tmp_path / "saves"
    save.mkdir()
    (save / "a.sav").write_bytes(b"NOW")
    save_backup.set_config(conn, gid, str(save))
    d = base / "save-backups" / str(gid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "2026-01-01-000000.zip").write_bytes(b"not a zip")
    with pytest.raises(save_backup.RestoreError):
        save_backup.restore(base, conn, gid, "2026-01-01-000000.zip")
    assert (save / "a.sav").read_bytes() == b"NOW"
    conn.close()


def test_a_disabled_backup_still_takes_the_safety_snapshot(tmp_path):
    """Automatic snapshots switched off is not "don't protect me during a
    restore": the safety copy is part of the restore, not of the schedule."""
    base, conn, gid = _setup(tmp_path)
    save = tmp_path / "saves"
    save.mkdir()
    (save / "a.sav").write_bytes(b"NOW")
    save_backup.set_config(conn, gid, str(save), enabled=False)
    snap = _snapshot_of(base, gid, "2026-01-01-000000.zip", {"a.sav": "OLD"})
    save_backup.restore(base, conn, gid, snap)
    assert (save / "a.sav").read_bytes() == b"OLD"
    assert len(save_backup.list_snapshots(base, gid)) == 2
    conn.close()


def test_prune_keeps_last_n(tmp_path):
    base, conn, gid = _setup(tmp_path)
    d = base / "save-backups" / str(gid)
    d.mkdir(parents=True)
    for i in range(1, 7):
        (d / f"2026-01-0{i}-000000.zip").write_bytes(b"x")
    save = tmp_path / "saves"
    save.mkdir()
    (save / "a.sav").write_bytes(b"D")
    save_backup.set_config(conn, gid, str(save))
    save_backup.backup_now(base, conn, gid, keep=3)                 # +1 new, prune to 3
    assert len(save_backup.list_snapshots(base, gid)) == 3
    conn.close()
