"""Your mods, on the game's page (app/mods.py) — READ-ONLY.

tModLoader had 467 hours and 22 mods switched on, and its page showed none.
orbit reads the list each game keeps of the mods it loads — and only reads:
every test below runs with the whole mod tree marked read-only, so a reader
that tried to write anything would fail here.

Everything is built in tmp: a fake Documents, AppData, LocalAppData and Steam
library (mods.Places), and real-format .tmod files.
"""
import json
import os
import stat
import struct
import zipfile
import zlib
from pathlib import Path

import pytest

from app import mods


# ---- building real-format files --------------------------------------------------

def _bw(s: str) -> bytes:
    """A .NET BinaryWriter string."""
    raw = s.encode("utf-8")
    n, out = len(raw), bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            break
    return bytes(out) + raw


def _deflate(data: bytes) -> bytes:
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return c.compress(data) + c.flush()


def make_tmod(path: Path, name, version, display, *, compress=True):
    """A .tmod as tModLoader 1.4 writes it — with the Info entry LAST, behind a
    big dll, so a reader has to walk the file table to find it."""
    info = (_bw("author") + _bw("someone") + _bw("version") + _bw(version)
            + _bw("displayName") + _bw(display) + _bw("homepage") + _bw("x") + _bw(""))
    files = [(f"{name}.dll", os.urandom(4000)), ("Info", info)]
    table, blobs = b"", b""
    for fn, data in files:
        stored = _deflate(data) if compress and len(_deflate(data)) < len(data) else data
        table += _bw(fn) + struct.pack("<ii", len(data), len(stored))
        blobs += stored
    body = _bw(name) + _bw(version) + struct.pack("<i", len(files)) + table + blobs
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"TMOD" + _bw("2026.4.3.0") + bytes(20) + bytes(256)
                     + struct.pack("<i", len(body)) + body)


@pytest.fixture
def places(tmp_path):
    return mods.Places(documents=tmp_path / "Documents",
                       appdata=tmp_path / "Roaming",
                       localappdata=tmp_path / "Local",
                       steam_libraries=lambda: [tmp_path / "SteamLib"])


def _tml_dir(places):
    return places.documents / "My Games" / "Terraria" / "tModLoader" / "Mods"


def _read_only(root: Path):
    """Mark every file under `root` read-only — what the reader may not touch."""
    for p in root.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IREAD)


@pytest.fixture(autouse=True)
def _writable_again(tmp_path):
    yield
    for p in tmp_path.rglob("*"):
        if p.is_file():
            os.chmod(p, stat.S_IREAD | stat.S_IWRITE)


TML = {"provider": "steam", "provider_game_id": mods.TMODLOADER_APPID, "title": "tModLoader"}
FACTORIO = {"provider": "steam", "provider_game_id": mods.FACTORIO_APPID, "title": "Factorio"}
BG3 = {"provider": "steam", "provider_game_id": mods.BG3_APPID, "title": "Baldur's Gate 3"}


# ---- tModLoader ---------------------------------------------------------------------

def test_tmodloader_lists_user_enabled_mods_by_their_own_names(places, tmp_path):
    d = _tml_dir(places)
    d.mkdir(parents=True)
    (d / "enabled.json").write_text(json.dumps(
        ["CalamityFables", "FargowiltasSouls", "MagicStorage", "HighFPSSupport"]))
    make_tmod(d / "CalamityFables.tmod", "CalamityFables", "0.1.24", "Calamity Fables")
    workshop = tmp_path / "SteamLib" / "steamapps" / "workshop" / "content" / mods.TMODLOADER_APPID
    make_tmod(workshop / "2562953970" / "2026.3" / "FargowiltasSouls.tmod",
              "FargowiltasSouls", "1.7.3.9", "[c/FF0000:Fargo's] Souls Mod")
    make_tmod(d / "ModPacks" / "GoodStuff" / "Mods" / "MagicStorage.tmod",
              "MagicStorage", "0.7.0.11", "Magic Storage", compress=False)
    _read_only(tmp_path)
    got = mods.for_game(TML, places)
    assert got["source"] == "tModLoader"
    assert got["mods"] == [
        {"id": "CalamityFables", "name": "Calamity Fables", "version": "0.1.24"},
        {"id": "FargowiltasSouls", "name": "Fargo's Souls Mod", "version": "1.7.3.9"},
        {"id": "MagicStorage", "name": "Magic Storage", "version": "0.7.0.11"},
        # no file on this PC to say what it calls itself: its name, in words
        {"id": "HighFPSSupport", "name": "High FPS Support", "version": None},
    ]


def test_the_mods_folder_wins_over_the_workshop_and_the_newest_workshop_copy_wins(
        places, tmp_path):
    d = _tml_dir(places)
    d.mkdir(parents=True)
    (d / "enabled.json").write_text(json.dumps(["Alpha", "Beta"]))
    workshop = tmp_path / "SteamLib" / "steamapps" / "workshop" / "content" / mods.TMODLOADER_APPID
    make_tmod(d / "Alpha.tmod", "Alpha", "2.0", "Alpha (local build)")
    make_tmod(workshop / "1" / "2025.1" / "Alpha.tmod", "Alpha", "1.0", "Alpha (workshop)")
    make_tmod(workshop / "2" / "2024.9" / "Beta.tmod", "Beta", "1.0", "Beta old")
    make_tmod(workshop / "2" / "2026.2" / "Beta.tmod", "Beta", "1.1", "Beta new")
    got = {m["id"]: m for m in mods.for_game(TML, places)["mods"]}
    assert got["Alpha"]["name"] == "Alpha (local build)"
    assert got["Beta"] == {"id": "Beta", "name": "Beta new", "version": "1.1"}


def test_a_broken_mod_file_costs_its_display_name_not_the_page(places):
    d = _tml_dir(places)
    d.mkdir(parents=True)
    (d / "enabled.json").write_text(json.dumps(["MagicStorage", "Half"]))
    (d / "MagicStorage.tmod").write_bytes(b"TMOD\x05trunc")
    make_tmod(d / "Half.tmod", "Half", "1.0", "Half")
    (d / "Half.tmod").write_bytes((d / "Half.tmod").read_bytes()[:300])
    got = mods.for_game(TML, places)["mods"]
    assert [m["name"] for m in got] == ["Magic Storage", "Half"]


@pytest.mark.parametrize("content", [None, "", "{not json", '{"a": 1}', "[]"])
def test_no_list_or_an_empty_one_is_no_mods(places, content):
    d = _tml_dir(places)
    d.mkdir(parents=True)
    if content is not None:
        (d / "enabled.json").write_text(content)
    assert mods.for_game(TML, places)["mods"] == []


def test_chat_tags_and_item_icons_leave_the_words():
    assert mods.clean_display_name("[c/FF0000:Calamity] [i:3460] Mod") == "Calamity Mod"
    assert mods.clean_display_name("[i/s1:29]Thorium") == "Thorium"


@pytest.mark.parametrize("internal,shown", [
    ("FargowiltasSouls", "Fargowiltas Souls"), ("HighFPSSupport", "High FPS Support"),
    ("MSStarterBag", "MS Starter Bag"), ("miningcracks_take_on_luiafk",
                                         "miningcracks take on luiafk"),
    ("DPSExtreme", "DPS Extreme"), ("Luminance", "Luminance")])
def test_an_internal_name_reads_as_words(internal, shown):
    assert mods.words(internal) == shown


# ---- Factorio -----------------------------------------------------------------------

def _factorio(places, listed, files=()):
    d = places.appdata / "Factorio" / "mods"
    d.mkdir(parents=True)
    (d / "mod-list.json").write_text(json.dumps(
        {"mods": [{"name": n, "enabled": on} for n, on in listed]}))
    for name, version, title in files:
        with zipfile.ZipFile(d / f"{name}_{version}.zip", "w") as z:
            z.writestr(f"{name}_{version}/info.json",
                       json.dumps({"name": name, "version": version, "title": title}))
    return d


def test_factorio_lists_enabled_mods_that_are_really_in_the_folder(places, tmp_path):
    _factorio(places, [("base", True), ("space-age", True), ("quality", False),
                       ("even-distribution", True), ("helmod", False)],
              [("even-distribution", "2.0.3", "Even Distribution"),
               ("helmod", "2.2.1", "Helmod")])
    _read_only(tmp_path)
    got = mods.for_game(FACTORIO, places)
    assert got == {"source": "Factorio", "mods": [
        {"id": "even-distribution", "name": "Even Distribution", "version": "2.0.3"}]}


def test_user_factorio_with_only_the_official_parts_has_no_mods(places):
    """The real mod-list.json: base on, the expansions off, nothing else."""
    _factorio(places, [("base", True), ("elevated-rails", False), ("quality", False),
                       ("recycler", False), ("space-age", False)])
    assert mods.for_game(FACTORIO, places)["mods"] == []


# ---- Baldur's Gate 3 ----------------------------------------------------------------

def test_bg3_lists_modsettings_without_the_games_own_modules(places, tmp_path):
    p = (places.localappdata / "Larian Studios" / "Baldur's Gate 3"
         / "PlayerProfiles" / "Public" / "modsettings.lsx")
    p.parent.mkdir(parents=True)
    node = ('<node id="ModuleShortDesc"><attribute id="Folder" type="LSString" value="{f}"/>'
            '<attribute id="Name" type="LSString" value="{n}"/>'
            '<attribute id="UUID" type="guid" value="{u}"/>'
            '<attribute id="Version64" type="int64" value="{v}"/></node>')
    v = (1 << 55) | (2 << 47) | (3 << 31) | 4
    p.write_text('<?xml version="1.0" encoding="UTF-8"?><save><region id="ModuleSettings">'
                 '<node id="root"><children><node id="Mods"><children>'
                 + node.format(f="GustavX", n="GustavX", u="cb55", v=36028797018963968)
                 + node.format(f="ImprovedUI", n="ImprovedUI", u="u-1", v=v)
                 + '</children></node></children></node></region></save>')
    _read_only(tmp_path)
    assert mods.for_game(BG3, places) == {"source": "Baldur's Gate 3", "mods": [
        {"id": "u-1", "name": "ImprovedUI", "version": "1.2.3.4"}]}


# ---- which game, and the page's door ---------------------------------------------------

def test_the_reader_is_found_by_steam_appid_or_by_the_exact_title():
    assert mods.reader_for(TML) is mods.read_tmodloader
    assert mods.reader_for({"provider": "gog", "provider_game_id": "1238653230",
                            "title": "Factorio"}) is mods.read_factorio
    assert mods.reader_for({"provider": "steam", "provider_game_id": "1",
                            "title": "Factorio: Space Age"}) is None
    assert mods.reader_for({"provider": "steam", "provider_game_id": "1",
                            "title": "Terraria"}) is None


def test_a_game_orbit_cannot_read_is_simply_no_mods(places):
    assert mods.for_game({"provider": "epic", "provider_game_id": "x",
                          "title": "Celeste"}, places) == {"mods": []}


def test_the_game_page_reads_them_through_the_api(tmp_path, places):
    from app import db
    from app.server import create_app
    app = create_app(tmp_path / "data")
    app.config["MOD_PLACES"] = places
    conn = db.connect(tmp_path / "data" / "library.db")
    conn.execute("INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
                 " added_at, updated_at) VALUES (55, 'tModLoader', 'tmodloader',"
                 " 'steam', '" + mods.TMODLOADER_APPID + "', 'x', 'x')")
    conn.commit()
    conn.close()
    d = _tml_dir(places)
    d.mkdir(parents=True)
    (d / "enabled.json").write_text(json.dumps(["MagicStorage"]))
    client = app.test_client()
    got = client.get("/api/games/55/mods").get_json()
    assert got == {"source": "tModLoader", "mods": [
        {"id": "MagicStorage", "name": "Magic Storage", "version": None}]}
    assert client.get("/api/games/999/mods").status_code == 404
