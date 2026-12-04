from app.metadata.media_cache import download_media

# The cache only keeps (and only reuses) a file that starts like a picture, so
# the fake bodies do. "COVER" and "OLD" were fine while reuse was `exists()`.
PNG = b"\x89PNG\r\n\x1a\n"


def fake_fetch_factory(payloads):
    def fake_fetch(url, timeout=None, stream=True):
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def iter_content(self, chunk_size):
                yield payloads.get(url, PNG + b"IMG")
        return R()
    return fake_fetch


def test_download_media_writes_files_and_returns_rel_paths(tmp_path):
    fetch = fake_fetch_factory({"https://x/c.png": PNG + b"COVER"})
    rel = download_media(tmp_path, 7, {
        "cover": "https://x/c.png", "hero": "https://x/h.png",
        "logo": "https://x/l.png", "icon": None,
    }, screenshot_urls=["https://x/s1.jpg", "https://x/s2.jpg"], fetch=fetch)
    assert rel["cover_path"] == "covers/7.png"
    assert (tmp_path / "media" / "covers" / "7.png").read_bytes() == PNG + b"COVER"
    assert rel["background_path"] == "backgrounds/7.png"
    assert rel["logo_path"] == "logos/7.png"
    assert rel["icon_path"] is None
    assert rel["screenshots"] == ["screenshots/7/1.jpg", "screenshots/7/2.jpg"]
    # art_status reports what the fetch queue shows (all freshly downloaded here)
    assert rel["art_status"]["cover"] == "new"
    assert rel["art_status"]["hero"] == "new"
    assert rel["art_status"]["screenshots"] == {"new": 2, "reused": 0}


def test_download_media_skips_files_already_on_disk(tmp_path):
    # pre-create the cover; the fetcher must NOT be called for it
    (tmp_path / "media" / "covers").mkdir(parents=True)
    (tmp_path / "media" / "covers" / "7.png").write_bytes(PNG + b"OLD")
    calls = []

    def fetch(url, timeout=None, stream=True):
        calls.append(url)
        class R:
            status_code = 200
            def raise_for_status(self): pass
            def iter_content(self, chunk_size): yield PNG + b"NEW"
        return R()

    rel = download_media(tmp_path, 7, {"cover": "https://x/c.png",
        "hero": "https://x/h.png", "logo": None, "icon": None},
        screenshot_urls=[], fetch=fetch)
    assert rel["cover_path"] == "covers/7.png"               # reused
    assert (tmp_path / "media" / "covers" / "7.png").read_bytes() == PNG + b"OLD"  # not overwritten
    assert "https://x/c.png" not in calls                    # skipped the existing one
    assert "https://x/h.png" in calls                        # but fetched the missing one
    assert rel["art_status"]["cover"] == "reused"            # already had it
    assert rel["art_status"]["hero"] == "new"                # downloaded


def test_download_media_survives_a_failed_url(tmp_path):
    def broken_fetch(url, timeout=None, stream=True):
        raise OSError("network down")
    rel = download_media(tmp_path, 7, {"cover": "https://x/c.png", "hero": None,
                                       "logo": None, "icon": None},
                         screenshot_urls=[], fetch=broken_fetch)
    assert rel["cover_path"] is None
