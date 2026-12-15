"""Every picture orbit opens goes through here, and JPEG 2000 is refused.

Pillow 13.0.0 bundles a JPEG 2000 decoder with a reported heap overflow
(GHSA-78g4-xqwv-q3g8). No fixed Pillow release existed as of 2026-12-13.
orbit never needs JPEG 2000 — game art is PNG, JPEG or WebP — but SteamGridDB
art is uploaded by anyone, so a JPEG 2000 file must never reach the decoder.

`open_image` opens with every format Pillow can read EXCEPT JPEG2000. A JPEG
2000 file then raises PIL.UnidentifiedImageError, exactly like any unreadable
picture, so each caller's existing error handling applies unchanged.
Every `Image.open(` in app/ is this function's; a test walks the tree.
"""
from __future__ import annotations

from PIL import Image

Image.init()

# Computed once: every format Pillow can open, minus the refused one.
ALLOWED = tuple(f for f in Image.OPEN if f != "JPEG2000")


def open_image(path_or_file):
    """`Image.open` for a picture from outside orbit (path or binary file)."""
    return Image.open(path_or_file, formats=ALLOWED)
