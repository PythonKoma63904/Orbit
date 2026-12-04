# orbit.spec — PyInstaller one-folder build of orbit (Universal Library).
#
# Build:  .venv\Scripts\python -m PyInstaller packaging\orbit.spec --noconfirm
# Output: dist\orbit\orbit.exe   (one-FOLDER build — send the whole dist\orbit
#         folder, not just the .exe; one-file unpacks slowly on every start.)
#
# The console window is OFF by default (the product goal: no terminal). Set
# ORBIT_CONSOLE=1 in the environment before building to get a debug console
# that prints startup tracebacks — invaluable while diagnosing a frozen build.

import os

from PyInstaller.utils.hooks import collect_all, collect_submodules

ROOT = os.path.abspath(os.path.join(SPECPATH, os.pardir))  # noqa: F821 (SPECPATH injected)

# --- data files ----------------------------------------------------------
# Path resolution at runtime uses Path(__file__).parent / "web" (server.py)
# and / "migrations" (db/__init__.py). PyInstaller maps a frozen module's
# __file__ into the bundle, so we just mirror the on-disk package layout.
datas = [
    (os.path.join(ROOT, "app", "web"), os.path.join("app", "web")),
    (os.path.join(ROOT, "app", "db", "migrations"),
     os.path.join("app", "db", "migrations")),
]
binaries = []
hiddenimports = collect_submodules("app")  # also grabs lazily-imported app.* modules

# --- the finicky native stack -------------------------------------------
# pywebview's Windows backend drives WebView2 through pythonnet (clr) +
# clr_loader; pystray's tray backend is selected at runtime. Pull all of
# their code, data and native DLLs so nothing is resolved lazily at runtime.
for pkg in ("webview", "clr_loader", "pythonnet", "pystray"):
    try:
        pkg_datas, pkg_binaries, pkg_hidden = collect_all(pkg)
        datas += pkg_datas
        binaries += pkg_binaries
        hiddenimports += pkg_hidden
    except Exception:
        pass  # absent/odd dist name — the contrib hooks still cover the basics

hiddenimports += ["clr"]

# --- Visual C++ runtime -------------------------------------------------
# A clean Windows PC (no Python/VS) lacks msvcp140.dll, which pythonnet's
# native side needs once the WebView2 window opens. PyInstaller grabs
# vcruntime140 automatically but not msvcp140, so bundle them explicitly.
_sys32 = os.path.join(os.environ.get("SystemRoot", r"C:\Windows"), "System32")
for _dll in ("msvcp140.dll", "msvcp140_1.dll", "vcruntime140.dll",
             "vcruntime140_1.dll", "concrt140.dll"):
    _p = os.path.join(_sys32, _dll)
    if os.path.exists(_p):
        binaries.append((_p, "."))

a = Analysis(
    [os.path.join(ROOT, "packaging", "orbit_main.py")],
    pathex=[ROOT],
    binaries=binaries,
    datas=datas,
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    # PyInstaller + webview.__pyinstaller are BUILD tools: pywebview ships a
    # PyInstaller hook module that imports the whole package, so 23 GPL-2.0
    # modules (and altgraph/pefile behind them) rode along in the PYZ. They
    # are never imported at runtime. Guarded by tests/test_release_licences.py.
    excludes=["pytest", "PyInstaller", "webview.__pyinstaller"],
    noarchive=False,
)

# OpenCV's own FFmpeg (LGPL-2.1) is only loaded for cv2.VideoCapture /
# VideoWriter. orbit reaches cv2 through windows-capture, which uses nothing
# but cv2.imwrite (screenshots); clips are encoded by imageio-ffmpeg's ffmpeg.
# Dropping the DLL saves ~30 MB and one LGPL component to ship.
a.binaries = [b for b in a.binaries
              if "opencv_videoio_ffmpeg" not in str(b[0]).lower()]
pyz = PYZ(a.pure)

# ORBIT_ONEFILE=1 → a single self-contained orbit.exe (send-one-file mode;
# unpacks to a temp dir at every launch, so a few seconds slower to start).
# Default → a one-FOLDER dist\orbit\ (faster start; for the local launcher
# and a future installer). Both produce the same working app.
_onefile = bool(os.environ.get("ORBIT_ONEFILE"))
_common = dict(
    name="orbit",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=bool(os.environ.get("ORBIT_CONSOLE")),
    disable_windowed_traceback=False,
    icon=os.path.join(ROOT, "app", "web", "favicon.ico"),
)

if _onefile:
    exe = EXE(
        pyz, a.scripts, a.binaries, a.datas, [],
        exclude_binaries=False, **_common,
    )
else:
    exe = EXE(pyz, a.scripts, [], exclude_binaries=True, **_common)
    coll = COLLECT(exe, a.binaries, a.datas, strip=False, upx=False, name="orbit")
