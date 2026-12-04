"""Hand a path or URI to the host OS's default opener — the cross-platform
replacement for `os.startfile` (which exists only on Windows).

Used to launch provider URIs (steam://…), open a game's install folder in the
file manager, and open store/install links. Windows keeps `os.startfile`;
Linux uses `xdg-open`; macOS uses `open`. Centralised here so there is a single
seam to test and the three call sites can't drift apart.

`arguments` and `cwd` exist for one caller: the launcher re-starting a program
that needs administrator rights through the shell (ShellExecute is what shows
the UAC prompt; CreateProcess cannot). They only mean something on Windows.
"""
from __future__ import annotations

import os
import subprocess
import sys


def open_external(target: str, *, arguments: str | None = None,
                  cwd: str | None = None) -> None:
    """Open `target` (a filesystem path or a URI) with the OS default handler."""
    if sys.platform == "win32":
        extra = {}
        if arguments:
            extra["arguments"] = arguments
        if cwd:
            extra["cwd"] = cwd
        os.startfile(target, **extra)  # type: ignore[attr-defined]  # Windows-only
    elif sys.platform == "darwin":
        subprocess.Popen(["open", target])
    else:
        subprocess.Popen(["xdg-open", target])
