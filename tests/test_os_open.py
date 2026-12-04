from app import os_open


def test_linux_uses_xdg_open(monkeypatch):
    monkeypatch.setattr(os_open.sys, "platform", "linux")
    calls = []
    monkeypatch.setattr(os_open.subprocess, "Popen", lambda args: calls.append(args))
    os_open.open_external("/home/me/Games/Celeste")
    assert calls == [["xdg-open", "/home/me/Games/Celeste"]]


def test_macos_uses_open(monkeypatch):
    monkeypatch.setattr(os_open.sys, "platform", "darwin")
    calls = []
    monkeypatch.setattr(os_open.subprocess, "Popen", lambda args: calls.append(args))
    os_open.open_external("steam://rungameid/620")
    assert calls == [["open", "steam://rungameid/620"]]


def test_windows_uses_startfile(monkeypatch):
    monkeypatch.setattr(os_open.sys, "platform", "win32")
    calls = []
    monkeypatch.setattr(os_open.os, "startfile", lambda t: calls.append(t), raising=False)
    os_open.open_external("C:\\Games\\game.exe")
    assert calls == ["C:\\Games\\game.exe"]


def test_windows_passes_arguments_and_cwd_only_when_given(monkeypatch):
    """The launcher re-starts a program that needs administrator rights through
    the shell (ShellExecute is what shows the UAC prompt), keeping its options
    and its working folder."""
    monkeypatch.setattr(os_open.sys, "platform", "win32")
    calls = []
    monkeypatch.setattr(os_open.os, "startfile",
                        lambda t, **kw: calls.append((t, kw)), raising=False)
    exe = "C:/g/g.exe"
    os_open.open_external(exe, arguments="-windowed", cwd="C:/g")
    os_open.open_external(exe)
    assert calls == [(exe, {"arguments": "-windowed", "cwd": "C:/g"}), (exe, {})]
