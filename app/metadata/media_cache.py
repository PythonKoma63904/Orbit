"""Downloads artwork into the media\\ folder. Atomic writes, best-effort."""
from __future__ import annotations

import logging
import time
from pathlib import Path

import requests

logger = logging.getLogger(__name__)

_KIND_DIRS = {"cover": "covers", "hero": "backgrounds",
              "logo": "logos", "icon": "icons"}
_KIND_KEYS = {"cover": "cover_path", "hero": "background_path",
              "logo": "logo_path", "icon": "icon_path"}

# Picture formats art arrives in. A file that starts with none of these is not
# one, whatever its name says (a CDN's "Just a moment..." page is a 200).
_SIGNATURES = (b"\x89PNG\r\n\x1a\n", b"\xff\xd8\xff", b"GIF87a", b"GIF89a",
               b"BM", b"\x00\x00\x01\x00")


def looks_like_image(data: bytes) -> bool:
    """Do these first bytes belong to a picture? Not a decode — twelve bytes."""
    head = bytes(data[:12])
    return (head.startswith(_SIGNATURES)
            or (head[:4] == b"RIFF" and head[8:12] == b"WEBP")     # WebP
            or head[4:8] == b"ftyp")                               # AVIF / HEIF


def is_picture_file(path: Path) -> bool:
    """Is the file on disk a picture worth reusing? Reuse used to be
    `path.exists()` alone, so a 0-byte file (a download killed between create and
    write) or an HTML body saved from a 200 was "already there" for ever."""
    try:
        with open(path, "rb") as f:
            return looks_like_image(f.read(12))
    except OSError:
        return False


def _fetch_to(url: str, dest: Path, fetch) -> bool:
    """Download `url` to `dest`. Best-effort: False on any failure.

    Writes through `app.atomic`, which gives every write its own uniquely-named
    temp and retries the final replace. The old code used ONE fixed temp name
    (`<dest>.tmp`) and replaced in a single attempt, which produced the user's
    2026-08-12 crash log twice over: two writers for the same picture shared a
    temp file, and on Windows `os.replace` raises WinError 32 for as long as
    another process holds the destination open — which for a hero the user had just
    set as the user's own artwork is the WebView2 renderer, displaying it.

    A failed refresh is a non-event: whatever is already on disk stays, and
    the picture on screen is the one the user chose. So it is logged as a warning,
    not as an exception with a traceback — an unreachable CDN is not a bug in
    orbit, and a stack trace in the user's log made it look like one.

    The body has to BE a picture. A proxy or a CDN under load answers 200 with a
    page, and saving that as `7.png` made every later fetch "reuse" it.
    """
    from app import atomic
    try:
        res = fetch(url, timeout=30, stream=True)
        res.raise_for_status()
        body = b"".join(res.iter_content(chunk_size=65536))
        if not looks_like_image(body):
            logger.warning("media download was not a picture, not saved: %s "
                           "(%d bytes)", url, len(body))
            return False
        dest.parent.mkdir(parents=True, exist_ok=True)
        atomic.write_bytes(dest, body)
        return True
    except PermissionError as exc:
        logger.warning("media file is in use, keeping the one on disk: %s (%s)",
                       dest.name, exc)
        return False
    except Exception as exc:
        logger.warning("media download failed: %s (%s)", url, exc)
        return False


def forget_game_art(data_dir: Path, game_id: int) -> int:
    """Delete this game's downloaded art (NOT the user's own `-custom` files) so the
    next fetch really replaces it. Without this, "Fix match — wrong game?"
    changed the facts but kept the wrong game's cover, hero and screenshots:
    the reuse check below only asks whether a file exists."""
    media_root = Path(data_dir) / "media"
    gone = 0
    for folder in _KIND_DIRS.values():
        for p in (media_root / folder).glob(f"{game_id}.*"):
            p.unlink(missing_ok=True)
            gone += 1
    # the moving cover (app/moving_covers.py) is the old match's too
    for p in (media_root / ".moving").glob(f"{game_id}.*"):
        p.unlink(missing_ok=True)
        gone += 1
    shots = media_root / "screenshots" / str(game_id)
    if shots.is_dir():
        for p in shots.iterdir():
            p.unlink(missing_ok=True)
            gone += 1
    return gone


# A temp file this old belongs to a write that was killed (the process died
# between `atomic.write_bytes` creating it and renaming it). A live download's
# temp is seconds old.
STRAY_TMP_AGE = 24 * 3600
_SWEEP_EVERY = 3600
_last_sweep = 0.0


def sweep_stray_tmp(data_dir: Path, *, now=time.time,
                    max_age: float = STRAY_TMP_AGE) -> int:
    """Delete `*.tmp` strays older than a day anywhere under media\\. Returns how
    many. Nothing ever looked for them: a hard kill mid-write left the temp
    beside the picture for good."""
    root = Path(data_dir) / "media"
    gone = 0
    cutoff = now() - max_age
    try:
        for p in root.rglob("*.tmp"):
            try:
                if p.is_file() and p.stat().st_mtime < cutoff:
                    p.unlink()
                    gone += 1
            except OSError:
                continue
    except OSError:
        return gone
    return gone


def _sweep_if_due(data_dir: Path) -> None:
    global _last_sweep
    t = time.monotonic()
    if _last_sweep and t - _last_sweep < _SWEEP_EVERY:
        return
    _last_sweep = t
    try:
        sweep_stray_tmp(data_dir)
    except Exception:
        logger.warning("sweeping stray media temp files failed", exc_info=True)


def _ext(url: str) -> str:
    tail = url.split("?")[0].rsplit(".", 1)
    return "." + tail[1].lower() if len(tail) == 2 and len(tail[1]) <= 4 else ".jpg"


# IGDB's own art is only ever a FALLBACK for where SteamGridDB has nothing. It
# is kept as `<id>.igdb.<ext>`, never as `<id>.<ext>`, so that the file's name
# says whose picture it is: during a SteamGridDB outage the fallback used to be
# saved under the very name SGDB's own `.jpg` would get, so it was "already
# there" and the real artwork never replaced it — and, arriving with a
# different extension, it deleted the better SGDB file beside it.
_FALLBACK_HOST = "images.igdb.com"


def _is_fallback(url: str) -> bool:
    return _FALLBACK_HOST in url


def _stock_file(folder: Path, game_id: int) -> Path | None:
    """A usable SteamGridDB (non-fallback) picture of this game in this folder,
    whatever its extension — or None."""
    for p in sorted(folder.glob(f"{game_id}.*")):
        if p.suffix != ".tmp" and ".igdb." not in p.name and is_picture_file(p):
            return p
    return None


def download_media(data_dir: Path, game_id: int, asset_urls: dict,
                   screenshot_urls: list[str], fetch=requests.get,
                   max_screenshots: int = 8) -> dict:
    media_root = data_dir / "media"
    _sweep_if_due(data_dir)
    result = {v: None for v in _KIND_KEYS.values()}
    result["screenshots"] = []
    status: dict = {}                 # kind -> "new" | "reused" (for the fetch queue)
    for kind, url in asset_urls.items():
        if not url or kind not in _KIND_DIRS:
            continue
        folder = media_root / _KIND_DIRS[kind]
        fallback = _is_fallback(url)
        if fallback:
            # SteamGridDB art already on disk outranks IGDB's, so a re-fetch while
            # SGDB is down can never trade it for the fallback.
            have = _stock_file(folder, game_id)
            if have is not None:
                result[_KIND_KEYS[kind]] = f"{_KIND_DIRS[kind]}/{have.name}"
                status[kind] = "reused"
                continue
        rel = (f"{_KIND_DIRS[kind]}/{game_id}{'.igdb' if fallback else ''}"
               f"{_ext(url)}")
        dest = media_root / rel
        # Already on disk → reuse it instead of re-downloading. This is what
        # makes "Fetch metadata for all games" fast on a library that already
        # has art: a re-fetch then only does the (cheap) metadata calls, not a
        # full re-download of every cover/background/logo/screenshot. A file
        # only counts if it is a PICTURE (see `is_picture_file`).
        if is_picture_file(dest):
            result[_KIND_KEYS[kind]] = rel
            status[kind] = "reused"
            fresh = False
        elif _fetch_to(url, dest, fetch):
            result[_KIND_KEYS[kind]] = rel
            status[kind] = "new"
            fresh = True
        else:
            continue
        # the filename carries the source's extension, so a provider that
        # switches jpg->png leaves the old file behind forever (and the reuse
        # check above never sees it again). SGDB art supersedes everything for
        # this game; a fallback only ever replaces an older fallback.
        for other in folder.glob(f"{game_id}.*"):
            if other == dest or other.suffix == ".tmp":
                continue
            if fallback and ".igdb." not in other.name:
                continue
            if fresh or ".igdb." in other.name:
                other.unlink(missing_ok=True)
    shots_new = shots_reused = 0
    for n, url in enumerate(screenshot_urls[:max_screenshots], start=1):
        rel = f"screenshots/{game_id}/{n}{_ext(url)}"
        dest = media_root / rel
        if is_picture_file(dest):
            result["screenshots"].append(rel); shots_reused += 1
        elif _fetch_to(url, dest, fetch):
            result["screenshots"].append(rel); shots_new += 1
    if shots_new or shots_reused:
        status["screenshots"] = {"new": shots_new, "reused": shots_reused}
    result["art_status"] = status     # ignored by apply_metadata (not a MEDIA_FIELD)
    return result


def download_single(data_dir: Path, rel: str, url: str,
                    fetch=requests.get) -> str | None:
    """Fetch one image to media/<rel>; returns rel on success else None."""
    return rel if _fetch_to(url, data_dir / "media" / rel, fetch) else None
