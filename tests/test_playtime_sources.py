"""ONE playtime definition, every source in it (migration 0035; the SUM,
migration 0040).

A game's hours are the SUM of every launcher: what orbit timed, the hours the
user typed, the game's own store (its account number or an import's reading of
that same store, counted once) and every other launcher an import reports, or
the one source the user picked on the game page. The game page lists each
launcher beside the hours it recorded. `games_repo.effective_playtime` is that
definition, `hours_by_launcher` the view's rows (they add up to it), and
game-signals.js `effectiveSecs` its mirror; all read the same case table
(tests/js/fixtures/playtime-cases.json), and every Python page that ranks or
totals hours is checked here against a game whose ONLY hours were imported and
one whose only hours the user typed: a page that still reads two columns would
call them unplayed.
"""
import ast
import json
import re
from pathlib import Path

import pytest

from app import db, dlc_deals, folder_moves, orbit_achievements, storage, studios
from app.db import games_repo

import app.db as dbpkg

ROOT = Path(__file__).resolve().parents[1]
CASES = json.loads((ROOT / "tests" / "js" / "fixtures" / "playtime-cases.json")
                   .read_text(encoding="utf-8"))
H = 3600


@pytest.mark.parametrize("case", CASES["hours"], ids=lambda c: c["why"])
def test_the_hours_table_python_reads(case):
    assert games_repo.effective_playtime(case["game"]) == case["secs"]


def _one_game(tmp_path, case):
    """A library holding just the case's game, its sources filed, refreshed."""
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    g = case["game"]
    conn.execute(
        f"INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        f" total_playtime_secs, account_playtime_secs, manual_playtime_secs,"
        f" playtime_pick, added_at, updated_at) VALUES ({games_repo.NEXT_GAME_ID},"
        " 'G', 'g', ?, '1', ?, ?, ?, ?, '2026-01-01', '2026-01-01')",
        (g["provider"], g.get("total_playtime_secs") or 0,
         g.get("account_playtime_secs"), g.get("manual_playtime_secs"),
         g.get("playtime_pick")))
    conn.executemany("INSERT INTO playtime_sources (game_id, source, secs)"
                     " VALUES (1, ?, ?)", case["sources"])
    games_repo.refresh_imported_hours(conn)
    conn.commit()
    return conn


@pytest.mark.parametrize("case", CASES["launchers"], ids=lambda c: c["why"])
def test_each_launcher_counts_once_and_the_view_adds_up_to_the_total(tmp_path, case):
    """The columns the refresh writes, the total, and the per-launcher view
    are ONE grouping of the sources: the rows the user sees when they click the
    hours add up to exactly the number every other page shows."""
    conn = _one_game(tmp_path, case)
    g = games_repo.get_game(conn, 1)
    assert {k: g[k] for k in case["columns"]} == case["columns"]
    assert games_repo.effective_playtime(g) == case["secs"]
    view = games_repo.hours_by_launcher(g, games_repo.playtime_sources_for(conn, 1))
    assert [[r["key"], r["secs"]] for r in view["launchers"]] == case["launchers"]
    assert view["total"] == case["secs"]
    assert sum(r["counted_secs"] for r in view["launchers"]) == case["secs"]


def test_the_view_shows_every_reading_of_a_launcher_read_twice(tmp_path):
    """"make them seable as different sources": Steam's own number and GOG
    Galaxy's reading of Steam both stay visible under the one Steam row."""
    case = CASES["launchers"][0]
    conn = _one_game(tmp_path, case)
    g = games_repo.get_game(conn, 1)
    steam = games_repo.hours_by_launcher(
        g, games_repo.playtime_sources_for(conn, 1))["launchers"][0]
    assert steam["key"] == "steam" and steam["readings"] == [
        {"source": "account", "secs": 1234000},
        {"source": "galaxy:steam", "secs": 1200000}]


@pytest.mark.parametrize("case", CASES["last_played"], ids=lambda c: c["why"])
def test_the_last_played_table_python_reads(case):
    assert games_repo.effective_last_played(case["game"]) == case["last"]


def test_the_imported_columns_have_one_writer():
    """`imported_playtime_secs`, `picked_import_secs` and
    `imported_last_played_at` are copies of `playtime_sources`; a second writer
    is how a copy drifts. Only `refresh_imported_hours` may SET them."""
    writes = re.compile(r"\b(imported_playtime_secs|picked_import_secs|"
                        r"store_import_secs|imported_last_played_at)\s*=", re.I)
    offenders = []
    for p in (ROOT / "app").rglob("*.py"):
        tree = ast.parse(p.read_text(encoding="utf-8"))
        for fn in ast.walk(tree):
            if (not isinstance(fn, (ast.FunctionDef, ast.AsyncFunctionDef))
                    or fn.name == "refresh_imported_hours"):
                continue
            offenders += [f"{p.name}:{fn.name}" for c in ast.walk(fn)
                          if isinstance(c, ast.Constant) and isinstance(c.value, str)
                          and "UPDATE" in c.value.upper() and writes.search(c.value)]
    assert offenders == [], offenders


def test_refresh_writes_each_launcher_the_pick_and_the_newest_date(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    conn.execute(f"INSERT INTO games (id, title, sort_title, provider, added_at,"
                 f" updated_at) VALUES ({games_repo.NEXT_GAME_ID}, 'F', 'f', 'epic',"
                 " '2026-01-01', '2026-01-01')")
    games_repo.replace_imported_hours(conn, "galaxy", [
        (1, "galaxy:xbox", 760 * H, "2023-12-28T07:21:25+00:00"),
        (1, "galaxy:epic", 66 * H, "2024-02-01T00:00:00+00:00")])
    conn.commit()
    g = games_repo.get_game(conn, 1)
    # an Epic game: Epic is its own store, Xbox another launcher — both count
    assert (g["imported_playtime_secs"], g["store_import_secs"], g["picked_import_secs"],
            g["imported_last_played_at"]) == (760 * H, 66 * H, None,
                                              "2024-02-01T00:00:00+00:00")
    assert games_repo.effective_playtime(g) == 826 * H
    games_repo.set_playtime_pick(conn, 1, "galaxy:epic")
    assert games_repo.get_game(conn, 1)["picked_import_secs"] == 66 * H
    assert games_repo.effective_playtime(games_repo.get_game(conn, 1)) == 66 * H
    # the source goes away: the pick stays the user's, the number falls back to the sum
    games_repo.replace_imported_hours(conn, "galaxy", [(1, "galaxy:xbox", 760 * H, None)])
    conn.commit()
    g = games_repo.get_game(conn, 1)
    assert (g["playtime_pick"], g["picked_import_secs"], g["store_import_secs"]) == (
        "galaxy:epic", None, None)
    assert games_repo.effective_playtime(g) == 760 * H


def test_a_pick_must_name_a_source_the_game_has(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    conn.execute(f"INSERT INTO games (id, title, sort_title, provider, added_at,"
                 f" updated_at) VALUES ({games_repo.NEXT_GAME_ID}, 'F', 'f', 'epic',"
                 " '2026-01-01', '2026-01-01')")
    conn.execute("INSERT INTO playtime_sources VALUES (1, 'galaxy:xbox', 60, NULL)")
    conn.commit()
    ok = games_repo.valid_playtime_pick
    assert ok(conn, 1, None) and ok(conn, 1, "orbit") and ok(conn, 1, "account")
    assert ok(conn, 1, "manual")        # the hours the user typed are a source too
    assert ok(conn, 1, "galaxy:xbox")
    assert not ok(conn, 1, "galaxy:epic") and not ok(conn, 1, 3) and not ok(conn, 1, "")


def test_deleting_a_game_takes_its_sources_with_it(tmp_path):
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    conn.execute(f"INSERT INTO games (id, title, sort_title, provider, added_at,"
                 f" updated_at) VALUES ({games_repo.NEXT_GAME_ID}, 'M', 'm', 'manual',"
                 " '2026-01-01', '2026-01-01')")
    conn.execute("INSERT INTO playtime_sources VALUES (1, 'galaxy:xbox', 60, NULL)")
    conn.commit()
    games_repo.delete_game(conn, 1)
    assert conn.execute("SELECT COUNT(*) FROM playtime_sources").fetchone()[0] == 0


# --- every Python page that ranks or totals hours --------------------------------

def _library(tmp_path):
    """Four games: one only Galaxy knows hours for (the biggest), one orbit
    timed, one the Steam account reports (and Galaxy reads again — one
    launcher, counted once), one whose only hours the user typed."""
    conn = db.connect(tmp_path / "library.db")
    db.migrate(conn)
    for gid, title, provider, total, account, typed in (
            (1, "Timed here", "folder-abc", 50 * H, None, None),
            (2, "On Steam", "steam", 0, 200 * H, None),
            (3, "On Xbox", "epic", 0, None, None),
            (4, "Typed by hand", "folder-abc", 0, None, 30 * H)):
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " owned, installed, install_dir, igdb_id, total_playtime_secs,"
            " account_playtime_secs, manual_playtime_secs, dlcs, added_at,"
            " updated_at) VALUES"
            " (?, ?, ?, ?, ?, 1, 1, ?, ?, ?, ?, ?, ?, '2026-01-01', '2026-01-01')",
            (gid, title, title.lower(), provider, str(gid), f"Z:\\gone\\{gid}",
             100 + gid, total, account, typed,
             json.dumps([{"name": f"{title} DLC"}])))
    games_repo.replace_imported_hours(
        conn, "galaxy", [(3, "galaxy:xbox", 760 * H, "2023-12-28T07:21:25+00:00"),
                         (2, "galaxy:steam", 190 * H, None)])
    conn.commit()
    return conn


def test_the_stats_deck_counts_and_ranks_imported_and_typed_hours(tmp_path):
    stats = games_repo.compute_stats(_library(tmp_path))
    assert stats["totals"]["playtime_secs"] == (50 + 200 + 760 + 30) * H
    assert [g["title"] for g in stats["top_games"]] == [
        "On Xbox", "On Steam", "Timed here", "Typed by hand"]


def test_the_orbit_badges_count_what_the_stats_deck_counts(tmp_path):
    conn = _library(tmp_path)
    facts = orbit_achievements.gather_facts(conn)
    assert facts["playtime_secs"] == games_repo.compute_stats(conn)["totals"]["playtime_secs"]


def test_the_studio_seed_and_the_dlc_deals_rank_by_the_one_definition(tmp_path):
    conn = _library(tmp_path)
    asked = []

    class IGDB:
        def developers_for(self, ids):
            asked.append(list(ids))
            return []
    studios.followed(conn, {"followed_studios": None}, lambda p: None,
                     igdb_factory=lambda: IGDB())
    assert asked == [[103, 102, 101, 104]]
    assert [t for _, _, t in dlc_deals.gather_dlc_names(conn)] == [
        "On Xbox", "On Steam", "Timed here", "Typed by hand"]


def test_the_user_pick_reaches_every_page(tmp_path):
    conn = _library(tmp_path)
    games_repo.set_playtime_pick(conn, 3, "orbit")      # "count only what orbit saw"
    assert games_repo.compute_stats(conn)["totals"]["playtime_secs"] == 280 * H
    assert orbit_achievements.gather_facts(conn)["playtime_secs"] == 280 * H
    assert [t for _, _, t in dlc_deals.gather_dlc_names(conn)][0] == "On Steam"


def test_the_disk_page_and_the_folder_question_carry_imported_hours(tmp_path):
    conn = _library(tmp_path)
    rows = {r["id"]: r for r in storage.storage_list(conn)}
    assert games_repo.effective_playtime(rows[3]) == 760 * H
    assert games_repo.effective_playtime(rows[4]) == 30 * H
    assert games_repo.effective_last_played(rows[3]) == "2023-12-28T07:21:25+00:00"
    conn.execute("UPDATE games SET provider = 'folder-abc' WHERE id = 3")
    conn.commit()
    gone = {g["id"]: g for g in folder_moves.gone_folder_games(conn, is_dir=lambda p: False)}
    assert games_repo.effective_playtime(gone[3]) == 760 * H
    assert games_repo.effective_playtime(gone[4]) == 30 * H


# --- migration 0040: the columns an old library already holds ---------------------

def test_migration_0040_rewrites_the_columns_exactly_as_the_refresh_would(
        tmp_path, monkeypatch):
    """A library imported under the old rule holds the HIGHEST import in
    `imported_playtime_secs`. 0040 must leave every row with what
    `refresh_imported_hours` writes today, or the totals stay on the old rule
    until Galaxy's file happens to change."""
    old = tmp_path / "old-migrations"
    old.mkdir()
    for f in sorted(dbpkg.MIGRATIONS_DIR.glob("*.sql")):
        if int(f.name.split("_")[0]) < 40:
            (old / f.name).write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
    live_dir = dbpkg.MIGRATIONS_DIR
    monkeypatch.setattr(dbpkg, "MIGRATIONS_DIR", old)
    conn = db.connect(tmp_path / "library.db")
    assert db.migrate(conn) == 39
    for gid, provider, account in ((1, "steam", 200 * H), (2, "epic", None),
                                   (3, "folder-abc", None)):
        conn.execute(
            "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
            " account_playtime_secs, added_at, updated_at) VALUES"
            " (?, 'G', 'g', ?, ?, ?, '2026-01-01', '2026-01-01')",
            (gid, provider, str(gid), account))
    conn.executemany("INSERT INTO playtime_sources VALUES (?, ?, ?, NULL)", [
        (1, "galaxy:steam", 190 * H), (1, "galaxy:xbox", 2 * H),
        (2, "galaxy:xbox", 760 * H), (2, "galaxy:epic", 66 * H),
        (2, "other:xbox", 700 * H), (3, "galaxy", 5 * H)])
    # what the 0035 refresh left behind: the highest import, everywhere
    conn.execute("UPDATE games SET imported_playtime_secs = (SELECT MAX(secs)"
                 " FROM playtime_sources s WHERE s.game_id = games.id)")
    conn.commit()
    monkeypatch.setattr(dbpkg, "MIGRATIONS_DIR", live_dir)
    assert db.migrate(conn) >= 40
    cols = ("imported_playtime_secs", "store_import_secs", "picked_import_secs")
    migrated = [tuple(r) for r in conn.execute(
        f"SELECT id, {', '.join(cols)} FROM games ORDER BY id")]
    games_repo.refresh_imported_hours(conn)
    refreshed = [tuple(r) for r in conn.execute(
        f"SELECT id, {', '.join(cols)} FROM games ORDER BY id")]
    assert migrated == refreshed == [(1, 2 * H, 190 * H, None),
                                     (2, 760 * H, 66 * H, None),
                                     (3, 5 * H, None, None)]
