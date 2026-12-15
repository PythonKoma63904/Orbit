"""Everything orbit files under a game's id, outside its database row — and
taking it away when the game goes (audit PERS-05).

A game's id names:

  * its art: `media/<covers|backgrounds|logos|icons>/<id>.<ext>` (the metadata
    worker's, also `<id>.igdb.<ext>`; Steam's own copied picture is
    `<id>.steam.<ext>`, `local_art.py`), `<id>-custom.<ext>` (the user's own pick) and
    `<id>-<surface>.<ext>` (a per-place pick, `art_surface.py`);
    `media/screenshots/<id>/`; the thumbnail cache under `media/.thumbs/<w>/`
    (its save pictures: `media/.thumbs/<w>/saves/<id>/`, save_pictures.py);
    `media/shortcut-icons/<id>.ico`
  * its save snapshots: `<save base>/save-backups/<id>/`
  * its achievement ticks: `achievement_unlocks` rows (no foreign key — game_id
    0 is orbit's own, library-wide achievements, and is never touched here)
  * settings keyed by it: `game_art["<id>"]`, `junk_reviewed`,
    `display.home_excluded`

None of it went with a deleted game, and because SQLite handed the next game
the deleted one's id, the newcomer inherited all of it. Ids are no longer
reused (migration 0030), and `forget()` clears what a deleted game left.
`sweep_orphans()` does the same for every id that belongs to no game — what a
delete before this fix left behind, or a row the scan folded away — and raises
the id floor past every id it can see, so nothing still on disk can ever be
inherited. `media/wishlist/` is keyed by WISHLIST ids and is not ours.
"""
from __future__ import annotations

import logging
import re
import shutil
from pathlib import Path
from sqlite3 import Connection

from app import backup, config
from app.metadata import media_cache

logger = logging.getLogger(__name__)

ART_FOLDERS = ("covers", "backgrounds", "logos", "icons")
_LEADING_ID = re.compile(r"^(\d+)(?=$|[.-])")


def _unlink(p: Path) -> None:
    try:
        if p.is_dir():
            shutil.rmtree(p)
        else:
            p.unlink(missing_ok=True)
    except OSError:
        logger.warning("could not remove %s", p, exc_info=True)


def _art_files(media: Path, game_id: int):
    """Every file and folder in media\\ named for this game."""
    for folder in ART_FOLDERS:
        d = media / folder
        yield from d.glob(f"{game_id}.*")
        yield from d.glob(f"{game_id}-*")
    yield media / "screenshots" / str(game_id)
    yield media / "shortcut-icons" / f"{game_id}.ico"
    thumbs = media / ".thumbs"
    if thumbs.is_dir():
        for width in thumbs.iterdir():
            for folder in ART_FOLDERS:
                d = width / folder
                yield from d.glob(f"{game_id}.*")
                yield from d.glob(f"{game_id}-*")
            yield width / "screenshots" / str(game_id)
            yield width / "saves" / str(game_id)        # save pictures


def _drop_from_settings(base: Path, ids: set[int]) -> None:
    keys = {str(i) for i in ids}

    def mutate(s: dict) -> None:
        art = s.get("game_art")
        if isinstance(art, dict):
            for k in keys & set(art):
                art.pop(k)
        if isinstance(s.get("junk_reviewed"), list):
            s["junk_reviewed"] = [x for x in s["junk_reviewed"]
                                  if str(x) not in keys]
        display = s.get("display")
        if isinstance(display, dict) and isinstance(display.get("home_excluded"), list):
            display["home_excluded"] = [x for x in display["home_excluded"]
                                        if str(x) not in keys]

    config.update_settings(base, mutate)


def forget(base: Path, conn: Connection, game_ids, *, snapshots: bool = True) -> None:
    """Clear what deleted games left under their ids. Call it AFTER the rows
    are gone. Fail-soft: the delete has already happened, and a file Windows
    won't let go of is logged and picked up by the next start's sweep.
    `snapshots=False` keeps their save snapshots (the sweep's choice: those are
    the user's saves, and an automatic tidy never deletes them)."""
    ids = {int(i) for i in game_ids if int(i) != 0}
    if not ids:
        return
    base = Path(base)
    media = base / "media"
    for gid in sorted(ids):
        try:
            media_cache.forget_game_art(base, gid)
            for p in list(_art_files(media, gid)):
                if p.exists():
                    _unlink(p)
        except OSError:
            logger.warning("could not clear the art of game %s", gid, exc_info=True)
    try:
        settings = config.load_settings(base)
        if snapshots:
            root = backup.save_base(base, settings) / "save-backups"
            for gid in ids:
                if (root / str(gid)).exists():
                    _unlink(root / str(gid))
        _drop_from_settings(base, ids)        # writes only if something changed
    except Exception:
        logger.warning("could not clear the settings of deleted games %s",
                       sorted(ids), exc_info=True)
    try:
        conn.executemany("DELETE FROM achievement_unlocks WHERE game_id = ?",
                         [(i,) for i in ids])
        conn.commit()
    except Exception:
        conn.rollback()
        logger.warning("could not clear the achievement ticks of %s", sorted(ids),
                       exc_info=True)


def _ids_in(folder: Path) -> set[int]:
    try:
        names = [e.name for e in folder.iterdir()]
    except OSError:
        return set()
    return {int(m.group(1)) for n in names if (m := _LEADING_ID.match(n))}


def _ids_on_disk(media: Path) -> set[int]:
    ids: set[int] = set()
    for folder in ART_FOLDERS + ("screenshots", "shortcut-icons"):
        ids |= _ids_in(media / folder)
    thumbs = media / ".thumbs"
    if thumbs.is_dir():
        for width in thumbs.iterdir():
            for folder in ART_FOLDERS + ("screenshots", "saves"):
                ids |= _ids_in(width / folder)
    return ids


def _ids_in_settings(settings: dict) -> set[int]:
    raw = list((settings.get("game_art") or {}).keys())
    raw += list(settings.get("junk_reviewed") or [])
    raw += list((settings.get("display") or {}).get("home_excluded") or [])
    return {int(x) for x in raw if str(x).isdigit()}


def sweep_orphans(base: Path, conn: Connection) -> dict:
    """Clear everything filed under an id no game has, and raise the id floor
    past every id still named anywhere. Returns what it found:
    `{"orphans": [...ids cleared], "snapshots_kept": [...ids], "floor": n}`.

    Looks BEFORE it reads the library: a file can only exist for a game whose
    row was committed first, so every file seen belongs to a row the SELECT
    below can see — a game added mid-sweep can never be mistaken for an orphan.
    An EMPTY library clears nothing (nothing to compare against — a library
    that failed to load must not cost the user its art)."""
    base = Path(base)
    settings = config.load_settings(base)
    seen = _ids_on_disk(base / "media") | _ids_in_settings(settings)
    unlocks = {r[0] for r in conn.execute(
        "SELECT DISTINCT game_id FROM achievement_unlocks WHERE game_id <> 0")}
    snaps = _ids_in(backup.save_base(base, settings) / "save-backups")
    games = {r[0] for r in conn.execute("SELECT id FROM games")}
    every = seen | unlocks | snaps
    if every:
        conn.execute("UPDATE game_id_floor SET id = MAX(id, ?)", (max(every),))
        conn.commit()
    floor = conn.execute("SELECT id FROM game_id_floor").fetchone()[0]
    if not games:
        return {"orphans": [], "snapshots_kept": [], "floor": floor}
    orphans = sorted((seen | unlocks) - games)
    if orphans:
        forget(base, conn, orphans, snapshots=False)
        logger.info("cleared what %d deleted game(s) left behind: ids %s",
                    len(orphans), orphans)
    kept = sorted(snaps - games)
    if kept:
        logger.info("save snapshots of deleted games kept: ids %s", kept)
    return {"orphans": orphans, "snapshots_kept": kept, "floor": floor}
