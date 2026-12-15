"""Battle.net: one table, so an installed game and an owned game are one row.

The detector and the account sync each kept their own table of Blizzard
products and disagreed: Hearthstone was `hs_beta` on the disk side and `wtcg` on
the account side, Heroes of the Storm `heroes` and `hero`. Installing either
made it appear twice (one "installed", one "owned") and neither row carried both
facts. Diablo IV existed on the disk side only. (Audit repro: `d_battlenet_ids`.)
"""
from app import db, scan_service
from app.db import games_repo
from app.providers import battlenet as bn
from app.sync import connections_repo
from app.sync.battlenet_sync import BattleNetSyncConnector


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def installed(*names):
    entries = [{"key_name": n, "display_name": n, "install_location": rf"C:\Games\{n}"}
               for n in names]
    return bn.BattleNetProvider(reader=lambda: entries, find_exe=lambda f: None,
                                is_dir=lambda p: True)


def owned(tmp_path, *title_ids):
    connections_repo.save(tmp_path, "battlenet", {"data": {"games": {
        "gameAccounts": [{"titleId": t} for t in title_ids]}, "classic": None}})
    return BattleNetSyncConnector(tmp_path).fetch_owned()


# --- the bug, end to end -----------------------------------------------------------

def test_installed_and_owned_land_on_one_row_each(tmp_path):
    conn = make_conn(tmp_path)
    detected = installed("Hearthstone", "Heroes of the Storm", "Overwatch",
                         "Diablo IV").detect_installed()
    # Hearthstone, Heroes, Overwatch, Diablo IV — as the account API names them
    mine = owned(tmp_path, "1465140039", "1214607983", "5272175", "4613486")

    games_repo.upsert_detected(conn, "battlenet", detected)
    games_repo.upsert_owned(conn, "battlenet", mine)

    rows = [dict(r) for r in conn.execute(
        "SELECT title, provider_game_id, installed, owned FROM games ORDER BY title")]
    assert [(r["title"], r["installed"], r["owned"]) for r in rows] == [
        ("Diablo IV", 1, 1), ("Hearthstone", 1, 1),
        ("Heroes of the Storm", 1, 1), ("Overwatch", 1, 1)]


def test_the_detector_and_the_sync_name_every_product_alike(tmp_path):
    for p in bn.PRODUCTS:
        if not p.code:
            continue
        det = installed(p.name).detect_installed()[0]
        got = owned(tmp_path, p.title_id)[0]
        assert det.provider_game_id == got.provider_game_id == p.id, p
        assert det.title == got.title == p.name, p


# --- the table itself ----------------------------------------------------------------

def test_ids_and_title_ids_are_unique_and_ids_are_lowercase():
    assert len({p.id for p in bn.PRODUCTS}) == len(bn.PRODUCTS)
    assert len({p.title_id for p in bn.PRODUCTS}) == len(bn.PRODUCTS)
    assert all(p.id == p.id.lower() for p in bn.PRODUCTS)


def test_a_title_id_is_the_launch_code_read_as_ascii_bytes():
    """Blizzard's titleId for b"WTCG" is 1465140039 — true of every product the
    account API has been seen to send. It is what lets a product be added from
    its launch code alone, and the reason Diablo IV's (derived, not yet seen in
    a capture) is believable."""
    for p in bn.PRODUCTS:
        if p.code:
            assert p.title_id == str(int.from_bytes(p.code.encode("ascii"), "big")), p


def test_the_ids_the_old_sync_table_used_still_name_the_same_rows():
    """A real library holds owned rows under these ids. Unifying the tables
    must not re-key a single one of them."""
    old = {"21297": "s1", "21298": "s2", "5730135": "wow", "5272175": "pro",
           "22323": "w3", "1465140039": "wtcg", "1214607983": "hero", "17459": "d3",
           "5198665": "osi", "1329875278": "odin", "1447645266": "vipr",
           "1514493267": "zeus", "1464615513": "wlby", "1146311730": "1146311730",
           "1381257807": "rtro"}
    for title_id, row_id in old.items():
        assert bn.product_for_title_id(title_id).id == row_id, title_id


def test_the_old_detector_ids_all_have_a_new_home():
    assert bn.LEGACY_IDS == {"hs_beta": "wtcg", "heroes": "hero", "fenris": "fen"}
    assert all(bn.product_for_id(new) for new in bn.LEGACY_IDS.values())


def test_launch_uris_use_the_battlenet_launch_code():
    det = {g.title: g.launch_uri for g in installed(
        "Hearthstone", "Heroes of the Storm", "Diablo IV").detect_installed()}
    assert det == {"Hearthstone": "battlenet://WTCG",
                   "Heroes of the Storm": "battlenet://Hero",
                   "Diablo IV": "battlenet://Fen"}


def test_an_account_only_product_has_no_launch_uri_and_keeps_its_numeric_id(tmp_path):
    destiny = owned(tmp_path, "1146311730")[0]
    assert (destiny.provider_game_id, destiny.title, destiny.store_url) == (
        "1146311730", "Destiny 2", None)


# --- a game that is a version of another: World of Warcraft: Forever ---------------------
# Forever (Nov 2026) has no account entry of its own: it is a "Game Version" under
# World of Warcraft, played on the same subscription. Blizzard's list says only
# "World of Warcraft" (a real capture says exactly that), so mapping one entry
# to one game could never show it — in the Library or in couch mode.

def test_a_wow_account_brings_wow_forever_with_it(tmp_path):
    got = {g.provider_game_id: (g.title, g.store_url)
           for g in owned(tmp_path, 5730135)}      # an int, as the real capture has it
    assert got == {"wow": ("World of Warcraft", "battlenet://WoW"),
                   "wowf": ("World of Warcraft: Forever", "battlenet://WoWF")}


def test_forever_comes_only_with_a_wow_account(tmp_path):
    assert [g.provider_game_id for g in owned(tmp_path, "1465140039")] == ["wtcg"]


def test_forever_is_listed_once_if_blizzard_ever_lists_it_as_well(tmp_path):
    forever = bn.product_for_id("wowf")
    ids = [g.provider_game_id for g in owned(tmp_path, "5730135", forever.title_id)]
    assert sorted(ids) == ["wow", "wowf"]


def test_an_installed_forever_is_the_row_the_account_brings(tmp_path):
    for spelling in ("World of Warcraft: Forever", "WoW Forever"):
        (det,) = installed(spelling).detect_installed()
        assert (det.provider_game_id, det.title, det.launch_uri) == (
            "wowf", "World of Warcraft: Forever", "battlenet://WoWF"), spelling

    conn = make_conn(tmp_path)
    games_repo.upsert_detected(
        conn, "battlenet", installed("World of Warcraft: Forever").detect_installed())
    games_repo.upsert_owned(conn, "battlenet", owned(tmp_path, 5730135))
    assert [tuple(r) for r in conn.execute(
        "SELECT title, installed, owned FROM games ORDER BY title")] == [
        ("World of Warcraft", 0, 1), ("World of Warcraft: Forever", 1, 1)]


def test_the_classic_list_folds_onto_the_same_ids(tmp_path):
    connections_repo.save(tmp_path, "battlenet", {"data": {
        "games": {"gameAccounts": []},
        "classic": {"classicGames": [{"localizedGameName": "StarCraft"},
                                     {"localizedGameName": "Diablo\xa0II"}]}}})
    got = {g.provider_game_id: g for g in BattleNetSyncConnector(tmp_path).fetch_owned()}
    assert got["s1"].title == "StarCraft Remastered"
    assert "Diablo II" in got                         # unknown to the table: by name


# --- rows written under the old detector ids ---------------------------------------------

def seed_legacy(conn, *, legacy_id="hs_beta", canonical_id="wtcg", legacy=True,
                canonical=True):
    """Ids the OLD detector wrote next to ids the sync wrote."""
    if legacy:
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id, install_dir,"
            " installed, added_at, updated_at) VALUES ('Hearthstone', 'hearthstone',"
            " 'battlenet', ?, 'C:\\Games\\Hearthstone', 1, '2026-01-01', '2026-01-01')",
            (legacy_id,))
    if canonical:
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id, installed,"
            " owned, account_playtime_secs, store_url, added_at, updated_at)"
            " VALUES ('Hearthstone', 'hearthstone', 'battlenet', ?, 0, 1, 3600,"
            " 'battlenet://WTCG', '2026-01-01', '2026-01-01')", (canonical_id,))
    conn.commit()


def rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM games ORDER BY id")]


def test_a_lone_legacy_row_is_re_keyed_with_everything_it_holds(tmp_path):
    conn = make_conn(tmp_path)
    seed_legacy(conn, canonical=False)
    games_repo.set_favorite(conn, 1, True)
    games_repo.record_session(conn, 1, "2026-02-01T10:00:00+00:00",
                              "2026-02-01T11:00:00+00:00", 3600)

    scan_service.fold_renamed_ids(conn, "battlenet", bn.LEGACY_IDS)

    (only,) = rows(conn)
    assert (only["id"], only["provider_game_id"], only["favorite"],
            only["total_playtime_secs"]) == (1, "wtcg", 1, 3600)


def test_a_legacy_row_with_nothing_of_user_in_it_gives_way_to_the_account_row(tmp_path):
    conn = make_conn(tmp_path)
    seed_legacy(conn)

    scan_service.fold_renamed_ids(conn, "battlenet", bn.LEGACY_IDS)

    (only,) = rows(conn)
    assert (only["provider_game_id"], only["owned"], only["account_playtime_secs"]) == (
        "wtcg", 1, 3600)


def test_a_legacy_row_with_user_data_wins_and_takes_the_account_facts(tmp_path):
    conn = make_conn(tmp_path)
    seed_legacy(conn)                                    # id 1 legacy, id 2 canonical
    games_repo.set_notes(conn, 1, "ranked ladder this season")
    games_repo.record_session(conn, 1, "2026-02-01T10:00:00+00:00",
                              "2026-02-01T11:00:00+00:00", 3600)

    scan_service.fold_renamed_ids(conn, "battlenet", bn.LEGACY_IDS)

    (only,) = rows(conn)
    assert only["id"] == 1 and only["provider_game_id"] == "wtcg"
    assert only["notes"] == "ranked ladder this season"
    assert only["total_playtime_secs"] == 3600
    assert (only["owned"], only["account_playtime_secs"], only["store_url"]) == (
        1, 3600, "battlenet://WTCG")                     # what the account row knew
    assert conn.execute("SELECT COUNT(*) FROM play_sessions").fetchone()[0] == 1


def test_when_both_rows_hold_user_data_neither_is_touched(tmp_path):
    conn = make_conn(tmp_path)
    seed_legacy(conn)
    games_repo.set_favorite(conn, 1, True)
    games_repo.set_notes(conn, 2, "mine too")

    scan_service.fold_renamed_ids(conn, "battlenet", bn.LEGACY_IDS)

    assert [r["provider_game_id"] for r in rows(conn)] == ["hs_beta", "wtcg"]


def test_a_tag_on_the_legacy_row_counts_as_user_data(tmp_path):
    from app.db import tags_repo
    conn = make_conn(tmp_path)
    seed_legacy(conn)
    tag = tags_repo.create_tag(conn, "Card games", "#ff0000")
    tags_repo.set_game_tags(conn, 1, [tag["id"]])

    scan_service.fold_renamed_ids(conn, "battlenet", bn.LEGACY_IDS)

    (only,) = rows(conn)
    assert only["id"] == 1                               # the tagged one survived
    assert conn.execute("SELECT COUNT(*) FROM game_tags").fetchone()[0] == 1


def test_folding_twice_changes_nothing_more(tmp_path):
    conn = make_conn(tmp_path)
    seed_legacy(conn)
    scan_service.fold_renamed_ids(conn, "battlenet", bn.LEGACY_IDS)
    after_one = rows(conn)
    assert scan_service.fold_renamed_ids(conn, "battlenet", bn.LEGACY_IDS) == 0
    assert rows(conn) == after_one


def test_another_providers_row_with_the_same_id_is_left_alone(tmp_path):
    conn = make_conn(tmp_path)
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id, installed,"
        " added_at, updated_at) VALUES ('Heroes', 'heroes', 'steam', 'heroes', 1,"
        " '2026-01-01', '2026-01-01')")
    conn.commit()
    scan_service.fold_renamed_ids(conn, "battlenet", bn.LEGACY_IDS)
    assert [(r["provider"], r["provider_game_id"]) for r in rows(conn)] == [
        ("steam", "heroes")]


def test_a_scan_folds_the_old_ids_before_it_detects(tmp_path):
    """The whole point: after upgrading, the first scan leaves ONE Hearthstone."""
    conn = make_conn(tmp_path)
    seed_legacy(conn)
    games_repo.set_favorite(conn, 1, True)

    provider = installed("Hearthstone")
    scan_service.scan_installed(conn, [provider])

    (only,) = rows(conn)
    assert (only["provider_game_id"], only["installed"], only["owned"],
            only["favorite"]) == ("wtcg", 1, 1, 1)


def test_a_failing_fold_does_not_stop_the_scan(tmp_path, monkeypatch):
    conn = make_conn(tmp_path)

    def boom(*a, **k):
        raise RuntimeError("fold exploded")
    monkeypatch.setattr(scan_service, "fold_renamed_ids", boom)
    result = scan_service.scan_installed(conn, [installed("Overwatch")])
    assert result["battlenet"]["added"] == 1
