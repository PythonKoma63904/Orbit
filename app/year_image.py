"""Your year, as one tall PNG.

One picture the user can save or post: the #1 game's key art across the top, the
rest of the top five, the month played the most and the game that made it,
the wall of what was finished, and the totals. Every panel is REAL artwork off
the user's own disk — the rule this app is built on is that covers and key art ARE
the content and a chart is a consolation prize.

Two decisions worth knowing before editing this file:

**It is painted here, not in the browser.** A canvas in the page could draw
the same picture, but the deliverable is a FILE — something that can be dragged into
Discord — and a canvas would have to be talked back out through a download
that WebView2 has nowhere to put. Pillow is already a runtime dependency,
the originals are already on disk beside the app (no HTTP, no network, and
none of the `/media/thumb` resizing), and a composer that takes a dict and
returns an Image can be tested in pytest without a browser at all.

**It invents nothing.** Everything it draws arrives in the `story` dict from
`stats-derive.js`' `yearStory()` — the same derivations the Stats deck paints
on screen. This module owns the LAYOUT and nothing else; there is no second
definition of "most played" in Python. A section whose data is missing is
simply not drawn, and the poster ends up shorter: an empty frame with a
heading over it is the one thing the user has consistently rejected.

Alpha is load-bearing. Every logo in the library is a PNG with transparency,
and pasting one without its own mask paints a black box over the key art —
exactly what the thumbnail endpoint shipped and fixed in v3.30.0. Art is
opened as RGBA and pasted with itself as the mask, everywhere, always.
"""
from __future__ import annotations

import logging
from pathlib import Path

from PIL import Image, ImageChops, ImageDraw, ImageFont

logger = logging.getLogger(__name__)

W = 1080                    # a story-shaped card: fixed width, height follows
PAD = 56                    # the poster's own left/right inset
INNER = W - PAD * 2

BG = (17, 18, 22)
TEXT = (236, 236, 237)
DIM = (154, 157, 166)
FAINT = (109, 112, 121)
ACCENT = (156, 127, 240)

# Inter and Space Grotesk ship as .woff2, which Pillow cannot read — so the
# poster uses the same faces the app's own font stack falls back to
# (`--font-ui: "Inter", "Segoe UI", …`). DejaVu is the Linux/CI stand-in and
# Pillow's built-in scalable default is the last resort, so a machine with
# neither still produces a readable picture rather than an exception.
_FACES = {
    "black": ("seguibl.ttf", "DejaVuSans-Bold.ttf"),
    "bold": ("segoeuib.ttf", "DejaVuSans-Bold.ttf"),
    "semi": ("seguisb.ttf", "DejaVuSans-Bold.ttf"),
    "regular": ("segoeui.ttf", "DejaVuSans.ttf"),
}
_font_cache: dict[tuple[str, int], ImageFont.FreeTypeFont] = {}


def font(kind: str, size: int) -> ImageFont.FreeTypeFont:
    key = (kind, size)
    if key not in _font_cache:
        for name in _FACES.get(kind, _FACES["regular"]):
            try:
                _font_cache[key] = ImageFont.truetype(name, size)
                break
            except OSError:
                continue
        else:
            _font_cache[key] = ImageFont.load_default(size=size)
    return _font_cache[key]


def load_art(media_dir: Path, rel: str) -> Image.Image | None:
    """One picture off the user's disk, as RGBA, or None for anything we won't paint.

    Kept deliberately paranoid even though the paths come from our own page:
    the same `relative_to` fence the `/media/thumb` endpoint uses, so a
    `../` in a posted story can't turn the poster into a file reader. Remote
    (https) art is skipped rather than fetched — this runs offline.
    """
    rel = str(rel or "").strip()
    if not rel or rel.startswith(("http://", "https://")):
        return None
    try:
        root = Path(media_dir).resolve()
        src = (root / rel.replace("\\", "/").lstrip("/")).resolve()
        src.relative_to(root)
        if not src.is_file():
            return None
        from app.images import open_image
        with open_image(src) as im:
            return im.convert("RGBA")
    except (OSError, ValueError, Image.DecompressionBombError):
        logger.debug("year image: skipping unreadable art %r", rel)
        return None


def _fill(im: Image.Image, w: int, h: int) -> Image.Image:
    """CSS `object-fit: cover` — scale to fill, crop the overflow, centred."""
    scale = max(w / im.width, h / im.height)
    size = (max(1, round(im.width * scale)), max(1, round(im.height * scale)))
    im = im.resize(size, Image.LANCZOS)
    left, top = (im.width - w) // 2, (im.height - h) // 2
    return im.crop((left, top, left + w, top + h))


def _fit(im: Image.Image, w: int, h: int) -> Image.Image:
    """CSS `object-fit: contain` — the whole picture, never stretched. Logos
    are artwork with a fixed shape; `fill` flattened a game's lockup from
    8.41 to 3.47 on Home and it was reported twice."""
    scale = min(w / im.width, h / im.height, 1.0 if im.width >= w else 99)
    return im.resize((max(1, round(im.width * scale)),
                      max(1, round(im.height * scale))), Image.LANCZOS)


def _rounded(im: Image.Image, radius: int) -> Image.Image:
    """Soften a tile's corners. The rounded mask MULTIPLIES the picture's own
    alpha rather than replacing it, so a cover that is itself part-transparent
    stays that way instead of gaining a hard rectangle."""
    mask = Image.new("L", im.size, 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.width - 1, im.height - 1),
                                           radius=radius, fill=255)
    out = im.copy()
    out.putalpha(ImageChops.multiply(im.getchannel("A"), mask))
    return out


def _paste(canvas: Image.Image, im: Image.Image, xy: tuple[int, int]) -> None:
    """Always with the picture's own alpha as the mask — this is the one line
    that keeps a transparent logo from becoming a black rectangle."""
    canvas.paste(im, xy, im)


def _scrim(w: int, h: int, top: float, bottom: float) -> Image.Image:
    """A vertical black wash, `top`→`bottom` opacity. Text over key art needs
    it; a hero that fades into the page needs it more."""
    ramp = Image.new("L", (1, h))
    ramp.putdata([round(255 * (top + (bottom - top) * (y / max(1, h - 1))))
                  for y in range(h)])
    wash = Image.new("RGBA", (w, h), BG + (255,))
    wash.putalpha(ramp.resize((w, h)))
    return wash


def _tracked(draw: ImageDraw.ImageDraw, xy, text: str, fnt, fill, track: int):
    """Letter-spaced small caps. Pillow has no letter-spacing and an eyebrow
    label without it reads as body text."""
    x, y = xy
    for ch in text:
        draw.text((x, y), ch, font=fnt, fill=fill)
        x += draw.textlength(ch, font=fnt) + track
    return x


def _plain(text: str) -> str:
    """A game's own title, minus anything these faces cannot draw.

    Not the emoji ban (that one is about orbit's own markup) — this is the user's
    data: a finished game's store title can carry an emoji in its
    store title, and Segoe UI / DejaVu would paint that as a tofu box in the
    middle of the poster. Everything from Miscellaneous Symbols upward goes;
    the trademark and dash signs the store titles are full of stay, and the
    cover says the rest anyway.
    """
    return " ".join("".join(c for c in str(text or "")
                            if ord(c) < 0x2600).split())


def _ellipsize(draw, text: str, fnt, max_w: int) -> str:
    text = _plain(text)
    if draw.textlength(text, font=fnt) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=fnt) > max_w:
        text = text[:-1]
    return (text.rstrip() + "…") if text else ""


def _placeholder(w: int, h: int, seed: str) -> Image.Image:
    """A deterministic tinted panel for a game with no art at all — the same
    idea as the Stats deck's `phStyle`, so an art-less tile still looks
    intentional instead of like a hole."""
    hue = (sum(ord(c) for c in str(seed)) * 37) % 360
    import colorsys
    r, g, b = colorsys.hsv_to_rgb(hue / 360, 0.34, 0.28)
    base = Image.new("RGBA", (w, h), (round(r * 255), round(g * 255),
                                      round(b * 255), 255))
    return Image.alpha_composite(base, _scrim(w, h, 0.0, 0.55))


def _tile(media_dir: Path, art: dict, w: int, h: int, radius: int = 14):
    """One cover, cropped to the tile and rounded. Never None — a game with no
    usable picture gets its own tint rather than a gap in the row."""
    im = load_art(media_dir, (art or {}).get("cover") or (art or {}).get("art"))
    tile = _fill(im, w, h) if im else _placeholder(w, h, (art or {}).get("title", "?"))
    return _rounded(tile, radius)


def _heading(draw, y: int, label: str) -> int:
    _tracked(draw, (PAD, y), label.upper(), font("semi", 23), DIM, 3)
    return y + 44


def _hero(canvas, draw, media_dir: Path, story: dict, height: int) -> int:
    """The #1 game, full-bleed, with its logo and its hours."""
    top = (story.get("top") or [{}])[0]
    art = load_art(media_dir, top.get("art") or top.get("cover"))
    bed = _fill(art, W, height) if art else _placeholder(W, height,
                                                         top.get("title", "orbit"))
    canvas.paste(bed.convert("RGB"), (0, 0))
    # one wash for legibility, one long fade into the page below it
    canvas.paste(Image.alpha_composite(
        canvas.crop((0, 0, W, height)).convert("RGBA"),
        _scrim(W, height, 0.30, 1.0)).convert("RGB"), (0, 0))

    _tracked(draw, (PAD, 54), "MY YEAR IN GAMES", font("semi", 26), TEXT, 6)
    draw.text((PAD - 6, 92), str(story.get("year") or ""),
              font=font("black", 132), fill=TEXT)

    y = height - 300
    _tracked(draw, (PAD, y), "MOST PLAYED", font("semi", 23), ACCENT, 4)
    y += 44
    logo = load_art(media_dir, top.get("logo"))
    if logo:
        logo = _fit(logo, INNER - 220, 150)
        _paste(canvas, logo, (PAD, y + max(0, (150 - logo.height) // 2)))
        y += 158
    else:
        title = _ellipsize(draw, top.get("title", ""), font("black", 74), INNER)
        draw.text((PAD - 4, y), title, font=font("black", 74), fill=TEXT)
        y += 108
    hours = str(top.get("hours") or 0)
    draw.text((PAD - 4, y), hours, font=font("black", 76), fill=TEXT)
    draw.text((PAD + draw.textlength(hours, font=font("black", 76)) + 14, y + 34),
              "hours, all-time", font=font("semi", 32), fill=DIM)
    return height


def _totals(canvas, draw, story: dict, y: int) -> int:
    """Three numbers, each saying which span it covers.

    The poster is headed with a YEAR, but two of these are all-time — and the
    third is `yearGrid`'s count over the last 53 weeks, which the deck's rhythm
    chapter must not be confused with: there "days you showed up" is every day
    orbit has ever timed. Same words, two spans, one poster apart."""
    cells = [(f"{story.get('hours', 0):,}", "hours played, all-time"),
             (f"{story.get('games', 0):,}", "games in my library")]
    if story.get("days"):
        cells.append((f"{story['days']:,}", "days played this past year"))
    step = INNER // len(cells)
    for i, (value, label) in enumerate(cells):
        x = PAD + i * step
        if i:
            draw.line((x - 24, y + 8, x - 24, y + 96), fill=(255, 255, 255, 26))
        draw.text((x, y), value, font=font("black", 62), fill=TEXT)
        draw.text((x + 2, y + 78), label, font=font("regular", 25), fill=DIM)
    return y + 168


def _top_row(canvas, draw, media_dir: Path, story: dict, y: int) -> int:
    rest = (story.get("top") or [])[1:5]
    if len(rest) < 2:
        return y
    # only claim a top five when there IS one — a thin library gets the true
    # heading rather than a headline about two games it doesn't have
    y = _heading(draw, y, "and the rest of your top five" if len(rest) == 4
                 else "and the rest of your most played")
    gap = 20
    tw = (INNER - gap * (len(rest) - 1)) // len(rest)
    th = round(tw * 1.5)
    for i, g in enumerate(rest):
        x = PAD + i * (tw + gap)
        _paste(canvas, _tile(media_dir, g, tw, th), (x, y))
        draw.text((x, y + th + 14), f"#{i + 2}", font=font("semi", 24),
                  fill=ACCENT)
        hours = f"{g.get('hours', 0):,} h"
        draw.text((x + tw - draw.textlength(hours, font=font("semi", 24)),
                   y + th + 14), hours, font=font("semi", 24), fill=DIM)
        name = _ellipsize(draw, g.get("title", ""), font("regular", 22), tw)
        draw.text((x, y + th + 48), name, font=font("regular", 22), fill=FAINT)
    return y + th + 132


def _month(canvas, draw, media_dir: Path, story: dict, y: int) -> int:
    m = story.get("month")
    if not m:
        return y
    y = _heading(draw, y, "your biggest month")
    cover = m.get("game") or None
    cw, ch = 210, 315
    text_x = PAD
    if cover:
        _paste(canvas, _tile(media_dir, cover, cw, ch), (PAD, y))
        text_x = PAD + cw + 34
    label = str(m.get("label") or "").upper()
    draw.text((text_x - 4, y + 6), label, font=font("black", 76), fill=TEXT)
    hours = f"{m.get('hours', 0):,}"
    draw.text((text_x, y + 116), hours, font=font("black", 54), fill=ACCENT)
    draw.text((text_x + draw.textlength(hours, font=font("black", 54)) + 12,
               y + 138), f"hours over {m.get('days', 0)} "
              f"{'day' if m.get('days') == 1 else 'days'}",
              font=font("semi", 30), fill=DIM)
    if cover and cover.get("title"):
        line = _ellipsize(draw, f"mostly {_plain(cover['title'])}",
                          font("regular", 28), INNER - (text_x - PAD))
        draw.text((text_x, y + 200), line, font=font("regular", 28), fill=FAINT)
    return y + ch + 82


def _finished(canvas, draw, media_dir: Path, story: dict, y: int) -> int:
    fin = story.get("finished")
    games = (fin or {}).get("games") or []
    if len(games) < 3:
        return y
    count = fin.get("count") or len(games)
    y = _heading(draw, y, f"what you finished · {count} "
                 f"{'game' if count == 1 else 'games'}")
    per, gap = 6, 14
    tw = (INNER - gap * (per - 1)) // per
    th = round(tw * 1.5)
    for i, g in enumerate(games[:per * 2]):
        x = PAD + (i % per) * (tw + gap)
        _paste(canvas, _tile(media_dir, g, tw, th, radius=10),
               (x, y + (i // per) * (th + gap)))
    rows = (min(len(games), per * 2) + per - 1) // per
    y += rows * th + (rows - 1) * gap
    more = count - min(len(games), per * 2)
    if more > 0:
        draw.text((PAD, y + 18), f"+{more} more", font=font("semi", 26),
                  fill=FAINT)
        y += 40
    return y + 56


def _footer(canvas, draw, story: dict, y: int) -> int:
    draw.line((PAD, y, W - PAD, y), fill=(255, 255, 255, 20))
    y += 34
    style = str(story.get("style") or "").strip()
    genre = str(story.get("genre") or "").strip()
    if style:
        line = style if not genre else f"{style} · {genre}"
        draw.text((PAD, y), _ellipsize(draw, line, font("semi", 30), INNER),
                  font=font("semi", 30), fill=TEXT)
        y += 46
    draw.text((PAD, y), "made with orbit — your library, always growing",
              font=font("regular", 25), fill=FAINT)
    return y + 46


def compose(story: dict, media_dir: Path) -> Image.Image:
    """The whole poster. `story` is `yearStory()`'s output, verbatim."""
    story = dict(story or {})
    if not (story.get("top") or []):
        raise ValueError("nothing played — there is no year to draw")
    media_dir = Path(media_dir)
    hero_h = 740
    tall = Image.new("RGB", (W, 3200), BG)
    canvas = tall.convert("RGBA")
    draw = ImageDraw.Draw(canvas, "RGBA")

    y = _hero(canvas, draw, media_dir, story, hero_h) + 52
    y = _totals(canvas, draw, story, y)
    y = _top_row(canvas, draw, media_dir, story, y)
    y = _month(canvas, draw, media_dir, story, y)
    y = _finished(canvas, draw, media_dir, story, y)
    y = _footer(canvas, draw, story, y)
    return canvas.crop((0, 0, W, min(canvas.height, y + 26))).convert("RGB")


def save(story: dict, media_dir: Path, dest: Path) -> tuple[int, int]:
    """Compose and write the PNG; returns (width, height)."""
    im = compose(story, media_dir)
    dest.parent.mkdir(parents=True, exist_ok=True)
    im.save(dest, "PNG", optimize=True)
    return im.width, im.height
