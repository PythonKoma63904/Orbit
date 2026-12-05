; orbit installer (additions round) — a normal double-click setup with
; Start-menu entry, optional desktop icon and a clean uninstaller.
; Compile via packaging\build.ps1 -Installer (builds dist\orbit first), or
; manually: ISCC.exe packaging\orbit.iss  (needs dist\orbit\ to exist).
;
; The user's library data (%APPDATA%\Universal Library) is NEVER touched —
; installing, upgrading and uninstalling all leave it exactly as it is.

#define AppName "orbit"
; AppVersion comes from app\web\changelog.json — build.ps1 passes /D; this
; fallback only fires when ISCC runs by hand.
#ifndef AppVersion
  #define AppVersion "3.0.0"
#endif
#define AppExe "orbit.exe"

[Setup]
AppId={{7C2A9F41-5B8E-4D06-9C1B-0F3E6A2D8B55}
AppName={#AppName}
AppVersion={#AppVersion}
AppPublisher={#AppName}
DefaultDirName={autopf}\{#AppName}
; UPDATER FEEL: when orbit is already installed (same AppId), skip the
; folder question — running a newer setup just updates in place.
DisableDirPage=auto
DisableProgramGroupPage=yes
; lowest + override dialog: installs per-user without UAC by default, but the
; user can still pick an all-users Program Files install if they want.
PrivilegesRequired=lowest
; `commandline` too: orbit's own updater (app/updater.py) passes /ALLUSERS or
; /CURRENTUSER to match how THIS copy was installed — without it a silent
; update of an all-users install would land a second, per-user copy
PrivilegesRequiredOverridesAllowed=commandline dialog
OutputDir=..\dist
OutputBaseFilename=orbit-setup-{#AppVersion}
SetupIconFile=..\app\web\favicon.ico
; orbit is GPL-3.0 free software: the licence is shown (and must be accepted)
; during setup, and ships beside the exe with the third-party notices.
LicenseFile=..\LICENSE
UninstallDisplayIcon={app}\{#AppExe}
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
; one setup at a time: orbit's updater may start one while another (a
; double-click by hand, or an earlier one waiting on a permission prompt) is running —
; two copying into one folder at once is how a program ends up half old, half new
SetupMutex=orbitSetupRunning
; a running orbit is closed by our own [Code] below (Restart Manager can't
; reliably close a tray app, so CloseApplications would just show a prompt)
CloseApplications=no

[InstallDelete]
; UPDATE = a clean slate for the PROGRAM files (the library data lives in
; %APPDATA%\Universal Library and is never touched). Inno only OVERWRITES
; matching files, so anything the previous build shipped that the new one
; doesn't (PyInstaller's _internal layout changes every release) would
; linger forever — stale DLLs have broken frozen apps before. Old payload
; out, then the new one copies in. Guarded by tests/test_installer_updater.py.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"
Type: files; Name: "{app}\{#AppExe}"

[Code]
// A running orbit is closed before its files are replaced (a locked exe or
// DLL would fail the copy mid-update). It is ASKED first, through its own
// door — POST /api/app/quit, exactly the tray's Quit: the running play
// session is filed at its last sighting and nothing orbit started is
// touched. Only an orbit that doesn't answer (a build older than the door, a
// hung one) is closed by force — and then ONLY orbit.exe. The old
// `taskkill /F /T` took the whole process TREE: every game orbit had started
// (a folder game, the Riot Client and its match, the user's sidekicks) died with it,
// unsaved progress and all (audit RT-04).
//
// Why games are not spawned outside orbit's tree instead: Windows' "tree"
// (taskkill /T, Task Manager's End process tree) is the recorded parent PID,
// which no CreateProcess flag removes — DETACHED_PROCESS only drops the
// console, and CREATE_BREAKAWAY_FROM_JOB only matters inside a job object
// (orbit runs in none when started normally; inside one that forbids
// breakaway the launch would FAIL). Not killing the tree is the fix.
const
  QuitWaitMs = 20000;

function OrbitPort(): String;
var
  Raw: AnsiString;
begin
  Result := '8756';
  // the port THIS orbit serves on (app/single_instance.py writes it)
  if LoadStringFromFile(ExpandConstant('{userappdata}\Universal Library\orbit.port'), Raw) then
    if StrToIntDef(Trim(String(Raw)), 0) > 0 then
      Result := Trim(String(Raw));
end;

function AskOrbitToQuit(): Boolean;
var
  Http: Variant;
  Url, Body: String;
  Status: Integer;
begin
  Result := False;
  Url := 'http://127.0.0.1:' + OrbitPort();
  try
    Http := CreateOleObject('WinHttp.WinHttpRequest.5.1');
    Http.SetTimeouts(2000, 2000, 2000, 5000);
    Http.Open('GET', Url + '/api/app', False);
    Http.Send('');
    // COM properties are Variants; Pos() won't take one ("Type mismatch"
    // at compile time), so copy them into typed variables first
    Status := Http.Status;
    Body := Http.ResponseText;
    // never knock on a door that isn't orbit's
    if (Status <> 200) or (Pos('"orbit"', Body) = 0) then
      Exit;
    Http.Open('POST', Url + '/api/app/quit', False);
    Http.Send('');
    Status := Http.Status;
    Result := (Status = 200);
  except
    Result := False;   // nothing listening there
  end;
end;

function OrbitIsRunning(): Boolean;
var
  Wmi, Found: Variant;
begin
  try
    Wmi := CreateOleObject('WbemScripting.SWbemLocator');
    Wmi := Wmi.ConnectServer('.', 'root\CIMV2');
    Found := Wmi.ExecQuery('SELECT ProcessId FROM Win32_Process WHERE Name = ''{#AppExe}''');
    Result := (Found.Count > 0);
  except
    Result := False;   // can't tell: the forced close below decides
  end;
end;

// orbit's own updater passes these (app/updater.py installer_args):
//   /afterquit=1  orbit is closing by itself and started this update on its
//                 way out — wait for it to finish before anything is forced
//   /relaunch=1   "Restart and update": start the new orbit afterwards
function AfterOrbitQuit(): Boolean;
begin
  Result := ExpandConstant('{param:afterquit|0}') = '1';
end;

function RelaunchAsked(): Boolean;
begin
  Result := ExpandConstant('{param:relaunch|0}') = '1';
end;

procedure CloseRunningOrbit();
var
  R, Waited: Integer;
begin
  if AfterOrbitQuit() then
  begin
    Waited := 0;
    while OrbitIsRunning() and (Waited < QuitWaitMs) do
    begin
      Sleep(250);
      Waited := Waited + 250;
    end;
  end;
  if AskOrbitToQuit() then
  begin
    Sleep(1500);       // it quits a moment after answering
    Waited := 1500;
    while OrbitIsRunning() and (Waited < QuitWaitMs) do
    begin
      Sleep(250);
      Waited := Waited + 250;
    end;
  end;
  // Whatever is still there: orbit itself and nothing it started (no /T).
  // A missing process makes taskkill return nonzero, which is fine.
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/IM {#AppExe} /F', '',
       SW_HIDE, ewWaitUntilTerminated, R);
  Sleep(500);   // let the OS release the file locks
end;

// What orbit itself wrote into the registry, removed on uninstall — but only
// when it points at THIS install (a dev checkout's or another copy's entry
// stays): the Start-with-Windows value (app/autostart.py) and the orbit://
// link handler (app/shortcuts.py). Left behind, Windows ran a deleted exe at
// every login and every shortcut opened nothing (audit RT-18).
procedure ForgetOrbitInTheRegistry();
var
  Cmd, Exe: String;
begin
  Exe := Lowercase(ExpandConstant('{app}\{#AppExe}'));
  if RegQueryStringValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'orbit', Cmd)
     and (Pos(Exe, Lowercase(Cmd)) > 0) then
  begin
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Run', 'orbit');
    RegDeleteValue(HKEY_CURRENT_USER, 'Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run', 'orbit');
  end;
  if RegQueryStringValue(HKEY_CURRENT_USER, 'Software\Classes\orbit\shell\open\command', '', Cmd)
     and (Pos(Exe, Lowercase(Cmd)) > 0) then
    RegDeleteKeyIncludingSubkeys(HKEY_CURRENT_USER, 'Software\Classes\orbit');
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  CloseRunningOrbit();
  Result := '';
end;

function InitializeUninstall(): Boolean;
begin
  CloseRunningOrbit();
  Result := True;
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usPostUninstall then
    ForgetOrbitInTheRegistry();
end;

[Tasks]
Name: "desktopicon"; Description: "Create a &desktop icon"; GroupDescription: "Shortcuts:"

[Files]
Source: "..\dist\orbit\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion
; LICENSE, THIRD_PARTY_NOTICES.md and licenses\ are already inside dist\orbit:
; packaging/build.ps1 copies them in after PyInstaller, so the zip-the-folder
; build is compliant too. Guarded by tests/test_release_licences.py and
; packaging\smoke_test.py.

[Icons]
Name: "{autoprograms}\{#AppName}"; Filename: "{app}\{#AppExe}"
Name: "{autodesktop}\{#AppName}"; Filename: "{app}\{#AppExe}"; Tasks: desktopicon

[Run]
Filename: "{app}\{#AppExe}"; Description: "Launch {#AppName}"; Flags: nowait postinstall skipifsilent
; orbit's "Restart and update" runs this setup silently with /relaunch=1: the
; new orbit opens by itself, as the user who clicked (never elevated)
Filename: "{app}\{#AppExe}"; Flags: nowait runasoriginaluser; Check: RelaunchAsked

[UninstallDelete]
; Only what is OURS inside the install folder — never the folder itself: it
; may be one the user picked that holds other things (D:\Games), and
; `filesandordirs; {app}` deleted all of it (audit RT-18). The uninstaller's
; own log removes every file it installed; these catch anything a run left
; beside them. The library (%APPDATA%\Universal Library) is never touched.
Type: filesandordirs; Name: "{app}\_internal"
Type: filesandordirs; Name: "{app}\licenses"
Type: files; Name: "{app}\{#AppExe}"
Type: dirifempty; Name: "{app}"
