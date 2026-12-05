"""Installer-as-updater guards — the setup exe must UPGRADE cleanly.

The rule for updates: "old stuff gone, new stuff there" — and the user's
library data survives untouched. Inno Setup upgrades in place (same AppId),
but by default it only OVERWRITES files: anything the previous build shipped
that the new one doesn't (a renamed DLL inside PyInstaller's _internal, a
dropped module) would linger forever — stale enough to break a launch.
These guards pin the three updater properties of packaging/orbit.iss so a
future edit can't silently drop them:

  1. the previous build's payload ({app}\\_internal + the exe) is DELETED
     right before the new files copy in,
  2. a running orbit is closed first (file locks would otherwise fail the
     copy mid-update),
  3. no install/uninstall delete rule ever points at the data dir — the
     library (%APPDATA%\\Universal Library) survives install, update and
     uninstall alike,
  4. an update does not re-ask where to install (`DisableDirPage=auto`),
  5. orbit is ASKED to quit (its /api/app/quit door, on the port it really
     serves) before anything is forced, and the forced close never takes the
     process tree — the games orbit started survive an update (RT-04),
  6. the uninstaller deletes only its own things inside the install folder,
     never the folder the user picked, and removes orbit's registry entries only
     when they point at this install (RT-18).

(4) was claimed as pinned by this file when the v3.5.0 entry was written and
never actually was — found in the round-10 recheck. It is pinned now.
"""
import pathlib
import re

ISS = (pathlib.Path(__file__).resolve().parents[1]
       / "packaging" / "orbit.iss").read_text(encoding="utf-8")


def _section(name: str) -> str:
    """The body of one [Section] (empty string when absent)."""
    m = re.search(rf"^\[{name}\](.*?)(?=^\[|\Z)", ISS,
                  flags=re.M | re.S)
    return m.group(1) if m else ""


def test_update_wipes_the_previous_builds_payload():
    body = _section("InstallDelete")
    assert re.search(r"filesandordirs;\s*Name:\s*\"\{app\}\\_internal\"", body), (
        "[InstallDelete] must remove {app}\\_internal before copying — "
        "stale files from the previous build linger (and can break the app) "
        "otherwise")
    assert re.search(r"files;\s*Name:\s*\"\{app\}\\\{#AppExe\}\"", body), (
        "[InstallDelete] must remove the old exe before copying")


def test_update_closes_a_running_orbit_first():
    code = _section("Code")
    assert "taskkill" in code and "PrepareToInstall" in code, (
        "the [Code] section must close a running orbit (taskkill in "
        "PrepareToInstall) or the update fails on locked files")
    assert "InitializeUninstall" in code, (
        "uninstall must also close a running orbit first")


def _code_body(name: str) -> str:
    """The body of one [Code] procedure/function, up to its final `end;`."""
    m = re.search(rf"(?:procedure|function) {name}\b.*?\n(.*?)\nend;",
                  _section("Code"), flags=re.S)
    assert m, f"[Code] has no {name}"
    return m.group(1)


def test_an_update_never_kills_the_games_orbit_started():
    """Audit RT-04: `taskkill /IM orbit.exe /F /T` took orbit's whole process
    TREE — every game it had launched directly (a folder game, the Riot
    Client and its match, the game's sidekicks) died mid-session with it."""
    calls = re.findall(r"taskkill\.exe'\)\s*,\s*'([^']*)'", _section("Code"),
                       flags=re.I)
    assert calls, "no forced close at all — a locked exe fails the update"
    for args in calls:
        assert "/T" not in args.upper().split(), (
            f"the forced close takes the process tree again: {args}")


def test_orbit_is_asked_to_quit_before_anything_is_forced():
    """The graceful door first — the session is filed, nothing it started is
    touched — and only an orbit that doesn't answer is closed by force."""
    body = _code_body("CloseRunningOrbit")
    assert body.index("AskOrbitToQuit") < body.lower().index("taskkill"), (
        "the force comes before the request")
    ask = _code_body("AskOrbitToQuit")
    assert "/api/app/quit" in ask and "/api/app'" in ask, (
        "the installer must check it is orbit, then use orbit's quit door")
    routes = (pathlib.Path(__file__).resolve().parents[1]
              / "app" / "api" / "routes.py").read_text(encoding="utf-8")
    assert '@api.post("/app/quit")' in routes, "the door the installer knocks on is gone"


def test_orbits_updater_and_this_script_speak_the_same_switches():
    """app/updater.py starts this setup with /relaunch=1 ("Restart and
    update") or /afterquit=1 (installing on close), and picks /ALLUSERS or
    /CURRENTUSER to match the copy it updates. A renamed switch on either
    side would be ignored without a word — Inno passes unknown ones through."""
    from app import updater
    sent = (updater.installer_args(mode="user", app_dir="C:\\x", relaunch=True)
            + updater.installer_args(mode="all", app_dir="C:\\x", relaunch=False))
    for switch in ("relaunch", "afterquit"):
        assert f"/{switch}=1" in sent
        assert f"{{param:{switch}|0}}') = '1'" in _section("Code"), (
            f"orbit.iss no longer reads /{switch}=1")
    assert {"/ALLUSERS", "/CURRENTUSER"} <= set(sent)
    allowed = re.search(r"^PrivilegesRequiredOverridesAllowed\s*=\s*(.+)$",
                        ISS, flags=re.M)
    assert allowed and "commandline" in allowed.group(1).split(), (
        "without `commandline` Inno ignores /ALLUSERS, and a silent update of "
        "an all-users install lands a second, per-user copy")


def test_two_setups_never_run_into_one_folder_at_once():
    """A setup whose permission prompt sat open past orbit's
    give-up could meet a second one. With a SetupMutex the second just exits."""
    assert re.search(r"^SetupMutex\s*=\s*\S+", ISS, flags=re.M), (
        "[Setup] has no SetupMutex — two setups can copy into one folder at once")


def test_restart_and_update_opens_the_new_orbit_and_only_then():
    runs = [line for line in _section("Run").splitlines()
            if line.strip() and not line.lstrip().startswith(";")]
    relaunch = [line for line in runs if "Check: RelaunchAsked" in line]
    assert len(relaunch) == 1, "no [Run] entry opens orbit after 'Restart and update'"
    flags = re.search(r"Flags:\s*([^;]+)", relaunch[0]).group(1).split()
    assert "runasoriginaluser" in flags, (
        "an all-users update runs elevated — the new orbit must not")
    assert "skipifsilent" not in flags and "postinstall" not in flags, (
        "the updater runs setup silently; this entry must run then")
    # the ordinary entry still skips a silent run — or every update by
    # closing orbit would open it again
    plain = [line for line in runs if "postinstall" in line]
    assert plain and all("skipifsilent" in line for line in plain)


def test_an_orbit_closing_by_itself_is_waited_for_before_anything_is_forced():
    """Installing on close: orbit starts this setup on its way out. Asking it
    to quit then finds no one answering — straight to the forced close, which
    would land while it is still filing the session."""
    body = _code_body("CloseRunningOrbit")
    assert body.index("AfterOrbitQuit") < body.index("AskOrbitToQuit")
    assert body.index("AfterOrbitQuit") < body.lower().index("taskkill")


def test_the_installer_finds_the_port_orbit_really_serves_on():
    from app import config, single_instance
    body = _code_body("OrbitPort")
    # config.get_data_dir(): %APPDATA%\Universal Library on Windows
    assert ('Path(base) / "Universal Library"'
            in pathlib.Path(config.__file__).read_text(encoding="utf-8"))
    assert f"{{userappdata}}\\Universal Library\\{single_instance.PORT_FILE}" in body
    assert f"'{config.DEFAULT_SETTINGS['port']}'" in body, (
        "the fallback port must be orbit's default")


def test_uninstall_deletes_only_what_is_ours():
    """Audit RT-18: `filesandordirs; {app}` deleted the whole folder the
    user picked — `D:\\Games` and everything in it."""
    for line in _section("UninstallDelete").splitlines():
        if not line.strip() or line.lstrip().startswith(";"):
            continue
        name = re.search(r'Name:\s*"([^"]+)"', line).group(1)
        if name.rstrip("\\") == "{app}":
            assert "dirifempty" in line, (
                f"the uninstaller deletes the install folder's contents: {line}")


def test_uninstall_forgets_orbit_in_the_registry_but_only_its_own():
    """The Start-with-Windows value and the orbit:// handler outlived the
    app: Windows ran a deleted exe at every login. Only entries that point at
    THIS install are removed."""
    from app import autostart, shortcuts
    body = _code_body("ForgetOrbitInTheRegistry")
    assert f"'{autostart.RUN_KEY}', '{autostart.VALUE_NAME}'" in body
    assert f"'Software\\Classes\\{shortcuts.PROTOCOL}'" in body
    assert body.count("Pos(Exe") == 2, "an entry is removed without checking it is ours"
    assert "usPostUninstall" in _code_body("CurUninstallStepChanged")


def test_an_update_does_not_re_ask_where_to_install():
    assert re.search(r"^DisableDirPage\s*=\s*auto\s*$", ISS, flags=re.M), (
        "[Setup] must keep DisableDirPage=auto — otherwise every update asks "
        "the install-folder question again, and answering it differently "
        "leaves two copies of orbit on disk")


def test_no_delete_rule_ever_touches_the_data_dir():
    for section in ("InstallDelete", "UninstallDelete"):
        rules = "\n".join(  # actual delete rules only — comments may explain
            line for line in _section(section).splitlines()
            if line.strip() and not line.lstrip().startswith(";"))
        for needle in ("{userappdata}", "{commonappdata}", "Universal Library"):
            assert needle not in rules, (
                f"[{section}] references {needle} — the library data must "
                "survive install/update/uninstall")


def _iscc():
    import os
    for base in (os.environ.get("LOCALAPPDATA", ""),
                 os.environ.get("ProgramFiles(x86)", "")):
        exe = pathlib.Path(base) / ("Programs" if base == os.environ.get(
            "LOCALAPPDATA") else "") / "Inno Setup 6" / "ISCC.exe"
        if base and exe.exists():
            return exe
    return None


def test_the_installer_script_actually_compiles(tmp_path):
    """Every guard above reads orbit.iss as TEXT, so a Pascal error in its
    [Code] passed them all: round 25's polite-quit change compared a COM
    Variant inside Pos() — "Type mismatch" — and the first installer build
    after the merge failed. This runs Inno's real compiler with output off
    (`/O-`, under a second) over a throwaway tree, because it still insists
    the [Files] payload exists."""
    import shutil
    import subprocess
    import pytest
    iscc = _iscc()
    if iscc is None:
        pytest.skip("Inno Setup is NOT installed, so orbit.iss was NOT "
                    "compiled — check it by hand with packaging\build.ps1 "
                    "-Installer (winget install -e --id JRSoftware.InnoSetup)")
    root = pathlib.Path(__file__).resolve().parents[1]
    (tmp_path / "packaging").mkdir()
    (tmp_path / "app" / "web").mkdir(parents=True)
    (tmp_path / "dist" / "orbit").mkdir(parents=True)
    shutil.copy(root / "packaging" / "orbit.iss", tmp_path / "packaging")
    shutil.copy(root / "app" / "web" / "favicon.ico", tmp_path / "app" / "web")
    # orbit.iss shows LICENSE during setup (LicenseFile=..\LICENSE)
    shutil.copy(root / "LICENSE", tmp_path)
    (tmp_path / "dist" / "orbit" / "orbit.exe").write_bytes(b"MZ")
    run = subprocess.run([str(iscc), "/O-", "/Q", "/DAppVersion=0.0.0",
                          str(tmp_path / "packaging" / "orbit.iss")],
                         capture_output=True, text=True, timeout=120)
    assert run.returncode == 0, (
        "packaging/orbit.iss does not compile:\n"
        + (run.stdout + run.stderr)[-1500:])
