"""Discord presence: stdlib IPC frames + the edge-triggered updater.
Everything injected — no pipe, no Discord, no threads in tests."""
import io

from app import discord_presence as dp


def test_frame_roundtrip():
    frame = dp.encode_frame(1, {"cmd": "SET_ACTIVITY", "nonce": "n"})
    op, payload, rest = dp.decode_frame(frame + b"tail")
    assert op == 1 and payload["cmd"] == "SET_ACTIVITY" and rest == b"tail"
    assert dp.decode_frame(frame[:6]) is None          # incomplete


def test_activity_payload_shape():
    p = dp.activity_payload("Lantern Drift", 1000.9, 42, "abc")
    assert p["args"]["activity"]["details"] == "Lantern Drift"
    assert p["args"]["activity"]["timestamps"]["start"] == 1000
    assert p["args"]["pid"] == 42 and p["nonce"] == "abc"
    c = dp.clear_payload(42, "n2")
    assert c["args"]["activity"] is None


class FakePipe(io.BytesIO):
    closed_count = 0

    def close(self):
        FakePipe.closed_count += 1
        # keep the buffer readable after close for assertions
        self._final = self.getvalue()
        super().close()


class FakeDiscord:
    """The local Discord app at the other end of `discord-ipc-N`: answers the
    handshake with READY and every command with its reply — or, when told,
    stays silent, refuses the client id, or dies like a restarted Discord."""

    def __init__(self, *, ready=True, silent=False):
        self.ready, self.silent = ready, silent
        self.frames, self.pending, self.dead, self.closed = [], b"", False, False

    # the pipe interface DiscordPresence uses
    def write(self, data):
        if self.dead:
            raise OSError("the pipe is broken")
        op, payload, _ = dp.decode_frame(data)
        self.frames.append((op, payload))
        if self.silent:
            return
        if op == dp.OP_HANDSHAKE:
            reply = ((dp.OP_FRAME, {"cmd": "DISPATCH", "evt": "READY", "data": {}})
                     if self.ready else
                     (dp.OP_CLOSE, {"code": 4000, "message": "Invalid Client ID"}))
        else:
            reply = (dp.OP_FRAME, {"cmd": payload["cmd"], "evt": None,
                                   "nonce": payload.get("nonce"), "data": {}})
        self.pending += dp.encode_frame(*reply)

    def available(self):
        if self.dead:
            raise OSError("the pipe is broken")
        return len(self.pending)

    def read(self, n):
        out, self.pending = self.pending[:n], self.pending[n:]
        return out

    def close(self):
        self.closed = True

    def sent(self, cmd="SET_ACTIVITY"):
        return [p for op, p in self.frames if op == dp.OP_FRAME and p.get("cmd") == cmd]


class Clock:
    def __init__(self):
        self.t = 1000.0

    def now(self):
        return self.t

    def sleep(self, s):
        self.t += s


def _presence(app_id="123", pipes=None):
    """`pipes`: {index: FakeDiscord}. An index not in it is "no such pipe"."""
    pipes = {0: FakeDiscord()} if pipes is None else pipes
    opened = []
    clock = Clock()

    def opener(index):
        opened.append(index)
        if index not in pipes:
            raise FileNotFoundError(f"no discord-ipc-{index}")
        return pipes[index]

    presence = dp.DiscordPresence(lambda: app_id, pipe_opener=opener, pid=7,
                                  now=clock.now, sleep=clock.sleep)
    return presence, pipes, opened


def test_set_playing_handshakes_waits_for_ready_then_sends_the_activity():
    presence, pipes, _ = _presence()
    assert presence.set_playing("Lantern Drift", 1234) is True
    (op0, hs), (op1, act) = pipes[0].frames
    assert op0 == dp.OP_HANDSHAKE and hs == {"v": 1, "client_id": "123"}
    assert op1 == dp.OP_FRAME and act["args"]["activity"]["details"] == "Lantern Drift"


def test_the_connection_stays_open_so_the_status_stays_up():
    """Audit RT-13: one short-lived connection per update — and Discord drops
    an app's activity the moment its socket closes, so the status vanished
    as soon as it was set."""
    presence, pipes, opened = _presence()
    presence.set_playing("Lantern Drift", 1234)
    assert not pipes[0].closed, "the pipe was closed right after the update"
    presence.set_playing("Lantern Drift — Chapter 2", 1234)
    assert opened == [0], "every update opened a new connection"
    assert [op for op, _ in pipes[0].frames].count(dp.OP_HANDSHAKE) == 1


def test_it_finds_discord_on_any_of_the_ten_pipes():
    """Only `discord-ipc-0` was tried; a second Discord (PTB, Canary) or a
    leftover takes 0 and the real one answers on the next free number."""
    presence, pipes, opened = _presence(pipes={3: FakeDiscord()})
    assert presence.set_playing("Lantern Drift", 1) is True
    assert opened == [0, 1, 2, 3]


def test_a_refused_client_id_is_not_reported_as_shown():
    presence, pipes, _ = _presence(pipes={0: FakeDiscord(ready=False)})
    assert presence.set_playing("Lantern Drift", 1) is False
    assert pipes[0].sent() == [], "the activity was sent after a refusal"


def test_a_discord_that_never_answers_cannot_hang_the_updater():
    presence, pipes, _ = _presence(pipes={0: FakeDiscord(silent=True)})
    assert presence.set_playing("Lantern Drift", 1) is False     # timed out, not stuck


def test_fail_soft_paths():
    off, pipes, opened = _presence(app_id="")           # no app id configured
    assert off.set_playing("X", 1) is False and opened == []
    gone, _, _ = _presence(pipes={})                    # Discord not running
    assert gone.set_playing("X", 1) is False
    assert gone.clear() is False


def test_the_real_pipe_path_speaks_to_a_real_named_pipe():
    """The fakes above can't vouch for `_WinPipe` — PeekNamedPipe's ctypes
    signature on a 64-bit handle, the open mode, the frame I/O. A real Windows
    named pipe (a private name — never one of Discord's) plays Discord."""
    import sys
    import threading
    import uuid as _uuid

    import pytest
    if sys.platform != "win32":
        pytest.skip("Windows named pipes")
    from multiprocessing.connection import Listener

    name = rf"\\.\pipe\orbit-test-{_uuid.uuid4().hex}"
    listener = Listener(name, family="AF_PIPE")
    seen = []

    def discord():
        with listener.accept() as conn:
            seen.append(dp.decode_frame(conn.recv_bytes())[:2])
            conn.send_bytes(dp.encode_frame(dp.OP_FRAME, {"evt": "READY"}))
            for _ in range(2):
                op, payload, _ = dp.decode_frame(conn.recv_bytes())
                seen.append((op, payload))
                conn.send_bytes(dp.encode_frame(
                    dp.OP_FRAME, {"cmd": payload["cmd"], "evt": None}))

    server = threading.Thread(target=discord, daemon=True)
    server.start()
    presence = dp.DiscordPresence(
        lambda: "123", pid=7,
        pipe_opener=lambda i: dp._WinPipe(open(name, "r+b", buffering=0)))
    try:
        assert presence.set_playing("Lantern Drift", 1234) is True
        assert presence.alive() is True
        assert presence.clear() is True
    finally:
        presence.close()
        server.join(5)
        listener.close()
    assert seen[0] == (dp.OP_HANDSHAKE, {"v": 1, "client_id": "123"})
    assert seen[1][1]["args"]["activity"]["details"] == "Lantern Drift"
    assert seen[2][1]["args"]["activity"] is None


class FakePresence:
    def __init__(self):
        self.calls = []

    def set_playing(self, title, started_at):
        self.calls.append(("set", title))
        return True

    def clear(self):
        self.calls.append(("clear",))
        return True

    def alive(self):
        return True


def test_the_status_starts_when_the_session_did():
    """The elapsed timer started "when orbit noticed" — after a 10 s poll, or
    hours late when Discord was opened mid-game. It is the session's start."""
    starts = []

    class Presence(FakePresence):
        def set_playing(self, title, started_at):
            starts.append(started_at)
            return True

    up = dp.PresenceUpdater(read_active=lambda: [5], get_title=lambda i: "Lantern Drift",
                            presence=Presence(), enabled=lambda: True,
                            started_at=lambda gid: 1_700_000_000.0,
                            now=lambda: 1_700_009_999.0)
    up.poll_once()
    assert starts == [1_700_000_000.0]


def test_discord_restarting_mid_game_gets_the_status_back():
    presence, pipes, opened = _presence()
    up = dp.PresenceUpdater(read_active=lambda: [5], get_title=lambda i: "Lantern Drift",
                            presence=presence, enabled=lambda: True,
                            now=lambda: 1.0)
    up.poll_once()
    assert len(pipes[0].sent()) == 1
    pipes[0].dead = True                          # Discord quit and came back
    pipes[0] = FakeDiscord()
    up.poll_once()
    assert len(pipes[0].sent()) == 1, "the status never came back"
    assert pipes[0].sent()[0]["args"]["activity"]["details"] == "Lantern Drift"


def test_a_discord_opened_after_the_game_started_still_shows_it():
    """set_playing failing (no Discord yet) used to count as done: the updater
    marked the game shown and never tried again."""
    presence, pipes, _ = _presence(pipes={})
    up = dp.PresenceUpdater(read_active=lambda: [5], get_title=lambda i: "Lantern Drift",
                            presence=presence, enabled=lambda: True,
                            now=lambda: 1.0)
    up.poll_once()                                # no Discord yet
    pipes[0] = FakeDiscord()                      # the user opens Discord
    up.poll_once()
    assert len(pipes[0].sent()) == 1


def test_updater_edge_transitions():
    fp = FakePresence()
    active = {"ids": []}
    up = dp.PresenceUpdater(
        read_active=lambda: active["ids"], get_title=lambda i: f"Game {i}",
        presence=fp, enabled=lambda: True, now=lambda: 1000)
    up.poll_once()
    assert fp.calls == []                          # idle -> idle: nothing
    active["ids"] = [5]
    up.poll_once()
    up.poll_once()                                 # unchanged -> no repeat
    assert fp.calls == [("set", "Game 5")]
    active["ids"] = []
    up.poll_once()
    assert fp.calls[-1] == ("clear",)


def test_updater_respects_the_toggle_and_survives_errors():
    fp = FakePresence()
    flags = {"on": False}
    active = {"ids": [3]}
    up = dp.PresenceUpdater(
        read_active=lambda: active["ids"], get_title=lambda i: "G",
        presence=fp, enabled=lambda: flags["on"], now=lambda: 1)
    up.poll_once()
    assert fp.calls == []                          # off -> nothing
    flags["on"] = True
    up.poll_once()
    assert fp.calls == [("set", "G")]
    flags["on"] = False
    up.poll_once()                                 # turned off mid-game -> clear
    assert fp.calls[-1] == ("clear",)

    def boom():
        raise OSError("db gone")

    up2 = dp.PresenceUpdater(read_active=boom, get_title=lambda i: "G",
                             presence=fp, enabled=lambda: True)
    up2.poll_once()                                # never raises
