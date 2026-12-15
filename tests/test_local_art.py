"""A full wall on day one, no keys — `app/local_art.py`.

Steam keeps a cover, a background and a logo for the games it lists in
`<steam>/appcache/librarycache/<appid>/`. The first scan copies them into
media/, and only where a game has NO picture of that kind:

* found by SHAPE, not name — newer Steam hashes its folder names and calls the
  cover `library_capsule.jpg` (300x450);
* never over art the user chose, never over art a fetch already brought, never pinned
  (a SteamGridDB fetch may still replace it; IGDB's fallback may not);
* a logo is copied byte for byte and keeps its transparency (the RGBA rule).
"""
import io

from PIL import Image

from app import db, local_art
from app.db import games_repo
from app.metadata import media_cache
from app.providers import steam
from app.providers.base import DetectedGame
from app.server import create_app

MANIFEST = '''"AppState"
{
\t"appid"\t\t"%s"
\t"name"\t\t"%s"
\t"StateFlags"\t\t"4"
\t"installdir"\t\t"%s"
}
'''


def _jpg(path, size, colour=(40, 90, 160)):
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", size, colour).save(path, "JPEG")


def _logo(path, size=(640, 200), mode="RGBA"):
    """A logo the way Steam ships one: a shape on a TRANSPARENT field."""
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGBA", size, (0, 0, 0, 0))
    for x in range(size[0] // 4, size[0] * 3 // 4):
        for y in range(size[1] // 3, size[1] * 2 // 3):
            im.putpixel((x, y), (250, 220, 60, 255))
    (im.convert("LA") if mode == "LA" else im).save(path, "PNG")


def steam_root(tmp_path):
    """Two games, one in each of Steam's cache layouts, plus the decoys."""
    root = tmp_path / "Steam"
    cache = root / "appcache" / "librarycache"
    # OLD layout: named files at the top
    old = cache / "620"
    _jpg(old / "library_600x900.jpg", (600, 900))
    _jpg(old / "library_hero.jpg", (1920, 620))
    _jpg(old / "library_hero_blur.jpg", (192, 62))         # not a hero
    _jpg(old / "header.jpg", (460, 215))                   # not a hero either
    _logo(old / "logo.png")
    _jpg(old / ("a" * 40 + ".jpg"), (32, 32))              # the game's icon
    # NEW layout: hashed folders, a 300x450 capsule, an LA logo
    new = cache / "1091500"
    _jpg(new / "1f2e" / "library_capsule.jpg", (300, 450))
    _jpg(new / "9c8d" / "library_hero.jpg", (1920, 620))
    _jpg(new / "9c8d" / "library_hero_blur.jpg", (192, 62))
    _jpg(new / "7a6b" / "library_header.jpg", (460, 215))
    _logo(new / "5e4f" / "logo.png", (640, 360), mode="LA")
    _jpg(new / ("b" * 40 + ".jpg"), (32, 32))
    # installs, so a real SteamProvider scan finds both games
    apps = root / "steamapps"
    apps.mkdir(parents=True)
    esc = str(root).replace("\\", "\\\\")
    (apps / "libraryfolders.vdf").write_text(
        '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"' + esc + '"\n\t}\n}',
        encoding="utf-8")
    for appid, name in (("620", "Portal 2"), ("1091500", "Cyberpunk 2077")):
        (apps / "common" / name).mkdir(parents=True)
        (apps / f"appmanifest_{appid}.acf").write_text(
            MANIFEST % (appid, name, name), encoding="utf-8")
    return root


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def finder(root):
    return steam.SteamProvider(steam_root_finder=lambda: root).art_finder()


# --- by shape, not by name --------------------------------------------------

def test_the_old_layout_is_sorted_by_shape(tmp_path):
    root = steam_root(tmp_path)
    found = local_art.steam_pictures(root, "620")
    assert {k: p.name for k, p in found.items()} == {
        "cover": "library_600x900.jpg", "hero": "library_hero.jpg", "logo": "logo.png"}


def test_the_hashed_layout_is_sorted_by_shape_too(tmp_path):
    root = steam_root(tmp_path)
    found = local_art.steam_pictures(root, "1091500")
    assert {k: (p.parent.name, p.name) for k, p in found.items()} == {
        "cover": ("1f2e", "library_capsule.jpg"),
        "hero": ("9c8d", "library_hero.jpg"),
        "logo": ("5e4f", "logo.png")}


def test_a_name_means_nothing_only_the_shape_does(tmp_path):
    folder = tmp_path / "x"
    _jpg(folder / "library_600x900.jpg", (32, 32))          # named a cover, an icon
    _jpg(folder / "logo.png", (3840, 1240))                  # named a logo, a hero
    _jpg(folder / "q" / "whatever.jpg", (600, 900))          # no name at all, a cover
    found = local_art.pictures_in(folder)
    assert {k: p.name for k, p in found.items()} == {
        "hero": "logo.png", "cover": "whatever.jpg"}


def test_the_biggest_picture_of_a_kind_wins(tmp_path):
    folder = tmp_path / "x"
    _jpg(folder / "a" / "library_capsule.jpg", (300, 450))
    _jpg(folder / "library_600x900.jpg", (600, 900))
    assert local_art.pictures_in(folder)["cover"].name == "library_600x900.jpg"


def test_a_steam_without_the_app_or_a_strange_id_finds_nothing(tmp_path):
    root = steam_root(tmp_path)
    assert local_art.steam_pictures(root, "999") == {}
    assert local_art.steam_pictures(root, "..\\..") == {}
    assert steam.SteamProvider(steam_root_finder=lambda: None).art_finder() is None


# --- only what is missing ---------------------------------------------------

def test_an_empty_game_gets_all_three_unpinned(tmp_path):
    root = steam_root(tmp_path)
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\P")])
    report = local_art.fill_missing(conn, tmp_path, {"steam": finder(root)})
    assert report == {"steam": {"cover": 1, "hero": 1, "logo": 1}}
    g = games_repo.get_game(conn, 1)
    assert (g["cover_path"], g["background_path"], g["logo_path"]) == (
        "covers/1.steam.jpg", "backgrounds/1.steam.jpg", "logos/1.steam.png")
    src = root / "appcache" / "librarycache" / "620"
    assert (tmp_path / "media" / "covers" / "1.steam.jpg").read_bytes() == \
        (src / "library_600x900.jpg").read_bytes(), "copied, never re-encoded"
    assert games_repo.locked_set(conn, 1) == set(), (
        "not the user's choice: a fetch with keys may still replace it")


def test_art_that_is_already_there_is_never_replaced(tmp_path):
    root = steam_root(tmp_path)
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\P")])
    games_repo.set_art_path(conn, 1, "cover_path", "covers/1.png")         # a fetch's
    games_repo.update_art(conn, 1, "background_path", "backgrounds/1-custom.jpg")  # the user's
    local_art.fill_missing(conn, tmp_path, {"steam": finder(root)})
    g = games_repo.get_game(conn, 1)
    assert g["cover_path"] == "covers/1.png"
    assert g["background_path"] == "backgrounds/1-custom.jpg"
    assert g["logo_path"] == "logos/1.steam.png", "only the missing one is filled"
    assert not (tmp_path / "media" / "covers" / "1.steam.jpg").exists()


def test_a_column_the_user_pinned_empty_stays_empty(tmp_path):
    root = steam_root(tmp_path)
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\P")])
    games_repo.lock_fields(conn, 1, ["logo_path"])
    local_art.fill_missing(conn, tmp_path, {"steam": finder(root)})
    assert games_repo.get_game(conn, 1)["logo_path"] is None


def test_a_fetch_that_fills_the_column_while_we_copy_wins(tmp_path):
    root = steam_root(tmp_path)
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\P")])
    real = finder(root)

    def racing(appid):
        other = db.connect(tmp_path / "t.db")       # the metadata worker's own
        games_repo.set_art_path(other, 1, "cover_path", "covers/1.png")
        other.close()
        return real(appid)
    local_art.fill_missing(conn, tmp_path, {"steam": racing})
    assert games_repo.get_game(conn, 1)["cover_path"] == "covers/1.png"
    assert not (tmp_path / "media" / "covers" / "1.steam.jpg").exists(), (
        "the copy that lost is not left behind")


def test_another_stores_game_is_not_steams_to_dress(tmp_path):
    root = steam_root(tmp_path)
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "epic", [DetectedGame("620", "Not Portal", "C:\\E")])
    local_art.fill_missing(conn, tmp_path, {"steam": finder(root)})
    assert games_repo.get_game(conn, 1)["cover_path"] is None


# --- the RGBA rule ------------------------------------------------------------

def test_a_steam_logo_keeps_its_transparency(tmp_path):
    """Every logo is a transparent PNG; flattening one paints a black box
    behind it (v3.30.0). The import copies the file's own bytes, and the
    resized copy the screens actually load keeps the alpha too."""
    root = steam_root(tmp_path)
    app = create_app(tmp_path / "data")
    app.config["HAS_KEYS"] = lambda: False
    conn = db.connect(app.config["DB_PATH"])
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\P"),
                                               DetectedGame("1091500", "Cyberpunk", "C:\\C")])
    local_art.fill_missing(conn, tmp_path / "data", {"steam": finder(root)})
    for gid in (1, 2):
        rel = games_repo.get_game(conn, gid)["logo_path"]
        with Image.open(tmp_path / "data" / "media" / rel) as im:
            assert im.mode in ("RGBA", "LA")
            assert im.convert("RGBA").getpixel((0, 0))[3] == 0, "the field stays clear"
        body = app.test_client().get(f"/media/thumb/480/{rel}").data
        with Image.open(io.BytesIO(body)) as im:
            assert im.mode == "RGBA"
            assert im.getpixel((0, 0))[3] == 0, "no black box behind the logo"


# --- with keys later ---------------------------------------------------------

def test_a_steamgriddb_fetch_later_replaces_it_but_igdbs_fallback_never_does(tmp_path):
    root = steam_root(tmp_path)
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "steam", [DetectedGame("620", "Portal 2", "C:\\P")])
    local_art.fill_missing(conn, tmp_path, {"steam": finder(root)})
    png = b"\x89PNG\r\n\x1a\n" + b"\0" * 64

    class Res:
        def raise_for_status(self): pass
        def iter_content(self, chunk_size): yield png

    # IGDB alone: its cover is a fallback and Steam's own outranks it
    files = media_cache.download_media(
        tmp_path, 1, {"cover": "https://images.igdb.com/x/cover.jpg"}, [],
        fetch=lambda *a, **k: Res())
    assert files["cover_path"] == "covers/1.steam.jpg"
    # SteamGridDB's own art supersedes it, as it supersedes any stock picture
    files = media_cache.download_media(
        tmp_path, 1, {"cover": "https://cdn2.steamgriddb.com/grid/x.png"}, [],
        fetch=lambda *a, **k: Res())
    games_repo.apply_metadata(conn, 1, {}, files, "auto")
    assert games_repo.get_game(conn, 1)["cover_path"] == "covers/1.png"
    assert not (tmp_path / "media" / "covers" / "1.steam.jpg").exists()


# --- day one: the first scan, no keys ------------------------------------------

def test_the_first_scan_without_keys_fills_the_wall(tmp_path):
    root = steam_root(tmp_path)
    app = create_app(tmp_path / "data")
    app.config["HAS_KEYS"] = lambda: False
    app.config["PROVIDERS"] = [steam.SteamProvider(steam_root_finder=lambda: root)]
    res = app.test_client().post("/api/providers/scan")
    assert res.status_code == 200
    games = app.test_client().get("/api/games").get_json()
    assert len(games) == 2
    for g in games:
        assert g["cover_path"] and g["background_path"] and g["logo_path"], g["title"]


def test_the_scan_cycle_tops_the_wall_up_too(tmp_path):
    from app.scheduler import ScanScheduler
    root = steam_root(tmp_path)
    conn = make_conn(tmp_path)
    conn.close()

    class Worker:
        def enqueue(self, *a, **k): pass
        def enqueue_unmatched(self, *a, **k): pass
        def enqueue_coop_missing(self): return 0
    sched = ScanScheduler(
        tmp_path / "t.db", tmp_path,
        [steam.SteamProvider(steam_root_finder=lambda: root)], [], Worker(),
        lambda: False, settings_loader=lambda: {"auto_scan": {}, "scan_roots": []})
    res = sched.run_once()
    assert res["local_art"]["steam"] == {"cover": 2, "hero": 2, "logo": 2}
