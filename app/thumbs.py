"""One encoder for every picture orbit shrinks to the size it is painted.

The cover thumbnailer (`/media/thumb/<w>/`, server.py) and the save pictures
on a game's page (save_pictures.py) both come through here, so the rule that
cost a release once — keep a picture's own alpha — lives in one place.
"""
from __future__ import annotations

import io
from pathlib import Path


def whole_webp(path: Path) -> bool:
    """Is this cached thumbnail a COMPLETE file, not the stump of a killed one?

    A WebP records its own byte length at offset 4, so the file can be asked
    whether it is all there — no decode, twelve bytes. Needed because caches
    written by the pre-2026-08-16 in-place writer may already be truncated on
    disk, and a stump with a fresh mtime looks newer than its source forever.
    """
    try:
        with open(path, "rb") as f:
            head = f.read(12)
        return (len(head) == 12 and head[:4] == b"RIFF" and head[8:] == b"WEBP"
                and path.stat().st_size >= int.from_bytes(head[4:8], "little") + 8)
    except OSError:
        return False


def webp(src, width: int) -> bytes:
    """`src` (a path or a binary file) as WebP bytes at most `width` wide.

    Raises whatever Pillow raises on a picture it cannot read — the caller
    decides what a broken picture falls back to. Pillow's thumbnail() only
    ever SHRINKS, so a width above the source's own returns the source's size.
    """
    from PIL import Image
    buf = io.BytesIO()
    from app.images import open_image
    with open_image(src) as im:
        # Keep transparency. EVERY logo in the library is a PNG with an alpha
        # channel, and flattening one to RGB paints a black box behind it —
        # invisible while only the Backlog (covers, opaque) used the thumbnail
        # endpoint, and a wall of black rectangles the moment logos came
        # through it (v3.30.0).
        alpha = (im.mode in ("RGBA", "LA")
                 or (im.mode == "P" and "transparency" in im.info))
        im = im.convert("RGBA" if alpha else "RGB")
        im.thumbnail((width, width * 4), Image.LANCZOS)
        im.save(buf, "WEBP", quality=82, method=4)
    return buf.getvalue()
