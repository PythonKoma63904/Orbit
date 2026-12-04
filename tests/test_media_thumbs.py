"""The cover thumbnailer behind the Backlog wall.

The wall paints every unfinished game at once — hundreds of covers on a real
library, originals 600x900 averaging ~596 KB. Serving those to draw 76px tiles
is well over 100 MB over the wire and roughly half a gigabyte of decoded RGBA in a
WebView2 window; an independent review called it the thing that would decide
whether the page felt good. These guards pin the three properties that matter:
it is much smaller, it cannot be used to read outside the media folder, and a
file Pillow cannot decode still yields a cover rather than an error.
"""
import io
import os

import pytest

from app.server import create_app

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402


@pytest.fixture()
def client(tmp_path):
    covers = tmp_path / "media" / "covers"
    covers.mkdir(parents=True)
    # a big, noisy cover — a flat colour would compress to nothing and the
    # size assertion below would pass for the wrong reason
    import random
    rnd = random.Random(7)
    im = Image.new("RGB", (600, 900))
    im.putdata([(rnd.randrange(256), rnd.randrange(256), rnd.randrange(256))
                for _ in range(600 * 900)])
    im.save(covers / "big.png")
    (covers / "broken.png").write_bytes(b"this is not a png")
    (tmp_path / "secret.txt").write_text("not yours", encoding="utf-8")
    app = create_app(tmp_path)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    return app.test_client()


def test_a_thumbnail_is_a_fraction_of_the_original(client):
    original = client.get("/media/covers/big.png")
    thumb = client.get("/media/thumb/300/covers/big.png")
    assert original.status_code == 200 and thumb.status_code == 200
    assert len(thumb.data) < len(original.data) / 5, (
        f"thumb is {len(thumb.data)} bytes against an original of "
        f"{len(original.data)} — the wall would still pay full price")
    with Image.open(io.BytesIO(thumb.data)) as im:
        assert im.width <= 300, f"asked for 300px wide, got {im.width}"


def test_the_second_request_is_served_from_cache(client, tmp_path):
    client.get("/media/thumb/300/covers/big.png")
    cached = tmp_path / "media" / ".thumbs" / "300" / "covers" / "big.webp"
    assert cached.is_file(), "nothing was cached; every visit would re-encode"
    before = cached.stat().st_mtime_ns
    assert client.get("/media/thumb/300/covers/big.png").status_code == 200
    assert cached.stat().st_mtime_ns == before, "re-encoded an unchanged cover"


def test_an_undecodable_cover_falls_back_instead_of_failing(client):
    """A cover Pillow cannot read must still paint. The first version of this
    route logged through a name that did not exist in the module, so the
    fallback branch would have raised NameError and 500ed on exactly the
    images it was written to rescue."""
    r = client.get("/media/thumb/300/covers/broken.png")
    assert r.status_code == 200, "a bad image became an error instead of a cover"
    assert r.data == b"this is not a png"


def test_the_thumbnailer_cannot_read_outside_the_media_folder(client, tmp_path):
    """The first version of this guard only probed an undecodable `.txt`, which
    werkzeug's own `safe_join` already refuses — so deleting the resolve/
    relative_to check left the test passing. A *decodable image* one level up is
    the case the guard actually exists for: it would sail through every other
    layer and hand back a picture from outside the media folder."""
    outside = tmp_path / "private.png"
    Image.new("RGB", (60, 90), (9, 9, 9)).save(outside)
    for path in ("/media/thumb/300/../secret.txt",
                 "/media/thumb/300/..%2fsecret.txt",
                 "/media/thumb/300/../private.png",
                 "/media/thumb/300/..%2fprivate.png",
                 "/media/thumb/300/covers/../../private.png"):
        r = client.get(path)
        assert r.status_code in (301, 308, 404), f"{path} -> {r.status_code}"
        assert b"not yours" not in r.data
        assert not r.data.startswith(b"\x89PNG"), f"{path} served an image"
        assert b"WEBP" not in r.data[:16], f"{path} thumbnailed a file outside media/"


def test_a_half_written_thumbnail_is_never_served(client, tmp_path):
    """CONFIRMED by experiment in the 2026-08-16 review: the cache was written
    in place, so an interrupted encode left a truncated `.webp` behind with a
    *fresh* mtime — and the freshness test then trusted it forever. One cover on
    the Backlog wall stayed blank through every reload."""
    client.get("/media/thumb/300/covers/big.png")
    cached = tmp_path / "media" / ".thumbs" / "300" / "covers" / "big.webp"
    whole = cached.read_bytes()
    assert len(whole) > 200, "the fixture never produced a real thumbnail"
    cached.write_bytes(whole[:40])          # what a killed encode leaves behind
    os.utime(cached, None)                  # ...with a mtime newer than the source

    r = client.get("/media/thumb/300/covers/big.png")
    assert r.status_code == 200
    assert r.data != whole[:40], "served the truncated cache — the cover is blank forever"
    with Image.open(io.BytesIO(r.data)) as im:
        assert im.width <= 300              # a real picture, not 40 bytes of one


def test_an_interrupted_encode_leaves_no_cache_file(client, tmp_path, monkeypatch):
    """The other half: the write must be all-or-nothing, so a crash mid-encode
    cannot create the truncated file in the first place."""
    real_save = Image.Image.save

    def die(self, fp, *a, **k):
        real_save(self, fp, *a, **k)        # write some bytes...
        raise OSError("disk full")          # ...then fall over, as a kill would

    monkeypatch.setattr(Image.Image, "save", die)
    r = client.get("/media/thumb/300/covers/big.png")
    assert r.status_code == 200, "a failed encode must still paint the cover"
    cached = tmp_path / "media" / ".thumbs" / "300" / "covers" / "big.webp"
    assert not cached.exists(), f"left a {cached.stat().st_size}-byte corpse behind"


def test_the_requested_width_is_clamped(client):
    with Image.open(io.BytesIO(
            client.get("/media/thumb/99999/covers/big.png").data)) as im:
        assert im.width <= 640, f"unclamped resize to {im.width}px"
