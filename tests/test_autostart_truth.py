r"""The "Start with Windows" toggle tells the truth about Windows.

PS-23. `is_autostart_enabled()` answered True whenever a Run value NAMED `orbit`
existed — even one pointing at an exe that was moved or uninstalled, and even
after the entry was switched off in Task Manager > Startup (which leaves the Run
value alone and writes a "disabled" flag under
`...\Explorer\StartupApproved\Run`). The toggle said "on"; nothing started.

Every registry touch goes through an injected fake: these tests never read or
write the real registry.
"""
from app import autostart

EXE = '"C:\\Program Files\\orbit\\orbit.exe" --minimized'
ENABLED = bytes([2, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])
DISABLED = bytes([3, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0])


def enabled(stored=EXE, approved=None, command=EXE):
    return autostart.is_autostart_enabled(
        read_run=lambda: stored, read_approved=lambda: approved, command=command)


def test_the_entry_this_orbit_would_write_reads_as_on():
    assert enabled() is True


def test_no_entry_reads_as_off():
    assert enabled(stored=None) is False


def test_an_entry_pointing_somewhere_else_reads_as_off():
    """Moved, reinstalled elsewhere, or another copy's entry: nothing would start
    THIS orbit at login, so the toggle must not claim it would."""
    assert enabled(stored='"D:\\old\\orbit.exe" --minimized') is False


def test_case_and_slash_differences_are_not_a_difference():
    assert enabled(stored='"c:/program files/ORBIT/orbit.exe" --minimized') is True


def test_switched_off_in_task_manager_reads_as_off():
    assert enabled(approved=DISABLED) is False


def test_switched_on_in_task_manager_reads_as_on():
    assert enabled(approved=ENABLED) is True
    assert enabled(approved=bytes([6, 0, 0, 0])) is True      # also "enabled"


def test_every_odd_flag_means_disabled():
    for flag in (1, 3, 7):
        assert enabled(approved=bytes([flag, 0, 0, 0])) is False


def test_an_unreadable_or_empty_approval_is_ignored():
    assert enabled(approved=b"") is True
    assert enabled(approved="garbage") is True


def test_the_command_defaults_to_what_run_command_writes(monkeypatch):
    monkeypatch.setattr(autostart, "run_command", lambda: EXE)
    assert autostart.is_autostart_enabled(
        read_run=lambda: EXE, read_approved=lambda: None) is True


# --- turning it on makes it so -------------------------------------------------------------

class FakeRegistry:
    """The few winreg calls autostart makes, over dicts."""
    HKEY_CURRENT_USER = "HKCU"
    REG_SZ = 1

    def __init__(self, run=None, approved=None):
        self.keys = {autostart.RUN_KEY: dict(run or {}),
                     autostart.STARTUP_APPROVED_KEY: dict(approved or {})}

    def CreateKey(self, root, path):
        self.keys.setdefault(path, {})
        return (root, path)

    OpenKey = CreateKey

    def SetValueEx(self, key, name, reserved, kind, value):
        self.keys[key[1]][name] = value

    def DeleteValue(self, key, name):
        if name not in self.keys[key[1]]:
            raise FileNotFoundError(name)
        del self.keys[key[1]][name]


def test_turning_it_on_writes_the_run_value():
    reg = FakeRegistry()
    assert autostart.set_autostart(True, EXE, registry=reg) is True
    assert reg.keys[autostart.RUN_KEY][autostart.VALUE_NAME] == EXE


def test_turning_it_on_also_clears_a_task_manager_off_switch():
    """Without this the toggle would flip on, read back as off (Windows still
    says disabled) and the person would be stuck."""
    reg = FakeRegistry(approved={autostart.VALUE_NAME: DISABLED})
    autostart.set_autostart(True, EXE, registry=reg)
    assert autostart.VALUE_NAME not in reg.keys[autostart.STARTUP_APPROVED_KEY]


def test_turning_it_on_when_nothing_was_switched_off_is_still_fine():
    reg = FakeRegistry()
    assert autostart.set_autostart(True, EXE, registry=reg) is True


def test_turning_it_off_removes_the_run_value_and_survives_there_being_none():
    reg = FakeRegistry(run={autostart.VALUE_NAME: EXE})
    assert autostart.set_autostart(False, registry=reg) is True
    assert autostart.VALUE_NAME not in reg.keys[autostart.RUN_KEY]
    assert autostart.set_autostart(False, registry=reg) is True      # nothing to remove


def test_a_registry_that_refuses_is_a_false_not_a_crash():
    class Broken(FakeRegistry):
        def CreateKey(self, root, path):
            raise PermissionError("denied")
    assert autostart.set_autostart(True, EXE, registry=Broken()) is False
