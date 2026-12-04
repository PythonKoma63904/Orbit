"""Controller watcher edge/gating logic (no physical pad needed — read_state is
injected). The XInput ctypes reader itself is exercised only for graceful
fallback, since CI has no controller."""
from app.controller_watch import (
    ControllerWatcher, read_xinput, read_joystick, read_controllers,
    _joy_active, PAD_A, PAD_B, TRIGGER_BIT, STICK_BIT, JOY_BIT)


def _watcher(masks, enabled=True, now_values=None):
    """A watcher whose read_state walks `masks` (one per tick), recording every
    on_input mask. `enabled` may be a bool or a list of bools (one per tick)."""
    seq = iter(masks)
    fired = []
    enabled_seq = iter(enabled) if isinstance(enabled, list) else None
    clock = iter(now_values) if now_values else None
    w = ControllerWatcher(
        read_state=lambda: next(seq, 0),
        on_input=fired.append,
        is_enabled=(lambda: next(enabled_seq, False)) if enabled_seq
                   else (lambda: enabled),
        now=(lambda: next(clock, 1e9)) if clock else (lambda: 1e9),
    )
    return w, fired


def test_fires_once_per_fresh_press_not_while_held():
    # press A (held three ticks), release, press A again
    w, fired = _watcher([0, PAD_A, PAD_A, PAD_A, 0, PAD_A])
    for _ in range(6):
        w.tick()
    assert fired == [PAD_A, PAD_A]            # two distinct presses, holds ignored


def test_any_input_triggers_including_trigger_and_stick():
    w, fired = _watcher([0, TRIGGER_BIT, 0, STICK_BIT, 0, PAD_B])
    for _ in range(6):
        w.tick()
    assert fired == [TRIGGER_BIT, STICK_BIT, PAD_B]   # ANY input is a wake


def test_a_button_held_across_re_arming_does_not_fire():
    # Disabled (e.g. in couch / app not foreground), then enabled. A button HELD
    # across the boundary must NOT fire — only a press after release counts, so
    # exiting couch with a button still held doesn't instantly re-pop the offer.
    # Nothing is read while disabled; the first read after re-arming is where
    # the watcher STARTS, not a press.
    masks = iter([PAD_A, PAD_A, 0, PAD_A])
    fired = []
    state = {"enabled": False}
    w = ControllerWatcher(read_state=lambda: next(masks, 0),
                          on_input=fired.append,
                          is_enabled=lambda: state["enabled"])
    w.tick()                # disabled — nothing read
    w.tick()
    state["enabled"] = True
    w.tick()                # first look: A is held → that is the start, no fire
    w.tick()                # still holding A → no fire
    w.tick()                # release (0)
    w.tick()                # fresh press of A → fires
    assert fired == [PAD_A]                   # only the press after the release


def test_nothing_is_read_while_orbit_is_not_in_front():
    """XInput's four slots plus winmm's sixteen took ~6.5 ms per read, at
    12.5 Hz, FOR NOTHING while a game had the foreground — `is_enabled()` was
    asked only after the read (audit RT-14: ~7.5% of a core while gaming)."""
    reads = []
    state = {"enabled": False}
    w = ControllerWatcher(read_state=lambda: reads.append(1) or 0,
                          is_enabled=lambda: state["enabled"])
    for _ in range(50):
        w.tick()
    assert reads == [], "the pad was read while orbit was not in front"
    state["enabled"] = True
    w.tick()
    assert len(reads) == 1


def test_re_arming_again_after_a_game_starts_fresh():
    """Enabled → disabled (the user alt-tabs into a game and mashes buttons) →
    enabled: what was held in the game is not a press on orbit."""
    seq = iter([0, PAD_B, PAD_B, 0, PAD_A])
    fired = []
    state = {"enabled": True}
    w = ControllerWatcher(read_state=lambda: next(seq, 0), on_input=fired.append,
                          is_enabled=lambda: state["enabled"])
    w.tick()                                 # first look: idle
    state["enabled"] = False
    w.tick()                                 # in the game: nothing read
    state["enabled"] = True
    w.tick()                                 # back: B still held → start here
    w.tick()                                 # still B
    w.tick()                                 # released
    w.tick()                                 # A → fires
    assert fired == [PAD_A]


class FakeWinmm:
    """winmm with `present` slots holding an idle pad; records every slot read."""
    JOYERR_UNPLUGGED = 167

    def __init__(self, present, ndev=16):
        self.present, self.ndev, self.asked = set(present), ndev, []

    def joyGetNumDevs(self):
        return self.ndev

    def joyGetPosEx(self, index, ref):
        self.asked.append(index)
        if index not in self.present:
            return self.JOYERR_UNPLUGGED
        info = ref._obj
        info.dwButtons, info.dwPOV = 0, 0xFFFF
        info.dwXpos = info.dwYpos = 32767
        return 0


def test_winmm_reads_only_the_slots_that_hold_a_pad():
    """Sixteen joyGetPosEx calls per read, fifteen of them on empty slots, at
    12.5 Hz. The slots are re-scanned every few seconds (a pad plugged in
    later is still found); in between only the ones that answered are read."""
    from app.controller_watch import JOY_RESCAN_SECS, JoystickReader
    winmm, clock = FakeWinmm(present={2}), {"t": 100.0}
    read = JoystickReader(winmm, now=lambda: clock["t"])
    assert read() == 0                         # a pad, idle
    assert sorted(winmm.asked) == list(range(16))
    winmm.asked.clear()
    clock["t"] += 0.08
    assert read() == 0
    assert winmm.asked == [2], "an empty slot was read between scans"
    winmm.present.add(5)                       # a second pad plugged in
    winmm.asked.clear()
    clock["t"] += JOY_RESCAN_SECS
    assert read() == 0 and sorted(winmm.asked) == list(range(16))
    winmm.asked.clear()
    clock["t"] += 0.08
    read()
    assert sorted(winmm.asked) == [2, 5], "the new pad was not kept"


def test_winmm_reports_no_pad_once_the_only_one_is_unplugged():
    from app.controller_watch import JoystickReader
    winmm, clock = FakeWinmm(present={0}), {"t": 0.0}
    read = JoystickReader(winmm, now=lambda: clock["t"])
    assert read() == 0
    winmm.present.clear()
    clock["t"] += 0.08
    assert read() is None, "an unplugged pad must read as no pad (the back-off)"


def test_winmm_still_sees_a_press_on_a_cached_slot():
    from app.controller_watch import JOY_BIT, JoystickReader
    winmm, clock = FakeWinmm(present={3}), {"t": 0.0}
    read = JoystickReader(winmm, now=lambda: clock["t"])
    read()
    real = winmm.joyGetPosEx

    def pressed(index, ref):
        code = real(index, ref)
        if code == 0:
            ref._obj.dwButtons = 0x1
        return code

    winmm.joyGetPosEx = pressed
    clock["t"] += 0.08
    assert read() == JOY_BIT


def test_a_and_b_bits_survive_for_frontend_mapping():
    w, fired = _watcher([0, PAD_A | STICK_BIT, 0, PAD_B])
    for _ in range(4):
        w.tick()
    assert fired[0] & PAD_A
    assert fired[1] & PAD_B


def test_log_is_throttled(caplog):
    import logging
    w, fired = _watcher([0, PAD_A, 0, PAD_A], now_values=[10.0, 10.5, 11.0, 13.0])
    with caplog.at_level(logging.INFO, logger="app.controller_watch"):
        for _ in range(4):
            w.tick()
    wakes = [r for r in caplog.records if "controller input detected" in r.message]
    assert len(wakes) == 1                    # second press <2s later isn't re-logged
    assert fired == [PAD_A, PAD_A]            # but BOTH still fire on_input


def test_read_xinput_is_failsoft():
    # Never raises; returns None (no pad / no XInput) or an int bitmask.
    result = read_xinput()
    assert result is None or isinstance(result, int)


# ── winmm / DirectInput reader (PlayStation pad wake) ────────────────────────

def test_joy_active_uses_buttons_and_pov():
    assert _joy_active(0x1, 0xFFFF, (32767, 32767)) is True        # any button
    assert _joy_active(0, 9000, (32767, 32767)) is True           # d-pad/POV pressed
    assert _joy_active(0, 0xFFFF, (32767, 32767)) is False        # idle, all centred
    assert _joy_active(0, 0xFFFFFFFF, (32767, 32767)) is False    # POV centred (32-bit form)


def test_joy_active_stick_needs_a_firm_push():
    assert _joy_active(0, 0xFFFF, (65535, 32767)) is True         # X slammed
    assert _joy_active(0, 0xFFFF, (32767, 0)) is True             # Y slammed
    assert _joy_active(0, 0xFFFF, (40000, 30000)) is False        # small drift in deadzone


def test_read_joystick_is_failsoft():
    result = read_joystick()
    assert result is None or isinstance(result, int)


def test_read_controllers_combines_both_stacks(monkeypatch):
    import app.controller_watch as cw
    # neither stack sees a device → None, so the watcher stays a true no-op
    monkeypatch.setattr(cw, "read_xinput", lambda: None)
    monkeypatch.setattr(cw, "read_joystick", lambda: None)
    assert cw.read_controllers() is None
    # a PlayStation pad: only winmm sees it → JOY_BIT
    monkeypatch.setattr(cw, "read_joystick", lambda: JOY_BIT)
    assert cw.read_controllers() == JOY_BIT
    # an Xbox A press while a joystick is idle → the A bit survives for the frontend
    monkeypatch.setattr(cw, "read_xinput", lambda: PAD_A)
    monkeypatch.setattr(cw, "read_joystick", lambda: 0)
    assert cw.read_controllers() & PAD_A
    # both present but idle → 0 (present, nothing pressed), distinct from None
    monkeypatch.setattr(cw, "read_xinput", lambda: 0)
    assert cw.read_controllers() == 0


def test_joy_bit_wakes_watcher_and_is_not_a_or_b():
    # A PlayStation press contributes only JOY_BIT — it wakes the watcher, and
    # because it's neither A nor B the frontend raises the couch offer (the Web
    # Gamepad poll then confirms with ✕/○ once focus returns).
    assert not (JOY_BIT & PAD_A) and not (JOY_BIT & PAD_B)
    w, fired = _watcher([0, JOY_BIT, 0, JOY_BIT])
    for _ in range(4):
        w.tick()
    assert fired == [JOY_BIT, JOY_BIT]


# --- idle back-off (2026-08-26) ---------------------------------------------

def test_the_watcher_backs_off_when_no_pad_is_attached():
    """Polling four XInput slots plus winmm at 12.5 Hz, forever, was the app's
    idle CPU floor — ~1.1 M ticks a day on a machine with no controller, each
    taking the GIL from the server threads.

    `None` is the reader's "no pad at all"; a connected pad reports an int.
    """
    from app.controller_watch import (ControllerWatcher, IDLE_AFTER_EMPTY_TICKS,
                                      IDLE_POLL_SECS, POLL_INTERVAL_SECS)
    w = ControllerWatcher(read_state=lambda: None)
    assert w._interval == POLL_INTERVAL_SECS, "should start responsive"
    for _ in range(IDLE_AFTER_EMPTY_TICKS):
        w.tick()
    assert w._interval == IDLE_POLL_SECS, (
        "with no pad attached the watcher must slow down")


def test_a_connected_but_idle_pad_keeps_the_watcher_fast():
    """The trap this guard exists for: a pad sitting connected with nothing
    pressed reads 0, not None. Backing off on falsiness would make the FIRST
    button press — the one that wakes the window for couch mode — take up to a
    second to register, which is precisely the press that must feel instant.
    """
    from app.controller_watch import (ControllerWatcher, IDLE_AFTER_EMPTY_TICKS,
                                      POLL_INTERVAL_SECS)
    w = ControllerWatcher(read_state=lambda: 0)          # present, nothing held
    for _ in range(IDLE_AFTER_EMPTY_TICKS * 2):
        w.tick()
    assert w._interval == POLL_INTERVAL_SECS, (
        "a connected pad reads 0, not None — the watcher must stay responsive")


def test_the_watcher_speeds_back_up_when_a_pad_appears():
    from app.controller_watch import (ControllerWatcher, IDLE_AFTER_EMPTY_TICKS,
                                      IDLE_POLL_SECS, POLL_INTERVAL_SECS)
    seen = {"pad": False}
    w = ControllerWatcher(read_state=lambda: 0 if seen["pad"] else None)
    for _ in range(IDLE_AFTER_EMPTY_TICKS):
        w.tick()
    assert w._interval == IDLE_POLL_SECS
    seen["pad"] = True
    w.tick()
    assert w._interval == POLL_INTERVAL_SECS, "plugging a pad in must wake it up"
