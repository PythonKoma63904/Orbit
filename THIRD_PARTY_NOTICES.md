# Third-party notices

orbit (Universal Library) is free software, licensed under the **GNU General
Public License, version 3** (`LICENSE`). It ships with, and depends on, the
components below. Each keeps its own licence; the full text of every licence
named here is in this folder's `licenses/` directory (the installer puts
`LICENSE`, this file and `licenses/` next to `orbit.exe`).

Versions are the ones in `requirements-lock.txt` and the installer build.
`tests/test_release_licences.py` fails if a component that ships is missing
from this file.

## 1. The ffmpeg program (clip recording) — GPL-3.0

| | |
|---|---|
| File | `_internal\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v7.1.exe` |
| What | FFmpeg 7.1, the gyan.dev **"essentials"** static build (`7.1-essentials_build-www.gyan.dev`, gcc 14.2.0) |
| Licence | **GPL-3.0** — built with `--enable-gpl --enable-version3` (libx264, libx265, libxvid, …). Full text: `LICENSE` |
| Copyright | (c) 2000-2024 the FFmpeg developers; the libraries inside have their own authors |
| Obtained via | the `imageio-ffmpeg` 0.6.0 wheel (BSD-2-Clause), which downloads it from the imageio binaries release |
| How orbit uses it | as a **separate program**, started as a child process to encode the H.264 clip from captured frames. orbit does not link to it. |

**Source code (GPL section 6 offer).** The complete corresponding source of
this build is available, free, from:

* FFmpeg 7.1 source: <https://ffmpeg.org/releases/ffmpeg-7.1.tar.xz>
  (git: <https://git.ffmpeg.org/ffmpeg.git>, tag `n7.1`)
* the gyan.dev build page, build scripts, patches and the exact configuration:
  <https://github.com/GyanD/codexffmpeg/releases/tag/7.1> and
  <https://www.gyan.dev/ffmpeg/builds/>
* the libraries it is built with (x264, x265, …) from their own projects,
  as listed on the gyan.dev page.

The exact `configuration:` line of the shipped binary is printed by
`ffmpeg-win-x86_64-v7.1.exe -version`. This written offer is valid for as long
as orbit ships this binary. You may replace the binary with any ffmpeg of your
choice: orbit finds it through the `imageio_ffmpeg` package.

The ffmpeg binary is an *aggregate* neighbour of orbit, not part of orbit's own
code; orbit's own code is GPL-3.0 as well, so the two never conflict.

## 2. Python packages that ship inside `orbit.exe` / `_internal`

| Package | Version | Licence | Source |
|---|---|---|---|
| Flask | 3.1.3 | BSD-3-Clause | https://github.com/pallets/flask |
| Werkzeug | 3.1.9 | BSD-3-Clause | https://github.com/pallets/werkzeug |
| Jinja2 | 3.1.6 | BSD-3-Clause | https://github.com/pallets/jinja |
| MarkupSafe | 3.0.3 | BSD-3-Clause | https://github.com/pallets/markupsafe |
| itsdangerous | 2.2.0 | BSD-3-Clause | https://github.com/pallets/itsdangerous |
| click | 8.4.1 | BSD-3-Clause | https://github.com/pallets/click |
| blinker | 1.9.0 | MIT | https://github.com/pallets-eco/blinker |
| colorama | 0.4.6 | BSD-3-Clause | https://github.com/tartley/colorama |
| waitress | 3.0.2 | ZPL-2.1 (GPL-compatible) | https://github.com/Pylons/waitress |
| requests | 2.34.2 | Apache-2.0 | https://github.com/psf/requests |
| urllib3 | 2.8.0 | MIT | https://github.com/urllib3/urllib3 |
| idna | 3.18 | BSD-3-Clause | https://github.com/kjd/idna |
| charset-normalizer | 3.4.7 | MIT | https://github.com/jawah/charset_normalizer |
| **certifi** | 2026.10.23 | **MPL-2.0** | https://github.com/certifi/python-certifi |
| pywebview | 6.2.1 | BSD-3-Clause | https://github.com/r0x0r/pywebview |
| bottle | 0.13.4 | MIT | https://github.com/bottlepy/bottle |
| proxy_tools | 0.1.0 | MIT (the sdist carries no licence file) | https://github.com/jtushman/proxy_tools |
| pythonnet | 3.1.0 | MIT | https://github.com/pythonnet/pythonnet |
| clr_loader | 0.3.1 | MIT | https://github.com/pythonnet/clr-loader |
| cffi | 2.0.0 | MIT | https://github.com/python-cffi/cffi |
| pycparser | 3.0 | BSD-3-Clause | https://github.com/eliben/pycparser |
| **pystray** | 0.19.5 | **LGPL-3.0-or-later** | https://github.com/moses-palmer/pystray |
| six | 1.17.0 | MIT | https://github.com/benjaminp/six |
| psutil | 7.2.2 | BSD-3-Clause | https://github.com/giampaolo/psutil |
| Pillow | 13.0.0 | MIT-CMU (HPND) | https://github.com/python-pillow/Pillow |
| NumPy | 2.5.1 | BSD-3-Clause AND 0BSD AND MIT AND Zlib AND CC0-1.0 | https://github.com/numpy/numpy |
| **opencv-python** | 5.0.0.93 | Apache-2.0 (wheel); statically links the libraries listed in its `LICENSE-3RD-PARTY.txt` | https://github.com/opencv/opencv-python |
| windows-capture | 2.0.0 | MIT | https://github.com/NiiightmareXD/windows-capture |
| imageio-ffmpeg | 0.6.0 | BSD-2-Clause | https://github.com/imageio/imageio-ffmpeg |
| vdf | 3.4 | MIT | https://github.com/ValvePython/vdf |
| packaging | 26.2 | Apache-2.0 OR BSD-2-Clause | https://github.com/pypa/packaging |
| setuptools | 84.2.1 | MIT (its vendored `_vendor` packages keep their own licences in `_internal/setuptools/_vendor/*.dist-info`) | https://github.com/pypa/setuptools |
| typing_extensions | 4.15.0 | PSF-2.0 | https://github.com/python/typing_extensions |

The licence file(s) each project distributes are in
`licenses/third-party/<package>/`. Notes:

* **pystray (LGPL-3.0).** Used as an unmodified library, imported by orbit's tray
  code. LGPL section 4 lets you replace it: orbit is open source, so rebuild
  the app with another pystray (`packaging\build.ps1`) and it is replaced.
  `LICENSE` (GPL-3.0) and `licenses/LGPL-3.0.txt` both apply; pystray's own
  `COPYING`/`COPYING.LGPL` are in `licenses/third-party/pystray/`.
* **certifi (MPL-2.0).** Unmodified; its CA bundle is data. Source:
  <https://github.com/certifi/python-certifi>. Text: `licenses/MPL-2.0.txt`.
* **OpenCV.** Only `cv2.imwrite` is used (via windows-capture, for screenshots).
  The wheel also contains an LGPL-2.1 FFmpeg DLL
  (`opencv_videoio_ffmpeg*.dll`, used only for OpenCV's own video I/O);
  **orbit's build excludes it**, so it is not shipped.
* **PyInstaller.** orbit.exe is built by PyInstaller (GPL-2.0-or-later with the
  *bootloader exception*, `licenses/third-party/pyinstaller/COPYING.txt`);
  the exception allows the bootloader inside orbit.exe under any licence.
  PyInstaller's own Python modules are **not** shipped.

## 3. Runtime files that come with Python and Windows

| Component | Licence | Notes |
|---|---|---|
| CPython 3.14 (`python314.dll`, the standard library) | PSF-2.0 | `licenses/PSF-Python-LICENSE.txt`; https://www.python.org/ |
| OpenSSL 3.0 (`libssl-3.dll`, `libcrypto-3.dll`) | Apache-2.0 | `licenses/Apache-2.0.txt`; https://www.openssl.org/ |
| SQLite 3.50 (`sqlite3.dll`) | Public domain | https://sqlite.org/copyright.html |
| libffi (`libffi-8.dll`) | MIT | https://github.com/libffi/libffi |
| OpenBLAS (`numpy.libs\libscipy_openblas64_*.dll`) | BSD-3-Clause | bundled by NumPy; https://github.com/OpenMathLib/OpenBLAS |
| Microsoft Visual C++ runtime (`msvcp140*.dll`, `vcruntime140*.dll`, `concrt140.dll`, `ucrtbase.dll`) | Microsoft Visual C++ Redistributable terms | Microsoft's redistributable runtime, shipped unmodified so orbit starts on a PC without Visual Studio. These are "System Libraries" in the sense of GPL-3.0 section 1. |
| WebView2 .NET wrapper (`webview\lib\Microsoft.Web.WebView2.*.dll`, `WebBrowserInterop.*.dll`) | BSD-3-Clause (Microsoft) | `licenses/WebView2-SDK-LICENSE.txt`. The WebView2 *runtime* itself is not shipped; it is part of Windows 10/11 or installed by Microsoft. |
| .NET reference assemblies (`pythonnet\runtime\System.*.dll`) | MIT (Microsoft) | bundled by pythonnet; https://github.com/dotnet/runtime |

## 4. Fonts — SIL Open Font License 1.1

`app/web/fonts/` (installed to `_internal\app\web\fonts\`), full text and
copyright lines in `app/web/fonts/OFL.txt`:

* **Inter** (Regular, Medium, SemiBold) — Copyright (c) 2016 The Inter Project
  Authors, <https://github.com/rsms/inter>
* **Space Grotesk** (Medium, Bold) — Copyright 2020 The Space Grotesk Project
  Authors, <https://github.com/floriankarsten/space-grotesk>

The fonts are used unmodified (converted to WOFF2 as released by the authors).

## 5. Icons and brand marks

* **Lucide / Feather line icons** — `app/web/js/icons.js` holds inline SVG path
  data from Lucide (ISC, Copyright (c) Lucide Icons and Contributors,
  <https://lucide.dev>), some of it derived from Feather (MIT, Copyright (c)
  2013-present Cole Bemis, <https://feathericons.com>). Text:
  `licenses/Lucide-and-Feather-LICENSE.txt`.
* **Simple Icons** — `app/web/js/brands.js` holds single-path logo data for
  Steam, Epic Games, GOG, Xbox, Battle.net and Ubisoft from
  <https://simpleicons.org> (CC0-1.0, `licenses/CC0-1.0.txt`).

**Trademarks.** Steam, Epic Games, GOG, Xbox, Battle.net, Ubisoft, Riot Games,
League of Legends, Discord, IGDB, Twitch and every other product or company
name shown in orbit are trademarks of their respective owners. CC0 waives
copyright in the *drawing* only; it does not license the trademark. orbit uses
the marks only to identify the store or account they stand for, and is **not
affiliated with, endorsed by or sponsored by** any of them.

## 6. Web services orbit talks to

orbit fetches metadata and art at run time from third-party services (Steam,
Epic Games Store, GOG, Xbox and Microsoft Store, Ubisoft, Battle.net,
PCGamingWiki, IGDB (via Twitch sign-in), SteamGridDB, IsThereAnyDeal, and
Discord's local app over its named pipe). They are not
part of orbit and their data is subject to their own terms. The public launcher
client ids embedded in the sync code are the same public ids that the open
source launchers Legendary and Heroic use; see the comment above each one.
Game art belongs to its publishers and is cached on the user's PC only.

## 7. GPL-3.0 compatibility review

Every component above was checked against GPL-3.0 for the combined/aggregate
work orbit distributes:

* BSD, MIT, ISC, Zlib, 0BSD, CC0, MIT-CMU/HPND, PSF-2.0, ZPL-2.1, Apache-2.0
  (Apache-2.0 is compatible with GPL-**3**, not GPL-2 — orbit is GPL-3.0-only,
  so it is fine), MPL-2.0 (section 3.3 secondary-licence clause), LGPL-3.0
  (pystray), OFL-1.1 (fonts, kept under their own licence): compatible.
* ffmpeg (GPL-3.0): a separate program, shipped with its source offer above.
* PyInstaller bootloader: GPL-2.0-or-later *with exception*; the exception
  covers embedding it in any program.
* Microsoft redistributables: not GPL, shipped as unmodified system runtime
  libraries (GPL-3.0 section 1 "System Libraries"); no source is required.

No component was found that cannot be shipped with a GPL-3.0 application.
