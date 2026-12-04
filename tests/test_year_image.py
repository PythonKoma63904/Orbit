"""Your year as one tall PNG (w3-year-image) — the composer and its route.

The poster is painted server-side with Pillow because it has to end up as a
FILE a user can post, and because the originals are already on disk next to the
app: nothing here touches the network, and nothing here re-computes a figure
the Stats page already derives (stats-derive.js hands the whole story over).

What these guards pin, in the order the bugs happen:

* the covers on the poster are the library's OWN covers, in the right places — checked by
  giving every picture its own colour and finding that colour in its panel,
  not by counting bytes;
* a logo keeps its transparency. Every logo in the library is a PNG with an
  alpha channel and flattening one paints a black box behind it — the exact
  bug the thumbnail endpoint shipped and fixed in v3.30.0;
* a section with nothing in it is left out rather than framed empty;
* missing, corrupt and `../`-escaping art paths make a poster anyway.
"""
import io
import json

import pytest

from app.server import create_app

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

RED = (214, 48, 49)
GREEN = (39, 174, 96)
BLUE = (41, 98, 214)
GOLD = (214, 172, 41)
PINK = (214, 41, 172)


def _solid(path, size, colour):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path)


def _logo(path, size=(600, 200)):
    """A logo the way the library really stores them: a mostly TRANSPARENT PNG
    with a small opaque mark in it."""
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    im.paste((255, 255, 255, 255), (240, 60, 360, 140))
    im.save(path)


@pytest.fixture()
def media(tmp_path):
    base = tmp_path / "media"
    _solid(base / "backgrounds" / "1.png", (1920, 620), RED)
    _logo(base / "logos" / "1.png")
    _solid(base / "covers" / "1.png", (600, 900), GREEN)
    for i in (2, 3, 4, 5):
        _solid(base / "covers" / f"{i}.png", (600, 900), BLUE)
    _solid(base / "covers" / "month.png", (600, 900), GOLD)
    for i in range(6):
        _solid(base / "covers" / f"done{i}.png", (600, 900), PINK)
    (base / "covers" / "broken.png").write_bytes(b"not a png at all")
    (tmp_path / "settings.json").write_text("{}", encoding="utf-8")
    return base


def _story(**over):
    story = {
        "year": 2026,
        "hours": 1200,
        "games": 120,
        "days": 80,
        "style": "A methodical Story-driven Explorer",
        "genre": "Role-playing (RPG)",
        "top": [
            {"title": "Terraria", "cover": "covers/1.png",
             "art": "backgrounds/1.png", "logo": "logos/1.png", "hours": 410},
            {"title": "Factorio", "cover": "covers/2.png",
             "art": "covers/2.png", "logo": "", "hours": 350},
            {"title": "Pocket Comet 2", "cover": "covers/3.png",
             "art": "covers/3.png", "logo": "", "hours": 300},
            {"title": "Clockwork Captain", "cover": "covers/4.png",
             "art": "covers/4.png", "logo": "", "hours": 260},
            {"title": "Skyward Realms Online", "cover": "covers/5.png",
             "art": "covers/5.png", "logo": "", "hours": 220},
        ],
        "month": {"label": "August", "year": 2026, "hours": 24, "days": 12,
                  "game": {"title": "HELLDIVERS 2", "cover": "covers/month.png",
                           "art": "covers/month.png", "logo": ""}},
        "finished": {"count": 14, "games": [
            {"title": f"Finished {i}", "cover": f"covers/done{i}.png",
             "art": f"covers/done{i}.png", "logo": ""} for i in range(6)]},
    }
    story.update(over)
    return story


# Art on the poster is DARKENED (a scrim under the text, a fade into the page),
# so a panel is identified by its hue rather than by an exact triplet — asking
# for (214, 48, 49) back would only ever pass on an unreadable poster.
HUES = {
    "red": lambda r, g, b: r > 70 and r > g * 1.9 and r > b * 1.9,
    "blue": lambda r, g, b: b > 70 and b > r * 1.7 and b > g * 1.4,
    "gold": lambda r, g, b: r > 70 and g > r * 0.6 and b < g * 0.7,
    "pink": lambda r, g, b: r > 70 and b > g * 1.7 and r > g * 1.7,
}


def _share(im, hue, box=None):
    """What fraction of the pixels (in `box`) carry that picture's hue?"""
    crop = (im.crop(box) if box else im).convert("RGB")
    test = HUES[hue]
    hits = total = 0
    for count, px in crop.getcolors(crop.width * crop.height):
        total += count
        if test(*px):
            hits += count
    return hits / max(1, total)


def _has(im, hue, box=None, floor=0.01):
    return _share(im, hue, box) >= floor


def test_the_poster_is_one_tall_png_of_the_users_own_artwork(media):
    from app import year_image

    im = year_image.compose(_story(), media)
    assert im.width == 1080, "a shareable is a fixed width"
    assert im.height > im.width * 1.6, (
        f"{im.width}x{im.height} is not a TALL image — it has to read as a "
        "story card, not a banner")
    # every panel's own picture is on the poster, so nothing fell back to a
    # placeholder: hero art, its cover, the month's game, the finished wall
    for hue, what in (("red", "the hero's key art"),
                      ("blue", "the top-five covers"),
                      ("gold", "the biggest month's game"),
                      ("pink", "the finished games")):
        assert _has(im, hue), f"{what} is missing from the poster"


def test_the_hero_is_the_top_game_and_it_is_at_the_top(media):
    from app import year_image

    im = year_image.compose(_story(), media)
    assert _share(im, "red", box=(0, 0, 1080, 300)) > 0.6, (
        "the #1 game's key art should FILL the top of the poster")
    assert _share(im, "red", box=(0, im.height - 300, 1080, im.height)) < 0.02, (
        "the hero art bleeding to the bottom means the scrim never faded")


def test_a_logo_keeps_its_transparency_no_black_box(media):
    """Every logo in the library is a PNG with alpha. Flattening one paints a
    black rectangle over the key art — caught on the thumbnail endpoint in
    v3.30.0, and a poster is where it would be most obvious."""
    from app import year_image

    im = year_image.compose(_story(), media).convert("RGB")
    # walk the hero band and count what a flattened logo would leave behind:
    # a solid, perfectly black block that is nowhere else in the picture
    black = 0
    for y in range(0, 760, 2):
        for x in range(0, 1080, 2):
            r, g, b = im.getpixel((x, y))
            if r < 12 and g < 12 and b < 12:
                black += 1
    assert black < 400, (
        f"{black} near-black pixels in the hero band — that is the logo's "
        "alpha channel flattened into a black box")


def test_a_section_with_nothing_in_it_is_left_out_not_framed_empty(media):
    from app import year_image

    full = year_image.compose(_story(), media)
    bare = year_image.compose(_story(month=None, finished=None), media)
    assert bare.height < full.height - 400, (
        f"{bare.height} vs {full.height}: dropping two whole sections has to "
        "make the poster shorter, not leave two empty frames")
    assert not _has(bare, "gold"), "the month panel's art is still being painted"
    assert not _has(bare, "pink"), "the finished wall's art is still painted"
    # and the sections that ARE there are unharmed
    assert _has(bare, "red") and _has(bare, "blue")


def test_missing_corrupt_and_escaping_art_still_make_a_poster(media, tmp_path):
    from app import year_image

    story = _story(
        top=[{"title": "Gone", "cover": "covers/nope.png", "art": "",
              "logo": "logos/nope.png", "hours": 12},
             {"title": "Corrupt", "cover": "covers/broken.png",
              "art": "covers/broken.png", "logo": "", "hours": 9},
             {"title": "Escape", "cover": "../settings.json",
              "art": "/../../settings.json", "logo": "", "hours": 3},
             {"title": "Remote", "cover": "https://example.com/x.png",
              "art": "https://example.com/x.png", "logo": "", "hours": 2}],
        month=None, finished=None)
    im = year_image.compose(story, media)
    assert im.width == 1080 and im.height > 800


def test_the_poster_never_reads_outside_the_media_folder(media, tmp_path):
    from app import year_image

    secret = tmp_path / "media" / "covers" / "peek.png"
    _solid(secret, (600, 900), (1, 2, 3))
    assert year_image.load_art(media, "../settings.json") is None
    assert year_image.load_art(media, "..\\settings.json") is None
    assert year_image.load_art(media, "C:/Windows/win.ini") is None
    assert year_image.load_art(media, "covers/peek.png") is not None


# ── the route ───────────────────────────────────────────────────────────────

@pytest.fixture()
def client(tmp_path, media):
    app = create_app(tmp_path)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    return app.test_client()


def test_making_the_image_writes_a_real_file_the_user_can_open(client, tmp_path):
    res = client.post("/api/stats/year-image", json=_story())
    assert res.status_code == 200, res.data
    body = json.loads(res.data)
    saved = tmp_path / "exports" / body["name"]
    assert saved.is_file(), f"nothing on disk at {saved}"
    assert body["path"] == str(saved)
    with Image.open(saved) as im:
        assert (im.width, im.height) == (body["width"], body["height"])
        assert im.format == "PNG"
    # and it can be fetched back for the preview
    got = client.get("/api/stats/year-image")
    assert got.status_code == 200 and got.mimetype == "image/png"
    with Image.open(io.BytesIO(got.data)) as im:
        assert im.width == 1080


def test_a_story_with_nothing_played_is_refused_not_half_drawn(client):
    res = client.post("/api/stats/year-image", json={"year": 2026, "top": []})
    assert res.status_code == 409
    assert "error" in json.loads(res.data)


def test_asking_for_an_image_that_was_never_made(client):
    assert client.get("/api/stats/year-image").status_code == 404


def test_show_in_folder_opens_the_exports_folder(client, tmp_path):
    opened = []
    client.application.config["FOLDER_OPENER"] = opened.append
    client.post("/api/stats/year-image", json=_story())
    res = client.post("/api/stats/year-image/reveal")
    assert res.status_code == 200
    assert opened == [str(tmp_path / "exports")]
