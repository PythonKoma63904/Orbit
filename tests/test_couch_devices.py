"""Couch mode picks its screen and its sound (app/couch_devices.py).

Every test here drives fakes: nothing may switch the default audio device of
the PC the suite runs on or move a window on it (conftest makes the real
setters raise). The one exception is deliberate and harmless — the real
placer moving a HIDDEN window this test made itself, to prove the per-monitor
pixel arithmetic against Windows rather than against a fake.
"""
import sys

import pytest

from app import backup, config, couch_devices
from app.couch_devices import ROLES, CouchDevices
from app.server import create_app
from tests.wallpaper_fake import TWO_SCREEN_DESK, SIDE, BIG, FakeDesktop

# captured at import, before conftest swaps it for a refusal (see the last test)
_REAL_PLACE = couch_devices.WindowsPlacer.place
_REAL_RESTORE = couch_devices.WindowsPlacer.restore

HEADPHONES = "{0.0.0.00000000}.{14ea63}"
SIDE_SPEAKERS = "{0.0.0.00000000}.{087ef6}"
OLED_SPEAKERS = "{0.0.0.00000000}.{90ed11}"
HEADSET_MIC_ROLE = "{0.0.0.00000000}.{a30773}"


class FakeAudio:
    """The outputs as WindowsAudio.outputs() read them on a sample day."""

    def __init__(self, outputs=None, defaults=None, fail=False):
        self._outputs = outputs if outputs is not None else [
            {"id": SIDE_SPEAKERS, "name": "ACME 24G (NVIDIA High Definition Audio)"},
            {"id": HEADPHONES, "name": "Headphones (Studio H1)"},
            {"id": OLED_SPEAKERS, "name": "ACME 27Q OLED (NVIDIA High Definition Audio)"},
            {"id": HEADSET_MIC_ROLE, "name": "Speakers (Steam Streaming Speakers)"},
        ]
        self.current = dict(defaults or {0: HEADPHONES, 1: HEADPHONES, 2: HEADPHONES})
        self.sets = []
        self.fail = fail

    def outputs(self):
        if self.fail:
            raise OSError("COM said no")
        return [dict(o) for o in self._outputs]

    def defaults(self):
        return dict(self.current)

    def set_default(self, device_id, role):
        self.sets.append((device_id, role))
        self.current[role] = device_id


class FakePlacer:
    def __init__(self, on=None):
        self.on = on                 # the screen id the window is on now
        self.calls = []

    def on_screen(self, hwnd, screen):
        return screen["id"] == self.on

    def place(self, hwnd, screen):
        self.calls.append(("place", hwnd, screen["id"]))
        was, self.on = self.on, screen["id"]
        return b"placement-on-" + was.encode()

    def restore(self, hwnd, saved):
        self.calls.append(("restore", hwnd, saved))


def _devices(want, audio=None, placer=None, desk=None):
    audio = audio or FakeAudio()
    placer = placer or FakePlacer(on=SIDE)
    desk = desk or FakeDesktop()
    group = dict(config.DEFAULT_SETTINGS["couch_devices"], **want)
    return CouchDevices(settings=lambda: group, screens=desk.screens,
                        audio=lambda: audio, placer=lambda: placer), audio, placer


# ----------------------------------------------------------- the decisions --

def test_nothing_chosen_touches_nothing():
    class Untouchable:
        def __getattr__(self, name):
            raise AssertionError(f"asked the devices for {name} with nothing chosen")
    dev = CouchDevices(settings=lambda: dict(config.DEFAULT_SETTINGS["couch_devices"]),
                       screens=lambda: (_ for _ in ()).throw(AssertionError("listed screens")),
                       audio=lambda: Untouchable(), placer=lambda: Untouchable())
    dev.arrive(1234)
    assert dev.leave(1234) is False


def test_the_window_goes_to_the_user_couch_screen_and_comes_back():
    dev, _, placer = _devices({"screen": BIG, "screen_name": "ACME 27Q OLED"})
    dev.arrive(77)
    assert placer.calls == [("place", 77, BIG)]
    assert dev.leave(77) is True                 # the route must not replay its snapshot
    assert placer.calls[-1] == ("restore", 77, b"placement-on-" + SIDE.encode())


def test_put_back_off_leaves_the_window_on_the_couch_screen():
    dev, _, placer = _devices({"screen": BIG, "put_back": False})
    dev.arrive(77)
    assert dev.leave(77) is True                 # still "moved": no snapshot replay either
    assert [c[0] for c in placer.calls] == ["place"]


def test_a_window_already_on_that_screen_is_not_moved():
    dev, _, placer = _devices({"screen": SIDE})
    dev.arrive(77)
    assert placer.calls == []
    assert dev.leave(77) is False                # nothing moved: the route's own restore runs


def test_an_unplugged_screen_is_skipped_quietly(caplog):
    """A TV, switched off tonight: couch opens where orbit is, and it is not
    a fault — an info line, never an error (a planted raise is caught by the
    outer guard and LOOKS the same on screen, so the log is what tells)."""
    tv = r"\\?\DISPLAY#SAM7136#tv"
    dev, audio, placer = _devices({"screen": tv, "screen_name": "Samsung TV",
                                   "sound": SIDE_SPEAKERS})
    with caplog.at_level("INFO", logger="app.couch_devices"):
        dev.arrive(77)
    assert placer.calls == []
    assert audio.current[0] == SIDE_SPEAKERS       # the sound still follows
    assert dev.leave(77) is False
    assert not [r for r in caplog.records if r.levelname in ("ERROR", "WARNING")]
    assert any("Samsung TV" in r.getMessage() for r in caplog.records)


def test_the_sound_switches_every_role_and_each_comes_back_on_its_own():
    audio = FakeAudio(defaults={0: HEADPHONES, 1: HEADPHONES, 2: HEADSET_MIC_ROLE})
    dev, _, _ = _devices({"sound": OLED_SPEAKERS}, audio=audio)
    dev.arrive(None)
    assert audio.current == {r: OLED_SPEAKERS for r in ROLES}
    dev.leave(None)
    assert audio.current == {0: HEADPHONES, 1: HEADPHONES, 2: HEADSET_MIC_ROLE}


def test_put_back_off_keeps_the_couch_sound():
    dev, audio, _ = _devices({"sound": OLED_SPEAKERS, "put_back": False})
    dev.arrive(None)
    dev.leave(None)
    assert audio.current[0] == OLED_SPEAKERS


def test_a_sound_output_that_is_gone_is_skipped_quietly():
    dev, audio, _ = _devices({"sound": "{0.0.0.00000000}.{gone}", "sound_name": "TV"})
    dev.arrive(None)
    dev.leave(None)
    assert audio.sets == []


def test_a_sound_already_on_the_user_choice_is_not_set_or_put_back():
    dev, audio, _ = _devices({"sound": HEADPHONES})
    dev.arrive(None)
    dev.leave(None)
    assert audio.sets == []


def test_the_old_device_unplugged_meanwhile_is_left_alone():
    audio = FakeAudio()
    dev, _, _ = _devices({"sound": OLED_SPEAKERS}, audio=audio)
    dev.arrive(None)
    audio._outputs = [o for o in audio._outputs if o["id"] != HEADPHONES]
    audio.sets.clear()
    dev.leave(None)
    assert audio.sets == []                      # nothing to go back to


def test_a_failing_device_never_stops_couch_mode():
    """The sound refuses: couch mode still opens on the couch screen and the
    window still goes back on leaving — and neither call raises."""
    dev, audio, placer = _devices({"screen": BIG, "sound": OLED_SPEAKERS},
                                  audio=FakeAudio(fail=True))
    dev.arrive(77)                               # logged, not raised
    assert placer.calls == [("place", 77, BIG)]
    assert dev.leave(77) is True
    assert placer.calls[-1][0] == "restore" and audio.sets == []


def test_arriving_twice_changes_nothing_twice():
    dev, audio, placer = _devices({"screen": BIG, "sound": OLED_SPEAKERS})
    dev.arrive(77)
    dev.arrive(77)
    assert len(placer.calls) == 1 and len(audio.sets) == len(ROLES)
    dev.leave(77)
    dev.leave(77)                                # already left: nothing again
    assert [c[0] for c in placer.calls] == ["place", "restore"]


def test_sound_back_returns_only_the_sound():
    """Restart from the couch menu: tomorrow's desk wakes on the headphones,
    and if the restart fails, leaving couch still puts the window back."""
    dev, audio, placer = _devices({"screen": BIG, "sound": OLED_SPEAKERS})
    dev.arrive(77)
    dev.sound_back()
    assert audio.current[0] == HEADPHONES
    assert placer.calls == [("place", 77, BIG)]
    audio.sets.clear()
    assert dev.leave(77) is True
    assert placer.calls[-1][0] == "restore" and audio.sets == []


def test_available_lists_the_user_screens_and_outputs_by_name():
    dev, _, _ = _devices({})
    got = dev.available()
    assert [s["name"] for s in got["screens"]] == ["ACME 27Q OLED", "ACME 24G"]
    assert "Headphones (Studio H1)" in [s["name"] for s in got["sounds"]]
    assert [s["name"] for s in got["sounds"] if s["default"]] == ["Headphones (Studio H1)"]


# --------------------------------------------------------------- the route --

class FakeWindow:
    width, height, x, y = 1280, 800, 100, 60

    class native:
        Handle = 4242

    def __init__(self, events):
        self.events = events

    def show(self):
        self.events.append("show")

    def resize(self, w, h):
        self.events.append("resize")

    def move(self, x, y):
        self.events.append("move")


@pytest.fixture
def couch_app(tmp_path):
    app = create_app(tmp_path)
    events = []
    audio, placer = FakeAudio(), FakePlacer(on=SIDE)
    app.config.update(WEBVIEW_WINDOW=FakeWindow(events), COUCH_AUDIO=audio,
                      COUCH_PLACER=placer, WALLPAPER_DESKTOP=FakeDesktop(),
                      WINDOW_FULLSCREEN=lambda: events.append("toggle"))
    return app, events, audio, placer


def _choose(app, **group):
    assert app.test_client().put("/api/settings",
                                 json={"couch_devices": group}).status_code == 200


def test_couch_opening_moves_the_window_before_it_goes_fullscreen(couch_app):
    app, events, audio, placer = couch_app
    _choose(app, screen=BIG, screen_name="ACME 27Q OLED", sound=OLED_SPEAKERS)
    placer.calls = _Spy(events, placer.calls)
    c = app.test_client()
    c.post("/api/window/fullscreen", json={"on": True})
    assert events[:2] == ["place", "toggle"]     # pywebview fullscreens where it IS
    assert audio.current[0] == OLED_SPEAKERS
    c.post("/api/window/fullscreen", json={"on": False})
    assert "move" not in events and "resize" not in events   # no snapshot replay
    assert events[-2:] == ["restore", "show"]
    assert audio.current[0] == HEADPHONES


def test_with_nothing_chosen_leaving_couch_replays_the_old_snapshot(couch_app):
    """The behaviour before this feature, untouched when the user has picked nothing."""
    app, events, audio, placer = couch_app
    c = app.test_client()
    c.post("/api/window/fullscreen", json={"on": True})
    c.post("/api/window/fullscreen", json={"on": False})
    assert events == ["toggle", "toggle", "resize", "move", "show"]
    assert audio.sets == [] and placer.calls == []


class _Spy(list):
    """placer.calls that also writes each call's name into the event order."""

    def __init__(self, events, start):
        super().__init__(start)
        self._events = events

    def append(self, item):
        self._events.append(item[0])
        super().append(item)


def test_the_devices_route_lists_names_for_settings(couch_app):
    app, *_ = couch_app
    got = app.test_client().get("/api/couch/devices").get_json()
    assert {s["name"] for s in got["screens"]} == {"ACME 27Q OLED", "ACME 24G"}
    assert any(s["name"] == "Headphones (Studio H1)" and s["default"]
               for s in got["sounds"])


def test_the_real_parts_are_wired_and_the_suite_cannot_reach_them(tmp_path):
    app = create_app(tmp_path)
    assert isinstance(app.config["COUCH_AUDIO"], couch_devices.WindowsAudio)
    assert isinstance(app.config["COUCH_PLACER"], couch_devices.WindowsPlacer)
    with pytest.raises(AssertionError, match="REAL default audio"):
        app.config["COUCH_AUDIO"].set_default(HEADPHONES, 0)
    with pytest.raises(AssertionError, match="REAL window mover"):
        app.config["COUCH_PLACER"].place(1, TWO_SCREEN_DESK[0])


# ---------------------------------------------------------- settings/backup --

def test_the_choice_saves_and_a_restore_keeps_this_pcs_devices(tmp_path):
    app = create_app(tmp_path)
    _choose(app, screen=BIG, screen_name="ACME 27Q OLED", sound=OLED_SPEAKERS,
            sound_name="ACME 27Q OLED (NVIDIA High Definition Audio)", put_back=False)
    here = config.load_settings(tmp_path)
    assert here["couch_devices"]["screen"] == BIG
    theirs = dict(config.DEFAULT_SETTINGS, couch_devices={
        "screen": r"\\?\DISPLAY#OTHERPC", "screen_name": "Other PC's screen",
        "sound": "{other}", "sound_name": "Other speakers", "put_back": True})
    out = backup.restored_settings(here, theirs)
    assert out["couch_devices"]["screen"] == BIG
    assert out["couch_devices"]["sound"] == OLED_SPEAKERS
    assert out["couch_devices"]["sound_name"].startswith("ACME 27Q")
    assert out["couch_devices"]["put_back"] is True     # the user's choice travels


def test_a_wrong_shape_is_refused(tmp_path):
    app = create_app(tmp_path)
    r = app.test_client().put("/api/settings", json={"couch_devices": {"put_back": "yes"}})
    assert r.status_code == 400


# ------------------------------------------------- real Windows, read-only --

@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_real_outputs_have_names_and_the_default_is_one_of_them():
    """READ-ONLY on this PC: list the outputs and the defaults, change nothing."""
    audio = couch_devices.WindowsAudio()
    outs = audio.outputs()
    if not outs:
        pytest.skip("this PC has no active sound output")
    assert all(o["id"] and o["name"] for o in outs)
    assert audio.defaults()[0] in {o["id"] for o in outs}


@pytest.mark.skipif(sys.platform != "win32", reason="Windows only")
def test_the_real_placer_moves_a_hidden_window_of_its_own_onto_a_screen():
    """The pixel arithmetic against Windows itself: a never-shown window this
    test creates is centred on a real screen (read from the real desk) and
    given back its own placement. No window of anyone else's moves."""
    import ctypes
    from ctypes import wintypes

    from app.wallpaper import WindowsDesktop, _PerMonitorDpi
    screens = WindowsDesktop().screens()
    u = ctypes.WinDLL("user32", use_last_error=True)
    u.CreateWindowExW.restype = wintypes.HWND
    u.CreateWindowExW.argtypes = [wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR,
                                  wintypes.DWORD, ctypes.c_int, ctypes.c_int,
                                  ctypes.c_int, ctypes.c_int, wintypes.HWND,
                                  wintypes.HMENU, wintypes.HINSTANCE, ctypes.c_void_p]
    u.DestroyWindow.argtypes = [wintypes.HWND]
    WS_OVERLAPPEDWINDOW = 0x00CF0000              # no WS_VISIBLE: never shown
    hwnd = u.CreateWindowExW(0, "STATIC", "orbit placer probe", WS_OVERLAPPEDWINDOW,
                             screens[0]["x"] + 40, screens[0]["y"] + 40, 640, 400,
                             None, None, None, None)
    assert hwnd
    def rect():                                   # in real pixels, like the placer
        with _PerMonitorDpi():
            return couch_devices._window_rect(hwnd)
    try:
        placer = couch_devices.WindowsPlacer()
        target = screens[-1]
        before = rect()
        saved = _REAL_PLACE(placer, hwnd, target)
        assert placer.on_screen(hwnd, target)
        left, top, right, bottom = rect()
        assert abs((left + right) // 2 - (target["x"] + target["w"] // 2)) <= 2
        assert abs((top + bottom) // 2 - (target["y"] + target["h"] // 2)) <= 2
        _REAL_RESTORE(placer, hwnd, saved)
        assert rect() == before
        assert not u.IsWindowVisible(hwnd)        # it was never shown, and still isn't
    finally:
        u.DestroyWindow(hwnd)
