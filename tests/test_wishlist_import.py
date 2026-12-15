"""Wishlist import: migration 0021, the Steam/GOG
payload parsers, and the insert/dedupe/skip-owned orchestration. Fetchers are
injected everywhere — no network."""
from app import db as _db
from app import wishlist_import as wi


def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


# ---- migration 0021 --------------------------------------------------------

def test_migration_adds_source_and_tier(tmp_path):
    conn = _conn(tmp_path)
    cols = {r[1] for r in conn.execute("PRAGMA table_info(wishlist)")}
    assert {"source", "source_id", "tier"} <= cols
    conn.execute("INSERT INTO wishlist (title, url, added_at)"
                 " VALUES ('X', '', '2026-01-01')")
    row = dict(conn.execute("SELECT * FROM wishlist").fetchone())
    assert row["source"] == "manual"
    assert row["tier"] == "must"          # hand-added rows are must-have


# ---- pure parsers ----------------------------------------------------------

STEAM_PAYLOAD = {"response": {"items": [
    {"appid": 9100001, "priority": 0}, {"appid": 1091500, "priority": 1}]}}
GOG_PAYLOAD = {"wishlist": {"1207658930": 1500000000, "2134842136": 1600000000}}
GOG_PRODUCT = {"title": "Cyberpunk 2077", "slug": "cyberpunk_2077",
               "images": {"logo2x": "//images.gog.com/abc.png"}}


def test_parse_steam_wishlist():
    assert wi.parse_steam_wishlist(STEAM_PAYLOAD) == ["9100001", "1091500"]


def test_parse_gog_wishlist():
    assert wi.parse_gog_wishlist(GOG_PAYLOAD) == ["1207658930", "2134842136"]


def test_parse_gog_product():
    t, img, url = wi.parse_gog_product(GOG_PRODUCT)
    assert t == "Cyberpunk 2077" and img == "https://images.gog.com/abc.png"
    assert url == "https://www.gog.com/game/cyberpunk_2077"


def test_parsers_fail_soft():
    assert wi.parse_steam_wishlist({}) == []
    assert wi.parse_gog_wishlist(None) == []
    assert wi.parse_gog_product({}) == (None, None, None)


# ---- orchestration ---------------------------------------------------------

def test_import_inserts_dedupes_and_skips_owned(tmp_path):
    conn = _conn(tmp_path)
    # owned steam game 1091500; existing manual wishlist row "Ironglass"
    conn.execute("INSERT INTO games (title, sort_title, provider,"
                 " provider_game_id, added_at, updated_at) VALUES"
                 " ('BG3', 'bg3', 'steam', '1091500', '2026-01-01', '2026-01-01')")
    conn.execute("INSERT INTO wishlist (title, url, added_at) VALUES "
                 "('Ironglass', '', '2026-01-01')")
    conn.commit()
    covers = []

    def save_cover(item_id, url):
        covers.append((item_id, url))
        return f"wishlist/{item_id}.jpg"

    res = wi.import_wishlists(
        conn,
        steam_appids=lambda: ["9100001", "1091500", "9100001"],
        steam_title=lambda a: {"9100001": "Ironglass 2"}.get(a),
        gog_ids=lambda: ["111"],
        gog_product=lambda pid: ("Sacrifice", "https://img/s.png"),
        save_cover=save_cover)
    assert res["steam"] == 1 and res["gog"] == 1
    rows = {r["title"]: dict(r) for r in
            conn.execute("SELECT * FROM wishlist").fetchall()}
    assert rows["Ironglass 2"]["tier"] == "someday"
    assert rows["Ironglass 2"]["source"] == "steam"
    assert rows["Ironglass 2"]["source_id"] == "9100001"
    assert rows["Ironglass 2"]["cover_path"] == f"wishlist/{rows['Ironglass 2']['id']}.jpg"
    assert rows["Sacrifice"]["source_id"] == "111"
    assert len(covers) == 2
    # second run: everything dedupes
    res2 = wi.import_wishlists(
        conn, steam_appids=lambda: ["9100001"],
        steam_title=lambda a: "Ironglass 2",
        gog_ids=lambda: ["111"], gog_product=lambda pid: ("Sacrifice", None),
        save_cover=lambda *a: None)
    assert res2["steam"] == 0 and res2["gog"] == 0


def test_import_title_collision_with_manual_row_skips(tmp_path):
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO wishlist (title, url, added_at) VALUES "
                 "('Ironglass', '', '2026-01-01')")
    conn.commit()
    res = wi.import_wishlists(
        conn, steam_appids=lambda: ["999"], steam_title=lambda a: "IRONGLASS",
        gog_ids=lambda: [], gog_product=lambda pid: (None, None),
        save_cover=lambda *a: None)
    assert res["steam"] == 0
    assert conn.execute("SELECT COUNT(*) FROM wishlist").fetchone()[0] == 1


def test_import_unresolvable_title_is_counted_apart_from_already_known(tmp_path):
    """A title the store wouldn't return (rate limit, delisted, region-locked)
    used to be filed as "skipped" — so a whole import that read NOTHING
    reported "all 50 are already here"."""
    conn = _conn(tmp_path)
    res = wi.import_wishlists(
        conn, steam_appids=lambda: ["424242"], steam_title=lambda a: None,
        gog_ids=lambda: [], gog_product=lambda pid: (None, None, None),
        save_cover=lambda *a: None)
    assert res["steam"] == 0
    assert res["unresolved"] == 1 and res["skipped"] == 0
    assert conn.execute("SELECT COUNT(*) FROM wishlist").fetchone()[0] == 0


def test_imported_rows_carry_a_real_store_link(tmp_path):
    """Every imported card's Open button used to answer "only http(s) links
    can be opened" — the url column was written empty and nothing ever
    filled it in."""
    conn = _conn(tmp_path)
    wi.import_wishlists(
        conn, steam_appids=lambda: ["9100001"],
        steam_title=lambda a: "Ironglass",
        gog_ids=lambda: ["111"],
        gog_product=lambda pid: ("Sacrifice", None,
                                 "https://www.gog.com/game/sacrifice"),
        save_cover=lambda *a: None)
    urls = {r["title"]: r["url"] for r in conn.execute(
        "SELECT title, url FROM wishlist")}
    assert urls["Ironglass"] == "https://store.steampowered.com/app/9100001/"
    assert urls["Sacrifice"] == "https://www.gog.com/game/sacrifice"


def test_import_fail_soft_per_side(tmp_path):
    conn = _conn(tmp_path)

    def boom():
        raise RuntimeError("gog down")

    res = wi.import_wishlists(
        conn, steam_appids=lambda: [], steam_title=lambda a: None,
        gog_ids=boom, gog_product=lambda pid: (None, None),
        save_cover=lambda *a: None)
    assert res["gog"] == 0        # error swallowed, logged — steam unaffected


def test_run_skips_disconnected_sides(tmp_path):
    conn = _conn(tmp_path)
    # no connections.json in tmp base → both sides skip, no crash, no network
    res = wi.run(conn, base=tmp_path)
    assert res == {"steam": 0, "gog": 0, "skipped": 0, "unresolved": 0}


def test_import_cover_failure_leaves_row(tmp_path):
    conn = _conn(tmp_path)

    def bad_cover(item_id, url):
        raise OSError("cdn 404")

    res = wi.import_wishlists(
        conn, steam_appids=lambda: ["7"], steam_title=lambda a: "New Game",
        gog_ids=lambda: [], gog_product=lambda pid: (None, None),
        save_cover=bad_cover)
    assert res["steam"] == 1
    row = dict(conn.execute("SELECT * FROM wishlist").fetchone())
    assert row["title"] == "New Game" and row["cover_path"] is None


# ---- stores audit: no lock across a store, and "the same game" ------------

from tests.lock_probe import WriteProbe  # noqa: E402


def test_the_import_holds_no_write_lock_while_it_waits_for_a_store(tmp_path):
    """A first import resolves hundreds of titles and downloads as many covers, one HTTP
    call after another, and the write transaction opened by the FIRST insert
    stayed open for all of it (committed once, at the very end). Measured on
    real data: a concurrent `record_session` failed "database is locked" after
    5.5 s — a lost play session. Resolve first, then write and commit per row."""
    conn = _conn(tmp_path)
    probe = WriteProbe(tmp_path / "library.db")

    def steam_title(appid):
        probe(f"title {appid}")
        return f"Game {appid}"

    def gog_product(pid):
        probe(f"gog {pid}")
        return (f"Gog Game {pid}", "https://img/g.png", None)

    def save_cover(item_id, url):
        probe(f"cover {item_id}")
        return f"wishlist/{item_id}.jpg"

    res = wi.import_wishlists(
        conn, steam_appids=lambda: ["1", "2", "3"], steam_title=steam_title,
        gog_ids=lambda: ["9"], gog_product=gog_product, save_cover=save_cover)
    assert res["steam"] == 3 and res["gog"] == 1
    assert probe.attempts == 3 + 3 + 1 + 1
    assert probe.locked == [], probe.locked
    paths = [r[0] for r in conn.execute("SELECT cover_path FROM wishlist")]
    assert all(p and p.startswith("wishlist/") for p in paths), paths


def test_a_crash_mid_import_keeps_the_rows_already_imported(tmp_path):
    """One commit at the very end meant a failure on game 40 of 50 threw
    away the 39 before it, and the next run did all of the fetching again."""
    conn = _conn(tmp_path)

    def steam_title(appid):
        if appid == "3":
            raise RuntimeError("steam fell over")
        return f"Game {appid}"

    res = wi.import_wishlists(
        conn, steam_appids=lambda: ["1", "2", "3", "4"], steam_title=steam_title,
        gog_ids=lambda: [], gog_product=lambda pid: (None, None),
        save_cover=lambda *a: None)
    titles = sorted(r[0] for r in conn.execute("SELECT title FROM wishlist"))
    assert titles == ["Game 1", "Game 2", "Game 4"], (
        "one unreadable title must cost one row, not the import")
    assert res["unresolved"] == 1 and res["steam"] == 3


def test_a_store_title_with_a_trademark_sign_is_not_a_second_copy(tmp_path):
    """Steam calls it "ELDEN RING™"; the wishlist (and the library) say
    "ELDEN RING". `make_sort_title` only lower-cases, so "elden ring" and
    "elden ring™" were two games and the importer added a duplicate."""
    conn = _conn(tmp_path)
    conn.execute("INSERT INTO wishlist (title, url, added_at) VALUES"
                 " ('ELDEN RING', '', '2026-01-01')")
    conn.execute("INSERT INTO games (title, sort_title, provider,"
                 " provider_game_id, added_at, updated_at) VALUES"
                 " ('Hades', 'hades', 'epic', 'h1', '2026-01-01', '2026-01-01')")
    conn.commit()
    res = wi.import_wishlists(
        conn, steam_appids=lambda: ["876543", "1145360", "7"],
        steam_title=lambda a: {"876543": "ELDEN RING™", "1145360": "HADES™",
                               "7": "Pokémon Café"}[a],
        gog_ids=lambda: [], gog_product=lambda pid: (None, None),
        save_cover=lambda *a: None)
    assert res["steam"] == 1 and res["skipped"] == 2
    titles = sorted(r[0] for r in conn.execute("SELECT title FROM wishlist"))
    assert titles == ["ELDEN RING", "Pokémon Café"]


def test_the_importer_describes_everything_it_returns():
    """The docstring promised {"steam","gog","skipped"} for a long time after
    `unresolved` was added; the one place a reader learns what an import can
    answer must name all four."""
    doc = wi.import_wishlists.__doc__
    for word in ("steam", "gog", "skipped", "unresolved"):
        assert word in doc, f"import_wishlists' docstring never mentions {word!r}"


def test_a_steam_row_imported_before_the_store_link_fix_gets_one(tmp_path,
                                                                 monkeypatch):
    """Six of the user's Steam-imported wishlist rows predate the
    importer writing STEAM_STORE, so their url was '' and Open answered "only
    http(s) links can be opened". Migration 0034 backfills them from source_id;
    a manual row with no link and a row that has one are left alone.

    The database starts at a REAL version 33 (tests/test_db.py's
    `_db_at_version`). It used to be a full database with its version number
    wound back to 33, which re-ran every later migration on top of itself and
    broke the day one of them added a column (0035, "duplicate column name")."""
    from tests.test_db import _db_at_version
    conn = _db_at_version(tmp_path, monkeypatch, 33)
    rows = [("Hades", "", "steam", "913572"),
            ("Typed by hand", "", "manual", None),
            ("Has a link", "https://example.com/x", "steam", "42")]
    for title, url, src, sid in rows:
        conn.execute("INSERT INTO wishlist (title, url, added_at, source, source_id)"
                     " VALUES (?, ?, '2026-01-01', ?, ?)", (title, url, src, sid))
    conn.commit()
    _db.migrate(conn)
    got = {r["title"]: r["url"] for r in conn.execute("SELECT title, url FROM wishlist")}
    assert got == {"Hades": "https://store.steampowered.com/app/913572/",
                   "Typed by hand": "",
                   "Has a link": "https://example.com/x"}
