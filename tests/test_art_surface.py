"""A per-place art choice lives on DISK, not as the artwork site's URL (V2-02).

`settings.game_art` used to store SteamGridDB's remote URL for "Only on this
page" / "big Home cards" / "small cards". Two things broke on that, and a real
settings file held one such entry (game 30):
  * `art-color.js` draws the picture into a canvas to pick the page's colour wash,
    and a cross-origin picture TAINTS the canvas — so no wash, ever;
  * offline the hero was simply blank.
The CSS rules (docs/web-ui.md) say /media art stays same-origin. So the choice
is downloaded into `media/` the way `applyArt` does it, and the settings keep
the local path; existing remote entries are moved over once, fail-soft.
"""
import pathlib

import pytest

from app import art_surface, config, db
from app.server import create_app


class _Resp:
    def __init__(self, data):
        self._d = data

    def raise_for_status(self):
        pass

    def iter_content(self, chunk_size=65536):
        yield self._d


PNG = b"\x89PNG\r\n\x1a\n"


def fetch_ok(url, timeout=30, stream=True):
    # the bytes name the URL they came from, behind a PNG signature: the media
    # cache only keeps a body that starts like a picture (MC-1)
    return _Resp(PNG + ("IMG:" + url).encode())


def fetch_down(url, timeout=30, stream=True):
    raise OSError("the artwork site is down")


def _settings(tmp_path, game_art):
    s = config.load_settings(tmp_path)
    s["game_art"] = game_art
    config.save_settings(tmp_path, s)


def _game_art(tmp_path):
    return config.load_settings(tmp_path)["game_art"]


# ------------------------------------------------------------------ choosing

def test_a_choice_is_downloaded_and_the_settings_keep_the_LOCAL_path(tmp_path):
    rel = art_surface.choose(tmp_path, 30, "hero",
                             "https://cdn2.steamgriddb.com/hero/abc.jpg", fetch=fetch_ok)
    assert rel == "backgrounds/30-hero.jpg"
    assert (tmp_path / "media" / rel).read_bytes() == PNG + b"IMG:https://cdn2.steamgriddb.com/hero/abc.jpg"
    # the settings hold the path under media/, never the URL
    assert _game_art(tmp_path) == {"30": {"hero": rel}}


def test_portrait_places_file_under_covers_and_each_place_has_its_own_file(tmp_path):
    a = art_surface.choose(tmp_path, 30, "card", "https://x/a.png", fetch=fetch_ok)
    b = art_surface.choose(tmp_path, 30, "hero", "https://x/b.png", fetch=fetch_ok)
    c = art_surface.choose(tmp_path, 30, "home", "https://x/c.png", fetch=fetch_ok)
    assert a == "covers/30-card.png"
    assert len({a, b, c}) == 3                      # a home pick never overwrites the hero
    assert _game_art(tmp_path)["30"] == {"card": a, "hero": b, "home": c}


def test_a_per_place_file_never_touches_the_games_own_art(tmp_path):
    """The metadata worker owns `<id>.<ext>` and a custom cover is `<id>-custom`;
    a per-place choice is a third file, so neither one's cleanup can eat it."""
    media = tmp_path / "media" / "backgrounds"
    media.mkdir(parents=True)
    (media / "30.jpg").write_bytes(b"worker's")
    (media / "30-custom.jpg").write_bytes(b"user custom")
    art_surface.choose(tmp_path, 30, "hero", "https://x/h.jpg", fetch=fetch_ok)
    assert (media / "30.jpg").read_bytes() == b"worker's"
    assert (media / "30-custom.jpg").read_bytes() == b"user custom"


def test_choosing_again_replaces_the_old_file_even_with_another_extension(tmp_path):
    art_surface.choose(tmp_path, 30, "hero", "https://x/old.jpg", fetch=fetch_ok)
    rel = art_surface.choose(tmp_path, 30, "hero", "https://x/new.png", fetch=fetch_ok)
    left = sorted(p.name for p in (tmp_path / "media" / "backgrounds").glob("30-hero.*"))
    assert left == ["30-hero.png"] and rel == "backgrounds/30-hero.png"


def test_a_failed_download_writes_nothing(tmp_path):
    assert art_surface.choose(tmp_path, 30, "hero", "https://x/h.jpg", fetch=fetch_down) is None
    assert _game_art(tmp_path) == {}                # no half-made entry, no URL kept


def test_the_extension_is_an_image_extension_whatever_the_url_says(tmp_path):
    rel = art_surface.choose(tmp_path, 30, "hero", "https://x/evil.html", fetch=fetch_ok)
    assert rel.endswith(".png")                     # never served back as a page
    rel = art_surface.choose(tmp_path, 31, "hero", "https://x/noext", fetch=fetch_ok)
    assert rel.endswith(".png")


# --------------------------------------------------------------- migrating

def test_existing_remote_choices_move_onto_disk(tmp_path):
    """A real settings shape: game 30 with a remote hero AND a remote home pick."""
    _settings(tmp_path, {"30": {"hero": "https://cdn2.steamgriddb.com/hero/bd8a.jpg",
                                "home": "https://cdn2.steamgriddb.com/hero/acdd.jpg"}})
    out = art_surface.localize_remote(tmp_path, fetch=fetch_ok)
    assert out["localized"] == 2 and out["failed"] == 0
    entry = _game_art(tmp_path)["30"]
    assert entry == {"hero": "backgrounds/30-hero.jpg", "home": "backgrounds/30-home.jpg"}
    assert out["game_art"] == _game_art(tmp_path)
    for rel in entry.values():
        assert (tmp_path / "media" / rel).is_file()


def test_migration_is_fail_soft_per_entry_and_keeps_what_it_could_not_fetch(tmp_path):
    remote_a, remote_b = "https://x/a.jpg", "https://x/b.jpg"
    _settings(tmp_path, {"1": {"hero": remote_a}, "2": {"hero": remote_b}})

    def flaky(url, timeout=30, stream=True):
        if url == remote_a:
            raise OSError("down")
        return _Resp(PNG + b"ok")
    out = art_surface.localize_remote(tmp_path, fetch=flaky)
    assert (out["localized"], out["failed"]) == (1, 1)
    art = _game_art(tmp_path)
    assert art["1"]["hero"] == remote_a             # still works while the user is online
    assert art["2"]["hero"] == "backgrounds/2-hero.jpg"


def test_migration_leaves_local_choices_alone_and_does_not_fetch_for_them(tmp_path):
    _settings(tmp_path, {"1": {"hero": "backgrounds/1-hero.jpg"}})
    called = []

    def spy(url, timeout=30, stream=True):
        called.append(url)
        return _Resp(b"x")
    out = art_surface.localize_remote(tmp_path, fetch=spy)
    assert called == [] and out["localized"] == 0 and out["failed"] == 0
    assert _game_art(tmp_path) == {"1": {"hero": "backgrounds/1-hero.jpg"}}


def test_migration_never_overwrites_a_choice_the_user_made_meanwhile(tmp_path):
    """The download takes seconds; if the user picks something else for that place
    in the meantime, the newer pick wins."""
    old = "https://x/old.jpg"
    _settings(tmp_path, {"1": {"hero": old}})

    def slow(url, timeout=30, stream=True):
        art_surface.choose(tmp_path, 1, "hero", "https://x/newer.png", fetch=fetch_ok)
        return _Resp(b"old bytes")
    art_surface.localize_remote(tmp_path, fetch=slow)
    assert _game_art(tmp_path)["1"]["hero"] == "backgrounds/1-hero.png"


# ------------------------------------------------------------------- routes

@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    conn.execute("INSERT INTO games (title, sort_title, provider, provider_game_id,"
                 " added_at, updated_at) VALUES ('Art Game', 'art game', 'manual', 'x',"
                 " '2026-01-01', '2026-01-01')")
    conn.commit()
    gid = conn.execute("SELECT id FROM games").fetchone()[0]
    conn.close()
    return app.test_client(), gid, tmp_path


def test_route_validates_its_input(client):
    c, gid, _ = client
    assert c.post(f"/api/games/{gid}/art-surface",
                  json={"surface": "nope", "url": "https://x/a.jpg"}).status_code == 400
    assert c.post(f"/api/games/{gid}/art-surface",
                  json={"surface": "hero", "url": "ftp://x/a.jpg"}).status_code == 400
    assert c.post("/api/games/9999/art-surface",
                  json={"surface": "hero", "url": "https://x/a.jpg"}).status_code == 404


def test_route_downloads_and_records_the_local_path(client, monkeypatch):
    c, gid, data = client
    from app.metadata import media_cache

    def fake_download(data_dir, rel, url, fetch=None):
        dest = pathlib.Path(data_dir) / "media" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x")
        return rel
    monkeypatch.setattr(media_cache, "download_single", fake_download)
    res = c.post(f"/api/games/{gid}/art-surface",
                 json={"surface": "home", "url": "https://x/a.webp"})
    assert res.status_code == 200
    assert res.get_json() == {"path": f"backgrounds/{gid}-home.webp"}
    assert _game_art(data) == {str(gid): {"home": f"backgrounds/{gid}-home.webp"}}


def test_route_reports_a_failed_download(client, monkeypatch):
    c, gid, data = client
    from app.metadata import media_cache
    monkeypatch.setattr(media_cache, "download_single", lambda *a, **k: None)
    res = c.post(f"/api/games/{gid}/art-surface",
                 json={"surface": "hero", "url": "https://x/a.jpg"})
    assert res.status_code == 502 and res.get_json()["error"]
    assert _game_art(data) == {}


def test_localize_route_migrates_and_answers_with_the_new_map(client, monkeypatch):
    c, gid, data = client
    from app.metadata import media_cache
    _settings(data, {str(gid): {"hero": "https://x/remote.jpg"}})

    def fake_download(data_dir, rel, url, fetch=None):
        dest = pathlib.Path(data_dir) / "media" / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(b"x")
        return rel
    monkeypatch.setattr(media_cache, "download_single", fake_download)
    body = c.post("/api/art/localize").get_json()
    assert body["localized"] == 1
    assert body["game_art"] == {str(gid): {"hero": f"backgrounds/{gid}-hero.jpg"}}
    assert c.post("/api/art/localize").get_json()["localized"] == 0    # idempotent
