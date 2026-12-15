"""Your saves, with the picture the game took. READ-ONLY.

Some games keep a picture beside every save, and orbit's game page can show
them as a row: where you left your factory, which V and what level. This
module knows two such games, each by the shape of its own save folder
(checked against real saves, 2026-12):

  * **Factorio** — `%APPDATA%\\Factorio\\saves\\<name>.zip`; inside, one
    `<folder>/preview.jpg` (1920x1080) of the factory as it was saved. The
    folder inside the zip keeps the save's FIRST name, so a renamed save is
    found by its member's shape, not by its file name.
  * **Cyberpunk 2077** — `Saved Games\\CD Projekt Red\\Cyberpunk 2077\\<save>\\`,
    a folder per save holding `screenshot.png` (456x256) and
    `metadata.9.json`, whose `level`, `lifePath` and `playthroughTime` are
    the facts under each picture. `locationName` and the tracked quest are
    localisation keys, not words, so they are not shown.

Where: the folder the user set as this game's save backup, if any (save_backup), then
the rows PCGamingWiki lists for the game, expanded by save_locate — orbit's
one save locator; this module never guesses a folder of its own.

Which saves: every save the user made by hand, newest first, plus only the NEWEST
autosave — the "where I left off" tile. Autosaves rotate every few minutes
(most of a long Cyberpunk playthrough's saves) and would fill the row with near-copies.

Cost: read only when a game's page opens; a zip is opened for its directory
and one member, never extracted. Every failure is per save and silent.

Privacy: save names are the user's own words — some are friends' names — so they are
shown on the user's screen and nowhere else: no log line here names a save (an
OSError's message carries the path, so it is never logged), and the picture
cache is keyed by a hash.
"""
from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import zipfile
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from typing import Callable

from app import atomic, save_locate, thumbs

logger = logging.getLogger(__name__)

MAX_SAVES = 60                    # a row, not an archive
MAX_PICTURE_BYTES = 16 << 20      # a preview is ~0.6 MB; a zip only CLAIMS sizes
MAX_METADATA_BYTES = 1 << 20      # metadata.9.json is ~3 KB


@dataclass(frozen=True)
class Reader:
    source: str                           # the game, as the section names it
    rows: tuple[str, ...]                 # PCGamingWiki save rows
    auto: re.Pattern                      # an autosave's name
    entries: Callable[[Path], list[Path]]     # the saves in a folder — no opening
    stamp: Callable[[Path], float]            # when a save (and its picture) was written
    describe: Callable[[Path], dict | None]   # its facts; None = it has no picture
    picture: Callable[[Path], bytes | None]   # the picture's own bytes
    mime: str                             # what `picture` returns, for the fallback


# ---- Factorio -------------------------------------------------------------------

def _zips(folder: Path) -> list[Path]:
    return [p for p in folder.iterdir()
            if p.suffix.lower() == ".zip" and p.is_file()]


def _preview(z: zipfile.ZipFile) -> zipfile.ZipInfo | None:
    """The save's own preview: `preview.jpg` at the top or one folder down."""
    for info in z.infolist():
        parts = info.filename.split("/")
        if parts[-1].lower() == "preview.jpg" and len(parts) <= 2:
            return info if info.file_size <= MAX_PICTURE_BYTES else None
    return None


def _factorio_describe(entry: Path) -> dict | None:
    with zipfile.ZipFile(entry) as z:
        if _preview(z) is None:
            return None
    return {"label": entry.stem}


def _factorio_picture(entry: Path) -> bytes | None:
    with zipfile.ZipFile(entry) as z:
        info = _preview(z)
        return z.read(info) if info is not None else None


def _mtime(entry: Path) -> float:
    return entry.stat().st_mtime


# ---- Cyberpunk 2077 ---------------------------------------------------------------

LIFE_PATHS = {"Corporate": "Corpo", "StreetKid": "Street Kid", "Nomad": "Nomad"}


def _folders(folder: Path) -> list[Path]:
    return [p for p in folder.iterdir() if p.is_dir()]


def _cyberpunk_stamp(entry: Path) -> float:
    # the folder's own time moves only when a file is added or removed, and
    # the game rewrites AutoSave-N in place
    times = [f.stat().st_mtime for f in (entry / "sav.dat", entry / "screenshot.png")
             if f.is_file()]
    return max(times) if times else entry.stat().st_mtime


def _number(value) -> float | None:
    return float(value) if isinstance(value, (int, float)) and value >= 0 else None


def _cyberpunk_describe(entry: Path) -> dict | None:
    shot = entry / "screenshot.png"
    if not shot.is_file() or shot.stat().st_size > MAX_PICTURE_BYTES:
        return None
    facts = {"level": None, "life_path": None, "playtime_secs": None}
    try:
        meta = sorted(entry.glob("metadata.*.json"))[-1]
        if meta.stat().st_size <= MAX_METADATA_BYTES:
            md = json.loads(meta.read_text(encoding="utf-8-sig"))["Data"]["metadata"]
            level = _number(md.get("level"))
            played = _number(md.get("playthroughTime", md.get("playTime")))
            facts = {"level": int(level) if level else None,
                     "life_path": LIFE_PATHS.get(md.get("lifePath")),
                     "playtime_secs": int(played) if played else None}
    except (IndexError, OSError, ValueError, KeyError, TypeError, AttributeError):
        pass               # the picture is still the user's; only the facts are missing
    return facts


def _cyberpunk_picture(entry: Path) -> bytes | None:
    shot = entry / "screenshot.png"
    if shot.stat().st_size > MAX_PICTURE_BYTES:
        return None
    return shot.read_bytes()


# ---- the table ------------------------------------------------------------------------

READERS = {
    "factorio": Reader(
        source="Factorio",
        rows=(r"{{p|appdata}}\Factorio\saves",),
        auto=re.compile(r"_autosave", re.IGNORECASE),
        entries=_zips, stamp=_mtime, describe=_factorio_describe,
        picture=_factorio_picture, mime="image/jpeg"),
    "cyberpunk2077": Reader(
        source="Cyberpunk 2077",
        rows=(r"{{p|userprofile}}\Saved Games\CD Projekt Red\Cyberpunk 2077",),
        auto=re.compile(r"AutoSave-", re.IGNORECASE),
        entries=_folders, stamp=_cyberpunk_stamp, describe=_cyberpunk_describe,
        picture=_cyberpunk_picture, mime="image/png"),
}
_BY_STEAM_APPID = {"427520": "factorio", "1091500": "cyberpunk2077"}


def reader_for(game: dict) -> Reader | None:
    """By Steam appid, else by the game's exact title — a GOG or folder copy
    keeps the same save folder. A DLC row ("…: Phantom Liberty") matches
    nothing, so its page shows no row."""
    if game.get("provider") == "steam":
        key = _BY_STEAM_APPID.get(str(game.get("provider_game_id") or ""))
        if key:
            return READERS[key]
    return READERS.get(re.sub(r"[^a-z0-9]", "", str(game.get("title") or "").lower()))


# ---- where -----------------------------------------------------------------------

def folders_on_this_pc(game: dict, reader: Reader) -> list[Path]:
    """The reader's PCGamingWiki rows, expanded by save_locate, that exist."""
    out: list[Path] = []
    for row in reader.rows:
        expanded = save_locate.expand_path(row, install_dir=game.get("install_dir"))
        for d in save_locate.existing_dirs(expanded) if expanded else []:
            if Path(d) not in out:
                out.append(Path(d))
    return out


def locate(reader: Reader, folders) -> Path | None:
    """The first folder holding anything that looks like one of its saves."""
    for folder in folders:
        try:
            if reader.entries(Path(folder)):
                return Path(folder)
        except OSError:
            continue
    return None


def inside(folder: Path, name: str) -> Path | None:
    """`name` as ONE entry directly in `folder`, resolved — or None.

    Two fences. The name must be a plain file name (no drive, no separator,
    not `.`/`..`): the client only ever sends back a name the list gave it.
    Then the /media/thumb/ guard: resolve, and ask whether it LANDED inside —
    an entry that is a junction to somewhere else does not."""
    if not name or PureWindowsPath(name).name != name or name in (".", ".."):
        return None
    try:
        root = folder.resolve()
        target = (folder / name).resolve()
        rel = target.relative_to(root)
    except (ValueError, OSError):
        return None
    return target if len(rel.parts) == 1 else None


# ---- reading ------------------------------------------------------------------------

def list_saves(reader: Reader, folder: Path) -> list[dict]:
    """The row: the user's saves with a picture, newest first, at most MAX_SAVES, the
    newest autosave and no other. One save that can't be read is skipped."""
    dated = []
    for entry in reader.entries(folder):
        try:
            dated.append((reader.stamp(entry), entry))
        except OSError:
            continue
    dated.sort(key=lambda t: t[0], reverse=True)
    out, had_auto, skipped = [], False, 0
    for stamp, entry in dated:
        if len(out) >= MAX_SAVES:
            break
        auto = bool(reader.auto.match(entry.name))
        if auto and had_auto:
            continue
        if inside(folder, entry.name) is None:
            continue
        try:
            facts = reader.describe(entry)
        except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError):
            facts, skipped = None, skipped + 1
        if facts is None:
            continue
        had_auto = had_auto or auto
        out.append({
            "name": entry.name,
            "label": None if auto else facts.get("label"),
            "auto": auto,
            "saved_at": datetime.fromtimestamp(stamp, timezone.utc)
                                .isoformat(timespec="seconds"),
            "level": facts.get("level"),
            "life_path": facts.get("life_path"),
            "playtime_secs": facts.get("playtime_secs"),
        })
    if skipped:
        logger.debug("%s: %d save(s) could not be read", reader.source, skipped)
    return out


def picture_bytes(reader: Reader, folder: Path, name: str) -> bytes | None:
    """One save's picture, fenced to `folder`. None on anything at all."""
    entry = inside(folder, name)
    if entry is None:
        return None
    try:
        return reader.picture(entry)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError, EOFError):
        return None


def thumbnail(base: Path, game_id: int, reader: Reader, folder: Path, name: str,
              width: int) -> tuple[bytes, str] | None:
    """(bytes, mime) for one save's picture at `width`, cached as WebP under
    `media/.thumbs/<width>/saves/<game_id>/` (a game's delete clears it, a
    backup leaves it out) and redone when the save is newer than the cache.
    A picture Pillow can't decode is served as it is — a slow picture, never
    a missing one, as on /media/thumb/."""
    entry = inside(folder, name)
    if entry is None:
        return None
    try:
        stamp = reader.stamp(entry)
    except OSError:
        return None
    key = hashlib.sha1(name.encode("utf-8")).hexdigest()[:24]
    cache = (Path(base) / "media" / ".thumbs" / str(width) / "saves"
             / str(int(game_id)) / f"{key}.webp")
    try:
        if thumbs.whole_webp(cache) and cache.stat().st_mtime >= stamp:
            return cache.read_bytes(), "image/webp"
    except OSError:
        pass
    raw = picture_bytes(reader, folder, name)
    if raw is None:
        return None
    try:
        data = thumbs.webp(io.BytesIO(raw), width)
    except Exception:
        logger.debug("%s: a save picture would not decode; serving it as it is",
                     reader.source)
        return raw, reader.mime
    try:
        cache.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_bytes(cache, data)
    except OSError:
        logger.debug("could not cache a save picture of game %s", game_id)
    return data, "image/webp"
