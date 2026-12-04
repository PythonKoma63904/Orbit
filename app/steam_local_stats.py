r"""Steam's own achievement cache, read off the disk.

The Steam client writes every unlock to
`<steam>\appcache\stats\UserGameStats_<steamid3>_<appid>.bin` — always, during
ordinary online sessions, not as an offline fallback (measured on a real
install: dozens of stat files, hundreds of unlock timestamps, `PendingChanges`
0 on every one). `UserGameStatsSchema_<appid>.bin` sits beside it and turns a
numbered slot into the api name the rest of orbit keys on.

Two things this does that the Web API flatly cannot: it needs **no API key**,
and it works with a **private profile**.

Three hard rules:

1. **Never write into Steam's directory.** Read-only, always — not a temp
   file, not a lock file, nothing. `test_it_never_writes_into_steams_directory`
   pins it.
2. **Local data may only ADD an unlock, never remove one.** A missing,
   truncated or unparseable file means "no news", so every failure path here
   returns an empty dict rather than raising.
3. **Never force or suggest offline mode.** It buys nothing — the client
   already writes these files — and costs multiplayer, Cloud saves, friends
   and Workshop.

## The format

Valve binary KeyValues: one type byte, a NUL-terminated key, then the value.

| byte | meaning |
|---|---|
| `0x00` | nested object, until `0x08` |
| `0x01` | NUL-terminated string |
| `0x02` | int32, little-endian |
| `0x03` | float32 |
| `0x07` / `0x0a` | uint64 / int64 |
| `0x08` | end of the current object |

## The trap

An achievement is **not** identified by its slot number. Each stats block is a
32-bit field of slots, so the numbering RESTARTS in every block: `cache -> 3 ->
AchievementTimes -> 0` and `cache -> 4 -> AchievementTimes -> 0` are different
achievements, and the schema mirrors that as `stats -> 3 -> bits -> 0` and
`stats -> 4 -> bits -> 0`. Keying on the slot alone parses cleanly, reports a
plausible number of unlocks, and names **well over half** of a real game's
unlocks wrong. The key is (block, slot), and nothing else will do.
"""
from __future__ import annotations

import logging
import struct
from pathlib import Path

logger = logging.getLogger(__name__)

# 76561197960265728 — the base Valve adds to an account id to make a 64-bit
# SteamID. connections.json stores the 64-bit one; the file names use the
# account id.
STEAM64_BASE = 76561197960265728


def parse_binary_kv(data: bytes) -> dict:
    """Binary KeyValues -> nested dict. Never raises.

    A truncated or corrupt file returns whatever was readable up to the break,
    which for our purposes is the same as "no news": rule 2 above means a bad
    read can only ever fail to add an unlock, never take one away.
    """
    try:
        # PLAIN BYTES, never a memoryview. `memoryview` has no `.find`, so the
        # version that took one had to write `bytes(buf).find(...)` — which
        # copies the WHOLE file, once per key, twice for a string value. That
        # is quadratic, and on a real library it was the single most
        # expensive thing orbit did: 19.6 of the 19.7 seconds a cold start
        # spent before the window could paint (profiled 2026-09-08: hundreds of
        # thousands of copies of two 200 KB blobs per game, across every game
        # with a stats file). `bytes` has
        # the same `.find`, needs no copy, and `struct.unpack_from` reads it
        # just as happily.
        out, _ = _parse(bytes(data or b""), 0)
        return out
    except Exception:                     # noqa: BLE001 — "no news", by design
        return {}


def _parse(buf: bytes, i: int):
    out: dict = {}
    n = len(buf)
    while i < n:
        kind = buf[i]
        i += 1
        if kind == 0x08:                  # end of this object
            return out, i
        end = buf.find(b"\x00", i)
        if end < 0:
            return out, n                 # truncated mid-key
        key = buf[i:end].decode("utf-8", "replace")
        i = end + 1
        if kind == 0x00:
            out[key], i = _parse(buf, i)
        elif kind == 0x01:
            end = buf.find(b"\x00", i)
            if end < 0:
                return out, n
            out[key] = buf[i:end].decode("utf-8", "replace")
            i = end + 1
        elif kind == 0x02:
            if i + 4 > n:
                return out, n
            out[key] = struct.unpack_from("<i", buf, i)[0]
            i += 4
        elif kind == 0x03:
            if i + 4 > n:
                return out, n
            out[key] = struct.unpack_from("<f", buf, i)[0]
            i += 4
        elif kind in (0x07, 0x0A):
            if i + 8 > n:
                return out, n
            # 0x07 is uint64, 0x0a int64 - as the table above says
            out[key] = struct.unpack_from("<Q" if kind == 0x07 else "<q", buf, i)[0]
            i += 8
        else:
            return out, n                 # a type we don't know: stop, quietly
    return out, i


def _schema_names(schema: dict) -> dict[tuple[str, str], str]:
    """(block, slot) -> api name, from `<appid> -> stats -> <block> -> bits`.

    The appid is the schema's only top-level key, so it is read positionally
    rather than by name — the caller would otherwise have to pass the appid
    twice and get it wrong once.
    """
    names: dict[tuple[str, str], str] = {}
    for top in schema.values():
        if not isinstance(top, dict):
            continue
        stats = top.get("stats")
        if not isinstance(stats, dict):
            continue
        for block, entry in stats.items():
            bits = entry.get("bits") if isinstance(entry, dict) else None
            if not isinstance(bits, dict):
                continue
            for slot, spec in bits.items():
                if isinstance(spec, dict) and spec.get("name"):
                    names[(block, slot)] = str(spec["name"])
    return names


def _times(node, block=None, out=None) -> dict[tuple[str, str], int]:
    """Walk for `AchievementTimes` wherever it is.

    The timestamps are not always the same distance down, and a walker that
    insists on one shape reports zero and looks like a real finding (it did,
    while the numbers above were being gathered — the bug was in the counting
    script, not in Steam). The BLOCK is whichever object owns the subtree.
    """
    if out is None:
        out = {}
    if not isinstance(node, dict):
        return out
    for key, value in node.items():
        if key == "AchievementTimes" and isinstance(value, dict):
            for slot, when in value.items():
                if isinstance(when, (int, float)) and when > 0:
                    out[(block, str(slot))] = int(when)
        elif isinstance(value, dict):
            # the first level under `cache` names the block; deeper levels keep
            # whichever block they are inside
            _times(value, block if block is not None else str(key), out)
    return out


def unlocks_from_bytes(stats: bytes, schema: bytes) -> dict[str, int]:
    """`{api_name: unix timestamp}` from one stat file + its schema. Pure."""
    parsed = parse_binary_kv(stats)
    cache = parsed.get("cache")
    if not isinstance(cache, dict):
        return {}
    names = _schema_names(parse_binary_kv(schema))
    if not names:
        return {}
    return {names[key]: when
            for key, when in _times(cache).items() if key in names}


def steam_id3(steam_id) -> str | None:
    """The account id the file names use, from either form of SteamID."""
    try:
        value = int(str(steam_id).strip())
    except (TypeError, ValueError):
        return None
    if value <= 0:
        return None
    return str(value - STEAM64_BASE if value > STEAM64_BASE else value)


def read_unlocks(steam_root, appid, steam_id3=None) -> dict[str, int]:
    """`{api_name: unix timestamp}` for one game, off the disk. Never raises.

    With no `steam_id3` and exactly one account's file present — the normal
    case — that file is used. With several and no id, this returns nothing
    rather than guessing: local data may only ADD an unlock, and adding
    somebody else's is a lie no later poll can take back.
    """
    if not steam_root or not appid:
        return {}
    stats_dir = Path(steam_root) / "appcache" / "stats"
    try:
        schema = (stats_dir / f"UserGameStatsSchema_{appid}.bin").read_bytes()
        if steam_id3:
            found = [stats_dir / f"UserGameStats_{steam_id3}_{appid}.bin"]
        else:
            found = sorted(stats_dir.glob(f"UserGameStats_*_{appid}.bin"))
            if len(found) != 1:
                return {}
        return unlocks_from_bytes(found[0].read_bytes(), schema)
    except OSError:
        return {}                          # no file, no news
