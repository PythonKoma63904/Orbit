"""Export / import the whole library as one zip — backup + machine transfer
("Extract Data", a day-one request). stdlib only (zipfile / shutil / the
SQLite backup API); media is streamed file-by-file, never loaded into RAM.

Export bundles a consistent `library.db` copy, `settings.json` (API keys
stripped unless asked), the `media/` tree (minus the thumbnail cache), the
save-game snapshots under `save-backups/`, and a `manifest.json`. Account
logins (`connections.json`) are never included: they are tokens.

Import **replaces** the current library (the new-machine / restore case) and,
unless told not to, the user's settings, laid over what is here setting by setting
(`restored_settings`). Everything is staged and checked beside the live files
first, then swapped; a failure at any step takes back every step already taken.
Save snapshots are MERGED in, never replaced. Merging two non-empty libraries
is deferred (media files are id-named, so ids would collide).
"""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import os
import shutil
import sqlite3
import tempfile
import time
import zipfile
from datetime import datetime, timezone
from pathlib import Path

from app import atomic, config, db
from app.branding import APP_NAME

logger = logging.getLogger(__name__)

# Every API key in settings.json. "Include my API keys" is the only thing that
# puts them in a backup, and a restore never blanks one with a backup's empty
# value. `itad_api_key` was missing for its whole life, so it rode along in
# every backup whichever way the box was set.
SECRET_KEYS = ("igdb_client_id", "igdb_client_secret", "sgdb_api_key",
               "itad_api_key")

# Settings that describe THIS install rather than a choice the user made, so a
# restore keeps them as they are here: the port this orbit is serving on right
# now (changed under a running app it breaks the one-window check and orbit://
# links until a restart, and nothing on screen offers it), and the mirror of the
# Windows startup entry, which a restore does not touch. `store_region` is the
# country whose prices this PC asks for: "follow Windows" is a statement
# about THIS machine's region, and a backup made in Germany restored on a PC in
# Britain must not turn its prices German. `handheld` is whether this PC is a
# gaming handheld: a desktop's backup restored on a Legion Go must not
# tell the Legion Go it is a desktop. The couch screen and sound output
# are this PC's monitor and audio device ids, meaningless anywhere
# else; whether to put them back afterwards is the user's choice and travels.
THIS_PC_KEYS = (("port",), ("autostart", "enabled"), ("store_region",),
                ("handheld",), ("couch_devices", "screen"),
                ("couch_devices", "screen_name"), ("couch_devices", "sound"),
                ("couch_devices", "sound_name"))

# A refused rename (another thread's handle on the library, a picture being
# served) is retried this many times, this far apart, before giving up cleanly.
_SWAP_TRIES = 12
_SWAP_WAIT = 0.25

# Bumped when `settings_fingerprint` changes recipe, so an older manifest's
# hash reads as "unknown" instead of being compared with a different one.
_FINGERPRINT_VERSION = 2

_MISSING = object()


class BackupError(Exception):
    pass


def _db_version(conn: sqlite3.Connection) -> int:
    try:
        row = conn.execute("SELECT version FROM schema_meta").fetchone()
    except sqlite3.OperationalError:
        return 0
    return row["version"] if row else 0


def _schema_version(db_path: Path) -> int:
    conn = db.connect(db_path)
    try:
        return _db_version(conn)
    finally:
        conn.close()


def _move(src: Path, dest: Path) -> None:
    """`os.replace`, waiting out a handle another thread holds.

    On Windows one open SQLite connection is enough to stop `library.db` being
    replaced, and one open picture is enough to stop the folder it sits in
    being renamed (`PermissionError [WinError 5]`, both measured).
    orbit's readers open-use-close, so the window is short but real:
    the scan scheduler holds a connection across a whole network sync, the
    achievement poller takes one every 90 seconds while a game runs, and
    /media streams pictures. Wait for the handle; the caller decides what
    giving up means.
    """
    for attempt in range(_SWAP_TRIES):
        try:
            os.replace(src, dest)
            return
        except PermissionError:
            if attempt == _SWAP_TRIES - 1:
                raise
            time.sleep(_SWAP_WAIT)


def library_counts(db_path: Path) -> dict:
    """What is in the library right now — the two numbers a backup is about.

    Anything unreadable comes back as an EMPTY dict rather than zeros: "0 games"
    and "we couldn't count" are different answers, and the screen must not
    report a missing database as an empty one.
    """
    try:
        conn = db.connect(db_path)
    except sqlite3.Error:
        return {}
    try:
        return {
            "games": conn.execute("SELECT COUNT(*) n FROM games").fetchone()["n"],
            "collections": conn.execute(
                "SELECT COUNT(*) n FROM user_collections").fetchone()["n"],
        }
    except sqlite3.Error:
        return {}
    finally:
        conn.close()


def settings_fingerprint(settings: dict) -> str:
    """A short hash of the choices a backup's settings hold.

    Two things are left out, so the answer moves only when the user changes
    something. The API keys: whether a backup carries them is a checkbox, not a
    change. And every value still at orbit's default: the hash used to be taken
    over the settings MERGED with the defaults, so the first release to add a
    setting made every older backup report "settings changed" when nothing had.
    """
    chosen = _chosen(config.DEFAULT_SETTINGS, settings or {})
    for key in SECRET_KEYS:
        chosen.pop(key, None)
    blob = json.dumps(chosen, sort_keys=True, default=str)
    return hashlib.sha1(blob.encode("utf-8")).hexdigest()[:16]


def _chosen(defaults: dict, settings: dict) -> dict:
    """`settings` minus everything still equal to its default, group by group."""
    out = {}
    for key, val in settings.items():
        default = defaults.get(key, _MISSING)
        if isinstance(default, dict) and default and isinstance(val, dict):
            sub = _chosen(default, val)
            if sub:
                out[key] = sub
        elif val != default:
            out[key] = val
    return out


def latest_backup(dest_dir: Path) -> Path | None:
    """The newest export in the backup folder, by file date."""
    dest_dir = Path(dest_dir)
    if not dest_dir.is_dir():
        return None
    zips = [p for p in dest_dir.glob("universal-library-backup-*.zip")
            if p.is_file()]
    return max(zips, key=lambda p: p.stat().st_mtime, default=None)


def _games_added_since(db_path: Path, when: str) -> int | None:
    """How many games arrived after that moment. `added_at` and the manifest's
    `created_at` are both UTC `isoformat(timespec="seconds")`, so they compare
    as strings — and this is the number that still works for a backup taken
    before the manifest recorded any counts at all."""
    try:
        conn = db.connect(db_path)
    except sqlite3.Error:
        return None
    try:
        return conn.execute("SELECT COUNT(*) n FROM games WHERE added_at > ?",
                            (when,)).fetchone()["n"]
    except sqlite3.Error:
        return None
    finally:
        conn.close()


def backup_status(base: Path, dest_dir: Path | None = None) -> dict:
    """What has changed since the newest backup in the export folder.

    Shape (every count may be None — see `library_counts`):
        {"backup": {path, created_at, games, collections, settings} | None,
         "now":    {games, collections, settings},
         "added_since": int | None}

    The *sentence* is not built here: it is `app/web/js/backup-diff-derive.js`,
    with its own Node suite, because deciding what to say about missing halves
    is exactly the kind of derivation that rots when it lives in a view.
    """
    base = Path(base)
    dest_dir = Path(dest_dir) if dest_dir else base / "exports"
    now = library_counts(base / "library.db")
    now["settings"] = settings_fingerprint(config.load_settings(base))
    newest = latest_backup(dest_dir)
    if newest is None:
        return {"backup": None, "now": now, "added_since": None}
    manifest = read_manifest(newest)              # {} if it is unreadable
    created = manifest.get("created_at")
    same_recipe = (manifest.get("settings_fingerprint_version")
                   == _FINGERPRINT_VERSION)
    return {
        "backup": {
            "path": str(newest),
            "created_at": created,
            "games": manifest.get("games"),
            "collections": manifest.get("collections"),
            "settings": (manifest.get("settings_fingerprint")
                         if same_recipe else None),
        },
        "now": now,
        "added_since": (_games_added_since(base / "library.db", created)
                        if isinstance(created, str) else None),
    }


def save_base(base: Path, settings: dict) -> Path:
    """Where save-game snapshots live (`<this>/save-backups/<game id>/`): the
    folder the user picked under Settings → Backup & data, or orbit's data folder.
    The one rule — the save-snapshot routes ask it too."""
    dest = (settings.get("save_backup") or {}).get("dest")
    return Path(dest) if dest else Path(base)


def _derived(rel: str) -> bool:
    """Files a backup leaves out: the thumbnail cache (rebuilt on demand, and
    39 MB on a real library), the moving-cover cache (up to
    200 MB, fetched again the next time a cover is pointed at —
    app/moving_covers.py) and temp files a crash left half-written."""
    return rel.split("/", 1)[0] in (".thumbs", ".moving") or rel.endswith(".tmp")


def _add_tree(z: zipfile.ZipFile, root: Path, prefix: str, **kw) -> None:
    if root.is_dir():
        for f in root.rglob("*"):
            rel = f.relative_to(root).as_posix()
            if f.is_file() and not _derived(rel):
                z.write(f, f"{prefix}/{rel}", **kw)


def _consistent_db_copy(src_db: Path, dest_path: Path) -> None:
    """Copy the DB safely while the app may be using it (SQLite backup API),
    through the app's one connection factory: this was the only bare
    sqlite3.connect in the app — no busy_timeout, no WAL."""
    src = db.connect(src_db)
    dst = db.connect(dest_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()


def _temp(dest_dir: Path, prefix: str, suffix: str) -> Path:
    """A temp file of our own. Fixed names (`.backup-<minute>.db`,
    `<zip>.part`) were shared by two exports in the same minute — a
    double-click on Export — and both failed."""
    fd, name = tempfile.mkstemp(dir=dest_dir, prefix=prefix, suffix=suffix)
    os.close(fd)
    return Path(name)


def export_backup(base: Path, dest_dir: Path, *, include_secrets: bool = False) -> Path:
    base, dest_dir = Path(base), Path(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d-%H%M")
    zip_path = dest_dir / f"universal-library-backup-{stamp}.zip"
    db_path = base / "library.db"

    tmp_db = _temp(dest_dir, ".backup-", ".db")
    # All-or-nothing, under a name nothing will restore from. Written straight
    # to `zip_path`, an export interrupted part-way (the window is closed, the
    # disk fills) left a 2.4 MB file sitting in the backup folder among the good
    # ones — and because `manifest.json` is written THIRD, before the thousands
    # of media entries, it was present and readable, so `read_manifest` and
    # /api/backup/inspect both reported the truncated file as a healthy backup
    # (measured). The one restored from a year later is the one
    # with the DB and almost none of the art.
    part = _temp(dest_dir, zip_path.name + ".", ".part")
    try:
        _consistent_db_copy(db_path, tmp_db)
        settings = config.load_settings(base)
        snapshots = save_base(base, settings) / "save-backups"
        if not include_secrets:
            for k in SECRET_KEYS:
                if k in settings:
                    settings[k] = ""
        manifest = {
            "app": APP_NAME,
            "schema_version": _schema_version(db_path),
            "created_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "includes_secrets": include_secrets,
            # What was in it, so a later "what has changed since?" has something
            # to compare against. Written from the COPY that is going into the
            # zip, never the live file, or a sync finishing mid-export would be
            # counted as part of a backup that does not contain it.
            **library_counts(tmp_db),
            "settings_fingerprint": settings_fingerprint(settings),
            "settings_fingerprint_version": _FINGERPRINT_VERSION,
        }
        with zipfile.ZipFile(part, "w", zipfile.ZIP_DEFLATED) as z:
            z.write(tmp_db, "library.db")
            z.writestr("settings.json", json.dumps(settings, indent=2))
            _add_tree(z, base / "media", "media")
            # the save-game snapshots — zips already, so stored
            _add_tree(z, snapshots, "save-backups",
                      compress_type=zipfile.ZIP_STORED)
            # last, so a truncated archive can never carry a valid manifest
            z.writestr("manifest.json", json.dumps(manifest, indent=2))
        os.replace(part, zip_path)
    finally:
        for leftover in (tmp_db, Path(f"{tmp_db}-wal"), Path(f"{tmp_db}-shm"),
                         part):
            leftover.unlink(missing_ok=True)
    return zip_path


def read_manifest(zip_path: Path) -> dict:
    try:
        with zipfile.ZipFile(zip_path) as z:
            return json.loads(z.read("manifest.json"))
    except (KeyError, zipfile.BadZipFile, json.JSONDecodeError, OSError):
        return {}


# --- what a restore does to the user's settings -------------------------------


def restored_settings(current: dict, theirs: dict) -> dict:
    """The settings a restore leaves behind: the backup's, laid over the ones
    here, setting by setting. The requirement: a restore must bring the old
    settings back exactly as they were before.

    - Every setting orbit knows takes the backup's value, at every depth of a
      settings group (`display`, `display.couch`, `hotkeys`, …).
    - A map (a group whose default is `{}` — per-game art, collection covers,
      remembered accents) and every list is replaced WHOLE: they are keyed by
      the ids of the library being restored, and an entry kept from the library
      being replaced would land on a different game.
    - A setting the backup predates keeps its value here; one orbit no longer
      knows is not written back; a value of the wrong shape (a scalar where a
      group belongs, or the reverse) is ignored, as PUT /api/settings refuses
      it.
    - An API key comes back only when the backup carries it — one made without
      them (the default) has them blank, and restoring that used to wipe the
      user's keys.
    - `THIS_PC_KEYS` stay as they are here.
    """
    out = _lay_over(config.DEFAULT_SETTINGS, current, theirs)
    for key in SECRET_KEYS:
        val = theirs.get(key)
        if not (isinstance(val, str) and val.strip()):
            out[key] = copy.deepcopy(current.get(key, ""))
    for *parents, leaf in THIS_PC_KEYS:
        here, there = current, out
        for p in parents:
            here, there = here.get(p), there.get(p)
            if not (isinstance(here, dict) and isinstance(there, dict)):
                break
        else:
            if leaf in here:
                there[leaf] = copy.deepcopy(here[leaf])
    return out


def _lay_over(schema: dict, here: dict, there: dict) -> dict:
    out = copy.deepcopy(here)
    for key, default in schema.items():
        if key not in there:
            continue                              # the backup predates it
        val = there[key]
        if isinstance(default, dict) != isinstance(val, dict):
            continue                              # wrong shape: keep ours
        if isinstance(default, dict) and default:     # a group of settings
            mine = here.get(key)
            out[key] = _lay_over(default, mine if isinstance(mine, dict)
                                 else copy.deepcopy(default), val)
        else:                                     # a value, a list or a map
            out[key] = copy.deepcopy(val)
    return out


def _backup_settings(z: zipfile.ZipFile) -> dict:
    """The backup's settings.json — checked before anything live is touched.
    A damaged one used to be written over the good file after the library had
    already been replaced, and the next start then ran on defaults."""
    try:
        theirs = json.loads(z.read("settings.json"))
        if not isinstance(theirs, dict):
            raise TypeError("settings.json does not hold an object")
    except (ValueError, TypeError, UnicodeDecodeError, zipfile.BadZipFile) as exc:
        raise BackupError(
            "The settings in this backup are damaged, so orbit can't put them "
            "back. Nothing was changed. Untick \"Also restore my settings\" to "
            "restore just your library.") from exc
    return theirs


# --- the restore --------------------------------------------------------------


def _stage_library(z: zipfile.ZipFile, incoming: Path) -> tuple[int, int]:
    """Unpack the backup's library beside the live one, check it, and bring it
    up to this build's schema — all BEFORE anything live is touched.

    The migration used to run after the swap, outside the try: a backup whose
    library could not be opened or migrated replaced the library and its
    artwork, and only then failed.
    """
    with z.open("library.db") as src, open(incoming, "wb") as dst:
        shutil.copyfileobj(src, dst)
    try:
        conn = db.connect(incoming)
        try:
            if conn.execute("PRAGMA quick_check").fetchone()[0] != "ok":
                raise sqlite3.DatabaseError("quick_check found damage")
            if _db_version(conn) > db.latest_schema_version():
                raise BackupError("This backup is from a newer version of "
                                  "orbit. Update orbit first.")
            version = db.migrate(conn)
            games = conn.execute("SELECT COUNT(*) n FROM games").fetchone()["n"]
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            conn.close()
    except sqlite3.Error as exc:
        raise BackupError("The library inside this backup is damaged, so orbit "
                          "can't restore it. Nothing was changed.") from exc
    return version, games


def _stage_media(z: zipfile.ZipFile, names: set, media_new: Path) -> None:
    # Zip names are data, not trusted paths: a crafted entry like
    # "media/../../evil" or an absolute path must never escape the data dir, so
    # the resolved target is verified to stay under media_new.
    shutil.rmtree(media_new, ignore_errors=True)
    media_new.mkdir(parents=True, exist_ok=True)
    new_root = media_new.resolve()
    for n in names:
        if n.startswith("media/") and not n.endswith("/"):
            rel = n[len("media/"):]
            target = (media_new / rel).resolve()
            if new_root not in target.parents or _derived(rel):
                continue           # hostile, or a cache an older backup carried
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)


def _keep_aside(live: Path, aside: Path) -> None:
    """A second name for the live library, so a failed swap can put it back.

    A HARD LINK rather than a rename: renaming `library.db` away leaves a moment
    with no library at all, and any thread that opens it in that moment creates
    a new empty one — which then blocks both the swap and the way back. A link
    is instant, keeps the file exactly, and needs no read of a library that may
    be the damaged one being restored over. The copy is for a filesystem
    without hard links.
    """
    if not live.exists():
        return
    try:
        os.link(live, aside)
    except OSError:
        shutil.copy2(live, aside)


def _take_back(steps: list) -> bool:
    """Undo the steps already taken, newest first. True if all went back."""
    ok = True
    for step in reversed(steps):
        try:
            step()
        except Exception:
            logger.exception("restore: could not take back a step")
            ok = False
    return ok


def _put_settings_back(base: Path, raw: bytes | None) -> None:
    """The settings file exactly as it was, byte for byte — under the settings
    lock, so no other write lands in the middle of the undo."""
    path = config.settings_path(base)
    with config.SETTINGS_LOCK:
        if raw is None:
            path.unlink(missing_ok=True)
        else:
            atomic.write_bytes(path, raw)
        config.forget_cached_settings()


def _merge_snapshots(z: zipfile.ZipFile, names: set, root: Path) -> tuple[int, int]:
    """Copy the backup's save-game snapshots in beside any already there.

    Never replaces or deletes one: a snapshot made after the backup is newer
    than anything the backup can offer. Returns (put back, could not).
    """
    put = failed = 0
    top = root.resolve()
    for n in sorted(names):
        if not n.startswith("save-backups/") or n.endswith("/"):
            continue
        target = (root / n[len("save-backups/"):]).resolve()
        if top not in target.parents or target.exists():
            continue
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with z.open(n) as src, open(target, "wb") as dst:
                shutil.copyfileobj(src, dst)
            put += 1
        except Exception:
            logger.exception("restore: could not put back %s", n)
            target.unlink(missing_ok=True)
            failed += 1
    return put, failed


_ASIDE = ("library.db.replaced", "media.replaced")


def import_backup(base: Path, zip_path: Path, *, restore_settings: bool = True) -> dict:
    """Replace the current library with the backup's — and, unless told not
    to, the user's settings with the backup's (`restored_settings`).

    Refuses a backup whose schema is newer than this build; an older one is
    migrated before it replaces anything. All-or-nothing: the library, the art
    and the settings are staged and checked first, then swapped one by one,
    and a failure at any step takes back every step already taken — so the
    library, its artwork and the settings always belong together.
    """
    base, zip_path = Path(base), Path(zip_path)
    try:
        zf = zipfile.ZipFile(zip_path)
    except (zipfile.BadZipFile, OSError) as exc:
        raise BackupError("That file isn't a readable zip backup.") from exc
    with zf as z:
        names = set(z.namelist())
        if "library.db" not in names or "manifest.json" not in names:
            raise BackupError("This isn't an orbit backup "
                              "(missing library.db / manifest.json).")
        # An unreadable manifest is an unreadable backup, not a server error.
        # `schema_version: null` and `"abc"` both escaped as TypeError/ValueError
        # and surfaced as the generic "import failed — the file may be corrupt",
        # which is true but tells the user nothing about which part is wrong.
        # A missing key stays 0 on purpose: that is a legacy backup.
        try:
            manifest = json.loads(z.read("manifest.json"))
            if not isinstance(manifest, dict):
                raise TypeError("manifest is not an object")
            # An ABSENT key means 0 — a legacy backup, restored then migrated.
            # A key that is present but not a number means the manifest is
            # damaged, and that is a different answer.
            backup_schema = int(manifest.get("schema_version", 0))
        except (json.JSONDecodeError, TypeError, ValueError, UnicodeDecodeError) as exc:
            raise BackupError("That backup's manifest is unreadable, so orbit "
                              "can't tell which version it came from.") from exc
        app_schema = db.latest_schema_version()
        if backup_schema > app_schema:
            raise BackupError(
                f"This backup is from a newer version of orbit "
                f"(schema {backup_schema} > {app_schema}). Update orbit first.")
        # What an earlier restore could not take back is the only copy of what
        # was there before it (see the message below). Never clear it here.
        stuck = [n for n in _ASIDE if (base / n).exists()]
        if stuck:
            raise BackupError(
                "An earlier restore didn't finish: orbit's data folder still "
                f"holds {' and '.join(stuck)}. Move them somewhere safe, then "
                "try again.")

        # The backup's settings are CHECKED here, before anything live is
        # touched; they are laid over this PC's at the swap, below.
        current = config.load_settings(base)
        theirs = (_backup_settings(z)
                  if restore_settings and "settings.json" in names else None)
        settings = None

        base.mkdir(parents=True, exist_ok=True)
        live, aside = base / "library.db", base / "library.db.replaced"
        incoming = base / "library.db.incoming"
        media = base / "media"
        media_new, media_old = base / "media.incoming", base / "media.replaced"
        undo: list = []                 # how to take back each step taken
        try:
            version, games = _stage_library(z, incoming)
            _stage_media(z, names, media_new)

            # --- the swap. The library first: the step most likely to be
            # refused (a sync holds a connection), and refused at no cost.
            _keep_aside(live, aside)
            try:
                _move(incoming, live)
            except PermissionError as exc:
                raise BackupError(
                    "orbit couldn't replace the library file because something "
                    "else is still using it. Nothing was changed. Close any "
                    "running game, wait for a sync to finish, then try the "
                    "restore again.") from exc
            undo.append(lambda: _move(aside, live) if aside.exists()
                        else live.unlink())
            # WAL leaves `library.db-wal`/`-shm` beside the file. They belong to
            # the OLD database; left next to a completely different one they are
            # at best stale and at worst applied to it.
            for sidecar in ("library.db-wal", "library.db-shm"):
                (base / sidecar).unlink(missing_ok=True)

            # --- the art: the current folder aside, the backup's in. Both are needed:
            # media files are named by game id, so the old library with the
            # backup's art (or the reverse) puts every cover on the wrong game.
            try:
                if media.exists():
                    _move(media, media_old)
                    undo.append(lambda: _move(media_old, media))
                _move(media_new, media)
                undo.append(lambda: _move(media, media_new))
            except PermissionError as exc:
                raise BackupError(
                    "orbit couldn't swap in the backup's artwork because a "
                    "picture was still in use. Nothing was changed. Wait a "
                    "moment, then try the restore again.") from exc

            # --- the settings last, through the same atomic write (and memo
            # reset) as every other save — never a raw write behind the
            # per-file lock, where a concurrent read could catch half a file.
            # Laid over the settings as they are AT THIS MOMENT, under the one
            # settings lock (config.update_settings): a change made while
            # the library was unpacking is the base, not a copy read before.
            if theirs is not None:
                taken = {}

                def lay_over(now):
                    taken["before"] = atomic.read_bytes(config.settings_path(base))
                    taken["current"] = copy.deepcopy(now)
                    return restored_settings(now, theirs)
                settings = config.update_settings(base, lay_over)
                current = taken["current"]
                undo.append(lambda: _put_settings_back(base, taken["before"]))
        except BaseException:
            if not _take_back(undo):
                logger.exception("restore failed and could not be taken back")
                kept = [n for n in _ASIDE if (base / n).exists()]
                where = (" What was there before is kept in orbit's data folder"
                         f" as {' and '.join(kept)}." if kept else "")
                raise BackupError(
                    "orbit couldn't finish the restore, and couldn't put "
                    "everything back by itself. Nothing has been deleted."
                    f"{where} Close orbit before trying again.") from None
            aside.unlink(missing_ok=True)       # a second name, nothing more
            raise
        finally:
            incoming.unlink(missing_ok=True)    # staging copies of the zip
            shutil.rmtree(media_new, ignore_errors=True)

        # --- done. What follows only adds; nothing in it can undo the restore.
        aside.unlink(missing_ok=True)
        shutil.rmtree(media_old, ignore_errors=True)
        snapshots = _merge_snapshots(
            z, names, save_base(base, config.load_settings(base)) / "save-backups")
    try:
        config.ensure_data_layout(base)
    except OSError:
        logger.exception("restore: could not recreate the data folders")
    return {
        "schema_version": version,
        "games": games,
        "settings_restored": settings is not None,
        # orbit reads the global hotkeys once, when it starts
        "restart_needed": (settings is not None
                           and settings.get("hotkeys") != current.get("hotkeys")),
        "save_snapshots": snapshots[0],
        "save_snapshots_failed": snapshots[1],
    }
