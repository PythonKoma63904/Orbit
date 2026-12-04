"""`app.screen_capture` — HDR-correct screenshots and orbit's own clip recorder.

Nothing here talks to a real screen: `windows_capture` and `imageio_ffmpeg` are
imported INSIDE the functions, which is the seam these tests use — a fake
module in `sys.modules` stands in for the graphics stack, so the suite never
grabs the user's desktop and never needs a GPU.

What actually has to hold:
  * every failure is soft — `False`/`None`, never an exception. `/api/captures/
    screenshot` falls back to PIL when the grab reports False, and a raised
    error there is a 500 with no picture at all;
  * a failed start must NOT leave the recorder thinking it is recording, or the
    Record button is dead until orbit restarts;
  * frames are copied, cropped to even dimensions and flipped BGRA->RGB before
    they reach the encoder — get any of those wrong and the clip is either
    corrupt, refused by H.264, or colour-swapped.
"""
import sys
import time
import types
from pathlib import Path

import pytest

from app import screen_capture
from app.screen_capture import ClipRecorder


# --- test doubles for the Windows Graphics Capture module --------------------

class FakeCtrl:
    def __init__(self):
        self.stopped = False

    def stop(self):
        self.stopped = True


def fake_wgc_module(monkeypatch, on_start, made):
    """Install a stand-in `windows_capture`. `on_start(cap)` is what the fake
    capture session does when orbit starts it — deliver a frame, deliver
    nothing, or raise."""
    class FakeCapture:
        def __init__(self, **kwargs):
            self.kwargs = kwargs
            self.events = {}
            self.ctrl = FakeCtrl()
            made.append(self)

        def event(self, fn):                 # the @cap.event decorator
            self.events[fn.__name__] = fn
            return fn

        def start(self):                     # blocking flavour (screenshots)
            on_start(self)

        def start_free_threaded(self):       # background flavour (recording)
            on_start(self)
            return self.ctrl

    mod = types.ModuleType("windows_capture")
    mod.WindowsCapture = FakeCapture
    monkeypatch.setitem(sys.modules, "windows_capture", mod)
    return mod


def no_module(monkeypatch, name):
    """A None in sys.modules makes `import name` raise — the machine that has
    no windows-capture wheel installed (or a broken one)."""
    monkeypatch.setitem(sys.modules, name, None)


# --- screenshots -------------------------------------------------------------

def test_a_grab_saves_the_frame_and_reports_success(tmp_path, monkeypatch):
    made = []

    class Frame:
        def save_as_image(self, path):
            Path(path).write_bytes(b"\x89PNG-tonemapped")

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), made)
    dest = tmp_path / "shot.png"
    assert screen_capture.grab_screen_wgc(dest) is True
    assert dest.read_bytes() == b"\x89PNG-tonemapped"
    assert made[0].ctrl.stopped, \
        "the capture session was left running after its one frame"


def test_the_grab_aims_at_the_monitor_it_was_told_to(tmp_path, monkeypatch):
    """User feedback: the first clip recorded the wrong screen. The route
    works out which monitor the game's window is on and passes it down — if
    it is dropped here, every capture silently goes back to the primary."""
    made = []

    class Frame:
        def save_as_image(self, path):
            Path(path).write_bytes(b"png")

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), made)
    screen_capture.grab_screen_wgc(tmp_path / "a.png", monitor_index=3)
    screen_capture.grab_screen_wgc(tmp_path / "b.png")
    assert made[0].kwargs["monitor_index"] == 3
    assert made[1].kwargs["monitor_index"] is None      # primary


def test_the_shot_has_no_cursor_and_no_capture_border(tmp_path, monkeypatch):
    """windows-capture draws a yellow "this screen is being captured" border
    and includes the pointer unless told otherwise. Both would be baked into
    the user's saved screenshot."""
    made = []

    class Frame:
        def save_as_image(self, path):
            Path(path).write_bytes(b"png")

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), made)
    screen_capture.grab_screen_wgc(tmp_path / "a.png")
    assert made[0].kwargs["cursor_capture"] is False
    assert made[0].kwargs["draw_border"] is False


def test_a_missing_wgc_is_a_false_not_a_crash(tmp_path, monkeypatch):
    """This is the fallback signal: the route only reaches for PIL's ImageGrab
    when this returns False. An exception instead would be a 500 and no
    screenshot at all on any machine without the wheel."""
    no_module(monkeypatch, "windows_capture")
    dest = tmp_path / "shot.png"
    assert screen_capture.grab_screen_wgc(dest) is False
    assert not dest.exists()


def test_a_frame_that_cannot_be_saved_reports_failure(tmp_path, monkeypatch):
    """Disk full, a vanished captures folder, an unwritable path — the grab
    must say False so the caller can fall back, not claim a shot it lost.

    And the session still has to be stopped: a save that throws its way out of
    the frame handler skips `ctrl.stop()`, leaving a live WGC capture (and its
    thread) running for the rest of the session, every time a shot fails."""
    made = []

    class Frame:
        def save_as_image(self, path):
            raise OSError("no space left on device")

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), made)
    assert screen_capture.grab_screen_wgc(tmp_path / "shot.png") is False
    assert made[0].ctrl.stopped, "a failed save leaked a live capture session"


def test_a_capture_that_never_delivers_a_frame_gives_up(tmp_path, monkeypatch):
    """A capture session that produces nothing (a monitor that just went to
    sleep, a driver hiccup) must not park the request thread forever — the
    popup would sit on "capturing…" and the hotkey would look broken."""
    fake_wgc_module(monkeypatch, lambda cap: None, [])
    started = time.monotonic()
    assert screen_capture.grab_screen_wgc(tmp_path / "shot.png",
                                          timeout=0.3) is False
    assert time.monotonic() - started < 3.0


def test_a_capture_that_blows_up_on_start_reports_failure(tmp_path, monkeypatch):
    """WGC raises on start when the session cannot be created at all (no
    permission, an index for a monitor that was unplugged)."""
    def explode(cap):
        raise RuntimeError("WGC session failed")

    fake_wgc_module(monkeypatch, explode, [])
    assert screen_capture.grab_screen_wgc(tmp_path / "shot.png",
                                          timeout=2) is False


# --- which monitor is the game on --------------------------------------------

def test_no_pids_means_no_answer():
    """Nothing is running (a manual screenshot from the popup) — the caller
    uses the primary monitor. It must not go poking at Win32 for that."""
    assert screen_capture.monitor_index_for_pids([]) is None
    assert screen_capture.monitor_index_for_pids(None) is None


def test_a_pid_with_no_window_falls_back_to_the_primary():
    """The real ctypes path, on the real OS: a process id that cannot exist
    owns no visible window, so there is nothing to aim at. This also proves
    the EnumWindows/EnumDisplayMonitors callbacks are wired correctly — a bad
    prototype would raise (or crash) here rather than answer None."""
    if sys.platform != "win32":
        pytest.skip("Win32 window enumeration")
    assert screen_capture.monitor_index_for_pids([999999999]) is None


def test_a_broken_lookup_answers_none_instead_of_raising():
    """This runs inline in the screenshot route, before anything is captured.
    Whatever Win32 does on an odd setup (no user32, a display being
    hot-plugged mid-enumeration), the answer is "use the primary"."""
    class NotIterable:
        def __bool__(self):
            return True

    assert screen_capture.monitor_index_for_pids(NotIterable()) is None


def test_a_machine_without_win32_answers_none(monkeypatch):
    """The whole body is inside one try/except for a reason — on anything but
    Windows `ctypes.windll` does not exist at all."""
    import ctypes
    monkeypatch.delattr(ctypes, "windll", raising=False)
    assert screen_capture.monitor_index_for_pids([1234]) is None


# --- clip recording ----------------------------------------------------------

def fake_ffmpeg_module(monkeypatch, encoders):
    """Stand-in for imageio_ffmpeg's bundled H.264 writer."""
    class FakeEncoder:
        def __init__(self, path, size, **kwargs):
            self.path, self.size, self.kwargs = path, size, kwargs
            self.sent, self.closed = [], False

        def send(self, data):
            if data is None:                 # priming the generator
                return
            self.sent.append(data)
            Path(self.path).write_bytes(b"fake mp4")

        def close(self):
            self.closed = True

    def write_frames(path, size, **kwargs):
        enc = FakeEncoder(path, size, **kwargs)
        encoders.append(enc)
        return enc

    mod = types.ModuleType("imageio_ffmpeg")
    mod.write_frames = write_frames
    monkeypatch.setitem(sys.modules, "imageio_ffmpeg", mod)
    return mod


def bgra_frame(width, height):
    """A WGC frame buffer: height x width x BGRA, one recognisable colour."""
    import numpy as np
    buf = np.zeros((height, width, 4), dtype=np.uint8)
    buf[:, :, 0] = 11        # B
    buf[:, :, 1] = 22        # G
    buf[:, :, 2] = 33        # R
    buf[:, :, 3] = 255       # A
    return buf


def wait_for(predicate, seconds=5.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)
    return False


def test_a_fresh_recorder_is_idle_and_stopping_it_says_nothing_happened():
    """`stop()` returning None is what the route turns into "nothing was
    recorded" — pressing stop twice must not claim a second clip."""
    rec = ClipRecorder()
    assert rec.is_recording() is False
    assert rec.stop() is None
    assert rec.stop() is None


def test_missing_recording_deps_are_a_false_not_a_crash(tmp_path, monkeypatch):
    """A user may have no Game Bar; if the encoder or the capture wheel is
    missing, the popup must report an honest failure and stay usable."""
    no_module(monkeypatch, "windows_capture")
    rec = ClipRecorder()
    assert rec.start(tmp_path / "clip.mp4") is False
    assert rec.is_recording() is False
    assert not (tmp_path / "clip.mp4").exists()


def test_a_failed_start_leaves_the_recorder_usable(tmp_path, monkeypatch):
    """The trap: if the session were recorded before the capture actually
    started, a single failure would wedge `is_recording()` at True and every
    later press would answer "already recording" (409) until orbit restarted.
    A failed start must leave no session behind."""
    fake_ffmpeg_module(monkeypatch, [])

    def explode(cap):
        raise RuntimeError("WGC recording start failed")

    fake_wgc_module(monkeypatch, explode, [])
    rec = ClipRecorder()
    assert rec.start(tmp_path / "clip.mp4") is False
    assert rec.is_recording() is False
    assert rec.stop() is None                 # nothing to stop, no crash


def test_a_recording_writes_even_sized_rgb_frames(tmp_path, monkeypatch):
    """Three conversions in one line of the source, each with its own failure:
    H.264's yuv420p needs EVEN dimensions (an odd width is refused outright),
    WGC hands over BGRA while the encoder wants RGB (a blue-for-red clip), and
    the pixels have to be an owned copy (below)."""
    encoders = []
    fake_ffmpeg_module(monkeypatch, encoders)
    frame = bgra_frame(width=5, height=3)     # deliberately odd on both axes

    class Frame:
        frame_buffer = frame

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), [])

    dest = tmp_path / "clip.mp4"
    rec = ClipRecorder(fps=50)
    assert rec.start(dest) is True
    assert rec.is_recording() is True
    assert wait_for(lambda: encoders and encoders[0].sent), \
        "no frame ever reached the encoder"
    saved = rec.stop()

    assert saved == dest
    assert rec.is_recording() is False
    enc = encoders[0]
    assert enc.size == (4, 2), "odd dimensions must be cropped, not passed on"
    assert enc.kwargs["fps"] == 50 and enc.kwargs["codec"] == "libx264"
    assert enc.closed, "the encoder was never closed — an unplayable .mp4"
    assert set(enc.sent) == {bytes([33, 22, 11]) * (4 * 2)}, \
        "frames reached the encoder as BGRA instead of RGB"


def test_the_recorder_keeps_its_own_copy_of_each_frame(tmp_path, monkeypatch):
    """WGC reuses one buffer and overwrites it between frames. Handing the
    encoder a view of it means the pixels can change *while* they are being
    written — a torn or wrong-coloured clip that only shows up on a moving
    screen, i.e. always in real use and never in a still test."""
    encoders = []
    fake_ffmpeg_module(monkeypatch, encoders)
    frame = bgra_frame(width=4, height=2)
    expected = bytes([33, 22, 11]) * (4 * 2)

    class Frame:
        frame_buffer = frame

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), [])

    rec = ClipRecorder(fps=50)
    assert rec.start(tmp_path / "clip.mp4") is True
    try:
        assert wait_for(lambda: encoders and encoders[0].sent)
        frame[:, :, :3] = 200                 # WGC recycles the buffer
        first = len(encoders[0].sent)
        assert wait_for(lambda: len(encoders[0].sent) > first + 2)
    finally:
        rec.stop()
    assert set(encoders[0].sent) == {expected}, \
        "the encoder was handed a live view of WGC's buffer, not a copy"


def test_a_second_start_is_refused_while_recording(tmp_path, monkeypatch):
    """One recording at a time — the route answers 409 on this False. Letting
    a second one through would leave the first clip's writer thread running
    with nothing able to stop it."""
    fake_ffmpeg_module(monkeypatch, [])

    class Frame:
        frame_buffer = bgra_frame(4, 2)

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), [])

    rec = ClipRecorder(fps=50)
    first, second = tmp_path / "a.mp4", tmp_path / "b.mp4"
    assert rec.start(first) is True
    try:
        assert rec.start(second) is False
        assert not second.exists()
    finally:
        rec.stop()


def test_a_recording_that_caught_no_frames_leaves_no_stub_behind(tmp_path,
                                                                 monkeypatch):
    """WGC delivers frames only when pixels change; on a screen that never
    did (or a session that died immediately) there is no clip. The user must
    get an honest "nothing was recorded" and NOT a 0-byte .mp4 sitting in the
    captures gallery, where it would show up as a broken thumbnail."""
    fake_ffmpeg_module(monkeypatch, [])
    fake_wgc_module(monkeypatch, lambda cap: None, [])       # no frame, ever
    dest = tmp_path / "clip.mp4"
    dest.write_bytes(b"")                                    # a stub in the way

    rec = ClipRecorder(fps=50)
    assert rec.start(dest) is True
    assert rec.stop() is None
    assert not dest.exists()
    assert rec.is_recording() is False


def test_a_late_frame_never_overwrites_the_fallback_shot(tmp_path, monkeypatch):
    """Audit RT-17: the grab gives up after its timeout and the route saves a
    GDI shot to the same name — then the WGC worker's frame arrived and wrote
    over it (or both wrote at once). After the grab returns, the worker may
    not touch `dest`, and it leaves no half-written file behind."""
    import threading as _t

    class Frame:
        def save_as_image(self, path):
            Path(path).write_bytes(b"late WGC frame")

    def deliver_late(cap):
        def later():
            time.sleep(0.4)
            cap.events["on_frame_arrived"](Frame(), cap.ctrl)
        _t.Thread(target=later, daemon=True).start()

    fake_wgc_module(monkeypatch, deliver_late, [])
    dest = tmp_path / "Hades orbit 28.06.2026 17_00_01.png"
    assert screen_capture.grab_screen_wgc(dest, timeout=0.1) is False
    dest.write_bytes(b"GDI fallback")                # what the route does next
    time.sleep(0.8)
    assert dest.read_bytes() == b"GDI fallback", "a late frame overwrote the shot"
    assert sorted(p.name for p in tmp_path.iterdir()) == [dest.name], \
        "the late frame left a file behind"


def test_an_encoder_that_dies_ends_the_recording_honestly(tmp_path, monkeypatch):
    """Disk full, ffmpeg gone: the writer thread died, the recorder still said
    "recording", and Stop handed back the truncated .mp4 as a saved clip."""
    encoders = []
    fake_ffmpeg_module(monkeypatch, encoders)

    class Frame:
        frame_buffer = bgra_frame(4, 2)

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), [])
    rec = ClipRecorder(fps=50)
    dest = tmp_path / "clip.mp4"
    assert rec.start(dest) is True
    assert wait_for(lambda: encoders and encoders[0].sent)

    def broken(data):
        raise BrokenPipeError("ffmpeg exited: No space left on device")

    encoders[0].send = broken
    assert wait_for(lambda: not rec.is_recording()), \
        "a dead writer still reports recording"
    with pytest.raises(screen_capture.RecordingFailed):
        rec.stop()
    assert encoders[0].closed, "the encoder was left open"
    assert not dest.exists(), "a truncated clip was left in the gallery"
    assert rec.stop() is None
    assert rec.start(tmp_path / "next.mp4") is True, "the recorder is wedged"
    rec.stop()


def test_a_resolution_change_mid_clip_keeps_every_frame_the_clip_size(
        tmp_path, monkeypatch):
    """A game switching the display mode mid-clip changed WGC's frame size,
    and the encoder — built for the first frame's size — was fed frames of
    another size: a scrambled clip. Every frame now reaches it at the clip's
    size (centred on black, or cropped)."""
    encoders = []
    fake_ffmpeg_module(monkeypatch, encoders)
    frames = {"buf": bgra_frame(4, 2)}

    class Frame:
        @property
        def frame_buffer(self):
            return frames["buf"]

    def feed(cap):
        import threading as _t

        def pump():
            for _ in range(200):
                if frames.get("stop"):
                    return
                cap.events["on_frame_arrived"](Frame(), cap.ctrl)
                time.sleep(0.005)
        _t.Thread(target=pump, daemon=True).start()

    fake_wgc_module(monkeypatch, feed, [])
    rec = ClipRecorder(fps=100)
    assert rec.start(tmp_path / "clip.mp4") is True
    try:
        assert wait_for(lambda: encoders and encoders[0].sent)
        frames["buf"] = bgra_frame(8, 6)            # bigger
        sent = len(encoders[0].sent)
        assert wait_for(lambda: len(encoders[0].sent) > sent + 3)
        frames["buf"] = bgra_frame(2, 2)            # smaller
        sent = len(encoders[0].sent)
        assert wait_for(lambda: len(encoders[0].sent) > sent + 3)
    finally:
        frames["stop"] = True
        rec.stop()
    assert encoders[0].size == (4, 2)
    assert {len(b) for b in encoders[0].sent} == {4 * 2 * 3}, \
        "a frame of another size reached the encoder"


def test_a_recording_that_never_got_a_frame_stops_saying_recording(
        tmp_path, monkeypatch):
    """No frame within the wait: the writer gave up, and the popup still
    offered "Stop recording" for a recording that did not exist."""
    fake_ffmpeg_module(monkeypatch, [])
    fake_wgc_module(monkeypatch, lambda cap: None, [])
    rec = ClipRecorder(fps=50, first_frame_wait=0.2)
    assert rec.start(tmp_path / "clip.mp4") is True
    assert wait_for(lambda: not rec.is_recording(), 3)
    assert rec.stop() is None


def test_stopping_twice_does_not_report_a_second_clip(tmp_path, monkeypatch):
    encoders = []
    fake_ffmpeg_module(monkeypatch, encoders)

    class Frame:
        frame_buffer = bgra_frame(4, 2)

    fake_wgc_module(monkeypatch, lambda cap: cap.events["on_frame_arrived"](
        Frame(), cap.ctrl), [])

    rec = ClipRecorder(fps=50)
    dest = tmp_path / "clip.mp4"
    rec.start(dest)
    assert wait_for(lambda: encoders and encoders[0].sent)
    assert rec.stop() == dest
    assert rec.stop() is None
