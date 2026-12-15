"""Your saves, with the picture the game took.

Every save here is made up, in a tmp folder shaped like the real ones (checked
read-only against a real PC): Factorio keeps `<name>.zip` with one
`<name>/preview.jpg` in it; Cyberpunk 2077 keeps a folder per save with
`screenshot.png`, `sav.dat` and `metadata.9.json`. No test reads the user's disk —
conftest turns the on-this-PC folder lookup off, and the tests here inject
their own folders. The names are invented: real save names include
friends' names, and none of them may reach a test, a log or a doc.
"""
import io
import json
import logging
import os
import sys
import time
import zipfile

import pytest

from app import save_pictures
from app.save_pictures import folders_on_this_pc as REAL_FOLDERS

PIL = pytest.importorskip("PIL")
from PIL import Image  # noqa: E402

T0 = 1_780_000_000          # a fixed clock, so "newest first" is exact


def _jpeg(color, size=(192, 108)):
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "JPEG", quality=90)
    return buf.getvalue()


def _png(color, size=(456, 256), mode="RGB"):
    buf = io.BytesIO()
    Image.new(mode, size, color).save(buf, "PNG")
    return buf.getvalue()


def _factorio_save(folder, name, *, at, color=(200, 40, 40), inner=None,
                   picture=True):
    path = folder / f"{name}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        top = inner or name
        z.writestr(f"{top}/level.dat0", b"\0" * 64)
        if picture:
            z.writestr(f"{top}/preview.jpg", _jpeg(color))
    os.utime(path, (at, at))
    return path


def _cyberpunk_save(folder, name, *, at, meta=None, color=(40, 200, 220),
                    screenshot=True, mode="RGB"):
    d = folder / name
    d.mkdir()
    (d / "sav.dat").write_bytes(b"\0" * 32)
    if screenshot:
        (d / "screenshot.png").write_bytes(
            _png(color if mode == "RGB" else (*color, 0), mode=mode))
    if meta is not None:
        (d / "metadata.9.json").write_text(
            meta if isinstance(meta, str)
            else json.dumps({"RootType": "metadata", "Data": {"metadata": meta}}),
            encoding="utf-8")
    for f in d.iterdir():
        os.utime(f, (at, at))
    return d


@pytest.fixture()
def factorio(tmp_path):
    saves = tmp_path / "Factorio" / "saves"
    saves.mkdir(parents=True)
    _factorio_save(saves, "Iron Valley", at=T0 - 500, color=(220, 30, 30))
    _factorio_save(saves, "Rail World", at=T0 - 100, color=(30, 30, 220))
    _factorio_save(saves, "_autosave1", at=T0 - 50)
    _factorio_save(saves, "_autosave2", at=T0 - 10)      # the newest of all
    _factorio_save(saves, "_autosave3", at=T0 - 900)
    _factorio_save(saves, "Renamed Later", at=T0 - 300, inner="Original Name")
    _factorio_save(saves, "Too Old To Have One", at=T0 - 200, picture=False)
    (saves / "Broken.zip").write_bytes(b"not a zip at all")
    os.utime(saves / "Broken.zip", (T0 - 5, T0 - 5))
    (saves / "notes.txt").write_text("not a save", encoding="utf-8")
    return saves


@pytest.fixture()
def cyberpunk(tmp_path):
    saves = tmp_path / "Saved Games" / "CD Projekt Red" / "Cyberpunk 2077"
    saves.mkdir(parents=True)
    _cyberpunk_save(saves, "ManualSave-3", at=T0 - 100, meta={
        "level": 13.0, "lifePath": "StreetKid", "playthroughTime": 29880.4,
        "playTime": 29880.4})
    _cyberpunk_save(saves, "AutoSave-0", at=T0 - 50, meta={
        "level": 14.0, "lifePath": "StreetKid", "playthroughTime": 30100.0})
    _cyberpunk_save(saves, "AutoSave-1", at=T0 - 400, meta={
        "level": 9.0, "lifePath": "StreetKid", "playthroughTime": 20000.0})
    _cyberpunk_save(saves, "ManualSave-1", at=T0 - 300, meta={
        "level": 2.0, "lifePath": "Corporate", "playthroughTime": 3581.3})
    # a third run whose life path is not one of the three: say nothing
    _cyberpunk_save(saves, "ManualSave-2", at=T0 - 200, meta={
        "level": 4.0, "lifePath": "Count", "playthroughTime": 4000.0})
    _cyberpunk_save(saves, "QuickSave-0", at=T0 - 250, meta="{ this is not json")
    _cyberpunk_save(saves, "ManualSave-9", at=T0 - 20, screenshot=False, meta={
        "level": 20.0, "lifePath": "Nomad", "playthroughTime": 1.0})
    (saves / "user.gls").write_bytes(b"\0")
    return saves


FACTORIO = {"id": 27, "title": "Factorio", "provider": "steam",
            "provider_game_id": "427520"}
CYBERPUNK = {"id": 35, "title": "Cyberpunk 2077", "provider": "gog",
             "provider_game_id": "1407385026"}


# ---- which games have a reader --------------------------------------------------

@pytest.mark.parametrize("game,source", [
    (FACTORIO, "Factorio"),
    ({"title": "FACTORIO", "provider": "folder-ab12", "provider_game_id": "x"}, "Factorio"),
    ({"title": "Factorio™", "provider": "manual"}, "Factorio"),
    (CYBERPUNK, "Cyberpunk 2077"),
    ({"title": "Some name Steam gave it", "provider": "steam",
      "provider_game_id": "1091500"}, "Cyberpunk 2077"),
    ({"title": "Cyberpunk 2077", "provider": "folder-e7", "provider_game_id": "c:\\x"},
     "Cyberpunk 2077"),
])
def test_a_reader_is_found_by_steam_appid_or_by_the_games_own_title(game, source):
    reader = save_pictures.reader_for(game)
    assert reader is not None and reader.source == source


@pytest.mark.parametrize("game", [
    {"title": "Ember Vale: Lantern Expansion", "provider": "gog"},
    {"title": "Ember Vale REDmod", "provider": "gog"},
    {"title": "Terraria", "provider": "steam", "provider_game_id": "381215"},
    {"title": "", "provider": "manual"},
])
def test_a_game_without_a_reader_gets_none_not_a_guess(game):
    assert save_pictures.reader_for(game) is None


# ---- Factorio ------------------------------------------------------------------

def test_factorio_lists_named_saves_newest_first_and_only_the_newest_autosave(factorio):
    reader = save_pictures.reader_for(FACTORIO)
    saves = save_pictures.list_saves(reader, factorio)
    assert [s["name"] for s in saves] == [
        "_autosave2.zip", "Rail World.zip", "Renamed Later.zip", "Iron Valley.zip"]
    auto = saves[0]
    assert auto["auto"] is True and auto["label"] is None
    named = saves[1]
    assert named == {"name": "Rail World.zip", "label": "Rail World", "auto": False,
                     "saved_at": named["saved_at"], "level": None,
                     "life_path": None, "playtime_secs": None}
    assert named["saved_at"].startswith("2026-")       # ISO, from the file's own time


def test_a_save_without_a_picture_a_broken_zip_or_a_stray_file_is_left_out(factorio):
    names = {s["name"] for s in save_pictures.list_saves(
        save_pictures.reader_for(FACTORIO), factorio)}
    assert not names & {"Too Old To Have One.zip", "Broken.zip", "notes.txt"}


def test_the_picture_is_the_one_member_and_survives_a_renamed_save(factorio):
    reader = save_pictures.reader_for(FACTORIO)
    for name, color in (("Iron Valley.zip", (220, 30, 30)),
                        ("Renamed Later.zip", (200, 40, 40))):
        data = reader.picture(factorio / name)
        with Image.open(io.BytesIO(data)) as im:
            r, g, b = im.convert("RGB").getpixel((5, 5))
        assert abs(r - color[0]) < 20 and abs(b - color[2]) < 20, (name, r, g, b)


def test_a_huge_member_is_never_read(factorio, monkeypatch):
    """A zip member's size is what the zip SAYS; a picture bigger than any
    preview a game writes is refused before a byte is inflated."""
    monkeypatch.setattr(save_pictures, "MAX_PICTURE_BYTES", 100)
    reader = save_pictures.reader_for(FACTORIO)
    assert reader.picture(factorio / "Iron Valley.zip") is None
    assert save_pictures.list_saves(reader, factorio) == []


def test_the_list_is_capped_newest_first(factorio, monkeypatch):
    monkeypatch.setattr(save_pictures, "MAX_SAVES", 2)
    saves = save_pictures.list_saves(save_pictures.reader_for(FACTORIO), factorio)
    assert [s["name"] for s in saves] == ["_autosave2.zip", "Rail World.zip"]


# ---- Cyberpunk 2077 ------------------------------------------------------------

def test_cyberpunk_reads_level_life_path_and_playtime(cyberpunk):
    saves = save_pictures.list_saves(save_pictures.reader_for(CYBERPUNK), cyberpunk)
    by = {s["name"]: s for s in saves}
    assert [s["name"] for s in saves] == [
        "AutoSave-0", "ManualSave-3", "ManualSave-2", "QuickSave-0", "ManualSave-1"]
    assert by["ManualSave-3"] | {"saved_at": None} == {
        "name": "ManualSave-3", "label": None, "auto": False, "saved_at": None,
        "level": 13, "life_path": "Street Kid", "playtime_secs": 29880}
    assert by["ManualSave-1"]["life_path"] == "Corpo"
    assert by["AutoSave-0"]["auto"] is True and by["AutoSave-0"]["level"] == 14


def test_a_life_path_orbit_does_not_know_is_not_guessed(cyberpunk):
    by = {s["name"]: s for s in save_pictures.list_saves(
        save_pictures.reader_for(CYBERPUNK), cyberpunk)}
    assert by["ManualSave-2"]["life_path"] is None
    assert by["ManualSave-2"]["level"] == 4


def test_unreadable_metadata_keeps_the_picture_and_drops_only_the_facts(cyberpunk):
    by = {s["name"]: s for s in save_pictures.list_saves(
        save_pictures.reader_for(CYBERPUNK), cyberpunk)}
    assert by["QuickSave-0"]["level"] is None
    assert by["QuickSave-0"]["playtime_secs"] is None
    assert "ManualSave-9" not in by          # no screenshot: nothing to show


# ---- where the saves are ---------------------------------------------------------

def test_the_folder_comes_from_the_pcgamingwiki_rows_expanded_by_save_locate(
        tmp_path, monkeypatch, factorio, cyberpunk):
    """The one save locator expands the rows — %APPDATA% and the user profile
    are read from this PC's environment, here pointed at tmp."""
    monkeypatch.setenv("APPDATA", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))
    monkeypatch.setenv("HOME", str(tmp_path))
    assert REAL_FOLDERS(FACTORIO, save_pictures.reader_for(FACTORIO)) == [factorio]
    assert REAL_FOLDERS(CYBERPUNK, save_pictures.reader_for(CYBERPUNK)) == [cyberpunk]


def test_no_folder_on_this_pc_is_an_empty_list(tmp_path, monkeypatch):
    monkeypatch.setenv("APPDATA", str(tmp_path / "nowhere"))
    assert REAL_FOLDERS(FACTORIO, save_pictures.reader_for(FACTORIO)) == []


def test_the_first_folder_holding_a_save_is_the_one_read(tmp_path, factorio):
    empty = tmp_path / "configured-but-empty"
    empty.mkdir()
    reader = save_pictures.reader_for(FACTORIO)
    assert save_pictures.locate(reader, [tmp_path / "missing", empty, factorio]) == factorio
    assert save_pictures.locate(reader, [empty]) is None


# ---- the fence -------------------------------------------------------------------

def test_a_name_can_only_be_one_entry_directly_in_the_save_folder(tmp_path, factorio):
    outside = tmp_path / "Factorio" / "private.zip"
    _factorio_save(outside.parent, "private", at=T0)
    reader = save_pictures.reader_for(FACTORIO)
    for name in ("../private.zip", "..\\private.zip", str(outside),
                 "/" + str(outside), "..", ".", "", "sub/Iron Valley.zip",
                 "C:private.zip"):
        assert save_pictures.inside(factorio, name) is None, name
        assert save_pictures.picture_bytes(reader, factorio, name) is None, name
    assert save_pictures.inside(factorio, "Iron Valley.zip") == (
        factorio / "Iron Valley.zip").resolve()


@pytest.mark.skipif(sys.platform != "win32", reason="NTFS junctions are Windows-only")
def test_a_junction_out_of_the_save_folder_is_neither_listed_nor_served(tmp_path, cyberpunk):
    """The /media/thumb/ fence: resolve first, then ask where it landed. A save
    folder entry that is really a junction to somewhere else must not hand
    out that somewhere else's picture."""
    import _winapi
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "screenshot.png").write_bytes(_png((9, 9, 9)))
    _winapi.CreateJunction(str(elsewhere), str(cyberpunk / "ManualSave-77"))
    reader = save_pictures.reader_for(CYBERPUNK)
    assert "ManualSave-77" not in {s["name"] for s in save_pictures.list_saves(reader, cyberpunk)}
    assert save_pictures.picture_bytes(reader, cyberpunk, "ManualSave-77") is None


# ---- privacy -----------------------------------------------------------------------

def test_a_save_that_cannot_be_read_never_puts_its_name_in_the_log(
        factorio, monkeypatch, caplog):
    reader = save_pictures.reader_for(FACTORIO)
    real = zipfile.ZipFile

    def locked(path, *a, **k):
        if "Rail World" in str(path):
            raise PermissionError(13, "Permission denied", str(path))
        return real(path, *a, **k)
    monkeypatch.setattr(save_pictures.zipfile, "ZipFile", locked)
    with caplog.at_level(logging.DEBUG):
        saves = save_pictures.list_saves(reader, factorio)
        assert save_pictures.picture_bytes(reader, factorio, "Rail World.zip") is None
    assert "Rail World.zip" not in {s["name"] for s in saves}
    assert "Rail World" not in caplog.text


# ---- the two routes ----------------------------------------------------------------

@pytest.fixture()
def app_and_folders(tmp_path, factorio, cyberpunk):
    from app import db
    from app.server import create_app

    data = tmp_path / "data"
    app = create_app(data)
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    folders = {"Factorio": [factorio], "Cyberpunk 2077": [cyberpunk]}
    app.config["SAVE_PICTURE_FOLDERS"] = (
        lambda game, reader: list(folders.get(reader.source, [])))
    conn = db.connect(data / "library.db")
    for gid, title, prov, pid in ((27, "Factorio", "steam", "427520"),
                                  (35, "Cyberpunk 2077", "gog", "1407385026"),
                                  (50, "Terraria", "steam", "381215")):
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " added_at, updated_at) VALUES (?,?,?,?,?,?,?)",
            (gid, title, title.lower(), prov, pid, "2026-01-01T00:00:00+00:00",
             "2026-01-01T00:00:00+00:00"))
    conn.commit()
    conn.close()
    return app, data, folders


@pytest.fixture()
def client(app_and_folders):
    return app_and_folders[0].test_client()


def _pic(client, gid, name, w=96):
    from urllib.parse import quote
    return client.get(f"/api/games/{gid}/saves/picture?name={quote(name)}&w={w}")


def test_the_list_route_reads_the_games_own_folder(client):
    r = client.get("/api/games/27/saves")
    assert r.status_code == 200
    body = r.get_json()
    assert body["source"] == "Factorio"
    assert [s["name"] for s in body["saves"]][:2] == ["_autosave2.zip", "Rail World.zip"]
    cp = client.get("/api/games/35/saves").get_json()
    assert cp["saves"][1]["level"] == 13


def test_a_game_with_no_reader_or_no_folder_answers_an_empty_list(client, app_and_folders):
    assert client.get("/api/games/50/saves").get_json() == {"saves": []}
    app_and_folders[2]["Factorio"].clear()
    assert client.get("/api/games/27/saves").get_json() == {"saves": []}
    assert client.get("/api/games/999/saves").status_code == 404


def test_the_folder_the_user_gave_the_save_backup_is_read_first(client, app_and_folders, tmp_path):
    from app import db, save_backup
    mine = tmp_path / "my saves"
    mine.mkdir()
    _factorio_save(mine, "Kept Elsewhere", at=T0)
    conn = db.connect(app_and_folders[1] / "library.db")
    save_backup.set_config(conn, 27, str(mine))
    conn.close()
    assert [s["name"] for s in client.get("/api/games/27/saves").get_json()["saves"]] == [
        "Kept Elsewhere.zip"]
    assert _pic(client, 27, "Kept Elsewhere.zip").status_code == 200


def test_a_picture_is_a_small_webp_cached_once_and_redone_when_the_save_changes(
        client, app_and_folders, factorio):
    data = app_and_folders[1]
    r = _pic(client, 27, "Iron Valley.zip", w=96)
    assert r.status_code == 200 and r.mimetype == "image/webp"
    with Image.open(io.BytesIO(r.data)) as im:
        assert im.width == 96
        assert im.convert("RGB").getpixel((4, 4))[0] > 180          # red factory
    cached = list((data / "media" / ".thumbs" / "96" / "saves" / "27").glob("*.webp"))
    assert len(cached) == 1, "nothing cached; every page open would re-encode"
    before = cached[0].stat().st_mtime_ns
    assert _pic(client, 27, "Iron Valley.zip", w=96).status_code == 200
    assert cached[0].stat().st_mtime_ns == before, "re-encoded an unchanged save"
    assert "Iron Valley" not in cached[0].name, "a save name ended up in a file name"

    (factorio / "Iron Valley.zip").unlink()                          # saved again
    _factorio_save(factorio, "Iron Valley", at=time.time() + 5, color=(30, 200, 30))
    r = _pic(client, 27, "Iron Valley.zip", w=96)
    with Image.open(io.BytesIO(r.data)) as im:
        r_, g_, _ = im.convert("RGB").getpixel((4, 4))
    assert g_ > 150 and r_ < 100, "served the picture of the save that was overwritten"


def test_the_width_is_clamped(client):
    with Image.open(io.BytesIO(_pic(client, 27, "Iron Valley.zip", w=1).data)) as im:
        assert im.width == 32
    assert _pic(client, 27, "Iron Valley.zip", w=99999).status_code == 200


def test_the_picture_route_cannot_read_outside_the_save_folder(client, tmp_path, factorio):
    """Mirrors test_the_thumbnailer_cannot_read_outside_the_media_folder: a
    DECODABLE picture one level up is the case the fence exists for."""
    _factorio_save(factorio.parent, "private", at=T0, color=(9, 9, 9))
    (factorio.parent / "secret.txt").write_text("not yours", encoding="utf-8")
    for name in ("../private.zip", r"..\private.zip", "..%2fprivate.zip",
                 str(factorio.parent / "private.zip"), "../secret.txt",
                 "Iron Valley.zip/../../private.zip", "C:private.zip", ""):
        r = _pic(client, 27, name)
        assert r.status_code == 404, f"{name!r} -> {r.status_code}"
        assert b"WEBP" not in r.data[:16] and b"not yours" not in r.data, name
    assert _pic(client, 50, "Iron Valley.zip").status_code == 404   # no reader
    assert _pic(client, 999, "Iron Valley.zip").status_code == 404


def test_a_transparent_picture_keeps_its_alpha_no_black_box(client, cyberpunk):
    """The RGBA rule: the save pictures go through the cover
    thumbnailer's own encoder, so a picture with alpha stays transparent."""
    _cyberpunk_save(cyberpunk, "ManualSave-40", at=T0 + 5, mode="RGBA",
                    meta={"level": 1.0, "lifePath": "Nomad", "playthroughTime": 60.0})
    r = _pic(client, 35, "ManualSave-40", w=200)
    assert r.status_code == 200
    with Image.open(io.BytesIO(r.data)) as im:
        assert im.mode == "RGBA", f"flattened to {im.mode}"
        assert im.getpixel((10, 10))[3] == 0, "the transparent picture came back opaque"


def test_a_deleted_game_takes_its_save_pictures_with_it(client, app_and_folders):
    from app import db, game_files
    data = app_and_folders[1]
    assert _pic(client, 27, "Rail World.zip").status_code == 200
    folder = data / "media" / ".thumbs" / "96" / "saves" / "27"
    assert folder.is_dir()
    conn = db.connect(data / "library.db")
    assert 27 in game_files._ids_on_disk(data / "media")
    game_files.forget(data, conn, [27])
    conn.close()
    assert not folder.exists()
