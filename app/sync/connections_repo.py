"""Per-connector credential + state store: data_dir/connections.json.

Kept out of the DB and out of settings.json on purpose — it holds tokens and
API keys. The file lives in %APPDATA%\\Universal Library and is gitignored.
"""
from __future__ import annotations

import copy
import json
import logging
import threading
from pathlib import Path

from app import atomic

logger = logging.getLogger(__name__)


def _path(base: Path) -> Path:
    return base / "connections.json"


# Parsed connections.json, kept only while the file on disk is untouched.
# `GET /api/connections` read and parsed this file TWELVE times per request —
# once per connector here, and once more inside each connector's own status()
# — and every read took the same per-path lock that writes use. Same memo as
# config.load_settings, for the same reason. (This file holds tokens, so it is
# never logged and the copy handed out is always a deep one.)
_cache: dict[str, tuple[tuple | None, dict]] = {}
_cache_guard = threading.Lock()

# One read-modify-write of connections.json at a time, across EVERY connector.
# `update()` is three steps (read the whole file, change one connector's entry,
# write the whole file back) and the file holds all six connectors' tokens: a
# token refresh landing between another update's read and its write was
# overwritten with the OLD tokens — and Epic/GOG/Xbox refresh tokens are
# single-use, so the next sync found a dead one. Re-entrant because update()
# calls save(); the per-path lock in app.atomic only ever nests inside it.
_mutate = threading.RLock()


def _stamp(path: Path) -> tuple | None:
    try:
        st = path.stat()
        return (st.st_mtime_ns, st.st_size)
    except OSError:
        return None


def forget_cached() -> None:
    """Drop the memo — for a test that writes connections.json behind us."""
    with _cache_guard:
        _cache.clear()


def load_all(base: Path) -> dict:
    path = _path(base)
    stamp = _stamp(path)
    with _cache_guard:
        hit = _cache.get(str(path))
    if hit is not None and hit[0] == stamp:
        return copy.deepcopy(hit[1])       # callers mutate what they get
    raw = atomic.read_text(path)  # serialized vs. concurrent writes
    data = _parse(raw, path)
    with _cache_guard:
        _cache[str(path)] = (stamp, copy.deepcopy(data))
    return data


def _parse(raw, path: Path) -> dict:
    """The file's contents, or {} when there are none or they are broken.

    A connections.json cut off mid-write (power loss, a full disk) used to make
    `json.loads` raise inside every connection route, so the whole Connections
    page — and each sync — failed until the file was deleted by hand. Same
    answer as settings.json: keep the broken file aside (it holds tokens, and
    an earlier copy is never overwritten) and carry on with no connections. The
    log gets the fact, never the contents."""
    if not raw:
        return {}
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("connections.json must hold a JSON object")
        return data
    except ValueError:
        bad = path.parent / "connections.json.bad"
        if not bad.exists():
            try:
                bad.write_text(raw, encoding="utf-8")
            except OSError:
                logger.exception("could not keep a copy of the broken connections.json")
        logger.error("connections.json is unreadable - starting from no connections "
                     "(the broken file was kept as %s)", bad.name)
        return {}


def _write(base: Path, data: dict) -> None:
    # unique-temp atomic write (see app.atomic) — safe when several connector
    # syncs/connects write concurrently on the threaded server.
    atomic.write_text(_path(base), json.dumps(data, indent=2))
    # Belt and braces with the stamp: two writes inside one filesystem
    # timestamp tick would otherwise be invisible to the memo, and a stale
    # token here reads as "you are logged out".
    forget_cached()


def get(base: Path, connector_id: str) -> dict:
    return load_all(base).get(connector_id, {})


def save(base: Path, connector_id: str, data: dict) -> None:
    with _mutate:
        all_ = load_all(base)
        all_[connector_id] = data
        _write(base, all_)


def update(base: Path, connector_id: str, fields: dict) -> dict:
    with _mutate:
        data = get(base, connector_id)
        data.update(fields)
        save(base, connector_id, data)
        return data


def delete(base: Path, connector_id: str) -> None:
    with _mutate:
        all_ = load_all(base)
        all_.pop(connector_id, None)
        _write(base, all_)
