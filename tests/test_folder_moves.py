"""A game whose folder was renamed is the SAME game, if the user says so.

Games from the user's own linked folders are keyed by their folder path, so
renaming `D:\\Games\\Some Game` used to strand everything on the old entry
(playtime, sessions, tags, the heart, notes, art, achievement ticks, save
backups) and offer the renamed folder as a brand-new game. orbit now spots the likely pair,
asks "Is this the same game?", and on Yes RE-POINTS the old entry — same id,
so everything filed under that id simply stays attached.
"""
import json

import pytest

from app import config, db, folder_moves, notices, scan_service
from app.db import games_repo
from app.providers.base import DetectedGame
from app.scheduler import ScanScheduler
from app.server import create_app


def _cand(title, folder, exe, provider="folder-a"):
    return {"provider": provider, "provider_game_id": folder.lower(),
            "title": title, "install_dir": folder, "exe_path": exe}


def _gone(gid, title, folder, exe, provider="folder-a"):
    return {"id": gid, "provider": provider, "title": title,
            "install_dir": folder, "exe_path": exe}


# ---- pairing (pure) ---------------------------------------------------------

def test_a_renamed_folder_with_the_same_exe_is_paired():
    pairs = folder_moves.pair_moves(
        [_cand("Hollow Knight v1 5", "D:\\Games\\Hollow Knight v1.5",
               "D:\\Games\\Hollow Knight v1.5\\hollow_knight.exe")],
        [_gone(7, "Hollow Knight", "D:\\Games\\Hollow Knight",
               "D:\\Games\\Hollow Knight\\hollow_knight.exe")])
    assert pairs == {"d:\\games\\hollow knight v1.5": 7}


def test_a_short_new_name_still_pairs_when_the_exe_is_its_own():
    # "Hollow Knight" -> "HK": the names share little, but hollow_knight.exe in
    # the same linked folder is that game
    pairs = folder_moves.pair_moves(
        [_cand("HK", "D:\\Games\\HK", "D:\\Games\\HK\\hollow_knight.exe")],
        [_gone(7, "Hollow Knight", "D:\\Games\\Hollow Knight",
               "D:\\Games\\Hollow Knight\\hollow_knight.exe")])
    assert pairs == {"d:\\games\\hk": 7}


def test_different_exes_are_never_paired_however_alike_the_names():
    # Dark Souls II gone, Dark Souls III arrives: a sequel, not a rename
    assert folder_moves.pair_moves(
        [_cand("Dark Souls III", "D:\\G\\DS3", "D:\\G\\DS3\\DarkSoulsIII.exe")],
        [_gone(1, "Dark Souls II", "D:\\G\\DS2", "D:\\G\\DS2\\DarkSoulsII.exe")]
    ) == {}


def test_a_generic_exe_needs_the_names_to_agree_too():
    # every RPG Maker game is Game.exe — the exe alone says nothing
    gone = [_gone(1, "Rakuen", "D:\\G\\Rakuen", "D:\\G\\Rakuen\\Game.exe")]
    assert folder_moves.pair_moves(
        [_cand("To the Moon", "D:\\G\\To the Moon", "D:\\G\\To the Moon\\Game.exe")],
        gone) == {}
    assert folder_moves.pair_moves(
        [_cand("Rakuen Deluxe", "D:\\G\\Rakuen Deluxe",
               "D:\\G\\Rakuen Deluxe\\Game.exe")], gone) == {
        "d:\\g\\rakuen deluxe": 1}


def test_a_generic_exe_with_a_different_number_is_a_sequel():
    assert folder_moves.pair_moves(
        [_cand("Some RPG 2", "D:\\G\\Some RPG 2", "D:\\G\\Some RPG 2\\Game.exe")],
        [_gone(1, "Some RPG", "D:\\G\\Some RPG", "D:\\G\\Some RPG\\Game.exe")]
    ) == {}


def test_a_move_to_another_linked_folder_needs_the_names_to_agree():
    gone = [_gone(3, "Celeste", "D:\\A\\Celeste", "D:\\A\\Celeste\\Celeste.exe",
                  provider="folder-a")]
    assert folder_moves.pair_moves(
        [_cand("Celeste", "E:\\B\\Celeste", "E:\\B\\Celeste\\Celeste.exe",
               provider="folder-b")], gone) == {"e:\\b\\celeste": 3}
    assert folder_moves.pair_moves(
        [_cand("Mountain", "E:\\B\\Mountain", "E:\\B\\Mountain\\Celeste.exe",
               provider="folder-b")], gone) == {}


def test_one_old_game_is_offered_for_one_new_folder_only():
    # two copies turned up; the old entry can only become one of them, and the
    # closer name wins it
    pairs = folder_moves.pair_moves(
        [_cand("Hades backup", "D:\\G\\Hades backup", "D:\\G\\Hades backup\\Hades.exe"),
         _cand("Hades", "D:\\G\\Hades (1)", "D:\\G\\Hades (1)\\Hades.exe")],
        [_gone(4, "Hades", "D:\\G\\Hades", "D:\\G\\Hades\\Hades.exe")])
    assert pairs == {"d:\\g\\hades (1)": 4}


def test_a_path_inside_the_old_folder_follows_it():
    old, new = "D:\\Games\\Hades", "D:\\Games\\Hades 2024"
    assert folder_moves.carried("d:\\games\\hades\\Saves", old, new) == \
        "D:\\Games\\Hades 2024\\Saves"
    assert folder_moves.carried("D:\\Games\\Hades", old, new) == new
    # a sibling that merely STARTS with the same letters is not inside it
    assert folder_moves.carried("D:\\Games\\Hades II\\x.exe", old, new) == \
        "D:\\Games\\Hades II\\x.exe"
    assert folder_moves.carried("steam://run/1", old, new) == "steam://run/1"
    assert folder_moves.carried(None, old, new) is None


# ---- the scan offers the pair -----------------------------------------------

def _conn(base):
    config.ensure_data_layout(base)
    conn = db.connect(base / "library.db")
    db.migrate(conn)
    return conn


def _game_dir(root, name, exe):
    d = root / name
    d.mkdir(parents=True)
    (d / exe).write_bytes(b"x" * 100)
    return d


def _scan(path, *, skip_under=()):
    from app import scanner
    return scanner.scan_root(path, skip_under=skip_under)


def _rename_setup(tmp_path):
    """A linked folder holding Hades, which the user has played and loved, then
    renames on disk."""
    conn = _conn(tmp_path / "data")
    root = tmp_path / "Games"
    old = _game_dir(root, "Hades", "Hades.exe")
    rid = "folder-a"
    roots = [{"id": rid, "path": str(root), "name": "Games", "enabled": True}]
    scan_service.refresh_folder_games(conn, roots, scan_root=_scan)
    games_repo.add_detected_games(conn, rid, _scan(str(root)))
    gid = conn.execute("SELECT id FROM games").fetchone()[0]
    games_repo.set_favorite(conn, gid, True)
    games_repo.record_session(conn, gid, "2026-11-01T10:00:00+00:00",
                              "2026-11-01T12:00:00+00:00", 7200)
    new = root / "Hades (old save)"
    old.rename(new)
    return conn, roots, gid, old, new


def test_the_scan_offers_the_renamed_folder_as_the_same_game(tmp_path):
    conn, roots, gid, old, new = _rename_setup(tmp_path)
    res = scan_service.refresh_folder_games(conn, roots, scan_root=_scan)
    [cand] = res["folder-a"]["new"]
    assert cand["install_dir"] == str(new)
    same = cand["same_as"]
    assert same["id"] == gid and same["title"] == "Hades"
    assert same["install_dir"] == str(old)
    assert same["playtime_secs"] == 7200


def test_a_launcher_game_is_never_offered(tmp_path):
    conn = _conn(tmp_path / "data")
    root = tmp_path / "Games"
    _game_dir(root, "Hades 2024", "Hades.exe")
    # an Epic Hades whose folder is gone: not a linked folder, not ours to re-point
    games_repo.upsert_detected(conn, "epic", [DetectedGame(
        "hades", "Hades", str(tmp_path / "Epic" / "Hades"),
        exe_path=str(tmp_path / "Epic" / "Hades" / "Hades.exe"))])
    res = scan_service.refresh_folder_games(
        conn, [{"id": "folder-a", "path": str(root), "enabled": True}],
        scan_root=_scan)
    assert "same_as" not in res["folder-a"]["new"][0]


def test_a_game_whose_folder_is_still_there_is_never_offered(tmp_path):
    conn, roots, gid, old, new = _rename_setup(tmp_path)
    # the user COPIED it rather than renaming: both folders exist
    _game_dir(old.parent, old.name, "Hades.exe")
    res = scan_service.refresh_folder_games(conn, roots, scan_root=_scan)
    assert "same_as" not in res["folder-a"]["new"][0]


# ---- carrying it over -------------------------------------------------------

def test_yes_repoints_the_old_entry_and_keeps_everything(tmp_path):
    conn, roots, gid, old, new = _rename_setup(tmp_path)
    conn.execute("INSERT INTO save_backups (game_id, save_path) VALUES (?, ?)",
                 (gid, str(old / "Saves")))
    games_repo.set_play_actions(conn, gid, [
        {"name": "Config", "target": str(old / "config.exe"), "args": "",
         "is_uri": False}])
    conn.execute("UPDATE games SET install_size_bytes = 5 WHERE id = ?", (gid,))
    conn.commit()
    [cand] = scan_service.refresh_folder_games(
        conn, roots, scan_root=_scan)["folder-a"]["new"]
    before = conn.execute("SELECT COUNT(*) FROM games").fetchone()[0]

    g = folder_moves.move_game(conn, gid, cand)

    assert g["id"] == gid
    assert conn.execute("SELECT COUNT(*) FROM games").fetchone()[0] == before
    assert g["install_dir"] == str(new) and g["installed"] == 1
    assert g["exe_path"] == str(new / "Hades.exe")
    assert g["provider_game_id"] == cand["provider_game_id"]
    assert g["favorite"] == 1 and g["total_playtime_secs"] == 7200
    assert games_repo.list_sessions(conn, gid)
    assert conn.execute("SELECT save_path FROM save_backups WHERE game_id = ?",
                        (gid,)).fetchone()[0] == str(new / "Saves")
    assert json.loads(g["play_actions"])[0]["target"] == str(new / "config.exe")
    assert g["install_size_bytes"] is None          # measured again, not trusted
    # the user's decision is pinned, like a re-link
    assert {"exe_path", "install_dir"} <= games_repo.locked_set(conn, gid)
    # and the next scan neither offers it again nor greys it out
    res = scan_service.refresh_folder_games(conn, roots, scan_root=_scan)
    assert res["folder-a"]["new"] == [] and res["folder-a"]["missing"] == 0
    assert games_repo.get_game(conn, gid)["installed"] == 1


def test_an_exe_the_user_chose_follows_the_folder(tmp_path):
    conn, roots, gid, old, new = _rename_setup(tmp_path)
    (new / "bin").mkdir()
    (new / "bin" / "Hades_DX12.exe").write_bytes(b"y")
    games_repo.relink(conn, gid, str(old / "bin" / "Hades_DX12.exe"), str(old))
    [cand] = scan_service.refresh_folder_games(
        conn, roots, scan_root=_scan)["folder-a"]["new"]
    g = folder_moves.move_game(conn, gid, cand)
    assert g["exe_path"] == str(new / "bin" / "Hades_DX12.exe")


def test_a_move_onto_a_folder_already_in_the_library_is_refused(tmp_path):
    conn, roots, gid, old, new = _rename_setup(tmp_path)
    [cand] = scan_service.refresh_folder_games(
        conn, roots, scan_root=_scan)["folder-a"]["new"]
    games_repo.add_detected_games(conn, "folder-a", [DetectedGame(
        cand["provider_game_id"], "Hades copy", cand["install_dir"],
        exe_path=cand["exe_path"])])
    with pytest.raises(folder_moves.MoveRefused):
        folder_moves.move_game(conn, gid, cand)
    assert games_repo.get_game(conn, gid)["install_dir"] == str(old)


def test_a_launcher_game_cannot_be_moved(tmp_path):
    conn, roots, gid, old, new = _rename_setup(tmp_path)
    conn.execute("UPDATE games SET provider = 'steam' WHERE id = ?", (gid,))
    conn.commit()
    with pytest.raises(folder_moves.MoveRefused):
        folder_moves.move_game(conn, gid, _cand(
            "Hades", str(new), str(new / "Hades.exe")))


# ---- the API ----------------------------------------------------------------

def _app_with_root(tmp_path):
    data = tmp_path / "data"
    app = create_app(data)
    root = tmp_path / "Games"
    old = _game_dir(root, "Hades", "Hades.exe")
    client = app.test_client()
    fid = client.post("/api/folders", json={"path": str(root)}).get_json()[
        "folder"]["id"]
    [c] = client.post("/api/folders/scan").get_json()["candidates"]
    client.post("/api/folders/confirm", json={"games": [c]})
    gid = client.get("/api/games").get_json()[0]["id"]
    new = root / "Hades 2024"
    old.rename(new)
    return client, fid, gid, new


def test_the_api_moves_the_game_and_the_next_scan_is_quiet(tmp_path):
    client, fid, gid, new = _app_with_root(tmp_path)
    [c] = client.post("/api/folders/scan").get_json()["candidates"]
    assert c["same_as"]["id"] == gid
    res = client.post("/api/folders/move", json={"game_id": gid, "candidate": c})
    assert res.status_code == 200, res.get_json()
    games = client.get("/api/games").get_json()
    assert [(g["id"], g["install_dir"]) for g in games] == [(gid, str(new))]
    assert client.post("/api/folders/scan").get_json()["candidates"] == []


def test_the_api_refuses_a_folder_that_is_not_there(tmp_path):
    client, fid, gid, new = _app_with_root(tmp_path)
    [c] = client.post("/api/folders/scan").get_json()["candidates"]
    c = {**c, "install_dir": str(new) + "-nope",
         "exe_path": str(new) + "-nope\\Hades.exe"}
    res = client.post("/api/folders/move", json={"game_id": gid, "candidate": c})
    assert res.status_code == 400
    assert client.get("/api/games").get_json()[0]["installed"] == 0


def test_the_api_refuses_a_folder_outside_the_users_linked_folders(tmp_path):
    client, fid, gid, new = _app_with_root(tmp_path)
    [c] = client.post("/api/folders/scan").get_json()["candidates"]
    res = client.post("/api/folders/move", json={
        "game_id": gid, "candidate": {**c, "provider": "folder-bogus"}})
    assert res.status_code == 400


# ---- the question still reaches the user when no pop-up opens --------------

def test_an_automatic_scan_leaves_the_user_a_notice(tmp_path):
    conn, roots, gid, old, new = _rename_setup(tmp_path)
    conn.close()
    sched = ScanScheduler(
        tmp_path / "data" / "library.db", tmp_path / "data", [], [], None,
        has_keys=lambda: False,
        settings_loader=lambda: {"auto_scan": {}, "scan_roots": roots},
        scan_root=_scan)
    sched.run_once()
    sched.run_once()                     # asked once, not once per cycle
    conn = db.connect(tmp_path / "data" / "library.db")
    [n] = [n for n in notices.unseen(conn) if n["kind"] == "moved"]
    assert "Hades" in n["title"]
    assert "same game" in n["body"]


def test_answering_settles_the_notice(tmp_path):
    conn, roots, gid, old, new = _rename_setup(tmp_path)
    [cand] = scan_service.refresh_folder_games(
        conn, roots, scan_root=_scan)["folder-a"]["new"]
    folder_moves.leave_notices(conn, [cand])
    assert [n["kind"] for n in notices.unseen(conn)] == ["moved"]
    folder_moves.move_game(conn, gid, cand)
    assert notices.unseen(conn) == []


def test_adding_the_folder_as_new_settles_only_its_own_notice(tmp_path):
    conn = _conn(tmp_path)
    for ref in ("1>d:\g\hades_1", "2>d:\g\hadesx1"):
        notices.add(conn, folder_moves.NOTICE_KIND, ref, title="t")
    folder_moves.settle(conn, "d:\g\hades_1")
    assert [n["ref"] for n in notices.unseen(conn)] == ["2>d:\g\hadesx1"]
