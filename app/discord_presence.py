"""Discord "Now Playing" presence (additions round).

Talks to the LOCAL Discord desktop app over its IPC named pipe — no SDK, no
account linking, stdlib only. While a game orbit launched is running, the
user's Discord status shows "Playing <their app name> — <game title>" with a
live elapsed timer. Silently does nothing when Discord isn't running.

Off by default: settings ``discord = {"enabled": false, "app_id": ""}``.
The app_id is a free Discord "application" the user creates once
(discord.com/developers → New Application → copy the Application ID); its
NAME is what Discord shows after "Playing", the game title rides in
``details``. A client id is not a secret.

Protocol (same one every RPC library speaks): little-endian
``<opcode:int32><length:int32><json>`` frames; op 0 = handshake
``{"v": 1, "client_id": …}`` answered by a READY dispatch, op 1 = frame
(SET_ACTIVITY and its reply), op 2 = close, op 3/4 = ping/pong.

ONE long-lived connection, owned by the updater thread. Discord drops an
app's activity the moment its socket closes, so the old one-connection-per-
update design showed the status for an instant and lost it (audit RT-13).
Discord listens on the first free of ``discord-ipc-0`` … ``-9`` (a second
client — PTB, Canary — takes the next), and every read has a deadline, so a
hung Discord can delay the updater thread but never stall it.
"""
from __future__ import annotations

import json
import logging
import os
import struct
import threading
import time
import uuid

logger = logging.getLogger(__name__)

PIPE = r"\\.\pipe\discord-ipc-{}"
PIPES = 10                     # discord-ipc-0 … discord-ipc-9
REPLY_TIMEOUT_SECS = 3.0       # how long one answer from Discord may take
OP_HANDSHAKE, OP_FRAME, OP_CLOSE, OP_PING, OP_PONG = 0, 1, 2, 3, 4


# ---- pure frame helpers (unit-tested) --------------------------------------

def encode_frame(opcode: int, payload: dict) -> bytes:
    raw = json.dumps(payload).encode("utf-8")
    return struct.pack("<ii", opcode, len(raw)) + raw


def decode_frame(buf: bytes):
    """(opcode, payload, rest) — or None while the buffer is incomplete."""
    if len(buf) < 8:
        return None
    opcode, length = struct.unpack("<ii", buf[:8])
    if len(buf) < 8 + length:
        return None
    return opcode, json.loads(buf[8:8 + length].decode("utf-8")), buf[8 + length:]


def activity_payload(title: str, started_at: float, pid: int,
                     nonce: str) -> dict:
    return {"cmd": "SET_ACTIVITY", "nonce": nonce,
            "args": {"pid": pid,
                     "activity": {"details": title,
                                  "timestamps": {"start": int(started_at)}}}}


def clear_payload(pid: int, nonce: str) -> dict:
    return {"cmd": "SET_ACTIVITY", "nonce": nonce,
            "args": {"pid": pid, "activity": None}}


# ---- the Windows pipe ---------------------------------------------------------

class _WinPipe:
    """A named-pipe client that can say how many bytes are waiting, so a read
    never blocks on a Discord that has nothing to say."""

    def __init__(self, f):
        self._f = f

    def write(self, data: bytes) -> None:
        self._f.write(data)

    def read(self, n: int) -> bytes:
        return self._f.read(n)

    def available(self) -> int:
        import ctypes
        import msvcrt
        from ctypes import wintypes
        peek = ctypes.windll.kernel32.PeekNamedPipe
        peek.argtypes = [wintypes.HANDLE, ctypes.c_void_p, wintypes.DWORD,
                         ctypes.c_void_p, ctypes.POINTER(wintypes.DWORD),
                         ctypes.c_void_p]
        peek.restype = wintypes.BOOL
        waiting = wintypes.DWORD(0)
        if not peek(msvcrt.get_osfhandle(self._f.fileno()), None, 0, None,
                    ctypes.byref(waiting), None):
            raise OSError("the Discord pipe is closed")
        return waiting.value

    def close(self) -> None:
        self._f.close()


def _open_pipe(index: int):
    # Windows named pipes accept plain open(); raises when nobody listens.
    return _WinPipe(open(PIPE.format(index), "r+b", buffering=0))


class DiscordPresence:
    """The connection to the local Discord app. Every path is fail-soft: a
    False answer means "not shown (yet)", and the updater tries again."""

    def __init__(self, app_id_getter, pipe_opener=_open_pipe, pid=None,
                 now=time.monotonic, sleep=time.sleep):
        self._app_id = app_id_getter
        self._open = pipe_opener
        self._pid = pid if pid is not None else os.getpid()
        self._now = now
        self._sleep = sleep
        self._pipe = None
        self._pipe_app_id = None
        self._buf = b""

    # -- the connection --

    def _next_frame(self, pipe) -> tuple[int, dict]:
        """The next frame Discord sends, answering its pings on the way."""
        deadline = self._now() + REPLY_TIMEOUT_SECS
        while True:
            got = decode_frame(self._buf)
            if got is not None:
                op, payload, self._buf = got
                if op == OP_PING:
                    pipe.write(encode_frame(OP_PONG, payload))
                    continue
                return op, payload
            waiting = pipe.available()
            if waiting:
                self._buf += pipe.read(waiting)
            elif self._now() >= deadline:
                raise TimeoutError("Discord did not answer")
            else:
                self._sleep(0.05)

    def _connect(self, app_id: str):
        for index in range(PIPES):
            try:
                pipe = self._open(index)
            except OSError:
                continue                       # nobody on this one
            self._buf = b""
            try:
                pipe.write(encode_frame(OP_HANDSHAKE, {"v": 1, "client_id": app_id}))
                op, payload = self._next_frame(pipe)
                if op == OP_FRAME and payload.get("evt") == "READY":
                    return pipe
                logger.info("Discord refused the presence handshake: %s",
                            payload.get("message") or payload)
            except Exception:
                logger.debug("discord-ipc-%d did not answer", index, exc_info=True)
            try:
                pipe.close()
            except Exception:
                pass
        return None

    def close(self) -> None:
        pipe, self._pipe, self._pipe_app_id = self._pipe, None, None
        if pipe is not None:
            try:
                pipe.close()
            except Exception:
                pass

    def alive(self) -> bool:
        """Is the connection still up? Reads whatever Discord sent meanwhile
        (and answers a ping); a broken pipe — Discord quit or restarted —
        closes it, so the updater shows the status again."""
        if self._pipe is None:
            return False
        try:
            while True:
                waiting = self._pipe.available()
                if not waiting:
                    break
                self._buf += self._pipe.read(waiting)
            while (got := decode_frame(self._buf)) is not None:
                op, payload, self._buf = got
                if op == OP_PING:
                    self._pipe.write(encode_frame(OP_PONG, payload))
                elif op == OP_CLOSE:
                    raise ConnectionError(payload.get("message") or "closed")
            return True
        except Exception:
            logger.debug("the Discord connection went away", exc_info=True)
            self.close()
            return False

    def _send(self, payload: dict) -> bool:
        app_id = (self._app_id() or "").strip()
        if not app_id:
            self.close()
            return False
        for _attempt in range(2):     # a pipe that died since last time: once more
            if self._pipe is None or self._pipe_app_id != app_id:
                self.close()
                self._pipe = self._connect(app_id)
                if self._pipe is None:
                    return False               # Discord not running — fine
                self._pipe_app_id = app_id
            try:
                self._pipe.write(encode_frame(OP_FRAME, payload))
                op, reply = self._next_frame(self._pipe)
                if op == OP_CLOSE:
                    raise ConnectionError(reply.get("message") or "closed")
                if reply.get("evt") == "ERROR":
                    logger.info("Discord refused the presence update: %s",
                                reply.get("data"))
                    return False
                return True
            except Exception:
                logger.debug("discord presence write failed", exc_info=True)
                self.close()
        return False

    def set_playing(self, title: str, started_at: float) -> bool:
        return self._send(activity_payload(title, started_at, self._pid,
                                           uuid.uuid4().hex))

    def clear(self) -> bool:
        return self._send(clear_payload(self._pid, uuid.uuid4().hex))


class PresenceUpdater:
    """Watches the playtime watcher's active set and mirrors it to Discord.

    Sets the activity when a game starts, clears it when it ends, and leaves
    it alone while nothing changes — except that a status Discord lost (it
    restarted, or was opened after the game began) is shown again on the next
    poll. Runs on a daemon thread (window mode); `poll_once()` is public for
    tests. `started_at(game_id)` is when the SESSION began (unix seconds), so
    Discord's elapsed timer is the session's, not "when orbit noticed".
    """

    def __init__(self, read_active, get_title, presence, enabled,
                 interval=10.0, now=time.time, started_at=None):
        self._read_active = read_active
        self._get_title = get_title
        self._presence = presence
        self._enabled = enabled
        self._interval = interval
        self._now = now
        self._started_at = started_at or (lambda game_id: None)
        self._current: int | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def poll_once(self) -> None:
        try:
            if not self._enabled():
                if self._current is not None:
                    self._presence.clear()
                    self._current = None
                return
            active = self._read_active() or []
            head = active[0] if active else None
            if head == self._current and (head is None or self._presence.alive()):
                return
            if head is None:
                self._presence.clear()
                self._current = None
                return
            title = self._get_title(head)
            if not title:
                return
            started = self._started_at(head) or self._now()
            # Only a status Discord ACCEPTED counts as shown: one that failed
            # (no Discord yet) used to be marked done and never retried.
            self._current = head if self._presence.set_playing(title, started) \
                else None
        except Exception:
            logger.debug("presence poll failed", exc_info=True)

    def _run(self) -> None:
        while not self._stop.wait(self._interval):
            self.poll_once()

    def start(self) -> None:
        if self._thread is None:
            self._stop.clear()
            self._thread = threading.Thread(target=self._run, daemon=True,
                                            name="discord-presence")
            self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        if self._current is not None:
            self._presence.clear()
            self._current = None
        close = getattr(self._presence, "close", None)
        if close is not None:
            close()
