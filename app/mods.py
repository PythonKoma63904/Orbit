"""Your mods, on the game's page. READ-ONLY.

tModLoader has 467 hours of play with 22 mods switched on, and orbit showed
its page as if none existed. Some games keep the list of mods they load in a
plain file of their own; this reads that list — and nothing else — when the
game's page opens. It never installs, updates, enables or disables anything,
and it opens every file for reading only.

Three games, chosen because each keeps ONE list that is the truth:

  * **tModLoader** — `Documents/My Games/Terraria/tModLoader/Mods/enabled.json`
    is the list of internal names it loads. The display name and version come
    from the mod's own `.tmod` (its `Info` entry), found in the Mods folder, in
    Steam's workshop folder for tModLoader, or in a mod pack; a mod whose file
    is not on this PC keeps its internal name, split into words.
  * **Factorio** — `%APPDATA%/Factorio/mods/mod-list.json`. Only an enabled
    mod that is actually in the mods folder counts: the base game and the
    official expansions are listed there too and live elsewhere.
  * **Baldur's Gate 3** — `modsettings.lsx`, minus the game's own modules.

Not read, and why: Minecraft and Stardew Valley have no list — every file in a
folder loads, per launcher instance — so "your mods" would be a guess.
"""
from __future__ import annotations

import json
import logging
import os
import re
import struct
import sys
import zipfile
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable
from xml.etree import ElementTree

logger = logging.getLogger(__name__)

TMODLOADER_APPID = "1281930"
FACTORIO_APPID = "427520"
BG3_APPID = "1086940"


def _documents() -> Path:
    """The real Documents folder, wherever Windows keeps it (OneDrive moves it)."""
    if sys.platform == "win32":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            # CSIDL_PERSONAL = 5: "My Documents", which is what tModLoader uses
            if ctypes.windll.shell32.SHGetFolderPathW(None, 5, None, 0, buf) == 0:
                return Path(buf.value)
        except Exception:
            pass
    return Path.home() / "Documents"


def _steam_libraries() -> list[Path]:
    """Every Steam library root on this PC (the workshop folders live there)."""
    from app.providers import steam
    root = steam.read_steam_root_from_registry()
    if root is None:
        return []
    try:
        text = (root / "steamapps" / "libraryfolders.vdf").read_text(
            encoding="utf-8", errors="replace")
        return steam.parse_library_folders(text) or [root]
    except Exception:
        return [root]


@dataclass
class Places:
    """Where to look. Injected whole by tests — no test reads the real disk."""
    documents: Path = field(default_factory=_documents)
    appdata: Path = field(default_factory=lambda: Path(
        os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming"))
    localappdata: Path = field(default_factory=lambda: Path(
        os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"))
    steam_libraries: Callable[[], list[Path]] = _steam_libraries


# ---- reading a .tmod (tModLoader's mod file), header and Info entry only ------

def _read_string(f) -> str:
    """A .NET BinaryWriter string: a 7-bit-encoded length, then UTF-8."""
    n, shift = 0, 0
    while True:
        b = f.read(1)
        if not b:
            raise EOFError
        n |= (b[0] & 0x7F) << shift
        if not b[0] & 0x80:
            break
        shift += 7
        if shift > 28:
            raise ValueError("bad string length")
    raw = f.read(n)
    if len(raw) != n:
        raise EOFError
    return raw.decode("utf-8", "replace")


def tmod_info(path: Path) -> dict:
    """{"name", "version", "display"} from a .tmod, reading only its header,
    its file table and the small `Info` entry — a 100 MB mod costs a few KB.

    Layout (tModLoader 1.4): "TMOD", the loader version, a 20-byte hash, a
    256-byte signature, the data length, then the mod's name, its version, the
    file count, one (name, length, stored length) per file, then the files in
    that order — an entry is raw-deflated when its stored length is smaller."""
    with open(path, "rb") as f:
        if f.read(4) != b"TMOD":
            raise ValueError("not a .tmod")
        _read_string(f)                      # the tModLoader that built it
        f.seek(20 + 256 + 4, os.SEEK_CUR)    # hash, signature, data length
        name, version = _read_string(f), _read_string(f)
        (count,) = struct.unpack("<i", f.read(4))
        if not 0 <= count <= 200_000:
            raise ValueError("bad file count")
        table = []
        for _ in range(count):
            entry = _read_string(f)
            length, stored = struct.unpack("<ii", f.read(8))
            table.append((entry, length, stored))
        base, offset, display = f.tell(), 0, ""
        for entry, length, stored in table:
            if entry == "Info":
                f.seek(base + offset)
                raw = f.read(stored)
                info = raw if stored == length else zlib.decompress(raw, -15)
                at = info.find(b"\x0bdisplayName")      # the tag, as a string
                if at >= 0:
                    import io
                    display = _read_string(io.BytesIO(info[at + 12:]))
                break
            offset += stored
    return {"name": name, "version": version, "display": display}


_CHAT_TAG = re.compile(r"\[c/[0-9a-fA-F]{6}:([^\]]*)\]")
_ITEM_TAG = re.compile(r"\[[a-z](?:/[^:\]]*)?:[^\]]*\]")


def clean_display_name(text: str) -> str:
    """tModLoader names may carry chat colour tags ("[c/FF0000:Calamity]") and
    item icons ("[i:123]"). Keep the words, drop the markup."""
    out = _ITEM_TAG.sub("", _CHAT_TAG.sub(r"\1", text or ""))
    return re.sub(r"\s{2,}", " ", out).strip()


def words(internal: str) -> str:
    """An internal name as words — "FargowiltasSouls" -> "Fargowiltas Souls",
    "HighFPSSupport" -> "High FPS Support". Used only when the mod's own file
    is not on this PC to say what it calls itself."""
    s = internal.replace("_", " ")
    s = re.sub(r"(?<=[a-z0-9])(?=[A-Z])", " ", s)
    s = re.sub(r"(?<=[A-Z])(?=[A-Z][a-z])", " ", s)
    return re.sub(r"\s+", " ", s).strip()


# ---- the readers ---------------------------------------------------------------

def _tmod_files(places: Places, mods_dir: Path) -> dict[str, Path]:
    """internal name -> a .tmod for it, in tModLoader's own order of
    preference: the Mods folder, then Steam's workshop copy (newest version
    folder), then any mod pack. The first found wins."""
    found: dict[str, Path] = {}

    def take(folder: Path):
        try:
            for e in os.scandir(folder):
                if e.is_file() and e.name.lower().endswith(".tmod"):
                    found.setdefault(e.name[:-5], Path(e.path))
        except OSError:
            pass

    take(mods_dir)
    for lib in places.steam_libraries():
        content = Path(lib) / "steamapps" / "workshop" / "content" / TMODLOADER_APPID
        try:
            items = [e for e in os.scandir(content) if e.is_dir()]
        except OSError:
            continue
        for item in items:
            take(Path(item.path))
            try:
                versions = sorted((e.path for e in os.scandir(item.path)
                                   if e.is_dir()), reverse=True)
            except OSError:
                versions = []
            for v in versions:
                take(Path(v))
    try:
        packs = [e.path for e in os.scandir(mods_dir / "ModPacks") if e.is_dir()]
    except OSError:
        packs = []
    for pack in sorted(packs):
        take(Path(pack) / "Mods")
    return found


def read_tmodloader(places: Places) -> dict | None:
    mods_dir = places.documents / "My Games" / "Terraria" / "tModLoader" / "Mods"
    try:
        enabled = json.loads((mods_dir / "enabled.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    if not isinstance(enabled, list):
        return None
    names = [n for n in enabled if isinstance(n, str) and n.strip()]
    files = _tmod_files(places, mods_dir) if names else {}
    mods = []
    for n in dict.fromkeys(names):                       # once each, in the order found
        display, version = "", None
        if n in files:
            try:
                info = tmod_info(files[n])
                display, version = clean_display_name(info["display"]), info["version"]
            except Exception:
                logger.debug("could not read %s", files[n], exc_info=True)
        mods.append({"id": n, "name": display or words(n), "version": version or None})
    return {"source": "tModLoader", "mods": mods}


_FACTORIO_FILE = re.compile(r"^(?P<name>.+)_(?P<ver>\d+\.\d+\.\d+)(?:\.zip)?$")


def read_factorio(places: Places) -> dict | None:
    mods_dir = places.appdata / "Factorio" / "mods"
    try:
        listed = json.loads((mods_dir / "mod-list.json").read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    entries = listed.get("mods") if isinstance(listed, dict) else None
    if not isinstance(entries, list):
        return None
    # what is really in the folder: name -> (version, path)
    present: dict[str, tuple[str | None, Path]] = {}
    try:
        for e in os.scandir(mods_dir):
            m = _FACTORIO_FILE.match(e.name)
            if m and (e.is_dir() or e.name.endswith(".zip")):
                present[m["name"]] = (m["ver"], Path(e.path))
            elif e.is_dir():
                present.setdefault(e.name, (None, Path(e.path)))
    except OSError:
        return None
    mods = []
    for item in entries:
        if not (isinstance(item, dict) and item.get("enabled") is True):
            continue
        name = item.get("name")
        if not isinstance(name, str) or name not in present:
            continue          # the base game and the official expansions
        version, where = present[name]
        title = ""
        try:
            if where.suffix == ".zip":
                with zipfile.ZipFile(where) as z:
                    info = next((i for i in z.namelist()
                                 if i.count("/") == 1 and i.endswith("/info.json")), None)
                    meta = json.loads(z.read(info)) if info else {}
            else:
                meta = json.loads((where / "info.json").read_text(encoding="utf-8-sig"))
            title = str(meta.get("title") or "")
            version = str(meta.get("version") or version or "") or None
        except Exception:
            logger.debug("could not read Factorio mod %s", where, exc_info=True)
        mods.append({"id": name, "name": title or name, "version": version})
    return {"source": "Factorio", "mods": mods}


# The game's own modules, which modsettings.lsx lists beside real mods.
_BG3_BUILTIN = re.compile(
    r"^(Gustav\w*|Shared\w*|Honour\w*|DiceSet_\d+|MainUI|ModBrowser|Engine|Game"
    r"|PhotoMode|FW3)$")


def read_bg3(places: Places) -> dict | None:
    path = (places.localappdata / "Larian Studios" / "Baldur's Gate 3"
            / "PlayerProfiles" / "Public" / "modsettings.lsx")
    try:
        root = ElementTree.parse(path).getroot()
    except (OSError, ElementTree.ParseError):
        return None
    mods = []
    for node in root.iter("node"):
        if node.get("id") != "ModuleShortDesc":
            continue
        attrs = {a.get("id"): a.get("value") for a in node.findall("attribute")}
        name = (attrs.get("Name") or "").strip()
        if not name or _BG3_BUILTIN.match(name) or _BG3_BUILTIN.match(
                attrs.get("Folder") or ""):
            continue
        version = None
        try:
            v = int(attrs.get("Version64") or 0)
            if v:
                version = (f"{v >> 55}.{(v >> 47) & 0xFF}."
                           f"{(v >> 31) & 0xFFFF}.{v & 0x7FFFFFFF}")
        except ValueError:
            pass
        mods.append({"id": attrs.get("UUID") or name, "name": name,
                     "version": version})
    return {"source": "Baldur's Gate 3", "mods": mods}


READERS = {TMODLOADER_APPID: read_tmodloader, FACTORIO_APPID: read_factorio,
           BG3_APPID: read_bg3}
_BY_TITLE = {"tmodloader": TMODLOADER_APPID, "factorio": FACTORIO_APPID,
             "baldursgate3": BG3_APPID}


def reader_for(game: dict):
    """The reader for a library row: by its Steam appid, else by its exact
    title (a GOG or folder copy of the same game keeps the same list)."""
    if game.get("provider") == "steam":
        hit = READERS.get(str(game.get("provider_game_id") or ""))
        if hit:
            return hit
    key = re.sub(r"[^a-z0-9]", "", str(game.get("title") or "").lower())
    return READERS.get(_BY_TITLE.get(key, ""))


def for_game(game: dict, places: Places | None = None) -> dict:
    """{"source", "mods": [{"id", "name", "version"}]} for a game whose mods
    orbit can read, else {"mods": []}. Never raises: a page must open whatever
    is in a mod folder."""
    reader = reader_for(game)
    if reader is None:
        return {"mods": []}
    try:
        return reader(places or Places()) or {"mods": []}
    except Exception:
        logger.exception("reading the mod list of %s failed", game.get("title"))
        return {"mods": []}
