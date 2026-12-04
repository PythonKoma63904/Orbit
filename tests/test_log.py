import logging
import sys
import threading

import pytest

from app.log import setup_logging


def _flush():
    for handler in logging.getLogger().handlers:
        handler.flush()


def test_logging_writes_to_rotating_file(tmp_path):
    setup_logging(tmp_path / "logs")
    logging.getLogger("test").info("hello log")
    _flush()
    content = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "hello log" in content


def test_a_refused_rotation_never_drops_a_record(tmp_path):
    """Audit RT-16 (rot_writer.py): with app.log open in another process —
    a second orbit, an old build — Windows refuses the rename, and the stock
    handler dropped every record that wanted the rollover: 43 of 60. A second
    handle in this process blocks the rename exactly the same way."""
    if sys.platform != "win32":
        pytest.skip("POSIX renames an open file without complaint")
    logs = tmp_path / "logs"
    setup_logging(logs)
    handler = next(h for h in logging.getLogger().handlers
                   if hasattr(h, "maxBytes"))
    handler.maxBytes = 2000
    held = open(logs / "app.log", "a", encoding="utf-8")   # the other process
    try:
        for i in range(60):
            logging.getLogger("first").info("record %03d %s", i, "x" * 60)
        _flush()
        text = (logs / "app.log").read_text(encoding="utf-8")
    finally:
        held.close()
    missing = [i for i in range(60) if f"record {i:03d}" not in text]
    assert missing == [], f"{len(missing)} of 60 records were dropped"


def test_a_thread_that_dies_says_so_in_the_log(tmp_path):
    """Audit RT-10: the frozen build has no console, so a background thread
    that raised (a failed server bind, the tray, the hotkeys) vanished with
    nothing in app.log, and the window sat on a dead URL."""
    setup_logging(tmp_path / "logs")

    def doomed():
        raise OSError("[WinError 10013] the port is reserved")

    t = threading.Thread(target=doomed, name="http-server")
    hook = threading.excepthook
    try:
        t.start()
        t.join(5)
    finally:
        threading.excepthook = hook
    _flush()
    text = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "the http-server thread died" in text
    assert "WinError 10013" in text


def test_an_error_nothing_caught_is_logged(tmp_path):
    setup_logging(tmp_path / "logs")
    try:
        raise RuntimeError("the library could not be opened")
    except RuntimeError:
        sys.excepthook(*sys.exc_info())
    _flush()
    text = (tmp_path / "logs" / "app.log").read_text(encoding="utf-8")
    assert "orbit stopped on an error nothing caught" in text
    assert "the library could not be opened" in text
