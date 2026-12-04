"""Your own screenshots, per game (additions round).

Read-only discovery of the captures the USER took:
- Steam's F12 folder: ``<steam>/userdata/<account>/760/remote/<appid>/screenshots``
  (exact per-appid mapping — Steam games only),
- Xbox Game Bar: ``~/Videos/Captures`` (files are named
  "<Game Title> <date> <time>.png"; orbit's own "<Game Title> orbit[ clip]
  <date> <time>") — the title before the stamp must EQUAL the game's.

Nothing is copied or moved; the API serves the files straight from disk by
INDEX into the freshly-computed list (no client-supplied paths → no traversal).
"""
from __future__ import annotations

import os
import re
import unicodedata
from datetime import datetime, timezone
from pathlib import Path

IMAGE_EXTS = {".jpg", ".jpeg", ".png"}
VIDEO_EXTS = {".mp4", ".mkv"}          # Game Bar records .mp4 (wave 5: clips)
DEFAULT_LIMIT = 400


def _norm(s: str) -> str:
    """Letters and digits of ANY script, compared case-blind. `[^a-z0-9]`
    turned "ペルソナ５" into "5" and a title with no digits into nothing."""
    s = unicodedata.normalize("NFKC", s or "").casefold()
    return "".join(c for c in s if c.isalnum())


# The time stamp after a capture's title. Its separators and order follow the
# Windows version and locale ("2026-06-28 17-00-01", "6_28_2026 5_00_01 PM",
# orbit's "28.06.2026 17_00_01"), so its SHAPE is what is matched — plus the
# "(2)" of a second shot inside the same second.
_STAMP = re.compile(
    r"\s+\d{1,4}[-_./]\d{1,2}[-_./]\d{1,4}"                    # the date
    r"(?:\s+\d{1,2}(?:[-_.:]\d{1,3})+(?:\s*[ap]\.?m\.?)?)?"    # the time
    r"(?:\s*\(\d+\))?$", re.IGNORECASE)
_COUNTER = re.compile(r"\s*\(\d+\)$")
_ORBIT_MARK = re.compile(r"\s+orbit(?:\s+clip)?$", re.IGNORECASE)


def _capture_titles(stem: str) -> set[str]:
    """Every normalised title a capture's file name can be read as: the whole
    name (a file renamed to just the title), the name minus its stamp, and
    that minus orbit's own " orbit"/" orbit clip" marker — kept as an
    ALTERNATIVE so a game whose title ends in "Orbit" still matches."""
    head = _COUNTER.sub("", _STAMP.sub("", stem))
    return {_norm(stem), _norm(head), _norm(_ORBIT_MARK.sub("", head))}


def fs_name(title: str | None) -> str:
    """`title` made safe for a Windows filename (strip \\/:*?"<>" and | —
    same rule as shortcuts.create_shortcut; ':' alone breaks half the
    catalogue). Gallery matching uses _norm (punctuation-blind), so a
    sanitized name still auto-imports."""
    return ("".join(c for c in (title or "") if c not in '\\/:*?"<>|').strip()
            or "game")


def reserve_capture_path(folder: Path, stem: str, suffix: str) -> Path:
    """A capture name nothing has yet, claimed on disk at once.

    The stamp in a capture's name has 1-second resolution, so a second shot
    inside the same second took the first one's name and wrote over it (audit
    RT-17). The empty file is created exclusively, so two requests can never
    get the same name; the shot or clip is then written over it, and a caller
    that fails removes it. The "(2)" is what `_STAMP` reads back."""
    folder.mkdir(parents=True, exist_ok=True)
    n = 1
    while True:
        path = folder / (f"{stem}{suffix}" if n == 1 else f"{stem} ({n}){suffix}")
        try:
            os.close(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY))
            return path
        except FileExistsError:
            n += 1


def steam_screenshot_dirs(appid: str, steam_root: Path | None) -> list[Path]:
    """Every account's F12 screenshots folder for one appid."""
    if not steam_root or not appid:
        return []
    userdata = Path(steam_root) / "userdata"
    if not userdata.is_dir():
        return []
    out = []
    for account in userdata.iterdir():
        d = account / "760" / "remote" / str(appid) / "screenshots"
        if d.is_dir():
            out.append(d)
    return out


def _images_in(folder: Path):
    for p in folder.iterdir():
        # a dot-file is a capture still being written (screen_capture's part
        # file), never one the user took
        if (p.is_file() and not p.name.startswith(".")
                and p.suffix.lower() in (IMAGE_EXTS | VIDEO_EXTS)):
            yield p


def gamebar_matches(title: str, captures_dir: Path | None) -> list[Path]:
    """Game Bar (and orbit's own) captures whose title IS this game's.

    It used to be a PREFIX match: "Hades" claimed every "Hades II" shot and
    Fallout claimed Fallout 2, 3, 76, Tactics and New Vegas (dozens of
    colliding pairs in a real library) — and hide/delete, which pick by index into this
    list, then acted on the other game's file (audit RT-15)."""
    want = _norm(title)
    if not captures_dir or not want or not Path(captures_dir).is_dir():
        return []
    return [p for p in _images_in(Path(captures_dir))
            if want in _capture_titles(p.stem)]


def find_captures(game: dict, *, steam_root: Path | None = None,
                  captures_dir: Path | None = None,
                  limit: int = DEFAULT_LIMIT) -> list[dict]:
    """[{name, path, taken_at}] newest first, across both sources."""
    files: list[Path] = []
    if game.get("provider") == "steam" and game.get("provider_game_id"):
        for d in steam_screenshot_dirs(game["provider_game_id"], steam_root):
            files.extend(_images_in(d))
    files.extend(gamebar_matches(game.get("title") or "", captures_dir))
    # THREE syscalls per file became one. This walks the whole Game Bar
    # captures folder on every request to a game page, and it used to
    # `resolve()` each path (a filesystem round trip per file, to follow links
    # these plain screenshots do not have), then `stat()` again to sort, then
    # `stat()` a third time to format. normcase+abspath answers the dedupe
    # question with string work, and the one stat is carried through.
    seen: set[str] = set()
    unique: list[tuple[float, Path]] = []
    for p in files:
        key = os.path.normcase(os.path.abspath(str(p)))
        if key in seen:
            continue
        seen.add(key)
        try:
            mtime = p.stat().st_mtime
        except OSError:
            continue          # deleted between listing and now — just skip it
        unique.append((mtime, p))
    unique.sort(key=lambda pair: pair[0], reverse=True)
    out = []
    for mtime, p in unique[:limit]:
        out.append({
            "name": p.name, "path": str(p),
            "kind": ("video" if p.suffix.lower() in VIDEO_EXTS else "image"),
            "taken_at": datetime.fromtimestamp(
                mtime, tz=timezone.utc).isoformat(timespec="seconds"),
        })
    return out
