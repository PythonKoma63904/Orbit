"""HDR-correct screenshots + native clip recording (feedback S15).

GDI grabbers (PIL.ImageGrab) read the raw HDR buffer -> blown highlights
("flashbang"; 29% of pixels blown on a real HDR game shot vs 0.0% via WGC,
measured live 2026-07-07). ``windows-capture`` uses Windows Graphics
Capture — the same tonemapped path the screen actually shows — so shots
look right with HDR on, no Game Bar / Xbox anything involved.

Recording pairs WGC frames with imageio-ffmpeg's bundled H.264 encoder into
a browser-playable .mp4. A paced writer thread re-sends the latest frame at
a fixed fps, so a static screen doesn't fast-forward the clip (WGC only
delivers frames when pixels change).

Fail-soft everywhere: any error -> False/None so callers can fall back to
GDI (screenshots) or report an honest failure (recording).
"""
from __future__ import annotations

import logging
import os
import threading
import time
from pathlib import Path

logger = logging.getLogger(__name__)


class RecordingFailed(Exception):
    """The clip's writer died (disk full, ffmpeg gone): nothing was saved."""


def monitor_index_for_pids(pids) -> int | None:
    """1-based monitor index (windows-capture's numbering, which follows
    EnumDisplayMonitors order) of the monitor showing the first visible
    top-level window owned by one of `pids` — so captures land on the
    GAME's screen, not the primary (it was reported that the clip recorded
    the wrong monitor). None when nothing is found (caller uses the primary)."""
    if not pids:
        return None
    try:
        import ctypes
        import ctypes.wintypes as wt

        user32 = ctypes.windll.user32
        pidset = set(pids)
        wins = []

        @ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)
        def enum_win(hwnd, _lp):
            if user32.IsWindowVisible(hwnd):
                pid = wt.DWORD()
                user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
                if pid.value in pidset:
                    wins.append(hwnd)
            return True

        user32.EnumWindows(enum_win, 0)
        if not wins:
            return None
        hmon = user32.MonitorFromWindow(wins[0], 2)   # MONITOR_DEFAULTTONEAREST
        monitors = []
        MONITORENUMPROC = ctypes.WINFUNCTYPE(
            ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p,
            ctypes.POINTER(wt.RECT), wt.LPARAM)

        @MONITORENUMPROC
        def enum_mon(h, _dc, _rect, _lp):
            monitors.append(h)
            return True

        user32.EnumDisplayMonitors(None, None, enum_mon, 0)
        for i, h in enumerate(monitors, start=1):
            if h == hmon:
                return i
    except Exception:
        logger.debug("monitor lookup failed", exc_info=True)
    return None


def grab_screen_wgc(dest: Path, timeout: float = 6.0,
                    monitor_index: int | None = None) -> bool:
    """One tonemapped frame of a monitor (default: primary) -> dest (.png).
    True on success; False (never raises) when WGC is unavailable.

    After this returns, the capture thread may not touch `dest`: on False the
    route saves a GDI shot to the same name, and a frame arriving late used to
    write over it (audit RT-17). The frame is saved to a hidden part file and
    only moved onto `dest` under a lock — never once the caller has left."""
    dest = Path(dest)
    done = threading.Event()
    gate = threading.Lock()
    state = {"ok": False, "abandoned": False}
    part = dest.with_name(f".{dest.stem}.wgc{dest.suffix}")

    def worker():
        try:
            from windows_capture import WindowsCapture

            cap = WindowsCapture(cursor_capture=False, draw_border=False,
                                 monitor_index=monitor_index)

            @cap.event
            def on_frame_arrived(frame, ctrl):
                try:
                    if not done.is_set():
                        try:
                            frame.save_as_image(str(part))
                            with gate:
                                if not state["abandoned"]:
                                    os.replace(part, dest)
                                    state["ok"] = True
                        except Exception:
                            logger.exception("WGC frame save failed")
                        finally:
                            part.unlink(missing_ok=True)
                        done.set()
                finally:
                    ctrl.stop()

            @cap.event
            def on_closed():
                done.set()

            cap.start()
        except Exception:
            logger.exception("WGC capture failed")
            done.set()

    threading.Thread(target=worker, daemon=True, name="wgc-shot").start()
    done.wait(timeout)
    with gate:
        state["abandoned"] = True
        return state["ok"]


def _fit(frame, canvas):
    """`frame` centred on `canvas` (black around it, cropped where bigger) —
    the clip's encoder only takes frames of the size it was built for."""
    fh, fw = frame.shape[:2]
    h, w = canvas.shape[:2]
    ch, cw = min(h, fh), min(w, fw)
    sy, sx = (fh - ch) // 2, (fw - cw) // 2
    dy, dx = (h - ch) // 2, (w - cw) // 2
    canvas[dy:dy + ch, dx:dx + cw] = frame[sy:sy + ch, sx:sx + cw]
    return canvas


class ClipRecorder:
    """One recording at a time: WGC frames in, H.264 .mp4 out.
    start(dest) -> bool, stop() -> Path | None (raises RecordingFailed when
    the writer died), is_recording() -> bool."""

    def __init__(self, fps: int = 30, first_frame_wait: float = 6.0):
        self.fps = fps
        self.first_frame_wait = first_frame_wait
        self._lock = threading.Lock()
        self._session = None          # {stop, ctrl, writer, dest, frames, failed}

    def is_recording(self) -> bool:
        """True only while the writer is alive. A writer that died (disk full,
        ffmpeg gone) or never got a frame used to leave this True, and the
        popup offered "Stop recording" for a recording that wasn't there."""
        s = self._session
        return s is not None and s["writer"].is_alive()

    def start(self, dest: Path, monitor_index: int | None = None) -> bool:
        with self._lock:
            if self._session is not None:
                if self._session["writer"].is_alive():
                    return False
                # the last recording already ended by itself — tidy it away
                self._finish(self._session)
                self._session = None
            try:
                import numpy as np
                from windows_capture import WindowsCapture
                import imageio_ffmpeg
            except Exception:
                logger.exception("recording deps unavailable")
                return False

            latest: dict = {"frame": None}
            stop_evt = threading.Event()

            cap = WindowsCapture(cursor_capture=False, draw_border=False,
                                 monitor_index=monitor_index)

            @cap.event
            def on_frame_arrived(frame, ctrl):
                if stop_evt.is_set():
                    ctrl.stop()
                    return
                # BGRA -> RGB, even dims (H.264 yuv420p needs them), own copy
                buf = frame.frame_buffer
                h, w = buf.shape[0] // 2 * 2, buf.shape[1] // 2 * 2
                latest["frame"] = np.ascontiguousarray(buf[:h, :w, 2::-1])

            @cap.event
            def on_closed():
                stop_evt.set()

            frames_written = []
            failed = []

            def write_loop():
                # wait (briefly) for the first frame so we know the size
                t0 = time.monotonic()
                while latest["frame"] is None:
                    if (stop_evt.is_set()
                            or time.monotonic() - t0 > self.first_frame_wait):
                        return
                    time.sleep(0.02)
                h, w = latest["frame"].shape[:2]
                canvas, canvas_for = None, None
                gen = None
                try:
                    gen = imageio_ffmpeg.write_frames(
                        str(dest), (w, h), fps=self.fps, codec="libx264",
                        quality=7, macro_block_size=2)   # dims already even
                    gen.send(None)
                    step = 1.0 / self.fps
                    nxt = time.monotonic()
                    while not stop_evt.is_set():
                        frame = latest["frame"]
                        if frame.shape[:2] != (h, w):
                            # the display mode changed mid-clip: the encoder
                            # takes only the size it was built for (RT-17)
                            if canvas_for != frame.shape:
                                canvas = np.zeros((h, w, 3), dtype=frame.dtype)
                                canvas_for = frame.shape
                            frame = _fit(frame, canvas)
                        gen.send(frame.tobytes())
                        frames_written.append(1)
                        nxt += step
                        delay = nxt - time.monotonic()
                        if delay > 0:
                            time.sleep(delay)
                        else:                      # encoder fell behind
                            nxt = time.monotonic()
                except Exception:
                    # Disk full, ffmpeg gone: the recording is over, and says
                    # so — it used to stay "recording" while Stop handed back
                    # a truncated .mp4 as a saved clip (audit RT-17).
                    logger.exception("clip recording failed")
                    failed.append(True)
                    stop_evt.set()                 # the capture stops too
                finally:
                    if gen is not None:
                        try:
                            gen.close()
                        except Exception:
                            logger.debug("closing the clip encoder failed",
                                         exc_info=True)

            try:
                ctrl = cap.start_free_threaded()
            except Exception:
                logger.exception("WGC recording start failed")
                return False
            writer = threading.Thread(target=write_loop, daemon=True,
                                      name="clip-writer")
            writer.start()
            self._session = {"stop": stop_evt, "ctrl": ctrl,
                             "writer": writer, "dest": Path(dest),
                             "frames": frames_written, "failed": failed}
            return True

    def stop(self) -> Path | None:
        with self._lock:
            s = self._session
            if s is None:
                return None
            self._session = None
        saved = self._finish(s)
        if s["failed"]:
            raise RecordingFailed("the clip could not be written")
        return saved

    @staticmethod
    def _finish(s) -> Path | None:
        """End one session: stop the capture, let the writer close the file,
        and keep the .mp4 only if it is a whole clip."""
        s["stop"].set()
        try:
            s["ctrl"].stop()
        except Exception:
            logger.debug("WGC control stop failed", exc_info=True)
        s["writer"].join(timeout=10)
        if not s["frames"] or s["failed"]:       # nothing arrived, or it broke
            try:
                s["dest"].unlink(missing_ok=True)
            except Exception:
                pass
            return None
        return s["dest"]
