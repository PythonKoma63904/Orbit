"""Install-size measurement.

Sizes are walked from each installed game's install_dir and cached on the
row; the scheduled scan measures only what's missing or stale, so the
steady state costs nothing, and it waits before every folder while a game is
played (`hold`, before every folder). Uninstalling stays with each
launcher; orbit never deletes game files.
"""
from __future__ import annotations

import logging
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from sqlite3 import Connection

from app.db import games_repo

logger = logging.getLogger(__name__)

REMEASURE_DAYS = 7


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _walk_size(root: Path) -> int:
    """Bytes really stored under `root`.

    A junction or symlink is not walked into: Python's own walks treat a
    junction as an ordinary folder, so one pointing back at the game (a loop)
    or at another drive counted those bytes again and again — 96,000 for a
    1,500-byte folder. And one folder or file vanishing while
    a launcher patches the game is skipped, not fatal: it used to make the
    whole size None, re-walked every scan cycle with a traceback each time."""
    total = 0
    stack = [os.fspath(root)]
    while stack:
        top = stack.pop()
        try:
            with os.scandir(top) as it:
                entries = list(it)
        except OSError:
            continue
        for e in entries:
            try:
                if e.is_junction() or e.is_symlink():
                    continue
                if e.is_dir(follow_symlinks=False):
                    stack.append(e.path)
                elif e.is_file(follow_symlinks=False):
                    total += e.stat(follow_symlinks=False).st_size
            except OSError:
                continue
    return total


def dir_size(path: str, *, walker=None) -> int | None:
    """Total bytes under a folder; None when it's missing/unreadable."""
    try:
        root = Path(path)
        if not root.is_dir():
            return None
        return (walker or _walk_size)(root)
    except Exception:
        logger.exception("size walk failed for %s", path)
        return None


def measure_missing(conn: Connection, *, sizer=dir_size, now=None,
                    hold=None) -> int:
    """Measure installed games with no/stale size. Returns how many rows
    were updated. Cheap once warm: only new installs measure. `hold()` is
    called before each folder walk — the scan cycle's wait-out-the-game."""
    cutoff = ((now() if now else datetime.now(timezone.utc))
              - timedelta(days=REMEASURE_DAYS)).isoformat(timespec="seconds")
    rows = conn.execute(
        "SELECT id, install_dir FROM games WHERE installed = 1 AND"
        " install_dir IS NOT NULL AND (install_size_bytes IS NULL OR"
        " size_measured_at IS NULL OR size_measured_at < ?)",
        (cutoff,)).fetchall()
    updated = 0
    for r in rows:
        if hold is not None:
            hold()
        size = sizer(r["install_dir"])
        conn.execute(
            "UPDATE games SET install_size_bytes = ?, size_measured_at = ?"
            " WHERE id = ?", (size, _now(), r["id"]))
        # commit per row: one transaction around the whole loop holds a write
        # lock for as long as the disk walk takes (a 98 GB game is minutes),
        # and every UI write in that window dies on "database is locked".
        conn.commit()
        updated += 1
    return updated


def storage_list(conn: Connection) -> list[dict]:
    """Installed games, heaviest first, for the Free-up-space view.

    Several rows can live in ONE folder (a game + its GOG DLC entries, or
    FFXIV and its free trial): each row measures the same bytes, so the page
    used to count those gigabytes twice and blame the wrong game. The
    heaviest row keeps the size; the rest are tagged as sharing its folder.
    """
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, cover_path, provider, install_dir,"
        " install_size_bytes, size_measured_at, last_played_at,"
        " account_last_played_at, imported_last_played_at,"
        f" {games_repo.PLAYTIME_SQL} FROM games WHERE installed = 1 AND hidden = 0"
        " ORDER BY COALESCE(install_size_bytes, -1) DESC, title")]
    claimed: dict[str, str] = {}
    for r in rows:
        key = (r.get("install_dir") or "").lower().rstrip("\\/")
        if not key:
            continue
        if key in claimed:
            r["shares_folder_with"] = claimed[key]
        else:
            claimed[key] = r["title"]
    return rows
