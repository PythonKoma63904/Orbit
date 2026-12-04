"""The metadata audit (2026-11), the small ones:

S-1  the followed-studios seed ranks by what was PLAYED
S-2  a host that is down is not asked again on every page view
SL-1 the binary-KeyValues reader agrees with its own docstring on int64
"""
import struct

from app import catalog, db as _db, studios
from app import steam_local_stats as sls


# ------------------------------------------------------------------ S-1

def _conn(tmp_path):
    conn = _db.connect(tmp_path / "library.db")
    _db.migrate(conn)
    return conn


def _add(conn, title, igdb_id, total, account):
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at, igdb_id, total_playtime_secs,"
        " account_playtime_secs) VALUES (?, ?, 'steam', ?, '2026-01-01',"
        " '2026-01-01', ?, ?, ?)",
        (title, title.lower(), title, igdb_id, total, account))
    conn.commit()


def test_the_studio_seed_ranks_by_the_hours_the_stats_deck_counts(tmp_path):
    """It ordered by `account_playtime_secs` alone, so a game played through
    orbit that Steam does not track (a GOG or Epic game) ranked as unplayed."""
    conn = _conn(tmp_path)
    _add(conn, "GOG favourite", 1, total=900, account=0)
    _add(conn, "Steam pick", 2, total=0, account=500)
    _add(conn, "Both", 3, total=100, account=700)
    asked = []

    class IGDB:
        def developers_for(self, ids):
            asked.append(list(ids))
            return []
    studios.followed(conn, {"followed_studios": None}, lambda p: None,
                     igdb_factory=lambda: IGDB())
    assert asked == [[1, 3, 2]]


# ------------------------------------------------------------------ S-2

def test_a_studio_fetch_that_failed_is_not_repeated_on_every_view(monkeypatch):
    studios.reset_cache()
    t = [1000.0]
    monkeypatch.setattr(studios, "_now", lambda: t[0])
    calls = []

    def down():
        calls.append(1)
        raise OSError("timeout")
    assert studios._cached(("up", (1,)), down) == []
    assert studios._cached(("up", (1,)), down) == []
    assert len(calls) == 1, "the host is down: do not pay its timeout again"
    t[0] += studios.FAIL_COOLDOWN + 1
    studios._cached(("up", (1,)), down)
    assert len(calls) == 2, "but try again once the cooldown is over"


def test_a_failure_is_never_remembered_as_an_answer(monkeypatch):
    """The cooldown is a stamp of its own. A good answer cached earlier is still
    served; a key that never succeeded still has NO answer, not an empty one."""
    studios.reset_cache()
    t = [1000.0]
    monkeypatch.setattr(studios, "_now", lambda: t[0])
    assert studios._cached("k", lambda: ["games"]) == ["games"]
    t[0] += studios.CACHE_TTL + 1

    def down():
        raise OSError("timeout")
    assert studios._cached("k", down) == ["games"], "stale beats nothing"
    assert "k" in studios._CACHE
    t[0] += studios.FAIL_COOLDOWN + 1
    assert studios._cached("k", lambda: ["fresh"]) == ["fresh"]
    studios.reset_cache()


def test_the_catalog_does_not_retry_a_down_host_on_every_call():
    catalog.reset_cache()
    t = [1000.0]
    calls = []

    def down(url):
        calls.append(url)
        raise OSError("timeout")
    assert catalog.fetch_gamepass_catalog(getter=down, now=lambda: t[0]) == []
    assert catalog.fetch_gamepass_catalog(getter=down, now=lambda: t[0]) == []
    assert len(calls) == 1
    t[0] += catalog.FAIL_COOLDOWN + 1
    catalog.fetch_gamepass_catalog(getter=down, now=lambda: t[0])
    assert len(calls) == 2
    assert catalog._CACHE["data"] is None, "a failure is not an empty catalogue"
    catalog.reset_cache()


# ------------------------------------------------------------------ SL-1

def _kv(kind, key, payload):
    return bytes([kind]) + key.encode() + b"\x00" + payload


def test_type_0x0a_is_a_signed_int64_and_0x07_an_unsigned_one():
    """The module says `0x07 / 0x0a | uint64 / int64` and read both as unsigned,
    so -5 came back as 18446744073709551611."""
    blob = (_kv(0x00, "k", _kv(0x0A, "neg", struct.pack("<q", -5))
                + _kv(0x07, "big", struct.pack("<Q", 2 ** 63 + 1)) + b"\x08")
            + b"\x08")
    parsed = sls.parse_binary_kv(blob)["k"]
    assert parsed["neg"] == -5
    assert parsed["big"] == 2 ** 63 + 1
