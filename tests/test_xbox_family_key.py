"""Xbox: a game is keyed by what stays the same when it updates.

PS-11. The detector used the registry subkey of the package as the game's id,
and that subkey is the PackageFullName — `<Name>_<Version>_<Arch>_<ResourceId>_<PublisherId>`.
The version is IN it, so every Game Pass update looked like a brand-new game: a
second row appeared, the old one went `installed = 0`, and the playtime, hearts
and notes stayed behind on a card that no longer launched anything. The package
FAMILY name (`<Name>_<PublisherId>`) is the same for every version.

Nothing here needs a real Xbox install: the derivation is a string rule on an id
the detector already has, and the registry is faked.
"""
from app import db, scan_service
from app.db import games_repo
from app.providers import xbox

V1 = "Microsoft.624F8B84B80_1.2.3.0_x64__8wekyb3d8bbwe"
V2 = "Microsoft.624F8B84B80_1.3.0.0_x64__8wekyb3d8bbwe"
FAMILY = "Microsoft.624F8B84B80_8wekyb3d8bbwe"


def package(full_name, root="C:\\XboxGames\\Forza", name="Forza Horizon 5"):
    return {"name": name, "package_id": full_name, "install_location": root,
            "aumid": f"{FAMILY}!App"}


def provider(*packages):
    return xbox.XboxProvider(lister=lambda: list(packages), is_dir=lambda p: True)


def make_conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def rows(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM games ORDER BY id")]


# --- the rule --------------------------------------------------------------------------

def test_family_name_drops_the_version_and_the_architecture():
    assert xbox.family_name(V1) == FAMILY
    assert xbox.family_name(V2) == FAMILY


def test_family_name_keeps_a_resource_id_out_of_it():
    assert xbox.family_name("Pkg.Name_1.0.0.0_neutral_split.scale-100_abc123") == "Pkg.Name_abc123"


def test_family_name_of_something_that_is_not_a_full_name_is_none():
    for odd in ("", "Microsoft.624F8B84B80_8wekyb", "a_b_c", "not a package"):
        assert xbox.family_name(odd) is None


# --- detection ------------------------------------------------------------------------------

def test_the_detector_keys_a_game_by_its_family():
    (game,) = provider(package(V1)).detect_installed()
    assert game.provider_game_id == FAMILY


def test_an_id_that_is_not_a_full_name_is_kept_as_it_was():
    (game,) = provider(package("Microsoft.624F8B84B80_8wekyb")).detect_installed()
    assert game.provider_game_id == "Microsoft.624F8B84B80_8wekyb"


def test_two_versions_present_at_once_are_one_game_and_the_newest_wins():
    """Mid-update both versions sit in the repository for a while."""
    games = provider(package(V1, root="C:\\old"), package(V2, root="C:\\new")).detect_installed()
    assert [(g.provider_game_id, g.install_dir) for g in games] == [(FAMILY, "C:\\new")]
    games = provider(package(V2, root="C:\\new"), package(V1, root="C:\\old")).detect_installed()
    assert [g.install_dir for g in games] == ["C:\\new"]


def test_different_games_stay_different():
    other = "Publisher.Other_2.0.0.0_x64__8wekyb3d8bbwe"
    games = provider(package(V1), package(other, name="Other")).detect_installed()
    assert len(games) == 2


# --- an update is not a new game ------------------------------------------------------------------

def test_an_update_keeps_the_one_row_and_everything_on_it(tmp_path):
    conn = make_conn(tmp_path)
    scan_service.scan_installed(conn, [provider(package(V1, root="C:\\v1"))])
    games_repo.set_favorite(conn, 1, True)
    games_repo.record_session(conn, 1, "2026-02-01T10:00:00+00:00",
                              "2026-02-01T12:00:00+00:00", 7200)

    scan_service.scan_installed(conn, [provider(package(V2, root="C:\\v2"))])

    (only,) = rows(conn)
    assert (only["favorite"], only["total_playtime_secs"], only["installed"]) == (1, 7200, 1)
    assert only["install_dir"] == "C:\\v2"


# --- rows the old detector already wrote -------------------------------------------------------------

def test_a_row_keyed_by_a_full_name_is_re_keyed_to_the_family(tmp_path):
    conn = make_conn(tmp_path)
    games_repo.upsert_detected(conn, "xbox", [xbox.XboxProvider(
        lister=lambda: [package("Microsoft.624F8B84B80_8wekyb")],
        is_dir=lambda p: True).detect_installed()[0]])
    conn.execute("UPDATE games SET provider_game_id = ? WHERE id = 1", (V1,))
    conn.commit()
    games_repo.set_favorite(conn, 1, True)

    scan_service.scan_installed(conn, [provider(package(V2))])

    (only,) = rows(conn)
    assert (only["id"], only["provider_game_id"], only["favorite"]) == (1, FAMILY, 1)


def test_several_bare_old_versions_collapse_into_one_row(tmp_path):
    conn = make_conn(tmp_path)
    for version in ("1.0.0.0", "1.1.0.0", "1.2.0.0"):
        full = f"Microsoft.624F8B84B80_{version}_x64__8wekyb3d8bbwe"
        games_repo.upsert_detected(conn, "xbox", [xbox.XboxProvider(
            lister=lambda full=full: [package(full)],
            is_dir=lambda p: True).detect_installed()[0]])
        conn.execute("UPDATE games SET provider_game_id = ? WHERE provider_game_id = ?",
                     (full, FAMILY))
        conn.commit()
    assert len(rows(conn)) == 3

    scan_service.scan_installed(conn, [provider(package(V2))])

    (only,) = rows(conn)
    assert only["provider_game_id"] == FAMILY and only["installed"] == 1


def test_old_versions_that_each_hold_the_users_data_are_never_merged_or_deleted(tmp_path):
    conn = make_conn(tmp_path)
    for n, version in enumerate(("1.0.0.0", "1.1.0.0"), start=1):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id, installed,"
            " notes, added_at, updated_at) VALUES ('Forza', 'forza', 'xbox', ?, 0, ?,"
            " '2026-01-01', '2026-01-01')",
            (f"Microsoft.624F8B84B80_{version}_x64__8wekyb3d8bbwe", f"note {n}"))
    conn.commit()

    scan_service.scan_installed(conn, [provider(package(V2))])

    assert sorted(r["notes"] for r in rows(conn) if r["notes"]) == ["note 1", "note 2"]


def test_the_xbox_provider_hands_the_scan_its_old_ids(tmp_path):
    conn = make_conn(tmp_path)
    for full in (V1, "plain-id-with-no-underscores"):
        conn.execute(
            "INSERT INTO games (title, sort_title, provider, provider_game_id, installed,"
            " added_at, updated_at) VALUES ('x', 'x', 'xbox', ?, 0, '2026-01-01', '2026-01-01')",
            (full,))
    conn.commit()
    assert xbox.XboxProvider.legacy_ids(conn) == {V1: FAMILY}
