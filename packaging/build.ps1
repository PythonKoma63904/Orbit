# Build a sendable orbit app.
#
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1            # one-folder
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -OneFile   # single .exe
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Console   # debug terminal
#   powershell -ExecutionPolicy Bypass -File packaging\build.ps1 -Installer # one-folder + dist\orbit-setup-<version>.exe
#
# Default (one-folder): output dist\orbit\ -- faster start, but you must send
#   the WHOLE folder (the .exe alone won't run; it needs the _internal folder).
# -OneFile: output dist\orbit.exe -- a single self-contained file you can send
#   on its own (a few seconds slower to start, as it unpacks at launch).
# -Installer: also compiles packaging\orbit.iss into dist\orbit-setup-<version>.exe --
#   a normal installer with Start-menu entry + uninstaller. Needs the
#   free Inno Setup compiler once:  winget install -e --id JRSoftware.InnoSetup
param([switch]$Console, [switch]$OneFile, [switch]$Installer)
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location $root
if ($Installer -and $OneFile) {
    throw "-Installer packages the one-folder build; drop -OneFile."
}

if ($Console) { $env:ORBIT_CONSOLE = "1" }
else { Remove-Item Env:\ORBIT_CONSOLE -ErrorAction SilentlyContinue }
if ($OneFile) { $env:ORBIT_ONEFILE = "1" }
else { Remove-Item Env:\ORBIT_ONEFILE -ErrorAction SilentlyContinue }

& "$root\.venv\Scripts\python.exe" -m PyInstaller "packaging\orbit.spec" `
    --noconfirm --distpath "dist" --workpath "build\pyi"

# GPL-3.0 + third-party notices travel WITH the app (zip the folder, or the
# installer -- orbit.iss ships dist\orbit\* whole).
if (-not $OneFile) {
    Copy-Item "$root\LICENSE", "$root\THIRD_PARTY_NOTICES.md" "$root\dist\orbit\" -Force
    Remove-Item "$root\dist\orbit\licenses" -Recurse -Force -ErrorAction SilentlyContinue
    Copy-Item "$root\licenses" "$root\dist\orbit\licenses" -Recurse -Force
}

if ($Installer) {
    $iscc = @(
        "$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe",
        "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe"
    ) | Where-Object { Test-Path $_ } | Select-Object -First 1
    if (-not $iscc) {
        throw ("Inno Setup not found. One-time install: " +
               "winget install -e --id JRSoftware.InnoSetup")
    }
    # the app version lives in ONE place: the newest changelog entry (wave 9)
    $version = (Get-Content "$root\app\web\changelog.json" -Raw |
                ConvertFrom-Json)[0].version
    & $iscc "/DAppVersion=$version" "packaging\orbit.iss"
    if ($LASTEXITCODE -ne 0) { throw "installer compile failed" }
}

Write-Host ""
if ($OneFile) {
    Write-Host "Done. Send this single file:  $root\dist\orbit.exe"
    Write-Host "(the recipient just double-clicks it -- no Python, nothing else needed)"
} elseif ($Installer) {
    Write-Host "Done. The installer:  $root\dist\orbit-setup-$version.exe"
    Write-Host "(double-click to install: Start-menu entry, optional desktop icon,"
    Write-Host " clean uninstall; your library data is never touched)"
} else {
    Write-Host "Done. Send the WHOLE folder:  $root\dist\orbit"
    Write-Host "(zip it; the .exe alone won't run -- it needs the _internal folder beside it)"
}
