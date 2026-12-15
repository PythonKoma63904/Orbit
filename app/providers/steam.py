"""Steam installed-game detection.

Reads the Steam install path from the registry, then parses
steamapps/libraryfolders.vdf for every library root and each
appmanifest_<appid>.acf inside them.
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone
from pathlib import Path

import vdf

from app.providers.base import DetectedGame, Provider, ProviderError

# Steam "apps" that are not games
APPID_BLACKLIST = {"228980"}  # Steamworks Common Redistributables
FULLY_INSTALLED_FLAG = 4


def read_steam_root_from_registry() -> Path | None:
    if sys.platform != "win32":
        return None  # registry detection is Windows-only
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Valve\Steam") as key:
            value, _ = winreg.QueryValueEx(key, "SteamPath")
            return Path(value)
    except OSError:
        return None


def parse_library_folders(vdf_text: str) -> list[Path]:
    data = vdf.loads(vdf_text)
    folders = data.get("libraryfolders", {})
    paths = []
    for entry in folders.values():
        if isinstance(entry, dict) and "path" in entry:
            paths.append(Path(entry["path"]))
    return paths


def parse_app_manifest(acf_text: str) -> dict | None:
    data = vdf.loads(acf_text)
    state = data.get("AppState")
    if not state:
        return None
    last_updated = None
    try:
        epoch = int(state.get("LastUpdated", 0))
        if epoch > 0:
            last_updated = datetime.fromtimestamp(
                epoch, tz=timezone.utc).isoformat(timespec="seconds")
    except (TypeError, ValueError):
        pass
    return {
        "appid": state.get("appid"),
        "name": state.get("name"),
        "installdir": state.get("installdir"),
        "state_flags": int(state.get("StateFlags", 0)),
        "last_updated": last_updated,
    }


class SteamProvider(Provider):
    id = "steam"
    display_name = "Steam"

    def __init__(self, steam_root_finder=read_steam_root_from_registry):
        self._find_root = steam_root_finder

    def detect_installed(self) -> list[DetectedGame]:
        root = self._find_root()
        if root is None:
            return []  # Steam not installed on this machine

        lib_file = root / "steamapps" / "libraryfolders.vdf"
        if not lib_file.exists():
            raise ProviderError(f"Steam found but {lib_file} is missing")
        try:
            library_roots = parse_library_folders(
                lib_file.read_text(encoding="utf-8", errors="replace"))
        except Exception as exc:
            raise ProviderError(f"Could not parse {lib_file}: {exc}") from exc

        games: list[DetectedGame] = []
        for lib_root in library_roots:
            steamapps = lib_root / "steamapps"
            if not steamapps.is_dir():
                continue
            for manifest in sorted(steamapps.glob("appmanifest_*.acf")):
                try:
                    info = parse_app_manifest(
                        manifest.read_text(encoding="utf-8", errors="replace"))
                except Exception:
                    continue  # one broken manifest must not kill detection
                if (not info or not info["appid"]
                        or info["appid"] in APPID_BLACKLIST):
                    continue
                if not info["state_flags"] & FULLY_INSTALLED_FLAG:
                    continue
                # An empty `installdir` used to make install_dir the whole
                # steamapps/common folder — which the playtime watcher then
                # took for "this game's folder" and credited every Steam
                # process to it. No name, no folder: the steam:// URI still
                # launches the game.
                folder = (info["installdir"] or "").strip()
                install_dir = steamapps / "common" / folder if folder else None
                games.append(DetectedGame(
                    provider_game_id=info["appid"],
                    title=info["name"] or f"Steam app {info['appid']}",
                    install_dir=str(install_dir) if install_dir else None,
                    launch_uri=f"steam://rungameid/{info['appid']}",
                    updated_at=info["last_updated"],
                ))
        return games

    def art_finder(self):
        """`appid -> {"cover"|"hero"|"logo": Path}` over the pictures Steam
        keeps on this PC (`appcache/librarycache`), or None without Steam.
        Read by `app.local_art.fill_from_providers` — the keyless day-one wall."""
        root = self._find_root()
        if root is None:
            return None
        from app import local_art
        return lambda appid: local_art.steam_pictures(root, appid)
