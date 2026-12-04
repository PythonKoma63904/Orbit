"""Per-place art choices, kept on disk (audit V2-02).

A game's art is chosen per PLACE (`settings.game_art[id][surface]`, see
`app/web/js/game-art.js`): "only on this page", "only on big Home cards", "only on
small cards". The choice used to be saved as SteamGridDB's remote URL, which

  * tainted the canvas `art-color.js` reads the page's colour wash from (a
    cross-origin picture cannot be read back), so the wash never appeared, and
  * left the hero blank offline.

`css-rules.md` says /media art stays same-origin, and the "Everywhere" choice
already downloads (`apply_art`). This module gives the per-place choice the same
treatment: the picture is fetched into `media/` and the settings keep the LOCAL
path. Existing remote entries are moved over once, fail-soft — a download that
fails leaves the URL in place, which keeps working while the user is online.

File naming: `media/<folder>/<game id>-<surface>.<ext>`. That is a THIRD name
beside the metadata worker's `<id>.<ext>` and the custom cover `<id>-custom.<ext>`,
so neither one's cleanup (`forget_game_art`, `reset-info`) can eat it, and each
place has its own file — a Home pick never overwrites the hero.
"""
from __future__ import annotations

import logging
import threading
from pathlib import Path

from app import config
from app.metadata import media_cache

logger = logging.getLogger(__name__)

SURFACES = ("hero", "home", "card", "cover", "thumb")

# Only a filing convention: the wide places (a banner behind a page, a big Home
# card) go with the backgrounds, the portrait ones with the covers.
_FOLDER = {"hero": "backgrounds", "home": "backgrounds",
           "card": "covers", "cover": "covers", "thumb": "covers"}
_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".bmp"}

# One writer of `game_art` at a time. The downloads happen OUTSIDE it (they take
# seconds); only the read-modify-write of settings.json is held.
_LOCK = threading.Lock()


def is_remote(path) -> bool:
    return isinstance(path, str) and path.lower().startswith(("http://", "https://"))


def _ext(url: str) -> str:
    """The URL's extension if it is an image one, else `.png` — never `.html` or
    anything else that `/media/` would serve back as something other than a
    picture."""
    tail = url.split("?")[0].rsplit(".", 1)
    ext = "." + tail[1].lower() if len(tail) == 2 and len(tail[1]) <= 4 else ""
    return ext if ext in _IMAGE_EXT else ".png"


def rel_for(game_id: int, surface: str, url: str) -> str:
    return f"{_FOLDER[surface]}/{game_id}-{surface}{_ext(url)}"


def download(data_dir, game_id: int, surface: str, url: str, *, fetch=None) -> str | None:
    """Fetch `url` into media/ as this game's picture for this place. Returns the
    relative path, or None when the download failed (nothing is left behind)."""
    rel = rel_for(game_id, surface, url)
    kwargs = {"fetch": fetch} if fetch else {}
    if media_cache.download_single(data_dir, rel, url, **kwargs) is None:
        return None
    return rel


def _keep_only(data_dir, rel: str, game_id: int, surface: str) -> None:
    """Drop an older file for the same place, whatever its extension, so a
    jpg -> png switch does not leave the first one on disk forever. Only ever
    called once `rel` is what the settings point at."""
    dest = Path(data_dir) / "media" / rel
    for other in dest.parent.glob(f"{game_id}-{surface}.*"):
        if other != dest:
            other.unlink(missing_ok=True)


def choose(data_dir, game_id: int, surface: str, url: str, *, fetch=None) -> str | None:
    """A new per-place choice: download it, then record the LOCAL path under
    `settings.game_art`. None (and nothing written) when the download failed."""
    rel = download(data_dir, game_id, surface, url, fetch=fetch)
    if rel is None:
        return None
    def record(settings):
        art = settings.get("game_art") or {}
        entry = dict(art.get(str(game_id)) or {})
        entry[surface] = rel
        art[str(game_id)] = entry
        settings["game_art"] = art
    with _LOCK:
        config.update_settings(data_dir, record)
        _keep_only(data_dir, rel, game_id, surface)
    return rel


def localize_remote(data_dir, *, fetch=None) -> dict:
    """Move every remote per-place choice onto disk, once.

    Fail-soft per entry: a picture that cannot be fetched stays as its URL. A
    place the user re-picked while the downloads ran is left as the USER set it. Returns
    `{"game_art": <the map now>, "localized": n, "failed": m}`.
    """
    settings = config.load_settings(data_dir)
    todo = [(gid, surface, url)
            for gid, entry in (settings.get("game_art") or {}).items()
            if isinstance(entry, dict)
            for surface, url in entry.items()
            if surface in SURFACES and is_remote(url)]
    done, failed = [], 0
    for gid, surface, url in todo:
        try:
            rel = download(data_dir, int(gid), surface, url, fetch=fetch)
        except Exception:
            logger.exception("could not localise %s art for game %s", surface, gid)
            rel = None
        if rel is None:
            failed += 1
        else:
            done.append((gid, surface, url, rel))
    kept, orphans = [], []

    def record(settings):
        art = settings.get("game_art") or {}
        for gid, surface, url, rel in done:
            entry = art.get(gid)
            current = entry.get(surface) if isinstance(entry, dict) else None
            if current == url:                          # still what we fetched
                entry[surface] = rel
                kept.append((rel, int(gid), surface))
            elif current != rel:
                # the user picked something else while this downloaded: that pick
                # wins, and what we fetched is an orphan (never the file now used)
                orphans.append(rel)
        settings["game_art"] = art
    with _LOCK:
        art = config.update_settings(data_dir, record).get("game_art") or {}
        for rel, gid, surface in kept:      # only once the settings point at it
            _keep_only(data_dir, rel, gid, surface)
        for rel in orphans:
            (Path(data_dir) / "media" / rel).unlink(missing_ok=True)
    return {"game_art": art, "localized": len(kept), "failed": failed}
