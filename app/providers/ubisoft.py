"""Ubisoft Connect (Uplay) installed-game detection.

Ubisoft Connect records every installed game under
HKLM\\SOFTWARE\\WOW6432Node\\Ubisoft\\Launcher\\Installs\\<gameId>, each with an
`InstallDir` (a forward-slash path ending in `/`). There is no title in the
registry, so we read it from the install folder name — the same approach the
linked-folder scanner uses — and a metadata fetch refines it afterwards.
Launch opens Ubisoft Connect to the game via its `uplay://` protocol URI.
"""
from __future__ import annotations

import os
import sys

from app.providers.base import (DetectedGame, Provider,
                                only_what_is_on_disk)

# Where Ubisoft Connect lists installs. The 32-bit (WOW6432Node) view is the
# one the launcher writes; the plain path is a fallback for odd setups.
_INSTALL_KEYS = (
    r"SOFTWARE\WOW6432Node\Ubisoft\Launcher\Installs",
    r"SOFTWARE\Ubisoft\Launcher\Installs",
)


def read_ubisoft_installs() -> list[dict]:
    """Each dict: game_id, install_dir. Windows-only; injected in tests."""
    if sys.platform != "win32":
        return []  # registry detection is Windows-only
    import winreg
    out: list[dict] = []
    for path in _INSTALL_KEYS:
        try:
            base = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, path)
        except OSError:
            continue
        with base:
            i = 0
            while True:
                try:
                    sub = winreg.EnumKey(base, i)
                except OSError:
                    break
                i += 1
                try:
                    with winreg.OpenKey(base, sub) as k:
                        try:
                            install_dir = winreg.QueryValueEx(k, "InstallDir")[0]
                        except OSError:
                            install_dir = None
                except OSError:
                    continue
                out.append({"game_id": sub, "install_dir": install_dir})
        if out:
            break  # found in this view; don't double-count from the other
    return out


def _clean_dir(raw) -> str | None:
    """Ubisoft stores forward slashes with a trailing slash; normalise to a
    plain Windows path so 'Open folder' works."""
    if not raw:
        return None
    return str(raw).replace("/", "\\").rstrip("\\") or None


def title_from_dir(raw) -> str | None:
    """The last path segment of the install dir, e.g. 'Anno 1800'."""
    if not raw:
        return None
    parts = [p for p in str(raw).replace("\\", "/").rstrip("/").split("/") if p]
    return parts[-1] if parts else None


class UbisoftProvider(Provider):
    id = "ubisoft"
    display_name = "Ubisoft Connect"

    def __init__(self, reader=read_ubisoft_installs, is_dir=os.path.isdir):
        self._reader = reader
        self._is_dir = is_dir

    def detect_installed(self) -> list[DetectedGame]:
        games: list[DetectedGame] = []
        seen: set[str] = set()
        for entry in self._reader():
            gid = str(entry.get("game_id") or "").strip()
            if not gid or gid in seen:
                continue
            seen.add(gid)
            install_dir = entry.get("install_dir")
            games.append(DetectedGame(
                provider_game_id=gid,
                title=title_from_dir(install_dir) or f"Ubisoft game {gid}",
                install_dir=_clean_dir(install_dir),
                launch_uri=f"uplay://launch/{gid}/0",
            ))
        # an Installs key outlives an uninstall that left it behind — see
        # only_what_is_on_disk
        return only_what_is_on_disk(games, is_dir=self._is_dir)
