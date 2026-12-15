r"""'Update waiting' for a Steam game, in Steam's own words.

The question the game page asks: has Steam queued an update for this
INSTALLED game that it has not downloaded yet? The manifests were never shown
to hold that state (Steam keeps some states only in memory), but
Steam's content log names every state change it makes:

    [2026-12-02 19:05:27] AppID 6104913 state changed : Update Required,Fully Installed, (Update delayed for 1048576 secs)
    [2026-12-02 19:05:27] AppID 6104913 update prefetch finished : 5368709120 bytes to download, 0 bytes to stage

Measured read-only on a real PC: 499
waits in ten months of log, every one ended by a LOGGED state line (Update
Running or Uninstalling); not one of 611 `update started` or 604 commits came
while the app's latest line still read "waiting"; a Steam restart neither
re-logs nor resets the state.

The rules, each guarded in `tests/test_steam_updates.py`:

1. **Read-only.** Never a write, a lock or a temp file in Steam's folder.
2. **Steam's words only.** An app waits when its LATEST `state changed` line
   holds Update Required and Fully Installed and nothing but the flags seen
   around a wait on a real PC (`WAITING_FLAGS`). An update running, an
   uninstall, a first install or a flag never seen is not waiting.
3. **Unknown is never waiting.** No line for the app in either log (rotated
   away), no manifest (not installed), or a manifest rewritten after the line
   (something happened that the log did not say) — no answer.
4. **Cached on each log's (size, mtime_ns)** from `os.stat`, which sees
   Steam's open log as it grows (a directory listing does not: Explorer and
   `Get-ChildItem` showed a content_log two days and 3.5 KB stale while
   `os.stat` matched the bytes). A failed read is never cached.
"""
from __future__ import annotations

import logging
import os
import re
import threading
from datetime import datetime
from pathlib import Path

logger = logging.getLogger(__name__)

LOGS = ("content_log.previous.txt", "content_log.txt")   # oldest first
MAX_BYTES = 8 * 1024 * 1024   # per file; Steam rotates at 4 MiB on a real PC
# Steam rewrites a manifest within seconds of a state line (on a real PC: to the
# second; BG3 three seconds late). Newer than this after the line = unknown.
MANIFEST_SLACK_SECS = 120

MUST = frozenset({"Update Required", "Fully Installed"})
# Every flag seen beside a wait on a real PC that does not end it. Anything else
# — Update Running, Uninstalling, Files Missing, Update Optional, a flag Valve
# adds next year — means "not waiting", because a missing chip beats a wrong one.
WAITING_FLAGS = MUST | {"Update Queued", "Prefetching Info", "Update Started",
                        "App Running"}

_LINE = re.compile(
    rb"^\[(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\] AppID (\d+) "
    rb"(?:state changed : ([^\r\n]*)|update prefetch finished : (\d+) bytes to download)",
    re.M)


def steam_root():
    """The real Steam folder, looked up at call time — conftest replaces this
    so no test or test server can ever read the real log."""
    from app.providers.steam import read_steam_root_from_registry
    return read_steam_root_from_registry()


def read_tail(path, limit: int) -> bytes:
    """The last `limit` bytes of `path`, opened read-only."""
    with open(path, "rb") as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        f.seek(max(0, size - limit))
        return f.read(limit)


def parse(data: bytes) -> dict[str, dict]:
    """appid -> {"waiting": bool, "at": epoch of the latest state line,
    "bytes": int | None, "flags": that line's flags} for every app with a
    state line in `data`.

    `bytes` is the latest prefetch size inside the CURRENT wait, and None when
    the update had already started (part of it is on disk) or names 0 bytes."""
    out: dict[str, dict] = {}
    for m in _LINE.finditer(data):
        stamp, appid, state, size = m.groups()
        appid = appid.decode()
        if state is None:
            entry = out.get(appid)
            if entry and entry["waiting"]:
                entry["size"] = int(size) or None
            continue
        flags = {f.strip() for f in
                 state.split(b" (")[0].decode("utf-8", "replace").split(",")}
        flags.discard("")
        waiting = MUST <= flags <= WAITING_FLAGS
        prev = out.get(appid)
        out[appid] = {
            "waiting": waiting,
            "at": datetime.strptime(stamp.decode(), "%Y-%m-%d %H:%M:%S").timestamp(),
            "size": prev["size"] if waiting and prev and prev["waiting"] else None,
            "started": "Update Started" in flags,
            "flags": frozenset(flags),
        }
    return {a: {"waiting": e["waiting"], "at": e["at"],
                "bytes": None if e["started"] else e["size"],
                "flags": e["flags"]}
            for a, e in out.items()}


class SteamUpdates:
    """The one reader. `root_finder` and `read` are injected so tests never
    touch the Steam install; `steam_root` (looked up per call) is the real one."""

    def __init__(self, root_finder=None, read=read_tail, max_bytes=MAX_BYTES):
        self._root_finder = root_finder
        self._read = read
        self._max = max_bytes
        self._lock = threading.Lock()
        self._key = None
        self._entries: dict[str, dict] = {}

    def _root(self):
        return (self._root_finder or steam_root)()

    def _states(self, root: Path) -> dict[str, dict]:
        paths = [root / "logs" / name for name in LOGS]
        key = []
        for p in paths:
            try:
                st = os.stat(p)
                key.append((st.st_size, st.st_mtime_ns))
            except OSError:
                key.append(None)
        key = (str(root), tuple(key))
        with self._lock:
            if key != self._key:
                data = b"\n".join(self._read(p, self._max)
                                  for p, k in zip(paths, key[1]) if k)
                self._entries = parse(data)
                self._key = key     # only after a read that worked
            return self._entries

    def _manifest_mtime(self, root: Path, appid: str):
        from app.providers.steam import parse_library_folders
        try:
            libs = parse_library_folders((root / "steamapps" / "libraryfolders.vdf")
                                         .read_text(encoding="utf-8", errors="replace"))
        except Exception:
            libs = []
        for lib in [root, *libs]:
            try:
                return os.stat(Path(lib) / "steamapps" / f"appmanifest_{appid}.acf").st_mtime
            except OSError:
                continue
        return None

    def all(self) -> dict[str, dict]:
        """{appid: {"waiting": True, "bytes": N | None}} — only what Steam's
        own log says is waiting right now, for a game still installed."""
        try:
            root = self._root()
            if root is None:
                return {}
            root = Path(root)
            out = {}
            for appid, e in self._states(root).items():
                if not e["waiting"]:
                    continue
                mtime = self._manifest_mtime(root, appid)
                if mtime is None or mtime > e["at"] + MANIFEST_SLACK_SECS:
                    continue
                out[appid] = {"waiting": True, "bytes": e["bytes"]}
            return out
        except Exception:
            logger.exception("reading Steam's content log failed")
            return {}

    def waiting(self, appid: str) -> dict | None:
        return self.all().get(str(appid))

    def state(self, appid: str) -> dict | None:
        """{"flags": frozenset, "at": epoch} — Steam's LATEST state line for
        this app, as it wrote it, or None (no line, no Steam, a failed read).
        The launch-outcome detector asks it "is Steam updating this right
        now?" (app/launch_outcome.py); no manifest check, because a running
        download rewrites the manifest without a state line."""
        try:
            root = self._root()
            if root is None:
                return None
            e = self._states(Path(root)).get(str(appid))
            return {"flags": e["flags"], "at": e["at"]} if e else None
        except Exception:
            logger.exception("reading Steam's content log failed")
            return None
