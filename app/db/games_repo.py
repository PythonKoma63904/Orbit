"""Read/write access to the games and play_sessions tables."""
from __future__ import annotations

import json
import os
from datetime import date, datetime, timezone
from pathlib import Path
from sqlite3 import Connection

from app.providers.base import DetectedGame
from app.sync.base import OwnedGame


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


# Failed automatic match attempts before a game is "benched" — the background
# scheduler then stops re-queuing it on every launch. The user re-tries it by
# hand from the Settings "Couldn't match" section. (One place defines it so the
# worker's skip filter and the benched-list query never drift.)
STRIKE_LIMIT = 3

# The id a new game gets: one past the highest id ANY game has ever had
# (migration 0030's `game_id_floor`), never max(id) + 1 — that is a deleted
# game's id whenever the newest game was the one deleted, and everything filed
# under it (art, achievement ticks, save snapshots, per-game settings) went to
# the newcomer (audit PERS-05). Every INSERT INTO games names its id with this.
NEXT_GAME_ID = ("(SELECT MAX(f.id, COALESCE((SELECT MAX(id) FROM games), 0)) + 1"
                " FROM game_id_floor f)")


def make_sort_title(title: str) -> str:
    t = title.lower().strip()
    if t.startswith("the "):
        t = t[4:]
    return t


def effective_playtime(g: dict) -> int:
    """Real total hours for a game: the larger of locally-tracked play and the
    playtime synced from the account (Steam/GOG/Xbox…). They OVERLAP — a Steam
    game's account total already includes any sessions orbit watched — so MAX,
    never the sum, avoids double-counting. Manual/folder games have no account
    side (0) so local wins; a synced game never launched through orbit reports
    its real account hours instead of a misleading zero."""
    return max(g.get("total_playtime_secs") or 0, g.get("account_playtime_secs") or 0)


def effective_last_played(g: dict) -> str | None:
    """Most recent of local and account last-played (both ISO-8601 UTC, so a
    lexical max is chronological)."""
    seen = [g[k] for k in ("last_played_at", "account_last_played_at") if g.get(k)]
    return max(seen) if seen else None


# Names in `user_locked` that a SCAN has to honour (the rest are metadata the
# fetcher honours). `title` is a name the user typed; `title_from_match` is the name
# Fix match gave the game - kept apart so picking a different match later can
# still rename it, which a plain `title` lock would have forbidden. `exe_path`
# and `install_dir` are where the user said the game lives (Re-link game).
TITLE_LOCKS = frozenset({"title", "title_from_match"})
PATH_LOCKS = frozenset({"exe_path", "install_dir"})


def _locks(raw) -> set[str]:
    return set(json.loads(raw or "[]"))


def _find(conn: Connection, provider: str, provider_game_id: str):
    return conn.execute(
        "SELECT id, user_locked FROM games"
        " WHERE provider = ? AND provider_game_id = ?",
        (provider, provider_game_id)).fetchone()


def _refresh_row(conn: Connection, row, d: DetectedGame, now: str, *,
                 rename: bool, provider_time: bool) -> None:
    """Write what a detector just saw onto a row we already have - except what
    the user has pinned: a typed title or one Fix-match chose, a re-linked path."""
    locked = _locks(row["user_locked"])
    sets, params = ["installed = 1", "updated_at = ?", "launch_uri = ?"], [
        now, d.launch_uri]
    if rename and not locked & TITLE_LOCKS:
        sets += ["title = ?", "sort_title = ?"]
        params += [d.title, make_sort_title(d.title)]
    for column, value in (("install_dir", d.install_dir), ("exe_path", d.exe_path)):
        if column not in locked:
            sets.append(f"{column} = ?")
            params.append(value)
    if provider_time:
        sets.append("updated_at_provider = ?")
        params.append(d.updated_at)
    conn.execute(f"UPDATE games SET {', '.join(sets)} WHERE id = ?",
                 (*params, row["id"]))


def upsert_detected(conn: Connection, provider: str,
                    detected: list[DetectedGame], *,
                    is_file=os.path.isfile) -> dict:
    """Sync one provider's detection results into the library.

    New games are inserted, known games refreshed, and games no longer
    reported are flagged installed = 0 - never deleted, so the user's
    tags and playtime survive a temporarily missing drive.

    What the user pinned by hand is not the scan's to rewrite: a typed title
    or one Fix-match chose, and a re-linked exe/folder. A re-linked game the
    detector no longer reports (it was moved out of the scanned folder - the
    reason for the re-link) keeps `installed = 1` for as long as the exe it
    points at exists; once that is gone it is swept like any other.
    """
    now = _now()
    added = 0
    seen_ids = []
    for d in detected:
        seen_ids.append(d.provider_game_id)
        row = _find(conn, provider, d.provider_game_id)
        if row is None:
            # ON CONFLICT, because the look above and this write are two steps:
            # a click on Scan and the schedule in the same second both saw "not
            # there yet", and the loser died on UNIQUE(provider, provider_game_id).
            cur = conn.execute(
                f"""INSERT INTO games (id, title, sort_title, provider,
                   provider_game_id, install_dir, exe_path, launch_uri,
                   installed, added_at, updated_at, updated_at_provider)
                   VALUES ({NEXT_GAME_ID}, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?, ?)
                   ON CONFLICT(provider, provider_game_id) DO NOTHING""",
                (d.title, make_sort_title(d.title), provider,
                 d.provider_game_id, d.install_dir, d.exe_path,
                 d.launch_uri, now, now, d.updated_at))
            if cur.rowcount:
                added += 1
                continue
            row = _find(conn, provider, d.provider_game_id)   # it exists now
        _refresh_row(conn, row, d, now, rename=True, provider_time=True)

    missing = 0
    for r in conn.execute(
            "SELECT id, provider_game_id, exe_path, user_locked FROM games"
            " WHERE provider = ? AND installed = 1", (provider,)).fetchall():
        if r["provider_game_id"] is None or r["provider_game_id"] in seen_ids:
            continue
        if ("exe_path" in _locks(r["user_locked"]) and r["exe_path"]
                and is_file(r["exe_path"])):
            continue               # the user told us where it lives, and it is there
        conn.execute("UPDATE games SET installed = 0, updated_at = ? WHERE id = ?",
                     (now, r["id"]))
        missing += 1
    conn.commit()
    return {"added": added, "updated": len(detected) - added, "missing": missing}


def add_detected_games(conn: Connection, provider: str,
                       detected: list[DetectedGame]) -> dict:
    """Insert (or refresh to installed=1) the given games WITHOUT the vanish
    sweep that upsert_detected does. Used to add a user-approved subset of a
    folder scan, so other already-added games in the same folder aren't touched.
    Returns added count + the new row ids (for metadata enqueue)."""
    now = _now()
    added = 0
    new_ids: list[int] = []
    for d in detected:
        row = _find(conn, provider, d.provider_game_id)
        if row is None:
            cur = conn.execute(
                f"""INSERT INTO games (id, title, sort_title, provider,
                   provider_game_id, install_dir, exe_path, launch_uri,
                   installed, added_at, updated_at)
                   VALUES ({NEXT_GAME_ID}, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                   ON CONFLICT(provider, provider_game_id) DO NOTHING""",
                (d.title, make_sort_title(d.title), provider, d.provider_game_id,
                 d.install_dir, d.exe_path, d.launch_uri, now, now))
            if cur.rowcount:
                new_ids.append(cur.lastrowid)
                added += 1
                continue
            row = _find(conn, provider, d.provider_game_id)
        _refresh_row(conn, row, d, now, rename=False, provider_time=False)
    conn.commit()
    return {"added": added, "new_ids": new_ids}


def upsert_owned(conn: Connection, provider: str,
                 owned: list[OwnedGame]) -> dict:
    """Fold one connector's owned-library results into the library.

    Sets owned=1 + account playtime/last-played + store_url on rows that
    already exist (matched by provider + provider_game_id), and inserts
    owned-but-not-installed rows for the rest. Never flips `installed` - the
    on-disk detector owns that flag. Returns new row ids so the caller
    can enqueue them for metadata (covers)."""
    now = _now()
    added = 0
    new_ids: list[int] = []
    for o in owned:
        row = _find(conn, provider, o.provider_game_id)
        if row is None:
            cur = conn.execute(
                f"""INSERT INTO games (id, title, sort_title, provider,
                   provider_game_id, install_dir, installed, owned,
                   account_playtime_secs, account_last_played_at, store_url,
                   added_at, updated_at)
                   VALUES ({NEXT_GAME_ID}, ?, ?, ?, ?, NULL, 0, 1, ?, ?, ?, ?, ?)
                   ON CONFLICT(provider, provider_game_id) DO NOTHING""",
                (o.title, make_sort_title(o.title), provider,
                 o.provider_game_id, o.playtime_secs, o.last_played_at,
                 o.store_url, now, now))
            if cur.rowcount:
                new_ids.append(cur.lastrowid)
                added += 1
                continue
            row = _find(conn, provider, o.provider_game_id)   # the scan got there first
        conn.execute(
            """UPDATE games SET owned = 1, account_playtime_secs = ?,
               account_last_played_at = ?,
               store_url = COALESCE(?, store_url), updated_at = ?
               WHERE id = ?""",
            (o.playtime_secs, o.last_played_at, o.store_url, now, row["id"]))
    conn.commit()
    return {"owned": len(owned), "added": added, "new_ids": new_ids}


def list_games(conn: Connection, hidden: bool = False) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM games WHERE hidden = ?"
        " ORDER BY COALESCE(sort_as, sort_title) COLLATE NOCASE",
        (1 if hidden else 0,)).fetchall()
    games = [dict(row) for row in rows]
    tagmap: dict[int, list[int]] = {}
    for r in conn.execute("SELECT game_id, tag_id FROM game_tags"):
        tagmap.setdefault(r["game_id"], []).append(r["tag_id"])
    for g in games:
        g["tag_ids"] = tagmap.get(g["id"], [])
        # dlcs is a heavy per-game blob (~9% of the /api/games payload) that only
        # the game detail page reads (via get_game). Drop it from the list so the
        # polled endpoint stays slim; detail still carries it.
        g.pop("dlcs", None)
    return games


def get_game(conn: Connection, game_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM games WHERE id = ?", (game_id,)).fetchone()
    return dict(row) if row else None


SESSION_KINDS = ("game", "client")


def _counted(conn: Connection, game_id: int):
    """(seconds, latest end) of one game's sessions that count as play — read
    from `counted_sessions`, the one definition (migration 0032)."""
    return tuple(conn.execute(
        "SELECT COALESCE(SUM(duration_secs), 0), MAX(ended_at)"
        " FROM counted_sessions WHERE game_id = ?", (game_id,)).fetchone())


def record_session(conn: Connection, game_id: int, started_at: str,
                   ended_at: str, duration_secs: int, kind: str = "game") -> None:
    """File one play session and add it to the game's total - once.

    A session IS its (game, kind, start): UNIQUE since 0028 (kind since 0032).
    The watcher retries a writer that raised, and the session-end hook used to
    raise AFTER this had committed, so the same session was inserted again
    every 5 seconds (a one-hour session became six). The same session can also
    arrive twice with different lengths — the heartbeat closed at boot, and the
    real end — so a second copy may only GROW the row.

    `kind` is "game" (the game's own program: for League, a match) or
    "client" (League open at all, matches included). The game's total and
    last-played move by what the row changed in `counted_sessions`, so a
    client session adds nothing while the switch is off, and while it is on a
    match inside it is never added twice. Filing a session never LOWERS the
    total (a clock set back, a client row shorter than the matches it covers);
    only the switch itself may (`set_counts_client_time`).
    """
    if kind not in SESSION_KINDS:
        raise ValueError(f"unknown session kind {kind!r}")
    duration_secs = max(0, int(duration_secs))
    before, _ = _counted(conn, game_id)
    added = conn.execute(
        """INSERT OR IGNORE INTO play_sessions
           (game_id, kind, started_at, ended_at, duration_secs)
           VALUES (?, ?, ?, ?, ?)""",
        (game_id, kind, started_at, ended_at, duration_secs)).rowcount
    if not added:
        kept = conn.execute(
            "SELECT duration_secs FROM play_sessions"
            " WHERE game_id = ? AND kind = ? AND started_at = ?",
            (game_id, kind, started_at)).fetchone()["duration_secs"]
        if duration_secs > kept:
            conn.execute(
                "UPDATE play_sessions SET ended_at = ?, duration_secs = ?"
                " WHERE game_id = ? AND kind = ? AND started_at = ?",
                (ended_at, duration_secs, game_id, kind, started_at))
    after, _ = _counted(conn, game_id)
    counts = conn.execute(
        "SELECT 1 FROM counted_sessions WHERE game_id = ? AND kind = ?"
        " AND started_at = ?", (game_id, kind, started_at)).fetchone()
    gained = max(0, after - before)
    if gained or counts:
        # last_played_at only moves forward: a retried older session can now
        # land after a newer one
        conn.execute(
            """UPDATE games SET total_playtime_secs = total_playtime_secs + ?,
               last_played_at = CASE WHEN ? AND (last_played_at IS NULL
                                       OR last_played_at < ?) THEN ?
                                     ELSE last_played_at END
               WHERE id = ?""",
            (gained, bool(counts), ended_at, ended_at, game_id))
    # filed, so its heartbeat is done — this session's only, never a newer one's
    conn.execute("DELETE FROM open_sessions WHERE game_id = ? AND kind = ?"
                 " AND started_at = ?", (game_id, kind, started_at))
    conn.commit()


def counts_client_time(conn: Connection) -> bool:
    """Is a game's client time (League's lobby) its playtime? Default off."""
    row = conn.execute("SELECT counts_client FROM playtime_mode LIMIT 1").fetchone()
    return bool(row and row[0])


def set_counts_client_time(conn: Connection, on: bool) -> None:
    """Flip the switch, and move every affected game's total and last-played
    to what `counted_sessions` now says — in one transaction. Only a game with
    client sessions can change; the rest are not touched. The total moves by
    the difference (it may also hold time from before sessions were kept)."""
    games = games_with_client_time(conn)
    before = {g: _counted(conn, g) for g in games}
    conn.execute("UPDATE playtime_mode SET counts_client = ?", (1 if on else 0,))
    for g in games:
        secs, last = _counted(conn, g)
        conn.execute(
            "UPDATE games SET total_playtime_secs = MAX(0, total_playtime_secs + ?),"
            " last_played_at = COALESCE(?, last_played_at) WHERE id = ?",
            (secs - before[g][0], last, g))
    conn.commit()


def playtime_split(conn: Connection, game_id: int) -> dict | None:
    """League's page: time in matches, and time in the client OUTSIDE them, so
    the two numbers add up and never count a minute twice. None for a game
    with no client time recorded (every game but League)."""
    row = conn.execute(
        """SELECT
             (SELECT COALESCE(SUM(duration_secs), 0) FROM play_sessions
               WHERE game_id = :g AND kind = 'game') AS match_secs,
             (SELECT COALESCE(SUM(duration_secs), 0) FROM play_sessions
               WHERE game_id = :g AND kind = 'client') AS client_secs,
             (SELECT COALESCE(SUM(s.duration_secs), 0) FROM play_sessions s
               WHERE s.game_id = :g AND s.kind = 'game' AND EXISTS (
                 SELECT 1 FROM play_sessions c
                  WHERE c.game_id = s.game_id AND c.kind = 'client'
                    AND c.started_at <= s.started_at
                    AND c.ended_at >= s.ended_at)) AS covered,
             EXISTS (SELECT 1 FROM play_sessions
                      WHERE game_id = :g AND kind = 'client') AS has_client""",
        {"g": game_id}).fetchone()
    if not row["has_client"]:
        return None
    return {"match_secs": row["match_secs"],
            "client_secs": max(0, row["client_secs"] - row["covered"])}


def games_with_client_time(conn: Connection) -> set[int]:
    """The games that have client time recorded (League of Legends)."""
    return {r[0] for r in conn.execute(
        "SELECT DISTINCT game_id FROM play_sessions WHERE kind = 'client'")}


def save_open_sessions(conn: Connection, rows) -> None:
    """The watcher's heartbeat: every running session as (game_id, started_at,
    last_seen, duration_secs[, kind]), one row per game and kind, so a session
    survives orbit being killed, a Windows shutdown or the installer's
    taskkill. A game whose row was deleted mid-session is skipped rather than
    raising every minute."""
    conn.executemany(
        """INSERT OR REPLACE INTO open_sessions
           (game_id, kind, started_at, last_seen, duration_secs)
           SELECT ?, ?, ?, ?, ? WHERE EXISTS (SELECT 1 FROM games WHERE id = ?)""",
        [(r[0], r[4] if len(r) > 4 else "game", r[1], r[2], max(0, int(r[3])), r[0])
         for r in rows])
    conn.commit()


def close_open_sessions(conn: Connection) -> int:
    """File every session a previous run left open, ending at its last
    sighting with the length measured so far. Only the ONE running orbit may
    call this (__main__ does, after the single-instance check): a second copy
    would file the first one's evening as of the moment it was double-clicked."""
    rows = conn.execute("SELECT game_id, kind, started_at, last_seen,"
                        " duration_secs FROM open_sessions").fetchall()
    for r in rows:
        record_session(conn, r["game_id"], r["started_at"], r["last_seen"],
                       r["duration_secs"], kind=r["kind"])
    return len(rows)


METADATA_FIELDS = {
    "igdb_id", "sgdb_id", "summary", "developer", "publisher",
    "release_date", "rating", "critics_rating", "multiplayer", "coop",
    "controller_support",
}
LIST_FIELDS = {"genres", "themes", "keywords", "videos", "franchises", "dlcs"}
MEDIA_FIELDS = {"cover_path", "background_path", "icon_path", "logo_path"}


def apply_metadata(conn: Connection, game_id: int, meta: dict,
                   media: dict, match_status: str) -> None:
    """Write fetched metadata. Never overwrites fields the user set by hand
    (anything in user_locked — see lock_fields)."""
    game = get_game(conn, game_id)
    if game is None:
        return
    locked = locked_set(conn, game_id)
    sets, params = [], []
    for field in METADATA_FIELDS & meta.keys() - locked:
        sets.append(f"{field} = ?")
        params.append(meta[field])
    for field in LIST_FIELDS & meta.keys() - locked:
        sets.append(f"{field} = ?")
        params.append(json.dumps(meta[field]))
    for field in MEDIA_FIELDS & media.keys() - locked:
        if media[field] is not None:
            sets.append(f"{field} = ?")
            params.append(media[field])
    sets.append("match_status = ?")
    params.append(match_status)
    sets.append("updated_at = ?")
    params.append(_now())
    params.append(game_id)
    conn.execute(f"UPDATE games SET {', '.join(sets)} WHERE id = ?", params)
    conn.commit()


def set_multiplayer(conn: Connection, game_id: int, value: str) -> None:
    conn.execute(
        "UPDATE games SET multiplayer = ?, updated_at = ? WHERE id = ?",
        (value, _now(), game_id))
    conn.commit()
    lock_fields(conn, game_id, ["multiplayer"])


def set_coop_auto(conn: Connection, game_id: int, value: int) -> None:
    """Store IGDB's co-op verdict (1/0) from the light backfill job."""
    conn.execute("UPDATE games SET coop = ? WHERE id = ?", (value, game_id))
    conn.commit()


CONTROLLER_VALUES = {"full", "partial", "none", "unknown"}


def set_controller_support(conn: Connection, game_id: int, value: str) -> None:
    """User-set controller level; a stored value of 'unknown' clears it to NULL.
    Locked so a metadata refetch won't override the manual choice (like
    multiplayer — auto-filled by default, but the user's edit always wins)."""
    stored = None if value == "unknown" else value
    conn.execute(
        "UPDATE games SET controller_support = ?, updated_at = ? WHERE id = ?",
        (stored, _now(), game_id))
    conn.commit()
    lock_fields(conn, game_id, ["controller_support"])


def set_controller_auto(conn: Connection, game_id: int, value: str) -> None:
    """Auto-fill controller_support WITHOUT locking — used by the fast
    controller-only backfill. Respects a user lock (skips if the user set it)."""
    if "controller_support" in locked_set(conn, game_id):
        return
    conn.execute(
        "UPDATE games SET controller_support = ?, updated_at = ? WHERE id = ?",
        (value, _now(), game_id))
    conn.commit()


USER_EDITABLE = {"title", "release_date", "developer", "publisher", "summary",
                 "genres"}


def update_user_fields(conn: Connection, game_id: int, fields: dict) -> dict:
    """Hand-edited values; each written field is locked against refetches."""
    sets, params = [], []
    for key, value in fields.items():
        if key not in USER_EDITABLE:
            continue
        if key == "genres":
            value = json.dumps(value)
        sets.append(f"{key} = ?")
        params.append(value)
        if key == "title":
            sets.append("sort_title = ?")
            params.append(make_sort_title(fields["title"]))
    if sets:
        sets.append("updated_at = ?")
        params += [_now(), game_id]
        conn.execute(f"UPDATE games SET {', '.join(sets)} WHERE id = ?", params)
        conn.commit()
        lock_fields(conn, game_id,
                    [k for k in fields if k in USER_EDITABLE])
    return get_game(conn, game_id)


def rename_to_match(conn: Connection, game_id: int, title: str) -> None:
    """Rename a game to the title of the match the user just picked
    ("Fix match - wrong game?"; e.g. RH6 -> Rally Horizon 6).

    The name sticks against SCANS: `upsert_detected` rewrote every unlocked
    title on each pass, so RH6 became "Rally Horizon 6" and then RH6 again at
    the next scan (a real library's game still wore "RH6" with a matched igdb_id).
    It is pinned under `title_from_match`, NOT `title`, on purpose: `title` is
    a name the user TYPED, which the caller refuses to overwrite, and picking a
    different match later has to rename again.
    """
    if not (title or "").strip():
        return
    conn.execute(
        "UPDATE games SET title = ?, sort_title = ?, updated_at = ?"
        " WHERE id = ?", (title, make_sort_title(title), _now(), game_id))
    conn.commit()
    lock_fields(conn, game_id, ["title_from_match"])


def update_art(conn: Connection, game_id: int, field: str, rel: str) -> None:
    """User-chosen artwork; locks the path field so refetches keep it."""
    if field not in MEDIA_FIELDS:
        raise ValueError(f"not an art field: {field}")
    conn.execute(f"UPDATE games SET {field} = ?, updated_at = ? WHERE id = ?",
                 (rel, _now(), game_id))
    conn.commit()
    lock_fields(conn, game_id, [field])


def set_art_path(conn: Connection, game_id: int, field: str, rel) -> None:
    """Point an art column at a file - or at nothing - WITHOUT pinning it.

    `update_art` records the USER's choice and locks the column; this is for a
    path orbit itself puts back (Reset info restoring the stock cover once the
    custom one is deleted), which must stay free for the next fetch to replace."""
    if field not in MEDIA_FIELDS:
        raise ValueError(f"not an art field: {field}")
    conn.execute(f"UPDATE games SET {field} = ?, updated_at = ? WHERE id = ?",
                 (rel, _now(), game_id))
    conn.commit()


def forget_old_match(conn: Connection, game_id: int) -> list[str]:
    """"Fix match - wrong game?": empty what the OLD match left on the row, so
    the corrected game is not shown wearing the wrong one's leftovers.

    The refetch only fills a column that is EMPTY (time-to-beat and controller
    level are skipped when the row already has one, art is reused when the file
    exists), so before this a Fix match kept the old game's time-to-beat and a
    non-Steam game's controller level — and, because the art FILES were deleted
    but never the columns, a missing new logo left `logo_path` pointing at a
    file that was gone.

    What the user pinned by hand stays: a controller level they set, art
    they chose. A Steam row keeps its controller level too: it comes from the
    row's own appid, which a wrong IGDB match does not change, and clearing it
    would trade a known value for a second Steam request that can fail.
    Returns the columns it emptied."""
    game = get_game(conn, game_id)
    if game is None:
        return []
    locked = locked_set(conn, game_id)
    cleared = ["hltb_main_secs", "hltb_extra_secs", "hltb_full_secs"]
    if game["provider"] != "steam" and "controller_support" not in locked:
        cleared.append("controller_support")
    cleared += [f for f in sorted(MEDIA_FIELDS) if f not in locked]
    conn.execute(f"UPDATE games SET {', '.join(f'{c} = NULL' for c in cleared)},"
                 " updated_at = ? WHERE id = ?", (_now(), game_id))
    conn.commit()
    return cleared


def locked_set(conn: Connection, game_id: int) -> set[str]:
    row = conn.execute("SELECT user_locked FROM games WHERE id = ?",
                       (game_id,)).fetchone()
    return _locks(row["user_locked"]) if row else set()


def lock_fields(conn: Connection, game_id: int, fields: list[str]) -> None:
    locked = sorted(locked_set(conn, game_id) | set(fields))
    conn.execute("UPDATE games SET user_locked = ? WHERE id = ?",
                 (json.dumps(locked), game_id))
    conn.commit()


def unlock_all(conn: Connection, game_id: int) -> None:
    """"Reset info": stop pinning what the user edited. Where they said the game lives
    (Re-link) is not info - a reset that forgot it would send the next scan's
    old path straight back over it."""
    keep = sorted(locked_set(conn, game_id) & PATH_LOCKS)
    conn.execute("UPDATE games SET user_locked = ?, updated_at = ?"
                 " WHERE id = ?", (json.dumps(keep), _now(), game_id))
    conn.commit()


def set_user_rating(conn: Connection, game_id: int, value: int | None) -> None:
    conn.execute("UPDATE games SET user_rating = ?, updated_at = ? WHERE id = ?",
                 (value, _now(), game_id))
    conn.commit()


def set_hidden(conn: Connection, game_id: int, value: bool) -> None:
    conn.execute("UPDATE games SET hidden = ?, updated_at = ? WHERE id = ?",
                 (1 if value else 0, _now(), game_id))
    conn.commit()


COMPLETION_STATUSES = {"unset", "plan", "playing", "beaten", "completed",
                       "abandoned"}
# the "backlog" = things you mean to play or are playing
BACKLOG_STATUSES = {"plan", "playing"}


def set_completion(conn: Connection, game_id: int, status: str) -> None:
    conn.execute(
        "UPDATE games SET completion_status = ?, updated_at = ? WHERE id = ?",
        (status, _now(), game_id))
    conn.commit()


def set_favorite(conn: Connection, game_id: int, value: bool) -> None:
    conn.execute("UPDATE games SET favorite = ?, updated_at = ? WHERE id = ?",
                 (1 if value else 0, _now(), game_id))
    conn.commit()


def set_notes(conn: Connection, game_id: int, text: str) -> None:
    conn.execute("UPDATE games SET notes = ?, updated_at = ? WHERE id = ?",
                 (text, _now(), game_id))
    conn.commit()


def set_sort_as(conn: Connection, game_id: int, value: str | None) -> None:
    """Custom 'sort as' override; blank clears it (back to derived sort_title)."""
    v = (value or "").strip() or None
    conn.execute("UPDATE games SET sort_as = ?, updated_at = ? WHERE id = ?",
                 (v, _now(), game_id))
    conn.commit()


def add_manual_game(conn: Connection, title: str, exe_path: str,
                    install_dir: str | None = None) -> dict:
    now = _now()
    cur = conn.execute(
        f"""INSERT INTO games (id, title, sort_title, provider, provider_game_id,
           install_dir, exe_path, installed, added_at, updated_at)
           VALUES ({NEXT_GAME_ID}, ?, ?, 'manual', NULL, ?, ?, 1, ?, ?)""",
        (title, make_sort_title(title),
         install_dir or str(Path(exe_path).parent), exe_path, now, now))
    conn.commit()
    return get_game(conn, cur.lastrowid)


def delete_game(conn: Connection, game_id: int) -> bool:
    """Really deletes (manual games only — enforced at the API layer).
    play_sessions, game_tags and every other FK child go with it via CASCADE,
    achievement_unlocks via migration 0030's trigger; what lives OUTSIDE the
    database (art, save snapshots, per-game settings) is the caller's to clear
    with `game_files.forget` — the id is never reused, so it is never
    inherited either way."""
    deleted = conn.execute(
        "DELETE FROM games WHERE id = ?", (game_id,)).rowcount > 0
    conn.commit()
    return deleted


def set_hltb(conn: Connection, game_id: int, main, extra, full) -> None:
    conn.execute(
        "UPDATE games SET hltb_main_secs = ?, hltb_extra_secs = ?,"
        " hltb_full_secs = ?, updated_at = ? WHERE id = ?",
        (main, extra, full, _now(), game_id))
    conn.commit()


def set_no_splash(conn: Connection, game_id: int, value: bool) -> None:
    """Per-game launch-splash opt-out — for games that boot instantly."""
    conn.execute("UPDATE games SET no_splash = ?, updated_at = ? WHERE id = ?",
                 (1 if value else 0, _now(), game_id))
    conn.commit()


def set_launch_args(conn: Connection, game_id: int, value: str) -> None:
    conn.execute("UPDATE games SET launch_args = ?, updated_at = ? WHERE id = ?",
                 (value or None, _now(), game_id))
    conn.commit()


def set_play_actions(conn: Connection, game_id: int, actions: list) -> None:
    conn.execute("UPDATE games SET play_actions = ?, updated_at = ? WHERE id = ?",
                 (json.dumps(actions), _now(), game_id))
    conn.commit()


def set_sidekicks(conn: Connection, game_id: int, kicks: list) -> None:
    """Companion apps started with the launch (wave 7)."""
    conn.execute("UPDATE games SET sidekicks = ?, updated_at = ? WHERE id = ?",
                 (json.dumps(kicks), _now(), game_id))
    conn.commit()


def relink(conn: Connection, game_id: int, exe_path: str,
           install_dir: str) -> dict:
    """Point a game at a moved/new executable + folder, mark it installed.
    Used when the original path went dead (drive remap, reinstall elsewhere).

    Pinned (`user_locked`) so the next scan cannot write the detector's old
    path back over it - which is what used to happen, leaving "Re-link game"
    working until the following scan."""
    conn.execute(
        "UPDATE games SET exe_path = ?, install_dir = ?, installed = 1,"
        " updated_at = ? WHERE id = ?",
        (exe_path, install_dir, _now(), game_id))
    conn.commit()
    lock_fields(conn, game_id, sorted(PATH_LOCKS))
    return get_game(conn, game_id)


def ids_of_provider(conn: Connection, provider: str) -> list[int]:
    return [r["id"] for r in conn.execute(
        "SELECT id FROM games WHERE provider = ?", (provider,))]


def delete_by_provider(conn: Connection, provider: str) -> int:
    """Delete every game from one provider — used when the user removes a linked
    custom folder outright (a wrongly-added folder). play_sessions / game_tags /
    collection membership cascade. Returns the count deleted."""
    n = conn.execute("DELETE FROM games WHERE provider = ?", (provider,)).rowcount
    conn.commit()
    return n


def set_match_status(conn: Connection, game_id: int, status: str) -> None:
    conn.execute("UPDATE games SET match_status = ?, updated_at = ? WHERE id = ?",
                 (status, _now(), game_id))
    conn.commit()


def add_match_strike(conn: Connection, game_id: int) -> None:
    """One more failed auto-match → one strike closer to being benched."""
    conn.execute("UPDATE games SET match_strikes = match_strikes + 1 WHERE id = ?",
                 (game_id,))
    conn.commit()


def reset_match_strikes(conn: Connection, game_id: int) -> None:
    """Clear strikes — a fresh slate (a success, or a user-requested retry)."""
    conn.execute("UPDATE games SET match_strikes = 0 WHERE id = ?", (game_id,))
    conn.commit()


def list_benched(conn: Connection) -> list[dict]:
    """Visible games that gave up matching after STRIKE_LIMIT auto-attempts — the
    Settings "Couldn't match" list. Only still-unmatched titles qualify (a game
    that later matched has its strikes cleared anyway)."""
    rows = conn.execute(
        "SELECT id, title, provider, cover_path, match_status, match_strikes"
        " FROM games WHERE hidden = 0 AND match_strikes >= ?"
        " AND match_status IN ('unmatched', 'needs_review')"
        " ORDER BY sort_title COLLATE NOCASE",
        (STRIKE_LIMIT,)).fetchall()
    return [dict(r) for r in rows]


def reset_benched_strikes(conn: Connection) -> list[int]:
    """Clear strikes for every benched game (user pressed 'Retry all'); returns
    the ids so the caller can re-queue them."""
    ids = [g["id"] for g in list_benched(conn)]
    if ids:
        conn.executemany("UPDATE games SET match_strikes = 0 WHERE id = ?",
                         [(i,) for i in ids])
        conn.commit()
    return ids


def list_collections(conn: Connection) -> list[dict]:
    """Franchises/series shared by >=2 owned, non-hidden games (by rule).

    Franchises whose member-game set is IDENTICAL are merged into one entry
    (e.g. 'Starfall' and 'Iron Vanguard' both hold exactly the two Starfall:
    Iron Vanguard games → one 'Starfall · Iron Vanguard' collection, not
    two). Each entry carries a `keys` list so callers stay uniform;
    `kind`/`id` echo the first key for back-compat. Sorted by count desc, name.
    Derived live so hiding a game re-counts automatically.
    """
    names: dict[tuple, str] = {}
    members: dict[tuple, set] = {}
    for row in conn.execute(
            "SELECT id, igdb_id, sort_title, franchises FROM games"
            " WHERE hidden = 0"):
        # Count distinct GAMES, not rows: one game owned on Steam AND Epic used
        # to satisfy the "2 games share a franchise" rule all by itself, so a
        # single Fallout 4 invented a "Fallout · 2 games" collection that then
        # listed the same game twice.
        ident = (f"i{row['igdb_id']}" if row["igdb_id"] is not None
                 else f"t{(row['sort_title'] or '').strip().lower()}")
        for f in json.loads(row["franchises"] or "[]"):
            key = (f["kind"], f["id"])
            names[key] = f["name"]
            members.setdefault(key, set()).add(ident)

    # group the qualifying franchises by their exact member-game-id set
    groups: dict[frozenset, list[tuple]] = {}
    for key, ids in members.items():
        if len(ids) >= 2:
            groups.setdefault(frozenset(ids), []).append(key)

    out = []
    for ids, keys in groups.items():
        keys = sorted(keys)
        label = " · ".join(sorted({names[k] for k in keys}))
        out.append({
            "keys": [{"kind": k[0], "id": k[1]} for k in keys],
            "kind": keys[0][0], "id": keys[0][1],  # back-compat primary key
            "name": label, "count": len(ids),
        })
    out.sort(key=lambda c: (-c["count"], c["name"].lower()))
    return out


def games_in_collection(conn: Connection, keys: list[dict]) -> list[dict]:
    """Owned, non-hidden games tagged with ANY of these franchise/collection
    keys (the union for a merged collection), deduped, sorted by title."""
    want = {(k["kind"], k["id"]) for k in keys}
    out = []
    seen: set[str] = set()
    for row in conn.execute(
            "SELECT * FROM games WHERE hidden = 0"
            " ORDER BY installed DESC, sort_title"):
        game = dict(row)
        if not any((f["kind"], f["id"]) in want
                   for f in json.loads(game["franchises"] or "[]")):
            continue
        # one card per game (the installed copy wins), matching the count
        ident = (f"i{game['igdb_id']}" if game.get("igdb_id") is not None
                 else f"t{(game.get('sort_title') or '').strip().lower()}")
        if ident in seen:
            continue
        seen.add(ident)
        out.append(game)
    out.sort(key=lambda g: (g.get("sort_title") or "").lower())
    return out


def _longest_streak(days: list[str]) -> int:
    """Longest run of consecutive calendar days with play, from sorted
    'YYYY-MM-DD' strings."""
    longest = streak = 0
    prev = None
    for d in days:
        cur = date.fromisoformat(d)
        streak = streak + 1 if prev is not None and (cur - prev).days == 1 else 1
        longest = max(longest, streak)
        prev = cur
    return longest


def _local_day(ended_at: str) -> str:
    """The calendar day a session belongs to, in the USER's timezone.

    Sessions are stored in UTC, and slicing the first 10 characters filed a
    late-evening session under the previous day (a 00:23 CEST finish is 22:23
    UTC). On a real history that hid a whole day of play and broke a 7-day
    streak into 5. Falls back to the raw prefix if the stamp is unparseable.
    """
    try:
        moment = datetime.fromisoformat(ended_at)
    except (TypeError, ValueError):
        return (ended_at or "")[:10]
    if moment.tzinfo is None:                 # legacy rows: already local-ish
        return moment.date().isoformat()
    return moment.astimezone().date().isoformat()


def is_play(session) -> bool:
    """Does this row count as PLAY — not merely as a launch?

    Two things have to be true: it lasted longer than nothing, and it knows
    which day it ended on. A launcher hand-off (orbit watches the process,
    Riot/Ubisoft/Epic takes over, the watched process dies instantly) writes a
    row whose start and end are the same instant. That is a launch, and
    `totals.sessions` still counts it — but it is not an evening played, and
    counting it as one made the Stats deck contradict itself one chapter apart:
    "Your rhythm" said 14 days you've played on while "A year of playing" drew
    12 lit squares for the very same days, because `yearGrid` drops a 0-second
    day and this function used to keep it. Such rows turn up in real
    libraries.

    ONE predicate, asked by everything that files a session under a day —
    `compute_stats` here and `orbit_achievements.gather_facts` — so the grid,
    the bands, the streak and the badges can never disagree about which
    sittings exist.
    """
    return bool(session["ended_at"]) and (session["duration_secs"] or 0) > 0


def compute_stats(conn: Connection) -> dict:
    """Aggregate play history for the Stats page.

    Two kinds of figure, two rules. What the user HAS — the game count,
    installed, stores, genres, the top-games fallback — is the library on
    screen, so hidden rows stay out: "120 worlds collected" sat beside a sidebar
    reading 118. What the user DID — hours, sessions, days, streaks — keeps
    hidden games in, because a game put away was still played."""
    every = [dict(r) for r in conn.execute("SELECT * FROM games")]
    games = [g for g in every if not g.get("hidden")]
    sessions = conn.execute(
        "SELECT game_id, ended_at, duration_secs FROM counted_sessions").fetchall()
    played = [s for s in sessions if is_play(s)]

    by_day: dict[str, int] = {}
    for s in played:
        day = _local_day(s["ended_at"])
        by_day[day] = by_day.get(day, 0) + s["duration_secs"]
    busiest = max(by_day.items(), key=lambda kv: kv[1], default=(None, 0))
    longest_streak = _longest_streak(sorted(by_day))

    prov: dict[str, int] = {}
    genre: dict[str, int] = {}
    for g in games:
        prov[g["provider"]] = prov.get(g["provider"], 0) + 1
        for name in json.loads(g["genres"] or "[]"):
            genre[name] = genre.get(name, 0) + 1

    # Rank + total by REAL playtime (local + synced account), so a game you only
    # ever played on Steam still counts and ranks — not just sessions orbit saw.
    top = sorted((g for g in games if effective_playtime(g) > 0),
                 key=effective_playtime, reverse=True)[:6]
    return {
        "totals": {
            "games": len(games),
            "installed": sum(1 for g in games if g["installed"]),
            "playtime_secs": sum(effective_playtime(g) for g in every),
            "sessions": len(sessions),
            "busiest_day": {"date": busiest[0], "secs": busiest[1]},
            "active_days": len(by_day),
            "longest_streak": longest_streak,
        },
        # One entry per day actually played — which is the contract
        # stats-derive.js states for `compute_stats`' `daily`, and `is_play` is
        # what makes it true.
        "daily": [{"date": d, "secs": by_day[d]} for d in sorted(by_day)],
        # How long each sitting lasted, what it was, and WHEN. Raw on purpose:
        # the Stats deck buckets these into human bands in stats-derive.js, the
        # way every other figure on that page is derived client-side, and the
        # year image asks the same rows which month was the biggest and which
        # game made it. Built from the SAME `played` list as `daily` above, and
        # `day` is the same `_local_day`: two different rules over one set of
        # sessions is how the grid and the bands end up counting different
        # evenings (a row with no `ended_at` used to reach here with `day: ""`,
        # a sitting no month and no square could ever show).
        "session_lengths": [{"secs": s["duration_secs"],
                             "game_id": s["game_id"],
                             "day": _local_day(s["ended_at"])}
                            for s in played],
        "top_games": [{"id": g["id"], "title": g["title"],
                       "cover_path": g["cover_path"],
                       "background_path": g["background_path"],
                       "logo_path": g["logo_path"],
                       "playtime_secs": effective_playtime(g)} for g in top],
        "by_provider": sorted(
            ({"provider": k, "count": v} for k, v in prov.items()),
            key=lambda x: (-x["count"], x["provider"])),
        "by_genre": sorted(
            ({"genre": k, "count": v} for k, v in genre.items()),
            key=lambda x: (-x["count"], x["genre"]))[:8],
    }


def list_sessions(conn: Connection, game_id: int, limit: int = 50) -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM counted_sessions WHERE game_id = ?"
        " ORDER BY started_at DESC LIMIT ?", (game_id, limit)).fetchall()
    return [dict(r) for r in rows]


def session_summary(conn: Connection, game_id: int) -> dict:
    """Every session of one game, not the newest fifty `list_sessions` returns
    — the game page counted `sessions.length` of that list, so a game played
    51 times said "50 sessions" forever. `count` is every launch (the Stats
    deck's "sessions logged"); `longest_secs` is the longest SITTING, so it
    asks `is_play` like everything else that measures play."""
    rows = conn.execute("SELECT ended_at, duration_secs FROM counted_sessions"
                        " WHERE game_id = ?", (game_id,)).fetchall()
    return {"count": len(rows),
            "longest_secs": max((r["duration_secs"] for r in rows if is_play(r)),
                                default=0)}
