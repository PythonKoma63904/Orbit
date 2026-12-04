"""Logging: rotating file in the data folder's logs\\ plus console output."""
import logging
import sys
import threading
import time
from logging.handlers import RotatingFileHandler
from pathlib import Path

# How long a refused rotation waits before it is tried again.
ROTATE_RETRY_SECS = 60.0


class _KeepWritingRotatingFileHandler(RotatingFileHandler):
    """A rotation that never costs a record.

    On Windows the rename is refused while ANOTHER process has app.log open
    (a second orbit, an old build, an editor holding it). The stock handler
    then dropped every record that wanted the rollover — 43 of 60 in the audit
    (RT-16, rot_writer.py). Here the record goes into the current file and the
    rollover is tried again later."""

    _retry_at = 0.0

    def shouldRollover(self, record):
        if time.monotonic() < self._retry_at:
            return False
        return super().shouldRollover(record)

    def doRollover(self):
        try:
            super().doRollover()
        except OSError:
            if self.stream is None:          # the refused attempt closed it
                self.stream = self._open()
            self._retry_at = time.monotonic() + ROTATE_RETRY_SECS


def _log_uncaught(exc_type, exc, tb) -> None:
    """The last word of an error nothing caught. The frozen build has no
    console (sys.stderr is None), so without this it vanished entirely."""
    if issubclass(exc_type, KeyboardInterrupt):
        sys.__excepthook__(exc_type, exc, tb)
        return
    logging.getLogger("app").critical("orbit stopped on an error nothing caught",
                                      exc_info=(exc_type, exc, tb))


def _log_thread_death(args) -> None:
    """A background thread that dies says so in app.log (audit RT-10): a
    failed server bind, the tray, the hotkeys — each used to die once,
    silently, and stay dead until a restart."""
    if args.exc_type is SystemExit:
        return
    name = args.thread.name if args.thread is not None else "a"
    logging.getLogger("app").error(
        "the %s thread died", name,
        exc_info=(args.exc_type, args.exc_value, args.exc_traceback))


def setup_logging(log_dir: Path, level: int = logging.INFO) -> None:
    log_dir.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s")

    file_handler = _KeepWritingRotatingFileHandler(
        log_dir / "app.log", maxBytes=1_000_000, backupCount=5, encoding="utf-8")
    file_handler.setFormatter(fmt)

    root = logging.getLogger()
    # Re-runnable: drop handlers from any previous setup call
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    root.setLevel(level)
    root.addHandler(file_handler)
    if sys.stderr is not None:           # the windowed frozen build has none
        console = logging.StreamHandler()
        console.setFormatter(fmt)
        root.addHandler(console)
    sys.excepthook = _log_uncaught
    threading.excepthook = _log_thread_death
