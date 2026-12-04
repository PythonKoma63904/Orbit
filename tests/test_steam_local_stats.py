"""Steam's own achievement cache, read off the disk.

The Steam client writes every unlock to
`<steam>\\appcache\\stats\\UserGameStats_<steamid3>_<appid>.bin` in binary
KeyValues, and `UserGameStatsSchema_<appid>.bin` turns a slot into an api name.
Two things the Web API cannot do: it needs no API key, and it works with a
private profile.

Pure bytes in, names and times out — so all of this is testable without Steam,
without a network and without a real install. The fixtures below are built
with the same writer the format uses, from the shapes measured on a real install
(dozens of stat files, hundreds of timestamps, PendingChanges 0 on every one).
"""
import struct

import pytest

from app import steam_local_stats as sls


# --- a tiny writer, so the fixtures are the real binary format ---------------

def obj(name, *children):
    return b"\x00" + name.encode() + b"\x00" + b"".join(children) + b"\x08"


def i32(name, value):
    return b"\x02" + name.encode() + b"\x00" + struct.pack("<i", value)


def s(name, value):
    return b"\x01" + name.encode() + b"\x00" + value.encode() + b"\x00"


def u64(name, value):
    return b"\x07" + name.encode() + b"\x00" + struct.pack("<Q", value)


def f32(name, value):
    return b"\x03" + name.encode() + b"\x00" + struct.pack("<f", value)


# Terraria's real shape: achievements are numbered per BLOCK, and each block
# restarts at slot 0 — block 3 slot 0 and block 4 slot 0 are different
# achievements. On a real copy of Terraria a slot-only mapping names most of
# its unlocks WRONG, silently.
STATS = obj("cache",
            i32("crc", 1234),
            i32("PendingChanges", 0),
            obj("3", i32("data", 7),
                obj("AchievementTimes", i32("0", 1610000000), i32("1", 1610002310))),
            obj("4", i32("data", 9),
                obj("AchievementTimes", i32("0", 1700000000))))

SCHEMA = obj("105600", obj("stats",
             obj("2", s("type", "ACHIEVEMENTS"), obj("bits")),
             obj("3", s("type", "ACHIEVEMENTS"), obj("bits",
                 obj("0", s("name", "TIMBER"),
                     obj("display", obj("name", s("english", "Timber!!")))),
                 obj("1", s("name", "NO_HOBO")))),
             obj("6", s("type", "INT")),
             obj("4", s("type", "ACHIEVEMENTS"), obj("bits",
                 obj("0", s("name", "DEFEAT_DEERCLOPS"))))))


# --- the KeyValues walker ---------------------------------------------------

def test_it_reads_every_value_type_the_format_uses():
    got = sls.parse_binary_kv(
        obj("root", i32("n", -5), s("t", "hi"), u64("big", 2 ** 40),
            f32("f", 0.5), obj("kid", i32("k", 1))))
    assert got == {"root": {"n": -5, "t": "hi", "big": 2 ** 40, "f": 0.5,
                            "kid": {"k": 1}}}


def test_a_truncated_file_is_no_news_not_a_crash():
    """A half-written file must read as "nothing to say". It can never mean
    "the user re-locked everything" — local data may only ADD an unlock."""
    for cut in range(1, len(STATS)):
        sls.parse_binary_kv(STATS[:cut])          # must not raise


def test_rubbish_bytes_are_no_news_either():
    assert sls.parse_binary_kv(b"\x99\x99\x99") == {}
    assert sls.parse_binary_kv(b"") == {}


# --- the two files together -------------------------------------------------

def test_a_slot_is_named_by_its_BLOCK_and_its_number():
    """The trap this whole module exists to avoid.

    "The schema maps a slot id to its api name" is not true: the slot numbers
    restart in every block, because each block is a 32-bit field of them.
    Block 3 slot 0 is TIMBER; block 4 slot 0 is DEFEAT_DEERCLOPS.
    """
    got = sls.unlocks_from_bytes(STATS, SCHEMA)
    assert got == {"TIMBER": 1610000000, "NO_HOBO": 1610002310,
                   "DEFEAT_DEERCLOPS": 1700000000}


def test_a_time_of_zero_is_not_an_unlock():
    stats = obj("cache", i32("PendingChanges", 0),
                obj("3", obj("AchievementTimes", i32("0", 0), i32("1", 99))))
    assert sls.unlocks_from_bytes(stats, SCHEMA) == {"NO_HOBO": 99}


def test_a_slot_the_schema_does_not_know_is_skipped_silently():
    stats = obj("cache", obj("3", obj("AchievementTimes", i32("77", 5))))
    assert sls.unlocks_from_bytes(stats, SCHEMA) == {}


def test_a_missing_or_unreadable_pair_says_nothing():
    assert sls.unlocks_from_bytes(b"", SCHEMA) == {}
    assert sls.unlocks_from_bytes(STATS, b"") == {}
    assert sls.unlocks_from_bytes(b"\x01\x02\x03", b"\x04\x05") == {}


def test_the_walk_does_not_insist_on_one_nesting_depth():
    """The timestamps are not always the same distance down — a walker that
    demands one shape reports zero and looks like a real finding."""
    deep = obj("cache", obj("3", obj("wrapper",
               obj("AchievementTimes", i32("0", 42)))))
    assert sls.unlocks_from_bytes(deep, SCHEMA) == {"TIMBER": 42}


# --- the files on disk ------------------------------------------------------

def _write(stats_dir, appid, steamid3="1", stats=STATS, schema=SCHEMA):
    stats_dir.mkdir(parents=True, exist_ok=True)
    (stats_dir / f"UserGameStats_{steamid3}_{appid}.bin").write_bytes(stats)
    (stats_dir / f"UserGameStatsSchema_{appid}.bin").write_bytes(schema)


def test_it_reads_the_pair_for_one_game(tmp_path):
    _write(tmp_path / "appcache" / "stats", 105600, "12345")
    got = sls.read_unlocks(tmp_path, 105600, steam_id3="12345")
    assert set(got) == {"TIMBER", "NO_HOBO", "DEFEAT_DEERCLOPS"}


def test_with_one_account_on_the_machine_it_does_not_need_the_steam_id(tmp_path):
    _write(tmp_path / "appcache" / "stats", 105600, "12345")
    assert set(sls.read_unlocks(tmp_path, 105600)) == {
        "TIMBER", "NO_HOBO", "DEFEAT_DEERCLOPS"}


def test_with_two_accounts_and_no_steam_id_it_refuses_to_guess(tmp_path):
    """Local data may only ADD an unlock. Adding someone else's would be a lie
    that no later poll can take back."""
    stats_dir = tmp_path / "appcache" / "stats"
    _write(stats_dir, 105600, "111")
    _write(stats_dir, 105600, "222")
    assert sls.read_unlocks(tmp_path, 105600) == {}
    assert set(sls.read_unlocks(tmp_path, 105600, steam_id3="222")) == {
        "TIMBER", "NO_HOBO", "DEFEAT_DEERCLOPS"}


def test_a_game_with_no_files_is_silent(tmp_path):
    (tmp_path / "appcache" / "stats").mkdir(parents=True)
    assert sls.read_unlocks(tmp_path, 999) == {}
    assert sls.read_unlocks(tmp_path / "nope", 999) == {}
    assert sls.read_unlocks(None, 999) == {}


def test_the_steam_id_converts_from_the_64_bit_one():
    """connections.json stores the 64-bit id; the folder names use the 32-bit
    account id. e.g. 76561197960278073 -> 12345."""
    assert sls.steam_id3("76561197960278073") == "12345"
    assert sls.steam_id3("12345") == "12345"    # already an id3
    assert sls.steam_id3("") is None
    assert sls.steam_id3("not a number") is None


def test_it_never_writes_into_steams_directory(tmp_path):
    """Read-only, always — not a temp file, not a lock file, nothing."""
    stats_dir = tmp_path / "appcache" / "stats"
    _write(stats_dir, 105600, "1")
    before = {p.name: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    sls.read_unlocks(tmp_path, 105600)
    sls.read_unlocks(tmp_path, 105600, steam_id3="1")
    after = {p.name: p.stat().st_mtime_ns for p in tmp_path.rglob("*")}
    assert after == before


@pytest.mark.parametrize("bad", [b"", b"\x00", b"\x00cache", b"\x02x\x00\x01"])
def test_no_input_can_make_it_raise(bad):
    sls.parse_binary_kv(bad)
    sls.unlocks_from_bytes(bad, bad)


def test_reading_a_stats_file_costs_time_in_proportion_to_its_SIZE():
    """The parser must not re-copy the whole file to read one key.

    This is the bug that made orbit take fifteen seconds to open a window
    (2026-09-08). `_parse` took a `memoryview`, which has no `.find`, so every
    key was located with `bytes(buf).find(...)` — a fresh copy of the ENTIRE
    blob, once per key and twice per string value. On a real library that was
    hundreds of thousands of copies of two ~200 KB files per game across over a
    hundred Steam games: 19.6 seconds of pure Python holding the GIL, on a
    thread started before the window existed, starving the very server the page
    was loading from. The
    achievement sweep that spent it learnt nothing — it runs every launch and
    those unlocks were already recorded.

    Asserting SHAPE, not speed: a millisecond threshold would encode this
    machine and fail on a slower one. Four times the file should cost about
    four times the work, so the bound sits well above linear and far below the
    ~16x a quadratic parser pays.
    """
    import time

    def blob(pairs):
        return obj("cache", obj("0", obj("AchievementTimes", *(
            u64(str(k), 1600000000 + k) for k in range(pairs)))))

    def cost(data):
        best = 9e9                      # best-of-3: a scheduler hiccup can
        for _ in range(3):              # only ever make a run LOOK slower
            start = time.perf_counter()
            sls.parse_binary_kv(data)
            best = min(best, time.perf_counter() - start)
        return best

    small, big = blob(6000), blob(24000)
    assert len(big) > 3.5 * len(small)          # the input really did grow 4x
    ratio = cost(big) / max(cost(small), 1e-6)
    # Measured on this pair: the shipped parser 4.3x, the memoryview one 10.7x.
    assert ratio < 7, (
        f"parsing 4x the bytes cost {ratio:.1f}x the time — that is not linear. "
        "Something in _parse is re-reading the whole buffer per key (it used to "
        "be `bytes(buf).find(...)` on a memoryview). Keep `buf` a plain bytes "
        "object and use its own .find and slicing.")
