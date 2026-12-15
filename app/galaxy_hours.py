"""Hours from GOG Galaxy's own library file .

GOG Galaxy 2.0 keeps how long the user played each game on every platform it is
connected to — Xbox and Epic hours orbit has no other way to learn — in
`C:\\ProgramData\\GOG.com\\Galaxy\\storage\\galaxy-2.0.db`. This reads that file
and files its numbers as `playtime_sources` rows (`galaxy:xbox`, …) on the
user's games. What they count for is `games_repo.effective_playtime` — every
launcher added up, each launcher once, or the one source the user picked on
the game page.

Rules (docs/playtime.md, "Hours from every source"):

* **Galaxy's file is never opened.** Galaxy keeps it open; it is COPIED (with
  its `-wal`) into a temporary folder and the copy is read. No login, nothing
  online.
* **The file is read completely before orbit's database is written**, so no
  write transaction is held while 40 MB are copied and parsed (`run`).
* A Galaxy game is matched to an orbit game by its release key
  (`steam_612345` is Steam app 612345), then by every key Galaxy files as the
  SAME game (`allGameReleases`: Lanternfall on Xbox is also `epic_Lanternfall`), then
  by title through the metadata matcher's `normalize_title`.
* A played game nothing matches **joins the wall** — everything shall be in one place — owned, not installed, under its platform.
* It writes `playtime_sources`, the derived columns and those new rows. Never a
  column the user edits, never an existing row's title or paths, never the user's pick.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from sqlite3 import Connection

from app import db
from app.db import games_repo
from app.metadata.matcher import normalize_title, spaced_title

logger = logging.getLogger(__name__)

GALAXY_DB = (Path(os.environ.get("PROGRAMDATA") or r"C:\ProgramData")
             / "GOG.com" / "Galaxy" / "storage" / "galaxy-2.0.db")
VIA = "galaxy"

# Galaxy's platform names -> orbit's provider ids (the key a game row carries
# and labels.js names). A platform orbit has no launcher for keeps its own name;
# `generic` is a game added to Galaxy by hand.
PLATFORMS = {"steam": "steam", "epic": "epic", "gog": "gog", "xboxone": "xbox",
             "battlenet": "battlenet", "uplay": "ubisoft", "origin": "ea",
             "eaApp": "ea", "psn": "psn", "generic": "galaxy"}
# The platforms whose release-key id IS orbit's own `provider_game_id`: Steam's
# appid, Epic's AppName, GOG's product id, Xbox's titleId (what the Xbox sync
# keys by). Anything else (Battle.net, Ubisoft, …) numbers its games
# differently from orbit's detector, so a row this import adds for one keeps
# Galaxy's whole key as its id and can never be mistaken for orbit's own.
SAME_IDS = {"steam", "epic", "gog", "xboxone"}
# The install link a game this import adds gets, where the id alone makes one
# — the same links the Steam and GOG syncs write (Epic's needs its catalogue
# ids and Xbox's its store product id, which Galaxy doesn't give: there the
# Install button says to connect the account, as for any game without a link).
INSTALL_LINKS = {"steam": "steam://install/{}",
                 "gog": "goggalaxy://openGameView/{}"}


class GalaxyError(Exception):
    """Galaxy's file is there but could not be read — said plainly, once."""


class GalaxyChanged(GalaxyError):
    """Galaxy's file is there but lacks a table or column this reader queries —
    GOG Galaxy is beta and has changed its database before."""


CHANGED_MESSAGE = ("GOG Galaxy changed how it stores your hours, so orbit couldn't "
                   "read them. Nothing was changed.")

# Every table and column the queries below read. The preflight in read_galaxy
# checks a copy against this before anything is parsed, so a Galaxy that
# renamed one says CHANGED_MESSAGE instead of importing nothing.
REQUIRED = {
    "GameTimes": ("userId", "releaseKey", "minutesInGame"),
    "LastPlayedDates": ("userId", "gameReleaseKey", "lastPlayedDate"),
    "GamePieces": ("releaseKey", "gamePieceTypeId", "value"),
    "GamePieceTypes": ("id", "type"),
}


@dataclass(frozen=True)
class Played:
    """One Galaxy release that has time on it."""
    key: str                                   # 'xboxone_267695549'
    title: str | None
    secs: int
    last_played_at: str | None = None          # ISO-8601 UTC
    releases: tuple[str, ...] = field(default=())   # the same game elsewhere


def _split(key: str) -> tuple[str, str]:
    platform, _, ident = key.partition("_")
    return platform, ident


def row_key(key: str) -> tuple[str, str]:
    """(provider, provider_game_id) of the orbit row a release key names."""
    platform, ident = _split(key)
    provider = PLATFORMS.get(platform, platform.lower())
    return provider, (ident if platform in SAME_IDS else key)


def source_of(key: str) -> str:
    """The `playtime_sources.source` a release's hours are filed under."""
    return f"{VIA}:{row_key(key)[0]}"


def file_stamp(path: Path) -> str | None:
    """Size and modified time of the file and its write-ahead log — what the
    scheduled scan compares to know whether anything could have changed. None
    when Galaxy isn't installed."""
    parts = []
    for p in (path, path.with_name(path.name + "-wal")):
        try:
            st = p.stat()
        except OSError:
            if p == path:
                return None
            parts.append("-")
            continue
        parts.append(f"{st.st_size}:{st.st_mtime_ns}")
    return "|".join(parts)


def _iso(value) -> str | None:
    """Galaxy writes '2023-12-28 07:21:25' in UTC (checked against Steam's own
    dates for the same games); orbit compares ISO-8601 UTC strings."""
    if not value:
        return None
    try:
        dt = datetime.fromisoformat(str(value).strip().replace(" ", "T"))
    except ValueError:
        return None
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc).isoformat(timespec="seconds")


def _piece(raw, name):
    try:
        value = json.loads(raw)
    except (TypeError, ValueError):
        return None
    return value.get(name) if isinstance(value, dict) else None


_PLAYED_SQL = """
SELECT t.releaseKey AS key, MAX(t.minutesInGame) AS minutes,
       MAX(l.lastPlayedDate) AS last_played
  FROM GameTimes t
  LEFT JOIN LastPlayedDates l
         ON l.gameReleaseKey = t.releaseKey AND l.userId = t.userId
 WHERE t.minutesInGame > 0
 GROUP BY t.releaseKey"""

_PIECES_SQL = """
SELECT p.releaseKey AS key, ty.type AS type, p.value AS value
  FROM GamePieces p JOIN GamePieceTypes ty ON ty.id = p.gamePieceTypeId
 WHERE ty.type IN ('title', 'originalTitle', 'allGameReleases')
   AND p.releaseKey IN (SELECT releaseKey FROM GameTimes WHERE minutesInGame > 0)"""


def _missing(conn: sqlite3.Connection) -> list[str]:
    """The REQUIRED tables and columns this copy does not have (a missing table
    has no columns, so every one of its names comes back)."""
    missing = []
    for table, columns in REQUIRED.items():
        have = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        missing += [f"{table}.{c}" for c in columns if c not in have]
    return missing


def _parse(conn: sqlite3.Connection) -> list[Played]:
    pieces: dict[str, dict] = {}
    for key, kind, value in conn.execute(_PIECES_SQL):
        pieces.setdefault(key, {})[kind] = value
    out = []
    for key, minutes, last in conn.execute(_PLAYED_SQL):
        p = pieces.get(key, {})
        title = (_piece(p.get("title"), "title")
                 or _piece(p.get("originalTitle"), "title"))
        releases = _piece(p.get("allGameReleases"), "releases") or []
        out.append(Played(
            key=key, title=title.strip() if isinstance(title, str) else None,
            secs=int(minutes) * 60, last_played_at=_iso(last),
            releases=tuple(r for r in releases if isinstance(r, str) and r != key)))
    return out


def read_galaxy(path: Path = GALAXY_DB) -> list[Played]:
    """Every release that has time on it, read from a COPY of Galaxy's file.

    FileNotFoundError when Galaxy isn't installed; GalaxyChanged when the file
    lacks a table or column REQUIRED names; GalaxyError when the file is there
    but is not a Galaxy library orbit can read."""
    path = Path(path)
    with tempfile.TemporaryDirectory(prefix="orbit-galaxy-") as tmp:
        copy = Path(tmp) / "galaxy.db"
        shutil.copyfile(path, copy)
        wal = path.with_name(path.name + "-wal")
        if wal.is_file():
            # The log holds whatever Galaxy wrote since its last checkpoint;
            # SQLite folds it in when the COPY is opened. A copy taken mid-write
            # at worst misses those last minutes — the next import sees them.
            shutil.copyfile(wal, copy.with_name(copy.name + "-wal"))
        conn = None
        try:
            # the app's one connection factory (PERS-19) — on the COPY
            conn = db.connect(copy)
            missing = _missing(conn)
            if missing:
                logger.warning("GOG Galaxy's library has no %s", ", ".join(missing))
                raise GalaxyChanged(CHANGED_MESSAGE)
            return _parse(conn)
        except sqlite3.Error as exc:
            logger.warning("GOG Galaxy's library could not be read: %s", exc)
            raise GalaxyError("Couldn't read GOG Galaxy's library file — "
                              "nothing was changed.") from exc
        finally:
            if conn is not None:
                conn.close()


def _best(rows: list[dict]) -> dict:
    """The row the user most likely sees: shown, installed, owned, oldest."""
    return min(rows, key=lambda r: (r["hidden"], -r["installed"],
                                    -(r["owned"] or 0), r["id"]))


def import_hours(conn: Connection, played: list[Played], *,
                 stamp: str | None = None) -> dict:
    """File `played` (already read — `read_galaxy`) on the user's games in ONE
    transaction: match each release, add the games nothing matches, replace
    every `galaxy:` source, stamp the import. Returns what it did."""
    rows = [dict(r) for r in conn.execute(
        "SELECT id, title, provider, provider_game_id, hidden, installed, owned"
        " FROM games")]
    by_key = {(r["provider"], r["provider_game_id"]): r for r in rows}
    by_title: dict[str, list[dict]] = {}

    def index_title(r):
        # as written, and (a space-less folder name) read as its words — the
        # matcher's own two readings: "LanternfallRise" is Lanternfall: Rise
        title = r["title"] or ""
        for norm in {normalize_title(title), normalize_title(spaced_title(title))}:
            if norm:
                by_title.setdefault(norm, []).append(r)
    for r in rows:
        index_title(r)

    now = games_repo._now()
    sources: dict[tuple[int, str], list] = {}
    new_ids: list[int] = []
    try:
        # biggest first, so the release a game is really played on is the one
        # that puts it on the wall and its other releases fold onto that row
        for p in sorted(played, key=lambda p: (-p.secs, p.key)):
            row = by_key.get(row_key(p.key))
            if row is None:
                found = [by_key[k] for k in map(row_key, p.releases) if k in by_key]
                if not found and p.title:
                    found = by_title.get(normalize_title(p.title)) or []
                row = _best(found) if found else None
            if row is None:
                if not p.title:
                    continue                  # nothing to call it on the wall
                provider, pid = row_key(p.key)
                link = INSTALL_LINKS.get(_split(p.key)[0])
                cur = conn.execute(
                    f"""INSERT INTO games (id, title, sort_title, provider,
                       provider_game_id, installed, owned, store_url,
                       added_at, updated_at)
                       VALUES ({games_repo.NEXT_GAME_ID}, ?, ?, ?, ?, 0, 1, ?, ?, ?)
                       ON CONFLICT(provider, provider_game_id) DO NOTHING""",
                    (p.title, games_repo.make_sort_title(p.title), provider,
                     pid, link and link.format(pid), now, now))
                if cur.rowcount:
                    new_ids.append(cur.lastrowid)
                row = dict(conn.execute(
                    "SELECT id, title, provider, provider_game_id, hidden,"
                    " installed, owned FROM games WHERE provider = ?"
                    " AND provider_game_id = ?", (provider, pid)).fetchone())
                by_key[(provider, pid)] = row
                index_title(row)
            slot = sources.setdefault((row["id"], source_of(p.key)), [0, None])
            # two releases of one game on one platform (Minecraft Dungeons has
            # two Xbox titleIds): the highest, like every other comparison here
            slot[0] = max(slot[0], p.secs)
            if p.last_played_at and (slot[1] is None or p.last_played_at > slot[1]):
                slot[1] = p.last_played_at
        games_repo.replace_imported_hours(
            conn, VIA, [(gid, src, secs, last)
                        for (gid, src), (secs, last) in sources.items()])
        games = len({gid for gid, _ in sources})
        conn.execute(
            "INSERT INTO playtime_imports (via, file_stamp, imported_at, games, added)"
            " VALUES (?, ?, ?, ?, ?) ON CONFLICT(via) DO UPDATE SET"
            " file_stamp = excluded.file_stamp, imported_at = excluded.imported_at,"
            " games = excluded.games, added = excluded.added",
            (VIA, stamp, now, games, len(new_ids)))
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    return {"games": games, "added": len(new_ids), "new_ids": new_ids,
            "secs": sum(s for s, _ in sources.values())}


def run(conn: Connection, path: Path = GALAXY_DB, *, read=read_galaxy) -> dict:
    """Read Galaxy's file, THEN write orbit's database — the read holds no
    lock on orbit's library at all."""
    stamp = file_stamp(Path(path))      # before the read: a change mid-read shows next time
    played = read(path)
    return import_hours(conn, played, stamp=stamp)


def last_import(conn: Connection) -> dict | None:
    row = conn.execute("SELECT file_stamp, imported_at, games, added"
                       " FROM playtime_imports WHERE via = ?", (VIA,)).fetchone()
    return dict(row) if row else None


def refresh_if_changed(conn: Connection, path: Path = GALAXY_DB, *,
                       read=read_galaxy) -> dict | None:
    """The scheduled scan's step: re-import only once the user has pressed the button
    at least once, and only when Galaxy's file changed since. None = nothing to do
    (two `stat` calls)."""
    last = last_import(conn)
    if last is None:
        return None
    stamp = file_stamp(Path(path))
    if stamp is None or stamp == last["file_stamp"]:
        return None
    return run(conn, path, read=read)


def status(conn: Connection, path: Path = GALAXY_DB) -> dict:
    """What the Settings row says: is Galaxy here, and the last import."""
    last = last_import(conn)
    if last:
        last.pop("file_stamp", None)
    return {"installed": Path(path).is_file(), "last": last}
