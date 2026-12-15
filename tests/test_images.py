"""Every picture orbit opens goes through app/images.open_image, which refuses
JPEG 2000 (the unfixed Pillow decoder flaw, GHSA-78g4-xqwv-q3g8)."""
from pathlib import Path

import pytest

PIL = pytest.importorskip("PIL")
from PIL import Image, UnidentifiedImageError  # noqa: E402

from app import images  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
APP = ROOT / "app"


def _jp2(tmp_path: Path) -> Path:
    p = tmp_path / "evil.jp2"
    Image.new("RGB", (8, 8)).save(p, "JPEG2000")
    # the guard below only means something if Pillow really identifies it
    assert Image.open(p).format == "JPEG2000"
    return p


def test_a_jpeg2000_file_is_refused_like_any_unreadable_picture(tmp_path):
    with pytest.raises(UnidentifiedImageError):
        images.open_image(_jp2(tmp_path))


def test_a_jpeg2000_file_is_refused_from_a_binary_file_too(tmp_path):
    import io
    raw = _jp2(tmp_path).read_bytes()
    with pytest.raises(UnidentifiedImageError):
        images.open_image(io.BytesIO(raw))


def test_png_jpeg_and_webp_still_open_and_a_png_keeps_its_alpha(tmp_path):
    png = tmp_path / "logo.png"
    Image.new("RGBA", (16, 16), (255, 0, 0, 0)).save(png, "PNG")
    jpg = tmp_path / "cover.jpg"
    Image.new("RGB", (16, 16), (0, 255, 0)).save(jpg, "JPEG")
    webp = tmp_path / "pic.webp"
    Image.new("RGB", (16, 16), (0, 0, 255)).save(webp, "WEBP")

    with images.open_image(png) as im:
        assert im.format == "PNG"
        assert im.mode == "RGBA"
    with images.open_image(jpg) as im:
        assert im.format == "JPEG"
    with images.open_image(webp) as im:
        assert im.format == "WEBP"


def test_the_allowed_list_is_every_format_but_jpeg2000():
    Image.init()
    assert "JPEG2000" not in images.ALLOWED
    assert set(images.ALLOWED) == set(Image.OPEN) - {"JPEG2000"}


def test_no_module_under_app_calls_Image_open_except_the_helper():
    offenders = []
    for path in sorted(APP.rglob("*.py")):
        if path == APP / "images.py":
            continue
        text = path.read_text(encoding="utf-8")
        if "Image.open(" in text:
            offenders.append(str(path.relative_to(ROOT)))
    assert offenders == [], (
        "call app.images.open_image instead of Image.open - it refuses "
        "JPEG 2000 (GHSA-78g4-xqwv-q3g8): " + ", ".join(offenders))


def test_the_thumbnail_encoder_fails_on_jpeg2000_like_any_broken_picture(tmp_path):
    from app import thumbs
    with pytest.raises(UnidentifiedImageError):
        thumbs.webp(_jp2(tmp_path), 300)
