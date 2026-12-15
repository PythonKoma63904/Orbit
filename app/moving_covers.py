"""Moving covers (`display.moving_covers`, OFF by default).

SteamGridDB has animated versions of many covers. With the switch on, a cover
a cover the user points at (or picks in couch mode) plays its animated version, fetched the
FIRST time that cover is asked for — never in bulk. It stays off until the user turns it on in settings, because animated files cost performance and disk space.

The decisions:

* **4 MB a file at most** (`MAX_BYTES`). Animated 600x900 covers measured
  0.2–8.8 MB on real games, and some run past 40 MB. A file announcing more
  is skipped on its Content-Length without being read; one that doesn't say
  is read only to the limit.
* **Up to `CANDIDATES` tried**, webp first (SteamGridDB only takes webp for
  new animated uploads; APNG and GIF are older ones and still play in an
  <img>). Every try is one request, so a game whose first few are all huge is
  "none" rather than a crawl through forty files.
* **A 200 MB cache, least recently used goes first** (`CACHE_CAP_BYTES`). The
  covers that fit average ~2.4 MB, so that is about eighty games — the ones
  the user actually points at — against a whole library of art. A cover served counts as
  used (its mtime is touched), and each new file evicts the oldest-used until
  the folder is under the cap again.
* **"None available" is remembered for a month, per SteamGridDB game**
  (`none.json`): no animated cover, or every one too big. Per SGDB id, so a
  Fix match (a new id) asks again. A FAILED call — SteamGridDB down, the CDN
  refusing, a challenge page on a 200 — is never remembered: the next hover
  asks again (`SGDBClient.animated_grids` is strict for exactly this).
* **One download at a time.** Each holds a server thread for a second or two;
  a second cover asked for meanwhile is told to ask again later.
* **A cover the user picked themselves never moves** — their pick is their edit, and an
  animation on hover would swap it for somebody else's picture.

The folder is `media/.moving/` — a derived cache, left out of backups
(`backup._derived`) and cleared per game by `media_cache.forget_game_art`
(Fix match, delete).
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
from pathlib import Path

import requests

from app import atomic
from app.metadata.media_cache import looks_like_image
from app.metadata.sgdb import SGDBUnavailable

logger = logging.getLogger(__name__)

FOLDER = ".moving"
MAX_BYTES = 4 * 1024 * 1024
CACHE_CAP_BYTES = 200 * 1024 * 1024
NONE_TTL_SECS = 30 * 86400
CANDIDATES = 4
# SteamGridDB's CDN sits behind Cloudflare, which turns away requests' own
# "python-requests/x" agent; a browser's is what the page fetch would send.
BROWSER_UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
              "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
EXT = {"image/webp": ".webp", "image/png": ".png", "image/gif": ".gif"}
_ORDER = list(EXT)                     # webp first

NONE = {"url": None, "why": "none"}     # an answer: the page may remember it
RETRY = {"url": None, "why": "retry"}   # no answer yet: ask again next time


class CoverFetchFailed(Exception):
    """The CDN did not hand over a picture (offline, refused, a page on a 200)."""


def user_own_cover(game: dict, game_art: dict | None) -> bool:
    """Did the user pick this game's cover themselves? The "Everywhere" choice is saved
    as `<id>-custom.<ext>`; the per-place ones live in `settings.game_art`."""
    if Path(game.get("cover_path") or "").stem.endswith("-custom"):
        return True
    entry = (game_art or {}).get(str(game["id"])) or {}
    return bool(entry.get("cover") or entry.get("card"))


class MovingCovers:
    def __init__(self, data_dir: Path, *, get=requests.get, now=time.time,
                 cap: int = CACHE_CAP_BYTES, max_bytes: int = MAX_BYTES):
        self._dir = Path(data_dir) / "media" / FOLDER
        self._get = get
        self._now = now
        self._cap = cap
        self._max = max_bytes
        self._busy = threading.Lock()       # the one download in flight
        self._none_lock = threading.Lock()
        self._none: dict[str, float] | None = None

    # ---- the cache ----------------------------------------------------------

    def _cached(self, game_id: int) -> Path | None:
        for ext in EXT.values():
            p = self._dir / f"{game_id}{ext}"
            if p.is_file():
                return p
        return None

    def _serve(self, path: Path) -> dict:
        try:
            os.utime(path)                  # used now: last in line for eviction
            size = path.stat().st_size
        except OSError:
            return RETRY
        return {"url": f"/media/{FOLDER}/{path.name}?v={size}"}

    def _evict(self, keep: Path) -> None:
        try:
            files = [p for p in self._dir.iterdir()
                     if p.is_file() and p.suffix in EXT.values()]
            stats = {p: p.stat() for p in files}
        except OSError:
            return
        total = sum(s.st_size for s in stats.values())
        for p in sorted(files, key=lambda f: stats[f].st_mtime):
            if total <= self._cap:
                break
            if p == keep:
                continue
            try:
                p.unlink()
                total -= stats[p].st_size
            except OSError:                 # on screen right now; next time
                continue

    # ---- "none available" ------------------------------------------------------

    def _none_file(self) -> Path:
        return self._dir / "none.json"

    def _nones(self) -> dict[str, float]:
        if self._none is None:
            try:
                raw = json.loads(atomic.read_text(self._none_file(), default="{}"))
                self._none = {str(k): float(v) for k, v in raw.items()}
            except (OSError, ValueError, TypeError, AttributeError):
                self._none = {}
        return self._none

    def _known_none(self, sgdb_id) -> bool:
        with self._none_lock:
            at = self._nones().get(str(sgdb_id))
        return at is not None and self._now() - at < NONE_TTL_SECS

    def _remember_none(self, sgdb_id) -> None:
        with self._none_lock:
            nones = self._nones()
            now = self._now()
            for k in [k for k, at in nones.items() if now - at >= NONE_TTL_SECS]:
                del nones[k]
            nones[str(sgdb_id)] = now
            try:
                self._dir.mkdir(parents=True, exist_ok=True)
                atomic.write_text(self._none_file(), json.dumps(nones))
            except OSError:
                logger.warning("could not save the moving-cover answers", exc_info=True)

    # ---- the fetch --------------------------------------------------------------

    def _download(self, url: str) -> bytes | None:
        """The file, or None when it is over the limit (or gone from the CDN).
        Raises CoverFetchFailed when nothing usable came back."""
        try:
            res = self._get(url, headers={"User-Agent": BROWSER_UA},
                            stream=True, timeout=20)
        except requests.RequestException as exc:
            raise CoverFetchFailed(type(exc).__name__) from exc
        try:
            if res.status_code == 404:
                return None
            if res.status_code >= 400:
                raise CoverFetchFailed(f"HTTP {res.status_code}")
            length = str(res.headers.get("Content-Length") or "")
            if length.isdigit() and int(length) > self._max:
                return None
            buf = bytearray()
            for chunk in res.iter_content(chunk_size=65536):
                buf += chunk
                if len(buf) > self._max:
                    return None
            if not looks_like_image(buf):
                raise CoverFetchFailed("not a picture")
            return bytes(buf)
        except requests.RequestException as exc:
            raise CoverFetchFailed(type(exc).__name__) from exc
        finally:
            close = getattr(res, "close", None)
            if close:
                close()

    def _fetch(self, game_id: int, sgdb, sgdb_id) -> Path | None:
        grids = [g for g in sgdb.animated_grids(sgdb_id) if g["mime"] in EXT]
        grids.sort(key=lambda g: _ORDER.index(g["mime"]))   # stable: SGDB's order
        for g in grids[:CANDIDATES]:
            body = self._download(g["url"])
            if body is None:
                continue
            dest = self._dir / f"{game_id}{EXT[g['mime']]}"
            self._dir.mkdir(parents=True, exist_ok=True)
            for old in self._dir.glob(f"{game_id}.*"):
                if old != dest and old.suffix in EXT.values():
                    old.unlink(missing_ok=True)
            atomic.write_bytes(dest, body)
            return dest
        return None

    # ---- the one question ------------------------------------------------------

    def answer(self, game: dict, sgdb_factory, *, may_fetch: bool = True,
               game_art: dict | None = None) -> dict:
        """{"url": …} to play, or {"url": None, "why": …}: "none" (an answer,
        the page may remember it), "retry" (ask again later), "nokey"."""
        gid = game["id"]
        if user_own_cover(game, game_art):
            return NONE
        hit = self._cached(gid)
        if hit:
            return self._serve(hit)
        sgdb_id = game.get("sgdb_id")
        if not sgdb_id or self._known_none(sgdb_id):
            return NONE
        if not may_fetch:
            return RETRY
        sgdb = sgdb_factory()
        if sgdb is None:
            return {"url": None, "why": "nokey"}
        if not self._busy.acquire(blocking=False):
            return RETRY
        try:
            hit = self._cached(gid)          # the download just before ours
            if hit:
                return self._serve(hit)
            try:
                path = self._fetch(gid, sgdb, sgdb_id)
            except (SGDBUnavailable, CoverFetchFailed, OSError) as exc:
                logger.warning("moving cover for game %s: no answer (%s)", gid, exc)
                return RETRY
            if path is None:
                self._remember_none(sgdb_id)
                return NONE
            self._evict(keep=path)
            return self._serve(path)
        finally:
            self._busy.release()
