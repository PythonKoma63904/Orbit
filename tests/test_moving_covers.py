"""Moving covers — the server half: what is fetched, what is
kept, what is remembered.

The switch is a toggle the user turns on in Settings, because its performance
and file size cost something. So the switch starts OFF, and with it on a
cover's animated version is fetched LAZILY — the first time the user points at that
cover — never in bulk. Anything over 4 MB is skipped (SteamGridDB has 42 MB
ones), what was fetched lives in an on-disk cache with a total cap and
least-recently-used eviction, and "this game has no moving cover" is
remembered so the next hover asks nobody. A FAILED call is never remembered as
"none" (a helper whose result is remembered gets a raising mode) —
`SGDBClient._query` swallows every failure as `[]`, which is right for the
optional art of a metadata fetch and exactly wrong for an answer kept a month.

Everything network-shaped is injected; nothing here reaches SteamGridDB.
"""
import json
import os
import threading
import time
from pathlib import Path

import pytest
import requests

from app import moving_covers as mc
from app.metadata.sgdb import SGDBClient, SGDBUnavailable

WEBP = b"RIFF\x00\x00\x00\x00WEBPVP8X" + b"\x00" * 64
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 64


# ---- fakes -------------------------------------------------------------------

class FakeSGDB:
    """`animated_grids` as SteamGridDB would answer it, counted."""

    def __init__(self, grids=None, fail=False):
        self.grids = grids or []
        self.fail = fail
        self.calls = 0

    def animated_grids(self, sgdb_id):
        self.calls += 1
        if self.fail:
            raise SGDBUnavailable("503")
        return list(self.grids)


class FakeCDN:
    """`requests.get` for the art CDN: url -> (status, body, headers)."""

    def __init__(self, files):
        self.files = files
        self.calls = []
        self.read = []           # urls whose BODY was iterated

    def __call__(self, url, headers=None, stream=False, timeout=None):
        self.calls.append((url, dict(headers or {})))
        entry = self.files[url]
        if isinstance(entry, Exception):
            raise entry
        status, body, hdrs = entry
        cdn = self

        class R:
            status_code = status
            headers = hdrs

            def iter_content(self, chunk_size=65536):
                cdn.read.append(url)
                for i in range(0, len(body), chunk_size):
                    yield body[i:i + chunk_size]

            def close(self):
                pass
        return R()


def _grid(url, mime="image/webp"):
    return {"url": url, "mime": mime}


def _game(gid=7, sgdb_id=1226, cover="covers/7.png"):
    return {"id": gid, "sgdb_id": sgdb_id, "cover_path": cover, "title": "T"}


def _covers(tmp_path, cdn, **kw):
    return mc.MovingCovers(tmp_path, get=cdn, **kw)


# ---- the switch ---------------------------------------------------------------

def test_moving_covers_start_off():
    from app import config
    assert config.DEFAULT_SETTINGS["display"]["moving_covers"] is False


def test_a_settings_file_from_before_the_switch_reads_as_off(tmp_path):
    from app import config
    old = {**config.DEFAULT_SETTINGS, "onboarded": True,
           "display": {k: v for k, v in config.DEFAULT_SETTINGS["display"].items()
                       if k != "moving_covers"}}
    (tmp_path / "settings.json").write_text(json.dumps(old), encoding="utf-8")
    config.forget_cached_settings()
    assert config.load_settings(tmp_path)["display"]["moving_covers"] is False


def test_put_the_looks_back_switches_them_off_again():
    """It is how orbit draws the user's covers — the Appearance reset owns it."""
    looks = (Path(__file__).resolve().parent.parent / "app" / "web" / "js"
             / "looks.js").read_text(encoding="utf-8")
    reset = looks.split("export const RESET_KEYS", 1)[1].split("];", 1)[0]
    assert '"moving_covers"' in reset


# ---- the SteamGridDB call -----------------------------------------------------

def _sgdb_get(status=200, body=None, exc=None, seen=None):
    def get(url, headers=None, params=None, timeout=None):
        if seen is not None:
            seen.append((url, params))
        if exc:
            raise exc

        class R:
            status_code = status

            def json(self):
                if body is None:
                    raise ValueError("an HTML error page")
                return body
        return R()
    return get


def test_the_animated_grids_asked_for_are_portrait_safe_and_typed():
    seen = []
    client = SGDBClient("k", get=_sgdb_get(body={"success": True, "data": [
        {"url": "https://cdn/a.webp", "mime": "image/webp", "thumb": "x.webm"},
        {"url": "https://cdn/b.png", "mime": "image/png"}]}, seen=seen))
    assert client.animated_grids(1226) == [
        {"url": "https://cdn/a.webp", "mime": "image/webp"},
        {"url": "https://cdn/b.png", "mime": "image/png"}]
    url, params = seen[0]
    assert url.endswith("/grids/game/1226")
    # animated, the 600x900 portrait the still covers are, and nothing that
    # flashes (a cover that plays under the pointer must never be a seizure risk)
    assert params["types"] == "animated"
    assert params["dimensions"] == "600x900"
    assert params["epilepsy"] == "false"
    assert params["nsfw"] == "false"


def test_an_empty_answer_is_an_answer():
    client = SGDBClient("k", get=_sgdb_get(body={"success": True, "data": []}))
    assert client.animated_grids(1) == []
    client = SGDBClient("k", get=_sgdb_get(status=404, body={"success": False}))
    assert client.animated_grids(1) == []


@pytest.mark.parametrize("kw", [
    {"exc": requests.ConnectionError("dns")},
    {"exc": requests.Timeout("slow")},
    {"status": 429, "body": {"success": False}},
    {"status": 500},
    {"status": 401, "body": {"success": False}},
    {"status": 200, "body": None},                  # HTML on a 200
    {"status": 200, "body": {"success": False}},
    {"status": 200, "body": {"success": True, "data": {"id": 1}}},  # wrong shape
])
def test_a_failed_call_raises_instead_of_reading_as_none(kw):
    client = SGDBClient("k", get=_sgdb_get(**kw))
    with pytest.raises(SGDBUnavailable):
        client.animated_grids(1)


def test_the_metadata_fetch_still_never_raises():
    """The strict mode is opt-in: the optional art of a metadata job keeps
    swallowing every failure."""
    client = SGDBClient("k", get=_sgdb_get(status=503))
    assert client.grids(1) == [] and client.game_id_by_steam_appid("1") is None


# ---- what is fetched ------------------------------------------------------------

def test_webp_is_preferred_and_saved_under_the_game_id(tmp_path):
    cdn = FakeCDN({"https://cdn/a.png": (200, PNG, {}),
                   "https://cdn/b.webp": (200, WEBP, {})})
    sgdb = FakeSGDB([_grid("https://cdn/a.png", "image/png"),
                     _grid("https://cdn/b.webp")])
    out = _covers(tmp_path, cdn).answer(_game(), lambda: sgdb)
    assert out["url"].startswith("/media/.moving/7.webp")
    assert (tmp_path / "media" / ".moving" / "7.webp").read_bytes() == WEBP
    assert [u for u, _ in cdn.calls] == ["https://cdn/b.webp"]


def test_the_cdn_is_asked_like_a_browser(tmp_path):
    cdn = FakeCDN({"https://cdn/b.webp": (200, WEBP, {})})
    _covers(tmp_path, cdn).answer(_game(), lambda: FakeSGDB([_grid("https://cdn/b.webp")]))
    ua = cdn.calls[0][1].get("User-Agent", "")
    assert ua.startswith("Mozilla/5.0") and "python-requests" not in ua


def test_a_file_over_the_limit_is_skipped_by_its_length_without_reading_it(tmp_path):
    big = str(mc.MAX_BYTES + 1)
    cdn = FakeCDN({"https://cdn/huge.webp": (200, WEBP, {"Content-Length": big}),
                   "https://cdn/ok.webp": (200, WEBP, {"Content-Length": str(len(WEBP))})})
    sgdb = FakeSGDB([_grid("https://cdn/huge.webp"), _grid("https://cdn/ok.webp")])
    out = _covers(tmp_path, cdn).answer(_game(), lambda: sgdb)
    assert out["url"]
    assert "https://cdn/huge.webp" not in cdn.read, "a 42 MB cover was downloaded to be skipped"


def test_a_file_with_no_length_stops_being_read_at_the_limit(tmp_path):
    body = WEBP + b"\x00" * (300)
    cdn = FakeCDN({"https://cdn/huge.webp": (200, body, {})})
    covers = _covers(tmp_path, cdn, max_bytes=len(WEBP))
    out = covers.answer(_game(), lambda: FakeSGDB([_grid("https://cdn/huge.webp")]))
    assert out == {"url": None, "why": "none"}
    assert not list((tmp_path / "media" / ".moving").glob("7.*"))


def test_only_the_first_few_candidates_are_tried(tmp_path):
    urls = [f"https://cdn/{i}.webp" for i in range(10)]
    cdn = FakeCDN({u: (200, WEBP, {"Content-Length": str(mc.MAX_BYTES + 1)}) for u in urls})
    _covers(tmp_path, cdn).answer(_game(), lambda: FakeSGDB([_grid(u) for u in urls]))
    assert len(cdn.calls) == mc.CANDIDATES


# ---- what is remembered -----------------------------------------------------------

def test_none_available_is_remembered_and_asks_nobody_next_time(tmp_path):
    sgdb = FakeSGDB([])
    covers = _covers(tmp_path, FakeCDN({}))
    assert covers.answer(_game(), lambda: sgdb) == {"url": None, "why": "none"}
    assert covers.answer(_game(), lambda: sgdb) == {"url": None, "why": "none"}
    assert sgdb.calls == 1
    # ...across a restart too
    again = _covers(tmp_path, FakeCDN({}))
    assert again.answer(_game(), lambda: sgdb) == {"url": None, "why": "none"}
    assert sgdb.calls == 1


def test_all_too_big_is_remembered_as_none(tmp_path):
    cdn = FakeCDN({"https://cdn/a.webp": (200, WEBP, {"Content-Length": str(mc.MAX_BYTES + 1)})})
    sgdb = FakeSGDB([_grid("https://cdn/a.webp")])
    covers = _covers(tmp_path, cdn)
    assert covers.answer(_game(), lambda: sgdb)["why"] == "none"
    covers.answer(_game(), lambda: sgdb)
    assert sgdb.calls == 1


def test_none_is_forgotten_after_a_while(tmp_path):
    """SteamGridDB's community keeps uploading; a month-old "none" is re-asked."""
    clock = [1_000_000.0]
    sgdb = FakeSGDB([])
    covers = _covers(tmp_path, FakeCDN({}), now=lambda: clock[0])
    covers.answer(_game(), lambda: sgdb)
    clock[0] += mc.NONE_TTL_SECS + 1
    covers.answer(_game(), lambda: sgdb)
    assert sgdb.calls == 2


def test_none_belongs_to_the_steamgriddb_game_so_fix_match_asks_again(tmp_path):
    sgdb = FakeSGDB([])
    covers = _covers(tmp_path, FakeCDN({}))
    covers.answer(_game(sgdb_id=1), lambda: sgdb)
    covers.answer(_game(sgdb_id=2), lambda: sgdb)
    assert sgdb.calls == 2


@pytest.mark.parametrize("cdn_entry", [
    requests.ConnectionError("offline"),
    (503, b"busy", {}),
    (403, b"blocked", {}),
    (200, b"<html>Just a moment...</html>", {}),   # a challenge page on a 200
])
def test_a_failed_download_is_never_remembered_as_none(tmp_path, cdn_entry):
    cdn = FakeCDN({"https://cdn/a.webp": cdn_entry})
    sgdb = FakeSGDB([_grid("https://cdn/a.webp")])
    covers = _covers(tmp_path, cdn)
    assert covers.answer(_game(), lambda: sgdb) == {"url": None, "why": "retry"}
    assert covers.answer(_game(), lambda: sgdb) == {"url": None, "why": "retry"}
    assert sgdb.calls == 2, "a failure was remembered as an answer"
    assert not list((tmp_path / "media" / ".moving").glob("7.*"))


def test_steamgriddb_down_is_never_remembered_as_none(tmp_path):
    sgdb = FakeSGDB(fail=True)
    covers = _covers(tmp_path, FakeCDN({}))
    assert covers.answer(_game(), lambda: sgdb) == {"url": None, "why": "retry"}
    covers.answer(_game(), lambda: sgdb)
    assert sgdb.calls == 2


def test_no_key_asks_nobody_and_remembers_nothing(tmp_path):
    covers = _covers(tmp_path, FakeCDN({}))
    assert covers.answer(_game(), lambda: None) == {"url": None, "why": "nokey"}
    sgdb = FakeSGDB([])
    covers.answer(_game(), lambda: sgdb)
    assert sgdb.calls == 1


def test_a_game_steamgriddb_does_not_know_is_none_without_a_call(tmp_path):
    sgdb = FakeSGDB([])
    out = _covers(tmp_path, FakeCDN({})).answer(_game(sgdb_id=None), lambda: sgdb)
    assert out == {"url": None, "why": "none"} and sgdb.calls == 0


@pytest.mark.parametrize("cover, game_art", [
    ("covers/7-custom.png", {}),                       # "Everywhere" pick
    ("covers/7.png", {"7": {"cover": "covers/7-cover.png"}}),   # the wall only
    ("covers/7.png", {"7": {"card": "covers/7-card.png"}}),     # Home's small card
])
def test_a_cover_the_user_picked_never_moves(tmp_path, cover, game_art):
    """A picture the user picked is the user's edit: a SteamGridDB animation on
    hover would swap the chosen picture for somebody else's (a scan must never
    become a second editor)."""
    sgdb = FakeSGDB([_grid("https://cdn/a.webp")])
    out = _covers(tmp_path, FakeCDN({})).answer(
        _game(cover=cover), lambda: sgdb, game_art=game_art)
    assert out == {"url": None, "why": "none"} and sgdb.calls == 0


# ---- the cache ----------------------------------------------------------------------

def test_a_cached_cover_asks_nobody_and_counts_as_used(tmp_path):
    cdn = FakeCDN({"https://cdn/a.webp": (200, WEBP, {})})
    sgdb = FakeSGDB([_grid("https://cdn/a.webp")])
    covers = _covers(tmp_path, cdn)
    first = covers.answer(_game(), lambda: sgdb)
    f = tmp_path / "media" / ".moving" / "7.webp"
    os.utime(f, (1, 1))
    assert covers.answer(_game(), lambda: sgdb) == first
    assert sgdb.calls == 1 and len(cdn.calls) == 1
    assert f.stat().st_mtime > 1000, "a hit did not count as a use (LRU)"


def test_the_cache_keeps_under_its_cap_by_forgetting_the_least_recently_used(tmp_path):
    files = {f"https://cdn/{g}.webp": (200, WEBP + bytes([g]) * 100, {}) for g in range(1, 5)}
    cdn = FakeCDN(files)
    size = len(WEBP) + 100
    covers = _covers(tmp_path, cdn, cap=size * 3)
    folder = tmp_path / "media" / ".moving"
    for g in (1, 2, 3):
        covers.answer(_game(gid=g, sgdb_id=g),
                      lambda g=g: FakeSGDB([_grid(f"https://cdn/{g}.webp")]))
        os.utime(folder / f"{g}.webp", (100 + g, 100 + g))
    # game 1 is used again, so game 2 is now the least recently used
    covers.answer(_game(gid=1, sgdb_id=1), lambda: FakeSGDB([]))
    covers.answer(_game(gid=4, sgdb_id=4), lambda: FakeSGDB([_grid("https://cdn/4.webp")]))
    assert sorted(p.name for p in folder.glob("*.webp")) == ["1.webp", "3.webp", "4.webp"]


def test_the_cap_and_the_limit_are_what_the_settings_hint_says():
    """Settings states the cost in numbers, so the user can judge it. The hint
    quotes the limit and the cap; change them together."""
    js = (Path(__file__).resolve().parent.parent / "app" / "web" / "js" / "views"
          / "settings.js").read_text(encoding="utf-8")
    hint = js.split("const MOVING_COVERS_HINT", 1)[1].split("`;", 1)[0]
    hint = " ".join(hint.split())
    assert f"up to {mc.MAX_BYTES // 2**20} MB" in hint
    assert f"up to {mc.CACHE_CAP_BYTES // 2**20} MB" in hint


def test_one_download_at_a_time(tmp_path):
    """Each fetch holds a server thread for a few seconds; a sweep of the
    pointer across the wall must not hold all of them."""
    gate, inside = threading.Event(), threading.Event()

    class SlowSGDB(FakeSGDB):
        def animated_grids(self, sgdb_id):
            inside.set()
            gate.wait(5)
            return super().animated_grids(sgdb_id)

    cdn = FakeCDN({"https://cdn/a.webp": (200, WEBP, {})})
    covers = _covers(tmp_path, cdn)
    slow = SlowSGDB([_grid("https://cdn/a.webp")])
    t = threading.Thread(target=covers.answer, args=(_game(gid=1, sgdb_id=1), lambda: slow))
    t.start()
    assert inside.wait(5)
    other = FakeSGDB([])
    assert covers.answer(_game(gid=2, sgdb_id=2), lambda: other) == {"url": None, "why": "retry"}
    assert other.calls == 0
    gate.set()
    t.join(5)


def test_while_chores_wait_only_the_cache_answers(tmp_path):
    sgdb = FakeSGDB([_grid("https://cdn/a.webp")])
    covers = _covers(tmp_path, FakeCDN({"https://cdn/a.webp": (200, WEBP, {})}))
    assert covers.answer(_game(), lambda: sgdb, may_fetch=False) == {"url": None, "why": "retry"}
    assert sgdb.calls == 0
    covers.answer(_game(), lambda: sgdb)
    assert covers.answer(_game(), lambda: sgdb, may_fetch=False)["url"]


def test_forgetting_a_games_art_forgets_its_moving_cover(tmp_path):
    """Fix match and delete both go through forget_game_art."""
    from app.metadata import media_cache
    folder = tmp_path / "media" / ".moving"
    folder.mkdir(parents=True)
    (folder / "7.webp").write_bytes(WEBP)
    (folder / "70.webp").write_bytes(WEBP)
    media_cache.forget_game_art(tmp_path, 7)
    assert sorted(p.name for p in folder.iterdir()) == ["70.webp"]


def test_a_backup_leaves_the_moving_cover_cache_out():
    from app import backup
    assert backup._derived(".moving/7.webp")
    assert backup._derived(".moving/none.json")
    assert not backup._derived("covers/7.png")


# ---- the route ----------------------------------------------------------------------

class FakeWatcher:
    def __init__(self, since=None, chores=True):
        self.since, self.chores = since, chores

    def secs_since_play(self):
        return self.since

    def chores_may_run(self):
        return self.chores

    def active_game_ids(self):
        return []


@pytest.fixture
def client(tmp_path):
    from app import config, db
    from app.server import create_app
    config.save_settings(tmp_path, {**config.DEFAULT_SETTINGS, "onboarded": True})
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id, owned,"
        " sgdb_id, cover_path, added_at, updated_at) VALUES (7, 'Stardew Valley',"
        " 'stardew valley', 'steam', '527316', 1, 1226, 'covers/7.png', '2026-01-01',"
        " '2026-01-01')")
    conn.commit()
    conn.close()
    sgdb = FakeSGDB([_grid("https://cdn/a.webp")])
    app.config["SGDB_FACTORY"] = lambda: sgdb
    app.config["MOVING_COVERS"] = mc.MovingCovers(
        tmp_path, get=FakeCDN({"https://cdn/a.webp": (200, WEBP, {})}))
    app.config["WATCHER"] = FakeWatcher()
    c = app.test_client()
    c.sgdb, c.app, c.dir = sgdb, app, tmp_path
    return c


def _switch(c, on):
    from app import config
    config.update_settings(c.dir, lambda s: s["display"].update(moving_covers=on))


def test_off_the_route_asks_nobody(client):
    res = client.get("/api/games/7/moving-cover").get_json()
    assert res == {"url": None, "why": "off"} and client.sgdb.calls == 0


def test_on_the_route_fetches_once_and_serves_the_file(client):
    _switch(client, True)
    res = client.get("/api/games/7/moving-cover").get_json()
    assert res["url"].startswith("/media/.moving/7.webp")
    body = client.get(res["url"])
    assert body.status_code == 200 and body.data == WEBP
    client.get("/api/games/7/moving-cover")
    assert client.sgdb.calls == 1


def test_while_a_game_is_played_nothing_moves(client):
    _switch(client, True)
    client.get("/api/games/7/moving-cover")                    # cached now
    client.app.config["WATCHER"] = FakeWatcher(since=0.0, chores=False)
    assert client.get("/api/games/7/moving-cover").get_json() == {
        "url": None, "why": "playing"}


def test_in_the_quiet_minute_after_a_game_nothing_downloads(client):
    _switch(client, True)
    client.app.config["WATCHER"] = FakeWatcher(since=20.0, chores=False)
    assert client.get("/api/games/7/moving-cover").get_json() == {
        "url": None, "why": "retry"}
    assert client.sgdb.calls == 0


def test_an_unknown_game_is_a_404(client):
    _switch(client, True)
    assert client.get("/api/games/999/moving-cover").status_code == 404
