"""Xbox / Microsoft Store installed-game detection (best-effort).

Xbox PC games are MSIX packages. They are distinguished from ordinary Store
apps by a `MicrosoftGame.config` (or `appxmanifest` game capability) in the
package install root. We enumerate installed packages, keep the ones that look
like games, and launch them through the shell AppsFolder by AUMID.

Account sync (batch 5d) is the more reliable Xbox path; this surfaces what is
installed locally without a login.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

from app.providers.base import (DetectedGame, Provider,
                                only_what_is_on_disk)


def list_xbox_game_packages() -> list[dict]:
    """Best-effort: installed MSIX packages that contain MicrosoftGame.config.

    Each dict: name, package_id, install_location, aumid. Injected in tests so
    the mapping logic needs no registry/filesystem. Returns [] on any failure
    (Xbox app not present, no permission) — never raises.
    """
    if sys.platform != "win32":
        return []  # registry detection is Windows-only
    import winreg
    out: list[dict] = []
    repo = (r"Software\Classes\Local Settings\Software\Microsoft\Windows"
            r"\CurrentVersion\AppModel\Repository\Packages")
    try:
        base = winreg.OpenKey(winreg.HKEY_CURRENT_USER, repo)
    except OSError:
        return []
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
                    def val(name):
                        try:
                            return winreg.QueryValueEx(k, name)[0]
                        except OSError:
                            return None
                    root = val("PackageRootFolder")
                    pfn = val("PackageFamilyName")
                    name = val("DisplayName")
                    if not root or not pfn:
                        continue
                    if not (Path(root) / "MicrosoftGame.config").exists():
                        continue
                    out.append({"name": name or pfn, "package_id": sub,
                                "install_location": root,
                                "aumid": f"{pfn}!App"})
            except OSError:
                continue
    return out


def family_name(package_full_name: str) -> str | None:
    """`Name_Version_Arch_ResourceId_PublisherId` -> `Name_PublisherId`.

    The PackageFullName has the version in it, so it changes on every update;
    the family name does not. None for anything that isn't shaped like a full
    name (the caller then keeps the id it was given)."""
    parts = (package_full_name or "").split("_")
    if len(parts) != 5 or not parts[0] or not parts[4]:
        return None
    return f"{parts[0]}_{parts[4]}"


def _version(package_full_name: str) -> tuple:
    try:
        return tuple(int(n) for n in package_full_name.split("_")[1].split("."))
    except (IndexError, ValueError):
        return ()


class XboxProvider(Provider):
    id = "xbox"
    display_name = "Xbox"

    def __init__(self, lister=list_xbox_game_packages, is_dir=os.path.isdir):
        self._lister = lister
        self._is_dir = is_dir

    @staticmethod
    def legacy_ids(conn) -> dict:
        """Rows an older orbit keyed by the full, versioned package name ->
        the family name they are keyed by now (see `scan_service.fold_renamed_ids`).
        Computed from the library itself, because the old ids are whichever
        versions the user happened to have installed."""
        out = {}
        for (pid,) in conn.execute("SELECT provider_game_id FROM games"
                                   " WHERE provider = 'xbox'"):
            family = family_name(pid or "")
            if family and family != pid:
                out[pid] = family
        return out

    def detect_installed(self) -> list[DetectedGame]:
        """Keyed by package FAMILY, not the versioned full name: every Game Pass
        update changed the full name, so one game turned into a new row each
        time and its playtime stayed behind on a card that no longer launched.
        Two versions can sit in the repository at once during an update; the
        newest one is the game."""
        newest: dict[str, tuple[tuple, DetectedGame]] = {}
        for pkg in self._lister():
            pid = str(pkg.get("package_id") or "").strip()
            name = pkg.get("name")
            if not pid or not name:
                continue
            aumid = pkg.get("aumid")
            key = family_name(pid) or pid
            game = DetectedGame(
                provider_game_id=key,
                title=name,
                install_dir=pkg.get("install_location"),
                launch_uri=f"shell:AppsFolder\\{aumid}" if aumid else None,
            )
            version = _version(pid)
            if key not in newest or version >= newest[key][0]:
                newest[key] = (version, game)
        return only_what_is_on_disk([g for _, g in newest.values()],
                                    is_dir=self._is_dir)
