"""One orbit at a time.

The boot port-probe used to treat ANY listener on the configured port as a
stale server and happily boot a second full orbit on a free port — so
autostart-in-tray + a desktop-icon double-click gave two instances (two
watchers double-counting playtime, two trays). Now the probe asks the
listener if it IS orbit (/api/app) and, if so, surfaces its window
(/api/window/show) and exits instead.
"""
import io
import json

import pytest

from app import single_instance
from app.server import create_app


@pytest.fixture
def client(tmp_path):
    return create_app(tmp_path).test_client()


# ---- the identity + show endpoints ----------------------------------------

def test_api_app_identifies_orbit(client):
    body = client.get("/api/app").get_json()
    assert body["app"] == "orbit"


def test_window_show_without_window_is_honest(client):
    assert client.post("/api/window/show").get_json() == {"ok": False}


def test_the_quit_door_closes_orbit_the_tray_way(tmp_path):
    """RT-04: the installer asks; orbit quits through its own shutdown (the
    session filed, nothing it started killed) — after the answer has left."""
    import threading
    app = create_app(tmp_path)
    client = app.test_client()
    assert client.post("/api/app/quit").status_code == 409   # nothing wired
    asked = threading.Event()
    app.config["QUIT_APP"] = asked.set
    r = client.post("/api/app/quit")
    assert r.status_code == 200 and r.get_json() == {"quitting": True}
    assert asked.wait(3), "quit was never asked of the app"


def test_the_quit_door_refuses_a_web_page(tmp_path):
    """Any page in the user's browser can POST to 127.0.0.1 — the origin guard is
    what keeps a web page from closing orbit (and the user's session) at will."""
    client = create_app(tmp_path).test_client()
    client.application.config["QUIT_APP"] = lambda: None
    r = client.post("/api/app/quit", headers={"Origin": "https://evil.example"})
    assert r.status_code == 403


def test_window_show_calls_the_window(tmp_path):
    app = create_app(tmp_path)

    class FakeWindow:
        shown = 0

        def show(self):
            FakeWindow.shown += 1

    app.config["WEBVIEW_WINDOW"] = FakeWindow()
    body = app.test_client().post("/api/window/show").get_json()
    assert body == {"ok": True}
    assert FakeWindow.shown == 1


# ---- the boot-side probe ---------------------------------------------------

def _opener_for(responses):
    """Fake urlopen: maps url-substring -> bytes body (or Exception)."""
    calls = []

    def opener(req, timeout=None):
        url = req if isinstance(req, str) else req.full_url
        calls.append(url)
        for frag, body in responses.items():
            if frag in url:
                if isinstance(body, Exception):
                    raise body
                return io.BytesIO(body)
        raise AssertionError(f"unexpected url {url}")

    opener.calls = calls
    return opener


def test_activate_running_surfaces_a_real_orbit():
    opener = _opener_for({"/api/app": json.dumps({"app": "orbit"}).encode(),
                          "/api/window/show": b'{"ok": true}'})
    assert single_instance.activate_running(8756, opener=opener) is True
    assert any("/api/window/show" in u for u in opener.calls)


def test_activate_running_ignores_a_foreign_listener():
    opener = _opener_for({"/api/app": b'{"whoami": "some dev server"}'})
    assert single_instance.activate_running(8756, opener=opener) is False


def test_activate_running_ignores_a_hung_listener():
    opener = _opener_for({"/api/app": OSError("timed out")})
    assert single_instance.activate_running(8756, opener=opener) is False


def test_activate_running_true_even_if_show_fails():
    # --browser mode has no window; it's still ONE running orbit — don't boot two
    opener = _opener_for({"/api/app": json.dumps({"app": "orbit"}).encode(),
                          "/api/window/show": OSError("no window")})
    assert single_instance.activate_running(8756, opener=opener) is True


def test_a_quitting_orbit_is_not_handed_the_launch():
    """RT-09(d): an orbit that is quitting still answered, took the hand-over,
    then exited — a quick relaunch opened nothing at all."""
    opener = _opener_for({"/api/app": json.dumps(
        {"app": "orbit", "quitting": True}).encode()})
    assert single_instance.activate_running(8756, opener=opener) is False
    assert not any("/api/window/show" in u for u in opener.calls)


def test_the_app_route_says_when_orbit_is_quitting(client):
    assert client.get("/api/app").get_json() == {"app": "orbit", "quitting": False}
    client.application.config["QUITTING"] = True
    assert client.get("/api/app").get_json()["quitting"] is True


# ---- the decision: a mutex per library, then a patient hand-over (RT-09) ------

class FakeLock:
    """Held by "another orbit" for `held_for` acquire attempts (None = forever).
    A failed acquire advances the fake clock by its timeout, as a real wait would."""

    def __init__(self, clock, held_for=None):
        self.clock, self.held_for, self.tries, self.released = clock, held_for, 0, 0

    def acquire(self, timeout):
        self.tries += 1
        if self.held_for is None or self.tries <= self.held_for:
            self.clock["t"] += timeout
            return False
        return True

    def release(self):
        self.released += 1


def _claim(tmp_path, lock, clock, answers, **kw):
    asked = []

    def handover(port, uri):
        asked.append((port, uri))
        clock["t"] += 0.1
        return answers(len(asked))

    got = single_instance.claim(tmp_path, 8756, lock=lock, handover=handover,
                                clock=lambda: clock["t"], **kw)
    return got, asked


def test_the_first_orbit_takes_the_library_without_asking_anyone(tmp_path):
    clock = {"t": 0.0}
    lock = FakeLock(clock, held_for=0)
    got, asked = _claim(tmp_path, lock, clock, lambda n: True)
    assert got is not None and got.lock is lock and asked == []


def test_a_second_launch_hands_over_and_exits(tmp_path):
    clock = {"t": 0.0}
    lock = FakeLock(clock)
    got, asked = _claim(tmp_path, lock, clock, lambda n: True, uri="orbit://launch/4")
    assert got is None
    assert asked == [(8756, "orbit://launch/4")]
    assert lock.released == 1


def test_a_busy_orbit_is_asked_again_not_taken_for_hung(tmp_path):
    """RT-09(c): one 2-second try, and a live orbit busy with a sync was
    "hung" — a second full orbit booted beside it on a free port."""
    clock = {"t": 0.0}
    lock = FakeLock(clock)
    got, asked = _claim(tmp_path, lock, clock, lambda n: n >= 6)
    assert got is None and len(asked) == 6


def test_a_quitting_orbit_is_waited_out_and_then_replaced(tmp_path):
    """RT-09(d): the holder is quitting (it refuses the hand-over); once it
    exits the mutex is free and THIS launch becomes orbit."""
    clock = {"t": 0.0}
    lock = FakeLock(clock, held_for=4)
    got, asked = _claim(tmp_path, lock, clock, lambda n: False)
    assert got is not None and got.lock is lock and not got.hung_holder
    assert len(asked) == 4


def test_only_a_holder_that_never_answers_is_booted_beside(tmp_path):
    clock = {"t": 0.0}
    lock = FakeLock(clock)
    got, asked = _claim(tmp_path, lock, clock, lambda n: False, wait=5.0)
    assert got is not None and got.lock is None and got.hung_holder
    assert got.waited >= 5.0 and lock.released == 1
    assert len(asked) > 3, "it gave up without asking more than once"


def test_the_hand_over_asks_the_port_orbit_really_serves_on(tmp_path):
    """A running orbit on a fallback port (8756 was taken) was invisible to the
    probe and to orbit:// links. It records its real port."""
    clock = {"t": 0.0}
    single_instance.write_port(tmp_path, 51234)
    got, asked = _claim(tmp_path, FakeLock(clock), clock, lambda n: True)
    assert asked == [(51234, None)]
    single_instance.clear_port(tmp_path, 51234)
    assert single_instance.read_port(tmp_path) is None


def test_the_port_file_is_only_removed_by_its_owner(tmp_path):
    single_instance.write_port(tmp_path, 40000)
    single_instance.clear_port(tmp_path, 40001)
    assert single_instance.read_port(tmp_path) == 40000


def test_each_library_has_its_own_lock(tmp_path):
    a = single_instance.lock_name(tmp_path / "one")
    assert a == single_instance.lock_name(tmp_path / "ONE")      # case-blind
    assert a != single_instance.lock_name(tmp_path / "two")
    assert a.startswith("Local\\orbit-")


def test_the_real_mutex_admits_one_orbit_at_a_time(tmp_path):
    """Two launches a moment apart: the OS lets exactly one through. (Threads
    stand in for processes — ownership is per thread.)"""
    import sys
    import threading
    if sys.platform != "win32":
        pytest.skip("Windows mutex")
    name = single_instance.lock_name(tmp_path)
    holder_has_it, let_go, done = threading.Event(), threading.Event(), threading.Event()

    def first_orbit():
        lock = single_instance.InstanceLock(name)
        assert lock.acquire(0)
        holder_has_it.set()
        let_go.wait(10)
        lock.release()
        done.set()

    threading.Thread(target=first_orbit, daemon=True).start()
    assert holder_has_it.wait(5)
    second = single_instance.InstanceLock(name)
    try:
        assert second.acquire(0) is False, "two orbits on one library"
        let_go.set()
        assert done.wait(5)
        assert second.acquire(2) is True, "the library never came free"
    finally:
        second.release()
