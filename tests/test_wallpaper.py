"""Game art as the desktop wallpaper — the core (app/wallpaper.py).

What these pin, in the order the mistakes would happen:

* the geometry: a 3:1 banner cut to one 16:9 screen keeps its middle, and the
  enlargement it reports is the one the UI warns with (1.7x for sharp
  3840-wide banners on the 4K screen, 3.5x for the 1920-wide ones);
* a desk is laid out by SCALED size — a 4K panel at 150% and a 1440p panel at
  100% are the same size, which is the whole reason orbit cuts a span itself
  instead of using Windows' "Span";
* a span lines up across the bezel: a horizon in the picture lands at the same
  height on both screens;
* transparency is pasted with its own alpha, never a black box;
* Windows is only ever pointed at a finished file in <data>/wallpapers, never at
  media/, and a refusal halfway leaves the old desk, not a mix.

No test here may reach the real desktop — conftest makes WindowsDesktop.set
raise, and every desktop below is tests/wallpaper_fake.FakeDesktop.
"""
import pytest

from app import wallpaper as wp
from tests.wallpaper_fake import TWO_SCREEN_DESK, SIDE, BIG, FakeDesktop

pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


# ---------------------------------------------------------------- geometry --

def test_a_wide_banner_on_one_screen_keeps_its_middle():
    box = wp.cover_crop(3840, 1240, 3840, 2160)
    left, top, right, bottom = box
    assert (top, bottom) == (0, 1240), "the full height of the banner is used"
    assert abs((right - left) / (bottom - top) - 16 / 9) < 1e-9
    assert abs(left - (3840 - right)) < 1e-9, "the crop is centred"


def test_a_tall_picture_on_a_wide_screen_trims_top_and_bottom():
    left, top, right, bottom = wp.cover_crop(600, 900, 2560, 1440)
    assert (left, right) == (0, 600)
    assert abs(top - (900 - bottom)) < 1e-9
    assert abs((right - left) / (bottom - top) - 16 / 9) < 1e-9


@pytest.mark.parametrize("art_w, screen, expect", [
    (3840, TWO_SCREEN_DESK[0], 1.74),     # sharp banners on the 4K screen
    (1920, TWO_SCREEN_DESK[0], 3.48),     # the 1920-wide half: soft — warn
    (3840, TWO_SCREEN_DESK[1], 1.16),     # the sharp ones on the 1440p screen
])
def test_the_enlargement_is_what_the_concept_promised(art_w, screen, expect):
    art_h = art_w / 3.097                        # Steam library banners
    box = wp.cover_crop(art_w, art_h, screen["w"], screen["h"])
    assert round(wp.enlargement(box, screen["w"]), 2) == expect


def test_the_users_desk_is_laid_out_by_scaled_size_not_pixels():
    layout = wp.desk_layout(TWO_SCREEN_DESK)
    assert layout[BIG] == (0, 0, 2560, 1440), "3840x2160 at 150% is 2560x1440"
    assert layout[SIDE] == (2560, 0, 2560, 1440), "right of it, same size"


@pytest.mark.parametrize("lg_y", [0, 720, 360])
def test_the_alignment_the_user_chose_carries_over(lg_y):
    """Top-, bottom- or centre-aligned in Windows' pixel arrangement: on this
    desk the two panels are the same height once scaled, so every one of those
    means the same thing — side by side, level."""
    desk = [dict(TWO_SCREEN_DESK[0]), dict(TWO_SCREEN_DESK[1], y=lg_y)]
    assert wp.desk_layout(desk)[SIDE][1] == 0


def test_a_screen_left_of_the_main_one_and_one_above_it():
    desk = [
        {"id": "main", "x": 0, "y": 0, "w": 1920, "h": 1080, "scale": 1.0,
         "primary": True},
        {"id": "left", "x": -2560, "y": 0, "w": 2560, "h": 1440, "scale": 1.0},
        {"id": "top", "x": 0, "y": -2160, "w": 3840, "h": 2160, "scale": 2.0},
    ]
    lay = wp.desk_layout(desk)
    assert lay["left"][0] == -2560 and lay["left"][2] == 2560
    assert lay["top"] == (0, -1080, 1920, 1080), "4K at 200% sits right above"


def test_one_screen_spans_to_its_own_crop():
    one = [TWO_SCREEN_DESK[0]]
    span = wp.span_crops(one, 3840, 1240)[BIG]
    single = wp.cover_crop(3840, 1240, 3840, 2160)
    assert all(abs(a - b) < 1e-6 for a, b in zip(span, single))


def test_a_span_lines_up_across_the_bezel():
    boxes = wp.span_crops(TWO_SCREEN_DESK, 3840, 1240)
    left, right = boxes[BIG], boxes[SIDE]
    assert abs(left[2] - right[0]) < 1e-6, "the pieces meet — nothing skipped"
    assert (left[1], left[3]) == pytest.approx((right[1], right[3])), (
        "both screens show the same band of the picture's height")
    assert left[2] - left[0] == pytest.approx(right[2] - right[0]), (
        "same-size panels get same-size pieces")
    up = {p["screen"]["id"]: p["upscale"] for p in wp.plan(TWO_SCREEN_DESK, 3840, 1240, "span")}
    assert up == {BIG: 2.0, SIDE: 1.33}


def test_windows_own_span_is_not_what_we_do():
    """The red check for the reason this module exists: cutting by PIXELS (what
    Windows' Span does) would give the 4K screen 3/5 of the picture and the 1440p
    one 2/5. By scaled size each gets half."""
    boxes = wp.span_crops(TWO_SCREEN_DESK, 3840, 1240)
    w_msi = boxes[BIG][2] - boxes[BIG][0]
    w_lg = boxes[SIDE][2] - boxes[SIDE][0]
    assert w_msi == pytest.approx(w_lg)


def test_a_screen_that_went_away_is_said_plainly():
    with pytest.raises(wp.WallpaperError, match="isn't connected"):
        wp.plan(TWO_SCREEN_DESK, 3840, 1240, "no-such-screen")


def test_soft_is_decided_in_one_place():
    plans = wp.plan(TWO_SCREEN_DESK, 1920, 620, BIG)
    assert plans[0]["soft"] and plans[0]["upscale"] > wp.SOFT_AT
    plans = wp.plan(TWO_SCREEN_DESK, 3840, 1240, SIDE)
    assert not plans[0]["soft"]


# ------------------------------------------------------------- the picture --

def _img(path, size, colour=(200, 40, 40), mode="RGB"):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new(mode, size, colour).save(path)
    return path


def test_the_art_is_the_game_pages_banner_then_background_then_cover(tmp_path):
    media = tmp_path / "media"
    _img(media / "backgrounds" / "7-hero.png", (40, 20))
    _img(media / "backgrounds" / "7.jpg", (40, 20))
    _img(media / "covers" / "7.png", (20, 30))
    game = {"id": 7, "background_path": "backgrounds/7.jpg",
            "cover_path": "covers/7.png"}
    chosen = {"game_art": {"7": {"hero": "backgrounds/7-hero.png"}}}
    assert wp.art_for(game, chosen, media).name == "7-hero.png"
    assert wp.art_for(game, {}, media).name == "7.jpg"
    remote = {"game_art": {"7": {"hero": "https://cdn.example/x.png"}}}
    assert wp.art_for(game, remote, media).name == "7.jpg", "remote is skipped"
    gone = dict(game, background_path="backgrounds/missing.jpg")
    assert wp.art_for(gone, {}, media).name == "7.png", "falls back to the cover"
    escape = {"id": 7, "background_path": "../settings.json", "cover_path": None}
    (tmp_path / "settings.json").write_text("{}")
    assert wp.art_for(escape, {}, media) is None, "nothing outside media/"
    assert wp.art_for({"id": 7}, {}, media) is None


def test_the_finished_file_is_the_screens_exact_size(tmp_path):
    src = _img(tmp_path / "art.png", (3840, 1240))
    box = wp.cover_crop(3840, 1240, 2560, 1440)
    out = wp.render(src, box, (2560, 1440), tmp_path / "wallpapers" / "x.jpg")
    with Image.open(out) as im:
        assert im.size == (2560, 1440) and im.format == "JPEG"


def test_a_transparent_picture_gets_orbits_backdrop_never_a_black_box(tmp_path):
    """Every logo in the library is a PNG with alpha. Flatten one to RGB and
    the transparent part comes out black — shipped once in v3.30.0."""
    src = tmp_path / "logo.png"
    im = Image.new("RGBA", (400, 225), (0, 0, 0, 0))
    im.paste((255, 255, 255, 255), (150, 80, 250, 145))
    im.save(src)
    out = wp.render(src, (0, 0, 400, 225), (800, 450), tmp_path / "w" / "l.jpg")
    with Image.open(out) as got:
        corner = got.getpixel((20, 20))
        middle = got.getpixel((400, 225))
    assert all(abs(c - b) <= 3 for c, b in zip(corner, wp.BACKDROP)), corner
    assert min(middle) > 240, "the opaque mark itself survives"


def test_a_horizon_lands_at_the_same_height_on_both_screens(tmp_path):
    """The thing a user would see: a line across the picture must cross the bezel
    without a step. Drawn in a 3840x1240 banner, rendered as a span on the desk,
    found again in both finished files."""
    src = tmp_path / "banner.png"
    im = Image.new("RGB", (3840, 1240), (30, 30, 60))
    im.paste((250, 250, 250), (0, 700, 3840, 712))       # the horizon
    im.save(src)
    rows = {}
    for p in wp.plan(TWO_SCREEN_DESK, 3840, 1240, "span"):
        s = p["screen"]
        out = wp.render(src, p["box"], (s["w"], s["h"]),
                        tmp_path / "w" / f"{s['w']}.jpg")
        with Image.open(out) as got:
            col = [got.getpixel((s["w"] // 2, y))[0] for y in range(s["h"])]
        bright = [y for y, v in enumerate(col) if v > 200]
        rows[s["id"]] = sum(bright) / len(bright) / s["h"]   # as a fraction
    assert rows[BIG] == pytest.approx(rows[SIDE], abs=0.004), rows


def test_a_picture_that_cannot_be_read_is_said_plainly(tmp_path):
    bad = tmp_path / "bad.png"
    bad.write_bytes(b"not a picture")
    with pytest.raises(wp.WallpaperError, match="couldn't read"):
        wp.art_size(bad)


# ------------------------------------------------------- setting it, faked --

@pytest.fixture()
def art(tmp_path):
    return _img(tmp_path / "data" / "media" / "backgrounds" / "7.png", (1920, 620))


def test_windows_is_pointed_at_a_finished_file_in_wallpapers(tmp_path, art):
    desk = FakeDesktop()
    data = tmp_path / "data"
    res = wp.apply(desk, data, 7, art, SIDE)
    assert [c[0] for c in desk.calls] == [SIDE], "only the screen that was clicked"
    path = desk.calls[0][1]
    assert path.startswith(str(data / "wallpapers")), path
    assert "media" not in path
    with Image.open(path) as im:
        assert im.size == (2560, 1440)
    assert res["previous"] == {SIDE: r"C:\Windows\Web\old.jpg"}
    assert res["set"][0]["name"] == "ACME 24G"


def test_a_span_sets_every_screen(tmp_path, art):
    desk = FakeDesktop()
    res = wp.apply(desk, tmp_path / "data", 7, art, "span")
    assert {c[0] for c in desk.calls} == {BIG, SIDE}
    assert {s["id"]: s["soft"] for s in res["set"]} == {BIG: True, SIDE: True}


def test_windows_refusing_halfway_leaves_the_old_desk(tmp_path, art):
    desk = FakeDesktop(fail_on=SIDE)
    with pytest.raises(wp.WallpaperError, match="left as it was"):
        wp.apply(desk, tmp_path / "data", 7, art, "span")
    assert desk.walls[BIG] == r"C:\Windows\Web\old.jpg", (
        "the screen already changed was put back")


def test_a_changed_picture_gets_a_new_file(tmp_path, art):
    """Windows ignores SetWallpaper to the path it already shows, so a new
    picture behind an old name would silently change nothing."""
    desk = FakeDesktop()
    first = wp.apply(desk, tmp_path / "data", 7, art, SIDE) and desk.calls[-1][1]
    import os
    import time
    _img(art, (1920, 620), (10, 200, 10))
    os.utime(art, (time.time() + 5, time.time() + 5))
    wp.apply(desk, tmp_path / "data", 7, art, SIDE)
    assert desk.calls[-1][1] != first


def test_old_files_are_pruned_but_never_one_on_screen(tmp_path, art, monkeypatch):
    monkeypatch.setattr(wp, "KEEP", 2)
    desk = FakeDesktop()
    data = tmp_path / "data"
    wp.apply(desk, data, 7, art, BIG)
    on_big = desk.walls[BIG]
    for n in range(5):                     # five different pictures on the other screen
        src = _img(data / "media" / f"{n}.png", (1920, 620), (n * 40, 0, 0))
        wp.apply(desk, data, 100 + n, src, SIDE)
    files = list((data / "wallpapers").glob("*.jpg"))
    assert len(files) <= 3, files
    assert any(str(f) == on_big for f in files), "the main screen's picture was deleted"


def test_undo_puts_back_only_what_it_can(tmp_path, art):
    keep = tmp_path / "mine.jpg"
    _img(keep, (10, 10))
    desk = FakeDesktop(current={BIG: str(keep), SIDE: ""})
    res = wp.apply(desk, tmp_path / "data", 7, art, "span")
    back = wp.restore(desk, res["previous"])
    assert back == [BIG]
    assert desk.walls[BIG] == str(keep)


def test_no_screens_is_said_plainly(tmp_path, art):
    with pytest.raises(wp.WallpaperError, match="can't see any screens"):
        wp.apply(FakeDesktop(screens=[]), tmp_path / "data", 7, art, "span")


def test_the_real_desktop_is_out_of_reach_in_tests():
    """conftest's guard: if a test ever reaches the real setter, it fails
    instead of changing the wallpaper of the PC running the suite."""
    with pytest.raises(AssertionError, match="REAL desktop"):
        wp.WindowsDesktop().set("x", "y")


def test_only_orbits_own_finished_file_names_a_game(tmp_path, art):
    """The room's "what is on this screen now": a file orbit made answers with
    its game; a user's own picture — even one with an orbit-shaped name somewhere
    else — answers None."""
    desk = FakeDesktop()
    wp.apply(desk, tmp_path, 42, art, SIDE)
    made = wp.made_by_orbit(tmp_path, desk.current(SIDE))
    assert made and made[0] == 42 and desk.current(SIDE).endswith(made[1])
    assert wp.made_by_orbit(tmp_path, desk.current(BIG)) is None
    from pathlib import Path
    elsewhere = tmp_path / "Pictures" / made[1]
    elsewhere.parent.mkdir()
    elsewhere.write_bytes(b"x")
    assert wp.made_by_orbit(tmp_path, str(elsewhere)) is None
    assert wp.made_by_orbit(tmp_path, "") is None
