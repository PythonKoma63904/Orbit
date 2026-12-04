"""GOG Galaxy installed-game detection.

GOG writes one registry key per installed game under
HKLM\\SOFTWARE\\WOW6432Node\\GOG.com\\Games\\<gameId>. GOG games are DRM-free
so they launch via their exe directly.
"""
from __future__ import annotations

import os
import sys

from app.providers.base import (DetectedGame, Provider,
                                only_what_is_on_disk)


def read_gog_games_from_registry() -> list[dict]:
    """Enumerate the GOG Games registry key (64-bit WOW6432Node view).

    Returns one dict of string values per installed game. Missing key (GOG not
    installed) → []. Injected in tests so the parser needs no registry.
    """
    if sys.platform != "win32":
        return []  # registry detection is Windows-only
    import winreg
    out: list[dict] = []
    try:
        games_key = winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\GOG.com\Games")
    except OSError:
        return []
    with games_key:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(games_key, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(games_key, sub) as gk:
                    entry = {"key_name": sub}
                    for name in ("gameID", "gameName", "path", "exe",
                                 "launchCommand", "dependsOn"):
                        try:
                            entry[name] = winreg.QueryValueEx(gk, name)[0]
                        except OSError:
                            pass
                    out.append(entry)
            except OSError:
                continue
    return out


class GOGProvider(Provider):
    id = "gog"
    display_name = "GOG"

    def __init__(self, reader=read_gog_games_from_registry,
                 is_dir=os.path.isdir):
        self._reader = reader
        self._is_dir = is_dir

    def detect_installed(self) -> list[DetectedGame]:
        games: list[DetectedGame] = []
        for entry in self._reader():
            gid = str(entry.get("gameID") or entry.get("key_name") or "").strip()
            name = entry.get("gameName")
            if not gid or not name:
                continue
            # DLC and components (a mod kit, an expansion…) get their own
            # registry key with `dependsOn` = the base game and no exe of
            # their own. They are not games: as library rows they show a Play
            # button that can only error, and each one re-counts the base
            # game's install size on the Free-up-space page.
            if str(entry.get("dependsOn") or "").strip():
                continue
            # launchCommand is richer than exe when present. GOG writes it
            # with a trailing space (seen on a real install: "...\prelauncher.exe "),
            # which is not part of any file name.
            exe = (entry.get("launchCommand") or entry.get("exe") or "").strip()
            games.append(DetectedGame(
                provider_game_id=gid,
                title=name,
                install_dir=entry.get("path"),
                exe_path=exe or None,
            ))
        # A key outlives an uninstall that left it behind (a real case: a
        # registry key and no folder on the PC) — see only_what_is_on_disk.
        return only_what_is_on_disk(games, is_dir=self._is_dir)
