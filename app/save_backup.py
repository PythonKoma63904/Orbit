"""Local save-game backups — snapshot a game's save folder to the data dir, on
session end or on demand. **No cloud** (privacy); **fail-soft** so a missing
or locked save folder never blocks a launch. stdlib `zipfile` only.

Snapshots live in `<data>/save-backups/<game_id>/<timestamp>.zip`; the last N are
kept (setting `save_backup.keep`, default 5). The user sets the save folder (we
don't guess — too unreliable across games).
"""
from __future__ import annotations

import io
import logging
import os
import shutil
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from sqlite3 import Connection

DEFAULT_KEEP = 5

logger = logging.getLogger(__name__)


def get_config(conn: Connection, game_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM save_backups WHERE game_id = ?",
                       (game_id,)).fetchone()
    return dict(row) if row else None


def set_config(conn: Connection, game_id: int, save_path: str,
               enabled: bool = True) -> dict:
    conn.execute(
        "INSERT INTO save_backups (game_id, save_path, enabled) VALUES (?, ?, ?) "
        "ON CONFLICT(game_id) DO UPDATE SET save_path = excluded.save_path, "
        "enabled = excluded.enabled",
        (game_id, save_path, 1 if enabled else 0))
    conn.commit()
    return get_config(conn, game_id)


def remove_config(conn: Connection, game_id: int) -> None:
    conn.execute("DELETE FROM save_backups WHERE game_id = ?", (game_id,))
    conn.commit()


def folder_problem(folder: Path) -> str | None:
    """Can snapshots be written under `folder`? None if they can — the folder
    then exists — else why not, in plain words.

    The Backup & data tab said "New snapshots land there from now on" for any
    text at all (S12): a typo'd drive, a folder the user can't write to. The
    first anyone heard of it was a game closing with no snapshot made."""
    if not folder.is_absolute():
        return ("Use the folder's full path, starting with the drive "
                "— like D:\\Save backups.")
    if folder.exists() and not folder.is_dir():
        return "That's a file, not a folder. Pick a folder instead."
    try:
        folder.mkdir(parents=True, exist_ok=True)
    except OSError:
        return ("orbit couldn't find or create that folder. Check the drive "
                "letter and the spelling.")
    try:
        probe = folder / f".orbit-write-test-{os.getpid()}"
        probe.write_bytes(b"")
        probe.unlink()
    except OSError:
        return "orbit isn't allowed to save files in that folder. Pick another one."
    return None


def _dir(base: Path, game_id: int) -> Path:
    d = Path(base) / "save-backups" / str(game_id)
    d.mkdir(parents=True, exist_ok=True)
    return d


def list_snapshots(base: Path, game_id: int) -> list[str]:
    d = Path(base) / "save-backups" / str(game_id)
    if not d.is_dir():
        return []
    return sorted((p.name for p in d.glob("*.zip")), reverse=True)


def backup_now(base: Path, conn: Connection, game_id: int, *,
               keep: int = DEFAULT_KEEP, protect: str | None = None) -> str | None:
    """Zip the game's save folder → snapshot name, or None (no/disabled config,
    or the folder is missing). Never raises."""
    cfg = get_config(conn, game_id)
    if not cfg or not cfg["enabled"]:
        return None
    return _snapshot(base, conn, game_id, Path(cfg["save_path"]),
                     keep=keep, protect=protect)


def _snapshot(base: Path, conn: Connection, game_id: int, src: Path, *,
              keep: int, protect: str | None) -> str | None:
    """Zip `src` into a new snapshot → its name, or None when the folder is
    missing or a file in it could not be read (a locked save). Never raises."""
    try:
        return _take_snapshot(base, conn, game_id, src, keep=keep, protect=protect)
    except (OSError, ValueError):
        return None


def _take_snapshot(base: Path, conn: Connection, game_id: int, src: Path, *,
                   keep: int, protect: str | None) -> str | None:
    """`_snapshot`, raising OSError when a file can't be read or written — a
    restore has to know WHY its safety copy failed before it can say so."""
    if not src.is_dir():
        return None
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M%S")
    out = _dir(base, game_id) / f"{stamp}.zip"
    n = 1
    while out.exists():            # never clobber an existing snapshot (e.g. the
        out = _dir(base, game_id) / f"{stamp}-{n}.zip"   # safety snap during a restore
        n += 1
    try:
        with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
            for f in _files_under(src):
                z.write(f, f.relative_to(src).as_posix())
    except BaseException:
        out.unlink(missing_ok=True)
        raise
    prunable = [p for p in sorted(_dir(base, game_id).glob("*.zip"), reverse=True)
                if p.name != protect]      # never prune the one being restored
    for old in prunable[keep:]:
        old.unlink(missing_ok=True)
    conn.execute("UPDATE save_backups SET last_backup_at = ? WHERE game_id = ?",
                 (datetime.now(timezone.utc).isoformat(timespec="seconds"), game_id))
    conn.commit()
    return out.name


class RestoreError(Exception):
    """A restore that did not happen, in a sentence the user can act on. Its
    text is shown to the user as it is."""


_STAGING = ".orbit-restore-"


def _files_under(root: Path) -> list[Path]:
    return sorted(p for p in root.rglob("*")
                  if p.is_file() and not any(part.startswith(_STAGING)
                                             for part in p.relative_to(root).parts))


def restore(base: Path, conn: Connection, game_id: int, snapshot: str, *,
            keep: int = DEFAULT_KEEP) -> None:
    """Restore a snapshot into the save folder — all of it, or none of it.

    1. The current saves are snapshotted first, and if that fails while the
       folder holds anything, NOTHING happens: the dialog promises "Your current
       saves are backed up first", and a locked file (the game, OneDrive, Steam
       Cloud) used to make the safety copy silently return None while the
       restore went ahead.
    2. The snapshot is unpacked beside the saves, then each file is swapped in
       with `os.replace` — a file that is in use refuses that whole, instead of
       being truncated the way `extractall` truncated it.
    3. Any failure puts back every file already swapped, from the safety
       snapshot (audit PERS-02).

    `keep` is the user's setting — the safety snapshot prunes to it, exactly as a
    manual backup does. Raises FileNotFoundError (no folder / no snapshot) or
    RestoreError (in a sentence)."""
    cfg = get_config(conn, game_id)
    if not cfg:
        raise FileNotFoundError("no save folder is configured for this game")
    snap = _dir(base, game_id) / Path(snapshot).name      # no path traversal
    if not snap.is_file():
        raise FileNotFoundError("that snapshot no longer exists")
    # Read it FIRST: the safety snapshot below prunes down to `keep`, and when
    # the user restores the oldest one (the usual case — "before I ruined my build")
    # that prune used to delete the very file we are about to extract.
    try:
        payload = zipfile.ZipFile(io.BytesIO(snap.read_bytes()))
        if payload.testzip() is not None:
            raise zipfile.BadZipFile("a member fails its CRC")
    except (OSError, zipfile.BadZipFile, ValueError):
        raise RestoreError("That snapshot can't be read — the file is damaged. "
                           "Nothing was changed.") from None
    dest = Path(cfg["save_path"])
    try:
        dest.mkdir(parents=True, exist_ok=True)
        had_files = bool(_files_under(dest))
    except OSError:
        raise RestoreError("orbit can't reach your save folder. Check that the "
                           "drive is there. Nothing was changed.") from None
    try:
        safety = _take_snapshot(base, conn, game_id, dest, keep=keep,
                                protect=snap.name)
    except (OSError, ValueError) as exc:
        logger.warning("safety snapshot before a restore failed", exc_info=True)
        safety = None
        if had_files:
            raise RestoreError(
                "orbit couldn't back up your current saves first, so it left "
                "them alone. " + _why(exc) + " Nothing was changed.") from None
    staging = dest / f"{_STAGING}{os.getpid()}-{datetime.now():%H%M%S%f}"
    done: list[tuple[str, bool]] = []     # (file, did it exist before)
    try:
        with payload:
            payload.extractall(staging)
        for f in _files_under(staging):
            rel = f.relative_to(staging).as_posix()
            target = dest / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            existed = target.exists()
            os.replace(f, target)
            done.append((rel, existed))
    except Exception as exc:
        put_back = _undo(dest, base, game_id, safety, done)
        logger.warning("restoring %s for game %s failed", snap.name, game_id,
                       exc_info=True)
        if put_back:
            raise RestoreError(
                "The restore couldn't finish, so your saves were put back "
                "exactly as they were. " + _why(exc)) from None
        if safety is None:        # the folder was empty: only new files to take back
            raise RestoreError(
                "The restore couldn't finish, and some of the snapshot's files "
                "are still in your save folder. " + _why(exc)) from None
        raise RestoreError(
            "The restore couldn't finish, and some files couldn't be put back. "
            f"Your saves from just before it are in the snapshot {safety} — "
            "restore that one once the game is closed.") from None
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _why(exc: BaseException) -> str:
    """What the user can do about it — named only when the error says which it is."""
    if isinstance(exc, PermissionError):
        return ("A save file is in use: close the game (and let OneDrive or "
                "Steam Cloud finish syncing), then try again.")
    return "orbit's log has the details."


def _undo(dest: Path, base: Path, game_id: int, safety: str | None,
          done: list[tuple[str, bool]]) -> bool:
    """Take back the files a restore already swapped in. True if it could."""
    from app import atomic
    ok = True
    old = None
    if safety:
        try:
            old = zipfile.ZipFile(_dir(base, game_id) / safety)
        except (OSError, zipfile.BadZipFile):
            old = None
    try:
        for rel, existed in reversed(done):
            try:
                if not existed:
                    (dest / rel).unlink(missing_ok=True)
                elif old is not None:
                    atomic.write_bytes(dest / rel, old.read(rel))
                else:
                    ok = False
            except (OSError, KeyError):
                ok = False
    finally:
        if old is not None:
            old.close()
    return ok


def backup_on_session_end(base: Path, conn: Connection, game_id: int,
                          keep: int = DEFAULT_KEEP) -> None:
    """Best-effort hook for the playtime watcher's end_session — never raises."""
    try:
        backup_now(base, conn, game_id, keep=keep)
    except Exception:
        pass
