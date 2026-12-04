"""Scan user-linked folders for standalone games.

A linked folder (a "scan root") is a container: each immediate subfolder is one
game, whose launch .exe may sit anywhere inside it (e.g. bin/x64). Pure logic —
filesystem access is plain pathlib so tests drive it with temp trees (the
steam.py test pattern); the reparse check is injectable.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
from fnmatch import fnmatch
from pathlib import Path

from app.providers.base import DetectedGame

logger = logging.getLogger(__name__)

# helper exes that are never the game
EXE_BLACKLIST = [
    "unins*", "setup*", "install*", "*redist*", "vcredist*", "dxsetup*",
    "dotnet*", "unitycrashhandler*", "*crashhandler*", "*crashreport*",
    "crashpad*", "notification_helper*", "*protocolselector*",
]
MAX_EXE_DEPTH = 4

# Release-group / scene tokens and markers that mean "everything from here on is
# noise" in a downloaded folder's name. One flat set so adding a group is one line.
# (e.g. "Some.Game.v1.2.CODEX", "Some Game Build 12345678")
_SCENE_TOKENS = {
    "fitgirl", "codex", "plaza", "skidrow", "empress",
    "dodi", "tenoke", "rune", "flt", "hoodlum", "razor1911", "goldberg", "cpy",
    "reloaded", "prophet", "steampunks", "elamigos", "kaos", "p2p", "tinyiso",
    "build", "update", "repack", "crack", "cracked", "proper", "incl",
    "preinstalled", "portable", "com", "net", "org",
}


def _is_junk_token(tok: str) -> bool:
    t = tok.lower().strip("()[]{}")
    if not t:
        return False
    if t in _SCENE_TOKENS:
        return True
    if re.fullmatch(r"v\d+", t):        # version: v1 (was v1.0.2 before dots split)
        return True
    if re.fullmatch(r"b\d{5,}", t):     # build code: B21129725
        return True
    if re.fullmatch(r"\d{6,}", t):      # bare long build number: 19761138
        return True
    if re.fullmatch(r"multi\d+", t):    # multi6 (language pack tag)
        return True
    return False


def normalize_path(p) -> str:
    return os.path.normcase(os.path.abspath(str(p)))


def source_id_for_path(p) -> str:
    digest = hashlib.sha1(normalize_path(p).encode("utf-8")).hexdigest()[:8]
    return f"folder-{digest}"


def default_name_for_path(p) -> str:
    return Path(str(p)).name or str(p)


def clean_title(name: str) -> str:
    """Derive a clean game title from a (possibly scene-tagged) folder name.

    Spaces out `_`/`.` separators, then drops everything from the first scene/
    version/build token onward — so "Star.Harbor.v1.0.9.CODEX" -> "Star Harbor",
    "Iron Vale Build 12345678" -> "Iron Vale", "Celeste v1.4.0" -> "Celeste" — while
    leaving clean names ("Stardew.Valley", "Hollow_Knight") untouched. The first
    token is never treated as junk, so a name that legitimately starts with a
    marker word (e.g. "Build A Bridge") survives.
    """
    s = re.sub(r"\s+", " ", name.replace("_", " ").replace(".", " ")).strip()
    tokens = s.split(" ")
    cut = next((i for i, tok in enumerate(tokens) if i > 0 and _is_junk_token(tok)), None)
    if cut is not None:
        tokens = tokens[:cut]
    title = " ".join(tokens).strip(" -–—·")
    return title or s


def _blacklisted(exe_name: str) -> bool:
    low = exe_name.lower()
    return any(fnmatch(low, pat) for pat in EXE_BLACKLIST)


def _find_exes(folder: Path, *, is_reparse) -> list[Path]:
    """All non-blacklisted .exe files under folder, capped at MAX_EXE_DEPTH."""
    found: list[Path] = []
    base_depth = len(folder.parts)
    for dirpath, dirnames, filenames in os.walk(folder):
        here = Path(dirpath)
        if len(here.parts) - base_depth > MAX_EXE_DEPTH:
            dirnames[:] = []
            continue
        dirnames[:] = [d for d in dirnames if not is_reparse(str(here / d))]
        for fn in filenames:
            if fn.lower().endswith(".exe") and not _blacklisted(fn):
                found.append(here / fn)
    return found


def _score_exe(exe: Path, folder_name: str) -> tuple:
    """Higher is better: name resembling the folder wins, then larger file."""
    stem = exe.stem.lower().replace("_", "").replace(" ", "")
    target = folder_name.lower().replace("_", "").replace(" ", "")
    name_match = 2 if stem == target else (1 if target and target in stem else 0)
    try:
        size = exe.stat().st_size
    except OSError:
        size = 0
    return (name_match, size)


def best_exe_in(folder, *, is_reparse=os.path.islink) -> str | None:
    """The most game-like .exe inside one folder, or None. Same blacklist and
    scoring as scan_root — used when a launcher tells us where a game lives
    but not how to start it (a Blizzard title with no product code).

    No folder means no exe: `Path("")` is `.`, an existing directory, so a
    missing folder used to send this walking the CURRENT WORKING DIRECTORY and
    could return orbit's own exe as "the game"."""
    if not folder or not str(folder).strip():
        return None
    root = Path(str(folder))
    if not root.is_dir():
        return None
    exes = _find_exes(root, is_reparse=is_reparse)
    if not exes:
        return None
    return str(max(exes, key=lambda e: _score_exe(e, root.name)))


def scan_root(path, *, skip_under=(), is_reparse=os.path.islink) -> list[DetectedGame]:
    """One DetectedGame per immediate subfolder of `path` that holds a real .exe.

    `skip_under` is a list of paths a launcher or a manual game already owns. A
    folder is ignored when it is one of them, lies under one, or HOLDS one —
    linking `D:\\Games` must not list `SteamLibrary` (which holds
    `steamapps\\common\\Foo`) as a game, nor double-list Foo itself.

    A root that is MISSING gives `[]` (an unplugged drive: its games rightly
    become not-installed). A root that exists but cannot be READ raises
    OSError — `[]` there would say "no games" and sweep every game in it.
    """
    root = Path(path)
    if not root.is_dir():
        return []
    skip_norm = [normalize_path(s) for s in skip_under]
    games: list[DetectedGame] = []
    try:
        children = sorted(p for p in root.iterdir() if p.is_dir())
    except OSError as exc:
        logger.warning("cannot read scan root %s: %s", path, exc)
        raise
    for child in children:
        child_norm = normalize_path(child)
        if is_reparse(str(child)):
            continue
        if any(child_norm == s or child_norm.startswith(s + os.sep)
               or s.startswith(child_norm + os.sep) for s in skip_norm):
            continue
        exes = _find_exes(child, is_reparse=is_reparse)
        if not exes:
            continue
        best = max(exes, key=lambda e: _score_exe(e, child.name))
        games.append(DetectedGame(
            provider_game_id=child_norm,
            title=clean_title(child.name),
            install_dir=str(child),
            exe_path=str(best),
            launch_uri=None,
        ))
    return games
