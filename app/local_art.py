"""Art a launcher already keeps on this PC — a full wall on day one, no keys

Someone who skips the API keys on the welcome screen used to get a wall of
drawn name tiles. Yet Steam keeps a cover, a background and a logo for every
game it has shown in its library, in `<steam>/appcache/librarycache/<appid>/`:
Most Steam games have a cover there, and many also a background and a
logo (a typical library: roughly 80 MB in all). The scan copies those into media/,
and only where the game has NO picture of that kind yet.

**Shape, not name.** Older Steam names the files (`library_600x900.jpg`,
`library_hero.jpg`, `logo.png`); newer Steam keeps them in folders named by a
hash, with a 300x450 `library_capsule.jpg` where the cover was and 32x32
hashed icons beside them. A name list would be wrong by the next Steam update,
so a picture is sorted by what it IS:

  * cover — portrait, about 2:3 (600x900, 300x450)
  * hero  — wide, about 3.1:1 and at least 960 across (3840x1240, 1920x620;
            the 192x62 `_blur` copy is not a hero)
  * logo  — has transparency (every Steam logo is a PNG with alpha), wider than
            tall. A logo is COPIED byte for byte, never re-encoded, so its alpha
            is the file's own (the RGBA rule;
            `test_a_steam_logo_keeps_its_transparency`).

The largest picture of each kind wins. Anything else (the 460x215 header, the
square icons, `markers.svg`) is left where it is.

**Never the user's, never in the way.** A copy is named `<id>.steam.<ext>` and written
through `games_repo.fill_missing_art`, which fills an EMPTY, unpinned column
and nothing else — so art chosen by the user, and art a fetch already brought, are never
touched. It does not pin what it writes: with a SteamGridDB key, the fetch's
own art replaces it exactly as it replaces any stock picture
(`media_cache.download_media` clears the game's other `<id>.*` files), while
IGDB's lower-ranked fallback never does (`_stock_file` counts `.steam.` as
stock). The art chooser can swap any of it.
"""
from __future__ import annotations

import logging
from pathlib import Path

from app import atomic
from app.db import games_repo

logger = logging.getLogger(__name__)

# kind -> (media folder, games column)
KINDS = {"cover": ("covers", "cover_path"),
         "hero": ("backgrounds", "background_path"),
         "logo": ("logos", "logo_path")}
_PICTURE_EXT = {".jpg", ".jpeg", ".png", ".webp"}


def classify(path: Path) -> tuple[str, int] | None:
    """`(kind, pixel area)` for a picture by its SHAPE, or None.

    Pillow reads only the header here (`Image.open` is lazy), so sorting a
    game's dozen files costs well under a millisecond each."""
    from PIL import Image
    try:
        from app.images import open_image
        with open_image(path) as im:
            w, h = im.size
            alpha = (im.mode in ("RGBA", "LA", "PA")
                     or "transparency" in im.info)
    except Exception:
        return None
    if not w or not h:
        return None
    if alpha:
        # a transparent picture is a logo, or nothing: a square one is an icon
        return ("logo", w * h) if w > h and w >= 128 else None
    if h > w and 1.3 <= h / w <= 1.7 and w >= 200:
        return ("cover", w * h)
    if w > h and 2.6 <= w / h <= 3.6 and w >= 960:
        return ("hero", w * h)
    return None


def pictures_in(folder: Path) -> dict[str, Path]:
    """The best cover / hero / logo anywhere under `folder`: `{kind: path}`."""
    best: dict[str, tuple[int, Path]] = {}
    try:
        files = [p for p in folder.rglob("*")
                 if p.suffix.lower() in _PICTURE_EXT and p.is_file()]
    except OSError:
        return {}
    for p in sorted(files):
        found = classify(p)
        if found is None:
            continue
        kind, area = found
        if kind not in best or area > best[kind][0]:
            best[kind] = (area, p)
    return {kind: p for kind, (_, p) in best.items()}


def steam_pictures(steam_root: Path, appid) -> dict[str, Path]:
    """What Steam keeps on this PC for one app."""
    if not str(appid or "").isdigit():
        return {}
    folder = Path(steam_root) / "appcache" / "librarycache" / str(appid)
    return pictures_in(folder) if folder.is_dir() else {}


def _wanting(conn, provider: str) -> list[dict]:
    """This provider's games with at least one EMPTY art column."""
    blank = " OR ".join(f"{f} IS NULL OR {f} = ''" for _, f in KINDS.values())
    return [dict(r) for r in conn.execute(
        "SELECT id, provider_game_id, cover_path, background_path, logo_path"
        f" FROM games WHERE provider = ? AND ({blank})", (provider,))]


def fill_missing(conn, data_dir: Path, sources: dict) -> dict:
    """Copy local art into every EMPTY art column of the games it belongs to.

    `sources` maps a provider id to `finder(provider_game_id) -> {kind: Path}`
    (`SteamProvider.art_finder()`). Files are copied FIRST and the row is then
    written and committed on its own, so no write transaction is ever held
    while a disk is read. Returns `{provider: {"cover": n, "hero": n,
    "logo": n}}` — what was filled."""
    media = Path(data_dir) / "media"
    report: dict = {}
    for provider, find in sources.items():
        filled = {kind: 0 for kind in KINDS}
        for row in _wanting(conn, provider):
            locked = games_repo.locked_set(conn, row["id"])
            want = [k for k, (_, f) in KINDS.items()
                    if not row[f] and f not in locked]
            if not want:
                continue
            try:
                found = find(row["provider_game_id"])
            except Exception:
                logger.warning("reading %s's own art for %s failed", provider,
                               row["provider_game_id"], exc_info=True)
                continue
            for kind in want:
                src = found.get(kind)
                if src is None:
                    continue
                folder, field = KINDS[kind]
                rel = f"{folder}/{row['id']}.{provider}{src.suffix.lower()}"
                dest = media / rel
                try:
                    data = src.read_bytes()
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    atomic.write_bytes(dest, data)
                except OSError:
                    logger.warning("could not copy %s", src, exc_info=True)
                    continue
                if games_repo.fill_missing_art(conn, row["id"], field, rel):
                    filled[kind] += 1
                else:
                    # a fetch (or the user) filled it while we copied: theirs stands
                    dest.unlink(missing_ok=True)
        if any(filled.values()):
            logger.info("filled %s art from the PC: %s", provider, filled)
        report[provider] = filled
    return report


def fill_from_providers(conn, data_dir: Path, providers) -> dict:
    """`fill_missing` for every provider that keeps art on this PC. Fail-soft:
    a launcher that can't be read is a launcher without local art, never a
    failed scan."""
    sources = {}
    for p in providers or ():
        make = getattr(p, "art_finder", None)
        if not callable(make):
            continue
        try:
            find = make()
        except Exception:
            logger.warning("finding %s's own art failed", p.id, exc_info=True)
            continue
        if find is not None:
            sources[p.id] = find
    if not sources:
        return {}
    try:
        return fill_missing(conn, data_dir, sources)
    except Exception:
        logger.exception("filling art from the PC failed")
        return {}
