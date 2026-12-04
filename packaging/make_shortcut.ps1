# Creates a double-click "orbit" shortcut (Desktop + Start Menu) that launches
# the app with NO console window, using this project's venv. The easy launcher:
# no build tools, no PyInstaller. Re-run any time (it overwrites the shortcuts).
#
#   Run once:   powershell -ExecutionPolicy Bypass -File packaging\make_shortcut.ps1
#
$ErrorActionPreference = "Stop"
$root    = Split-Path -Parent $PSScriptRoot              # repo root (packaging\ is under it)
$pythonw = Join-Path $root ".venv\Scripts\pythonw.exe"   # windowless Python = no terminal
$icon    = Join-Path $root "app\web\favicon.ico"

if (-not (Test-Path $pythonw)) { throw "pythonw.exe not found at $pythonw (set up the .venv first)." }

$targets = @(
  [Environment]::GetFolderPath("Desktop"),
  (Join-Path $env:APPDATA "Microsoft\Windows\Start Menu\Programs")
)
$ws = New-Object -ComObject WScript.Shell
foreach ($dir in $targets) {
  $path = Join-Path $dir "orbit.lnk"
  $lnk = $ws.CreateShortcut($path)
  $lnk.TargetPath       = $pythonw
  $lnk.Arguments        = "-m app"
  $lnk.WorkingDirectory = $root
  $lnk.IconLocation     = $icon
  $lnk.Description       = "orbit - your universal game library"
  $lnk.Save()
  Write-Output "Created: $path"
}
Write-Output "Done. Double-click 'orbit' on your Desktop or in the Start menu."
