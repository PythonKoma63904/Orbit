"""Shared scan + account-sync logic.

Both the API routes (manual Scan / Sync buttons) and the background
`ScanScheduler` call these, so manual and automatic runs execute the exact same
code - and never at the same time: a launcher scan and an account sync each run
ONE AT A TIME app-wide (a tray "Scan", the schedule and a click used to overlap,
which refreshed one single-use token twice and inserted one new game twice).
A caller that arrives mid-run waits for it, then does its own pass over the
state the first one left. Per-item errors are caught - one broken launcher or
login never stops the rest, whatever it raised (fail-soft, like the original
endpoints).
"""
from __future__ import annotations

import logging
import os
import sqlite3
import threading
from dataclasses import asdict
from datetime import datetime, timezone
from sqlite3 import Connection

from app import folder_moves
from app.db import games_repo
from app.providers.base import ProviderError
from app.sync import connections_repo
from app.sync.base import (ConnectorError, TRANSIENT_ERRORS, empty_library,
                           transient_message)

# `OFFLINE_ERRORS` used to live here as a second name for the same idea, and a
# narrower one (ConnectionError/Timeout only). It is gone: "the store is having
# a bad day" is judged once, in app.sync.base, and the API routes catch the
# same tuple — they had no equivalent at all before that.


logger = logging.getLogger(__name__)

# One launcher scan / one account sync at a time, app-wide (see the docstring).
# Blocking on purpose: a manual click that lands mid-cycle should get its own
# answer a moment later, not a "busy" it has to interpret.
_detect_lock = threading.Lock()
_sync_lock = threading.Lock()


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def scan_installed(conn: Connection, providers, only: str | None = None) -> dict:
    """Detect installed games per provider (or just `only` when given).

    One launcher failing - a `ProviderError` it raised on purpose, or anything
    its registry/disk reader threw by accident - is that launcher's result and
    nothing more: every launcher after it is still scanned."""
    results: dict = {}
    with _detect_lock:
        for provider in providers:
            if only and provider.id != only:
                continue
            legacy = getattr(provider, "legacy_ids", None)
            if callable(legacy):        # worked out from the library (Xbox)
                try:
                    legacy = legacy(conn)
                except Exception:
                    logger.exception("working out old %s ids failed", provider.id)
                    legacy = None
            if legacy:
                try:
                    fold_renamed_ids(conn, provider.id, legacy)
                except Exception:           # tidying old rows never costs a scan
                    conn.rollback()
                    logger.exception("folding old %s ids failed", provider.id)
            try:
                results[provider.id] = games_repo.upsert_detected(
                    conn, provider.id, provider.detect_installed())
            except ProviderError as exc:
                results[provider.id] = {"error": str(exc)}
            except Exception:
                conn.rollback()
                logger.exception("detecting %s failed", provider.id)
                results[provider.id] = {"error": "Couldn't read the installed games "
                                        f"from {getattr(provider, 'display_name', provider.id)}."}
    return results


# What a row holds that the user put there. A row with all of these at rest and no
# child row anywhere (tags, sessions, collections, achievements...) has nothing
# of the user's in it; anything else does and is never deleted.
_USER_DATA = ("favorite", "hidden", "notes", "user_rating", "completion_status",
        "launch_args", "play_actions", "sidekicks", "sort_as", "no_splash",
        "user_locked", "total_playtime_secs", "manual_playtime_secs",
        "last_played_at", "playtime_pick",
        "players_typed", "art_focus")
_AT_REST = (None, "", 0, "[]", "unset")


def _games_row(conn: Connection, provider: str, provider_game_id: str) -> dict | None:
    cur = conn.execute("SELECT * FROM games WHERE provider = ? AND provider_game_id = ?",
                       (provider, provider_game_id))
    row = cur.fetchone()
    return dict(zip([d[0] for d in cur.description], row)) if row else None


def _tables_pointing_at_games(conn: Connection) -> list[tuple[str, str]]:
    """(table, column) for every foreign key into games(id) - found, not listed,
    so a table a later migration adds is protected without anyone remembering."""
    found = []
    for (name,) in conn.execute("SELECT name FROM sqlite_master"
                                " WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"):
        for fk in conn.execute(f'PRAGMA foreign_key_list("{name}")'):
            if fk[2] == "games":
                found.append((name, fk[3]))
    return found


def _has_user_data(conn: Connection, row: dict, children) -> bool:
    if any(row[c] not in _AT_REST for c in _USER_DATA if c in row):
        return True
    return any(conn.execute(f'SELECT 1 FROM "{table}" WHERE "{column}" = ? LIMIT 1',
                            (row["id"],)).fetchone() for table, column in children)


def fold_renamed_ids(conn: Connection, provider: str, renames: dict) -> int:
    """Fold rows a provider used to key under an OLD id onto the id it uses now.

    Battle.net's detector keyed Hearthstone `hs_beta` while its account sync
    keyed it `wtcg`, so an installed game was two rows. `renames` maps each old
    id to the current one; returns how many pairs were folded. Safe by
    construction - it never deletes anything of the user's:

      * only the old row exists   -> it is re-keyed, id and everything on it
      * old row holds nothing     -> it goes; the current row is the keeper
      * only the current row is bare -> the old row stays, takes what the current
                                    row learnt from the account, and is re-keyed
      * both hold user data       -> neither is touched (logged)

    Idempotent, and a no-op when there is nothing to fold.
    """
    children = _tables_pointing_at_games(conn)
    folded = 0
    for old, new in renames.items():
        legacy = _games_row(conn, provider, old)
        if legacy is None:
            continue
        current = _games_row(conn, provider, new)
        try:
            if current is None:
                conn.execute("UPDATE games SET provider_game_id = ? WHERE id = ?",
                             (new, legacy["id"]))
            elif not _has_user_data(conn, legacy, children):
                conn.execute("DELETE FROM games WHERE id = ?", (legacy["id"],))
            elif not _has_user_data(conn, current, children):
                conn.execute(
                    """UPDATE games SET owned = MAX(owned, ?),
                       account_playtime_secs = COALESCE(?, account_playtime_secs),
                       account_last_played_at = COALESCE(?, account_last_played_at),
                       store_url = COALESCE(store_url, ?) WHERE id = ?""",
                    (current["owned"], current["account_playtime_secs"],
                     current["account_last_played_at"], current["store_url"],
                     legacy["id"]))
                conn.execute("DELETE FROM games WHERE id = ?", (current["id"],))
                conn.execute("UPDATE games SET provider_game_id = ? WHERE id = ?",
                             (new, legacy["id"]))
            else:
                logger.warning("%s %r and %r both hold your own data - left as two rows",
                               provider, old, new)
                continue
            conn.commit()
            folded += 1
        except sqlite3.Error:
            conn.rollback()
            logger.exception("could not fold %s %r onto %r", provider, old, new)
    return folded


def _folder_skip_dirs(conn: Connection) -> list[str]:
    """Install dirs of launcher/manual games — so linking a parent of a
    launcher library never double-lists those games."""
    rows = conn.execute(
        "SELECT DISTINCT install_dir FROM games "
        "WHERE install_dir IS NOT NULL AND provider NOT LIKE 'folder-%'")
    return [r["install_dir"] for r in rows]


def refresh_folder_games(conn: Connection, roots, *, scan_root,
                         skip_under=None, is_dir=os.path.isdir) -> dict:
    """Re-scan each ENABLED linked folder. Games already in the library are
    refreshed (present -> installed=1, vanished -> installed=0, never deleted);
    games NOT yet in the library are returned as `new` candidates and are NOT
    added. The user approves them through the review pop-up first. This
    keeps approved folder games current automatically while gating new ones.

    Per root: {"new": [candidate dict, …], "refreshed": n, "missing": n}.

    A new candidate that is probably one of the user's folder games whose folder is
    gone (the user renamed or moved it) carries `same_as` — the old entry — so the
    review can ask "Is this the same game?" (`folder_moves`). Paired across
    every root in this call, so one old game is offered once.
    """
    if skip_under is None:
        skip_under = _folder_skip_dirs(conn)
    results: dict = {}
    for root in roots:
        if not root.get("enabled", True):
            continue
        try:
            detected = scan_root(root["path"], skip_under=skip_under)
        except Exception:  # one bad folder never stops the rest
            logging.getLogger(__name__).exception(
                "folder scan failed for %s", root.get("path"))
            results[root["id"]] = {"error": "could not read folder"}
            continue
        known = {r["provider_game_id"] for r in conn.execute(
            "SELECT provider_game_id FROM games WHERE provider = ?",
            (root["id"],))}
        present = [d for d in detected if d.provider_game_id in known]
        new = [d for d in detected if d.provider_game_id not in known]
        up = games_repo.upsert_detected(conn, root["id"], present)
        results[root["id"]] = {
            "new": [{**asdict(d), "provider": root["id"]} for d in new],
            "refreshed": len(present), "missing": up["missing"]}
    folder_moves.offer(conn, [c for r in results.values()
                              for c in r.get("new", [])], is_dir=is_dir)
    return results


def _owns_anything(conn: Connection, provider: str) -> bool:
    return conn.execute("SELECT 1 FROM games WHERE provider = ? AND owned = 1"
                        " LIMIT 1", (provider,)).fetchone() is not None


def unexpected_message(name: str) -> str:
    """The one sentence for a sync error nobody foresaw. It cannot tell a bug
    from a bad reply from a disk error, so it names none of them — and above
    all not the user's login (a catch-all that ends in advice is writing a
    diagnosis). Shared by the scheduled sync, Sync now and the first sync."""
    return (f"{name} sync failed unexpectedly — your sign-in was not touched. "
            "Try again later; if it keeps happening, the log says why.")


def _flag_reconnect(base, c, results: dict, reason: str) -> None:
    """The user's sign-in needs attention: flag it, keep WHY for the Connections card
    (it used to say "Needs reconnect" and nothing else), and report it."""
    connections_repo.update(base, c.id, {"needs_reconnect": True,
                                         "reconnect_reason": reason})
    results[c.id] = {"error": reason}


def sync_owned(conn: Connection, connectors, base) -> tuple[dict, list[int]]:
    """Re-pull owned libraries from every CONNECTED connector. A failed sync
    flags `needs_reconnect` and is skipped. Returns (results, new game ids).

    Three failure shapes, because they are
    treated as one:
      * **the platform is having a bad day** — not the user's login's fault. A dead
        network, a timeout, a 5xx, an HTML maintenance page, a JSON shape the
        parse never expected: all of it arrives as `TransientError` or a raw
        `requests` failure (`TRANSIENT_ERRORS`, judged once in `app.sync.base`).
        No `needs_reconnect`, no "Disconnect and reconnect", no traceback in
        the log (a Steam URL carries the API key in the query string).
        Severing every socket used to put four "Needs reconnect" badges on the
        Connections page; so did one 500 from a store.
      * **an empty library from a platform the user owns games on** — no connector
        calls `raise_for_status()` and every one reads its list with `.get()`,
        so a revoked session answering with a JSON error body returns `[]`.
        `upsert_owned([])` is a no-op, so this used to stamp `last_synced`,
        clear `needs_reconnect` and look perfectly healthy while the library
        quietly stopped growing.
      * **anything else** — the old catch-all, still an auth-shaped failure.
    """
    with _sync_lock:
        results: dict = {}
        new_ids: list[int] = []
        for c in connectors:
            try:
                connected = c.status() == "connected"
            except Exception:
                # status() reads and json.loads connections.json. Raising here used
                # to escape sync_owned and take the whole scan cycle with it —
                # folder refresh, wishlist prices, notices and storage all run after
                # this block in ScanScheduler.run_once.
                logger.exception("reading the %s connection failed", c.id)
                results[c.id] = {"error": f"{c.display_name}'s saved sign-in "
                                 "couldn't be read."}
                continue
            if not connected:
                continue
            try:
                owned = c.fetch_owned()
            except TRANSIENT_ERRORS as exc:
                # FIRST, because TransientError is a ConnectorError: the store
                # having a bad day must never reach the branch below.
                logger.info("%s unreachable this cycle: %s", c.id, type(exc).__name__)
                results[c.id] = {"error": transient_message(
                    exc, getattr(c, "display_name", c.id))}
                continue
            except ConnectorError as exc:
                _flag_reconnect(base, c, results, str(exc))
                continue
            except Exception:  # something nobody foresaw — never a crashed cycle
                # It says nothing about the user's login (that is a ConnectorError), so
                # it may not name one: report it, don't flag the account.
                logger.exception("sync failed for %s", c.id)
                results[c.id] = {"error": unexpected_message(c.display_name)}
                continue
            if not owned and _owns_anything(conn, c.id):
                _flag_reconnect(base, c, results, empty_library(
                    c.display_name, getattr(c, "auth_kind", "oauth")))
                continue
            res = games_repo.upsert_owned(conn, c.id, owned)
            fields = {"needs_reconnect": False}
            # A connector that can't refresh (Battle.net hands its library over
            # only at sign-in) must not claim it just did — "Last synced 2 minutes
            # ago" was a lie about data that could be months old.
            if getattr(c, "syncs_live", True):
                fields["last_synced"] = _now_iso()
            connections_repo.update(base, c.id, fields)
            new_ids += res["new_ids"]
            results[c.id] = {"owned": res["owned"], "added": res["added"]}
    return results, new_ids
