"""The metadata audit (2026-11): what the media cache trusts, and what it keeps.

Every test hands `download_media` a fake `fetch`; none touches the network.
"""
import os
import time

import pytest

from app.metadata import media_cache
from app.metadata.media_cache import (download_media, download_single,
                                      forget_game_art, looks_like_image,
                                      sweep_stray_tmp)

PNG = b"\x89PNG\r\n\x1a\n" + b"pixels"
JPG = b"\xff\xd8\xff\xe0" + b"pixels"
HTML = b"<html><body>Just a moment...</body></html>"

IGDB_COVER = "https://images.igdb.com/igdb/image/upload/t_cover_big_2x/co1abc.jpg"
SGDB_COVER_PNG = "https://cdn2.steamgriddb.com/grid/abc.png"
SGDB_COVER_JPG = "https://cdn2.steamgriddb.com/grid/abc.jpg"
IGDB_HERO = "https://images.igdb.com/igdb/image/upload/t_1080p/ar1.jpg"
SGDB_HERO_JPG = "https://cdn2.steamgriddb.com/hero/abc.jpg"


def _fetch(body, calls=None):
    def fetch(url, timeout=None, stream=True):
        if calls is not None:
            calls.append(url)

        class R:
            status_code = 200

            def raise_for_status(self):
                pass

            def iter_content(self, chunk_size):
                yield body
        return R()
    return fetch


def _put(tmp_path, rel, data):
    p = tmp_path / "media" / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)
    return p


# ------------------------------------------------ MC-1: trust a file only if it is a picture

def test_looks_like_image_knows_the_formats_art_comes_in():
    for data in (PNG, JPG, b"GIF89a....", b"GIF87a....", b"BM\x00\x00\x00\x00",
                 b"RIFF\x24\x00\x00\x00WEBPVP8 ", b"\x00\x00\x01\x00\x01\x00",
                 b"\x00\x00\x00\x1cftypavif\x00\x00"):
        assert looks_like_image(data), data[:12]
    for data in (b"", HTML, b"<!DOCTYPE html>", b"{\"error\": \"rate limited\"}",
                 b"Just a moment...", b"\x00\x00\x00\x00"):
        assert not looks_like_image(data), data[:12]


def test_an_empty_file_on_disk_is_not_reused(tmp_path):
    """Reuse was `dest.exists()` alone, so a 0-byte file — a download killed
    between create and write, a disk that filled — was "already there" for ever
    and the cover was blank for good."""
    _put(tmp_path, "covers/7.png", b"")
    calls = []
    rel = download_media(tmp_path, 7, {"cover": SGDB_COVER_PNG}, [],
                         fetch=_fetch(PNG, calls))
    assert calls == [SGDB_COVER_PNG], "it must be fetched again"
    assert rel["cover_path"] == "covers/7.png" and rel["art_status"]["cover"] == "new"
    assert (tmp_path / "media" / "covers" / "7.png").read_bytes() == PNG


def test_a_challenge_page_on_disk_is_replaced_not_reused(tmp_path):
    _put(tmp_path, "covers/7.png", HTML)
    rel = download_media(tmp_path, 7, {"cover": SGDB_COVER_PNG}, [], fetch=_fetch(PNG))
    assert rel["art_status"]["cover"] == "new"
    assert (tmp_path / "media" / "covers" / "7.png").read_bytes() == PNG


def test_a_200_with_an_html_body_is_never_written(tmp_path):
    """A CDN or a proxy that answers 200 with "Just a moment..." used to be saved
    as `7.png` and reused for ever. Now it is a failed download: nothing on
    disk, nothing recorded, and a later fetch tries again."""
    rel = download_media(tmp_path, 7, {"cover": SGDB_COVER_PNG}, ["https://x/s1.jpg"],
                         fetch=_fetch(HTML))
    assert rel["cover_path"] is None and rel["screenshots"] == []
    assert "cover" not in rel["art_status"]
    media = tmp_path / "media"
    assert not media.exists() or not [p for p in media.rglob("*") if p.is_file()]
    again = download_media(tmp_path, 7, {"cover": SGDB_COVER_PNG}, [], fetch=_fetch(PNG))
    assert again["cover_path"] == "covers/7.png"


def test_a_picture_that_is_really_a_picture_is_kept_and_reused(tmp_path):
    calls = []
    download_media(tmp_path, 7, {"cover": SGDB_COVER_PNG}, [], fetch=_fetch(PNG, calls))
    rel = download_media(tmp_path, 7, {"cover": SGDB_COVER_PNG}, [], fetch=_fetch(PNG, calls))
    assert calls == [SGDB_COVER_PNG], "a good file is reused, not fetched again"
    assert rel["art_status"]["cover"] == "reused"


def test_a_broken_screenshot_is_replaced_and_a_html_one_is_refused(tmp_path):
    _put(tmp_path, "screenshots/7/1.jpg", b"")
    rel = download_media(tmp_path, 7, {}, ["https://x/s1.jpg", "https://x/s2.jpg"],
                         fetch=_fetch(JPG))
    assert rel["screenshots"] == ["screenshots/7/1.jpg", "screenshots/7/2.jpg"]
    assert rel["art_status"]["screenshots"] == {"new": 2, "reused": 0}
    refused = download_media(tmp_path, 8, {}, ["https://x/s1.jpg"], fetch=_fetch(HTML))
    assert refused["screenshots"] == []


def test_download_single_refuses_a_page_that_is_not_a_picture(tmp_path):
    """A user's own chosen cover goes through here; "Just a moment..." must not
    become it."""
    assert download_single(tmp_path, "covers/7-custom.png", "https://x/c.png",
                           fetch=_fetch(HTML)) is None
    assert not (tmp_path / "media" / "covers" / "7-custom.png").exists()
    assert download_single(tmp_path, "covers/7-custom.png", "https://x/c.png",
                           fetch=_fetch(PNG)) == "covers/7-custom.png"


# ------------------------------------------------- MC-2: whose picture is it

@pytest.mark.parametrize("kind,folder,igdb,sgdb", [
    ("cover", "covers", IGDB_COVER, SGDB_COVER_JPG),
    ("hero", "backgrounds", IGDB_HERO, SGDB_HERO_JPG)])
def test_igdb_fallback_art_is_kept_under_its_own_name(tmp_path, kind, folder, igdb, sgdb):
    rel = download_media(tmp_path, 7, {kind: igdb}, [], fetch=_fetch(JPG))
    key = {"cover": "cover_path", "hero": "background_path"}[kind]
    assert rel[key] == f"{folder}/7.igdb.jpg"
    assert (tmp_path / "media" / folder / "7.igdb.jpg").exists()


@pytest.mark.parametrize("kind,folder,igdb,sgdb", [
    ("cover", "covers", IGDB_COVER, SGDB_COVER_JPG),
    ("hero", "backgrounds", IGDB_HERO, SGDB_HERO_JPG)])
def test_a_later_steamgriddb_picture_replaces_the_fallback_even_with_the_same_extension(
        tmp_path, kind, folder, igdb, sgdb):
    """The fallback IGDB art was written as `<id>.jpg` — the same name SGDB's own
    `.jpg` would get — so during an SGDB outage the fallback was "already there"
    and the real artwork never replaced it."""
    download_media(tmp_path, 7, {kind: igdb}, [], fetch=_fetch(JPG))
    calls = []
    rel = download_media(tmp_path, 7, {kind: sgdb}, [], fetch=_fetch(PNG, calls))
    key = {"cover": "cover_path", "hero": "background_path"}[kind]
    assert calls == [sgdb], "SteamGridDB's picture must be fetched"
    assert rel[key] == f"{folder}/7.jpg" and rel["art_status"][kind] == "new"
    assert (tmp_path / "media" / folder / "7.jpg").read_bytes() == PNG
    assert not (tmp_path / "media" / folder / "7.igdb.jpg").exists(), (
        "and the fallback it supersedes is removed")


def test_an_sgdb_outage_cannot_downgrade_art_the_user_already_has(tmp_path):
    """A re-fetch during a SteamGridDB outage offers only the IGDB fallback. The
    fallback arrives with its own extension, so the old code saw no file by that
    name, downloaded it, and then DELETED the better `7.png` beside it ("a
    provider that switches jpg->png leaves the old file behind"). Run over a
    whole library by "Re-fetch everything", that downgrades every cover."""
    _put(tmp_path, "covers/7.png", PNG)
    calls = []
    rel = download_media(tmp_path, 7, {"cover": IGDB_COVER}, [], fetch=_fetch(JPG, calls))
    assert calls == [], "nothing is fetched: a better picture is already here"
    assert rel["cover_path"] == "covers/7.png" and rel["art_status"]["cover"] == "reused"
    assert (tmp_path / "media" / "covers" / "7.png").read_bytes() == PNG


def test_a_fallback_already_on_disk_is_reused(tmp_path):
    download_media(tmp_path, 7, {"cover": IGDB_COVER}, [], fetch=_fetch(JPG))
    calls = []
    rel = download_media(tmp_path, 7, {"cover": IGDB_COVER}, [], fetch=_fetch(JPG, calls))
    assert calls == [] and rel["art_status"]["cover"] == "reused"
    assert rel["cover_path"] == "covers/7.igdb.jpg"


def test_art_from_before_this_change_is_reused_as_it_always_was(tmp_path):
    """No record exists of where an old `<id>.jpg` came from, so it is trusted
    the way it always was."""
    _put(tmp_path, "covers/7.jpg", JPG)
    calls = []
    rel = download_media(tmp_path, 7, {"cover": SGDB_COVER_JPG}, [], fetch=_fetch(PNG, calls))
    assert calls == [] and rel["cover_path"] == "covers/7.jpg"


def test_forget_game_art_takes_the_fallback_file_too(tmp_path):
    download_media(tmp_path, 7, {"cover": IGDB_COVER}, [], fetch=_fetch(JPG))
    assert forget_game_art(tmp_path, 7) == 1
    assert not (tmp_path / "media" / "covers" / "7.igdb.jpg").exists()


# ------------------------------------------- MC-2: strays from a killed download

def _stray(tmp_path, rel, age_secs):
    p = _put(tmp_path, rel, b"half a picture")
    then = time.time() - age_secs
    os.utime(p, (then, then))
    return p


def test_a_stray_temp_file_older_than_a_day_is_swept(tmp_path):
    """`atomic.write_bytes` writes `<name>.<random>.tmp` beside the target and
    renames it. Kill the process between the two and the temp stays — nothing
    ever looked for it again."""
    old = _stray(tmp_path, "covers/7.png.k3j2x9.tmp", 2 * 86400)
    deep = _stray(tmp_path, "screenshots/7/1.jpg.zz8.tmp", 3 * 86400)
    young = _stray(tmp_path, "covers/8.png.abc.tmp", 60)       # a write in progress
    keep = _put(tmp_path, "covers/9.png", PNG)
    assert sweep_stray_tmp(tmp_path) == 2
    assert not old.exists() and not deep.exists()
    assert young.exists(), "a live download's temp file is not a stray"
    assert keep.exists(), "and a real picture is never touched"


def test_sweeping_a_folder_that_does_not_exist_is_a_non_event(tmp_path):
    assert sweep_stray_tmp(tmp_path / "nowhere") == 0


def test_downloading_sweeps_strays_at_most_once_an_hour(tmp_path, monkeypatch):
    monkeypatch.setattr(media_cache, "_last_sweep", 0.0)
    # another game's strays: the extension-switch cleanup in `download_media`
    # only ever touches files with THIS game's id, so only the sweep can take them
    old = _stray(tmp_path, "covers/99.png.k3j2x9.tmp", 2 * 86400)
    download_media(tmp_path, 7, {"cover": SGDB_COVER_PNG}, [], fetch=_fetch(PNG))
    assert not old.exists()
    again = _stray(tmp_path, "covers/99.png.second.tmp", 2 * 86400)
    download_media(tmp_path, 7, {"cover": SGDB_COVER_PNG}, [], fetch=_fetch(PNG))
    assert again.exists(), "the sweep is due once an hour, not on every job"
