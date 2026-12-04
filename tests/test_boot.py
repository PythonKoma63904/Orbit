"""How orbit starts and stops — `app/__main__.py`, driven for real.

The boot audit (RT-04, RT-09, RT-10, RT-12, RT-16, RT-21, RT-22) found the
start and the end of the process doing things no test executed: a second
launch running every worker before it handed over, a port two servers could
share, a quit that left a tray icon behind, a window profile wiped at every
exit, and an installer that could only close orbit by killing it — and every
game it had started. Workers are stubbed (their own suites cover them); the
server, the mutex, the port and the shutdown order are real.
"""
import contextlib
import json
import socket
import sys
import threading
import time
import types
import urllib.request

import pytest

from app import config, single_instance


class FakeServer:
    """Stands in for waitress.create_server: run() returns at once."""

    def __init__(self, app, sockets=(), threads=None, **kw):
        self.app, self.sockets = app, list(sockets)
        self._map = {}
        self.trigger = self

    def pull_trigger(self, thunk=None):
        if thunk:
            thunk()

    def run(self):
        for s in self.sockets:
            s.close()


@contextlib.contextmanager
def other_orbit_holds(base):
    """The real mutex for this library, held by "another orbit" (a thread —
    a mutex is owned per thread)."""
    if sys.platform != "win32":
        pytest.skip("Windows mutex")
    held, release = threading.Event(), threading.Event()

    def other():
        lock = single_instance.InstanceLock(single_instance.lock_name(base))
        lock.acquire(0)
        held.set()
        release.wait(30)
        lock.release()

    t = threading.Thread(target=other, daemon=True)
    t.start()
    assert held.wait(5)
    try:
        yield
    finally:
        release.set()
        t.join(5)


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _library(tmp_path, monkeypatch, **settings_over):
    port = _free_port()
    monkeypatch.setenv("UNILIB_DATA_DIR", str(tmp_path))
    config.ensure_data_layout(tmp_path)
    settings = config.load_settings(tmp_path)
    settings.update(port=port, **settings_over)
    config.save_settings(tmp_path, settings)
    return port


def _stub_workers(monkeypatch, events):
    import app.__main__ as main_mod

    class Stub:
        def __init__(self, name):
            self.name = name

        def start(self):
            events.append(f"{self.name}.start")

        def stop(self, *a, **k):
            events.append(f"{self.name}.stop")
            return True

        def flush_all(self):
            events.append("WATCHER.flush_all")

        def active_game_ids(self):
            return []

        def session_started_at(self, gid):
            return None

    real = main_mod.create_app

    def create_app_with_stubs(base):
        events.append("create_app")
        app = real(base)
        for key in ("WATCHER", "METADATA_WORKER", "SCAN_SCHEDULER",
                    "ACHIEVEMENT_POLLER"):
            app.config[key] = Stub(key)
        return app

    monkeypatch.setattr(main_mod, "create_app", create_app_with_stubs)
    return main_mod


def _get(port, path, timeout=2):
    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}",
                                timeout=timeout) as r:
        return json.loads(r.read())


def _until(predicate, seconds=10.0):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            if predicate():
                return True
        except Exception:
            pass
        time.sleep(0.05)
    return False


# --- the second launch (RT-09, RT-16) -------------------------------------------

def test_a_second_launch_starts_nothing_and_opens_no_log(tmp_path, monkeypatch):
    """It used to run create_app (migrations), start all four workers, open
    and ROTATE app.log under the running orbit, and only then find it."""
    _library(tmp_path, monkeypatch)
    events = []
    main_mod = _stub_workers(monkeypatch, events)
    handed = []
    monkeypatch.setattr(single_instance, "hand_over",
                        lambda port, uri=None: handed.append((port, uri)) or True)
    monkeypatch.setattr("sys.argv", ["orbit", "--headless", "orbit://launch/7"])
    with other_orbit_holds(tmp_path):
        main_mod.main()
    assert handed and handed[0][1] == "orbit://launch/7", "the link was not handed over"
    assert events == [], f"a second launch did work: {events}"
    assert not (tmp_path / "logs" / "app.log").exists(), \
        "a second launch opened the running orbit's log"


# --- the port (RT-09) -----------------------------------------------------------

def test_the_listener_is_exclusive_and_steps_aside_from_a_taken_port():
    """waitress binds with SO_REUSEADDR, and on Windows that let a second server
    bind a port the first already served: two orbits answering in turn."""
    if not hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
        pytest.skip("Windows socket option")
    import app.__main__ as main_mod
    squatter = socket.socket()
    squatter.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    squatter.bind(("127.0.0.1", 0))
    taken = squatter.getsockname()[1]
    ours = main_mod._bind(taken)
    try:
        assert ours.getsockname()[1] != taken, "it shared a port in use"
        intruder = socket.socket()
        intruder.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        with pytest.raises(OSError):
            intruder.bind(("127.0.0.1", ours.getsockname()[1]))
        intruder.close()
    finally:
        ours.close()
        squatter.close()


def test_a_bind_that_cannot_happen_is_an_error_not_a_dead_window(
        tmp_path, monkeypatch):
    """RT-10: the bind happened inside the server thread; when it failed the
    thread died silently and the window loaded a dead URL. It happens on the
    main thread now, before any window exists, and the library is let go."""
    _library(tmp_path, monkeypatch)
    main_mod = _stub_workers(monkeypatch, [])

    def refuse(port):
        raise OSError(10013, "An attempt was made to access a socket in a way "
                             "forbidden by its access permissions")

    monkeypatch.setattr(main_mod, "_listen", refuse)
    monkeypatch.setattr("sys.argv", ["orbit", "--headless"])
    with pytest.raises(OSError):
        main_mod.main()
    lock = single_instance.InstanceLock(single_instance.lock_name(tmp_path))
    assert lock.acquire(0), "the library stayed claimed after a failed start"
    lock.release()


# --- the quit door (RT-04) and a headless boot (RT-19) --------------------------

def test_the_installer_s_quit_door_closes_orbit_gracefully(tmp_path, monkeypatch):
    """The installer asks; orbit leaves through its own shutdown — session
    filed first, the server closed, the port file and the library let go.
    Headless, so nothing opens: no browser tab, no orbit:// registration."""
    port = _library(tmp_path, monkeypatch)
    events = []
    main_mod = _stub_workers(monkeypatch, events)
    opened, registered = [], []
    monkeypatch.setattr(main_mod.webbrowser, "open", opened.append)
    from app import shortcuts
    monkeypatch.setattr(shortcuts, "register_protocol",
                        lambda *a, **k: registered.append(1))
    monkeypatch.setattr("sys.argv", ["orbit", "--headless"])
    booted = threading.Thread(target=main_mod.main, daemon=True)
    booted.start()
    assert _until(lambda: _get(port, "/api/app")["app"] == "orbit"), "never served"
    assert single_instance.read_port(tmp_path) == port
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/app/quit",
                                 method="POST")
    with urllib.request.urlopen(req, timeout=5) as r:
        assert json.loads(r.read()) == {"quitting": True}
    booted.join(15)
    assert not booted.is_alive(), "orbit did not quit when asked"
    stops = [e for e in events if e.endswith((".stop", ".flush_all"))]
    assert stops[0] == "WATCHER.flush_all", events
    assert single_instance.read_port(tmp_path) is None
    assert opened == [] and registered == []
    with pytest.raises(OSError):
        _get(port, "/api/app", timeout=1)          # nothing answers any more
    lock = single_instance.InstanceLock(single_instance.lock_name(tmp_path))
    assert lock.acquire(0), "the library was not let go"
    lock.release()


# --- window mode, with a stand-in pywebview (RT-12, RT-21, RT-22) ----------------

class _Events:
    def __init__(self):
        self.handlers = []

    def __iadd__(self, fn):
        self.handlers.append(fn)
        return self


class FakeWindow:
    def __init__(self, title, url, **kw):
        self.title, self.url, self.kw = title, url, kw
        self.native = None              # no WinForms here
        self.events = types.SimpleNamespace(shown=_Events(), loaded=_Events(),
                                            closed=_Events())
        self.destroyed = False

    def show(self):
        pass

    def hide(self):
        pass

    def destroy(self):
        self.destroyed = True

    def evaluate_js(self, script):
        return None


def test_window_mode_keeps_its_profile_and_takes_its_tray_icon_away(
        tmp_path, monkeypatch):
    _library(tmp_path, monkeypatch,
             hotkeys={"enabled": False, "journal": "ctrl+alt+j",
                      "summon": "ctrl+alt+o"})
    events = []
    main_mod = _stub_workers(monkeypatch, events)
    started, windows = {}, []
    fake = types.ModuleType("webview")

    def create_window(title, url, **kw):
        windows.append(FakeWindow(title, url, **kw))
        return windows[-1]

    def start(icon=None, private_mode=True, storage_path=None):
        started.update(icon=icon, private_mode=private_mode,
                       storage_path=storage_path)

    fake.create_window, fake.start, fake.windows = create_window, start, windows
    monkeypatch.setitem(sys.modules, "webview", fake)
    icons = []

    class FakeIcon:
        def __init__(self):
            self.stopped, self._quit = False, threading.Event()

        def run(self):
            self._quit.wait(10)

        def stop(self):
            self.stopped = True
            self._quit.set()

        def notify(self, *a):
            pass

    from app import tray
    monkeypatch.setattr(tray, "make_tray_icon",
                        lambda ctl, path: icons.append(FakeIcon()) or icons[-1])
    monkeypatch.setattr("sys.argv", ["orbit", "--minimized"])

    main_mod.main()

    assert started["private_mode"] is False, "the window profile is wiped at exit"
    assert started["storage_path"] == str(tmp_path / "webview")
    assert windows[0].kw.get("hidden") is True
    assert icons and icons[0].stopped, "quitting left the tray icon behind"


def test_the_packaged_smoke_test_boots_headless():
    """RT-19: the smoke test booted the frozen exe with --minimized — window
    mode, hidden — which repointed the user's orbit:// handler at dist\\orbit,
    registered the global hotkeys and left a ghost tray icon when it was
    terminated. Headless touches none of that (driven above)."""
    import pathlib
    import re
    src = (pathlib.Path(__file__).resolve().parents[1]
           / "packaging" / "smoke_test.py").read_text(encoding="utf-8")
    boots = re.findall(r"Popen\(\[str\(exe\),\s*([^\]]*)\]", src)
    assert boots and all('"--headless"' in b for b in boots), boots
    assert "/api/app/quit" in src, "the smoke test should leave by the quit door"


def test_the_webview_profile_lives_in_the_data_folder(tmp_path):
    import app.__main__ as main_mod

    def start(icon=None, private_mode=True, storage_path=None):
        pass

    icon = tmp_path / "favicon.ico"
    icon.write_bytes(b"ico")
    kw = main_mod._webview_start_kwargs(start, tmp_path, icon)
    assert kw == {"icon": str(icon), "private_mode": False,
                  "storage_path": str(tmp_path / "webview")}

    def old_start(icon=None):           # a pywebview without the option
        pass
    assert main_mod._webview_start_kwargs(old_start, tmp_path, icon) == {
        "icon": str(icon)}


def test_only_the_main_window_counts_as_orbit_being_in_front():
    """RT-21: any window of the process counted — the launch splash, a hotkey
    popup — so a pad press during the splash showed the main window that
    minimise-on-launch had just hidden."""
    import app.__main__ as main_mod
    main = types.SimpleNamespace(native=types.SimpleNamespace(Handle=4242))
    assert main_mod._main_window_is_foreground(main, foreground=lambda: 4242)
    assert not main_mod._main_window_is_foreground(main, foreground=lambda: 777)
    assert not main_mod._main_window_is_foreground(main, foreground=lambda: None)
    unborn = types.SimpleNamespace(native=None)      # not created yet
    assert not main_mod._main_window_is_foreground(unborn, foreground=lambda: 1)
