"""Epic Games Store installed-game detection.

Epic writes one JSON manifest per installed game under
ProgramData\\Epic\\EpicGamesLauncher\\Data\\Manifests\\*.item. Presence of a
manifest means the game is installed (Epic deletes them on uninstall).
"""
from __future__ import annotations

import json
import os
from pathlib import Path

from app.providers.base import (DetectedGame, Provider, ProviderError,
                                only_what_is_on_disk)

# %PROGRAMDATA%, not a hardcoded C: — on a PC where Windows lives on another
# drive every Epic game silently "vanished" (the vanish sweep then stamped
# every Epic row not-installed on each scan, with no error anywhere).
DEFAULT_MANIFEST_DIR = Path(
    os.environ.get("PROGRAMDATA", r"C:\ProgramData")
) / "Epic" / "EpicGamesLauncher" / "Data" / "Manifests"


def parse_manifest(text: str) -> dict | None:
    data = json.loads(text)
    if not data.get("AppName") or not data.get("DisplayName"):
        return None
    return {
        "app_name": data["AppName"],
        "display_name": data["DisplayName"],
        "install_location": data.get("InstallLocation"),
        "namespace": data.get("CatalogNamespace", ""),
        "catalog_item_id": data.get("CatalogItemId", ""),
        "incomplete": bool(data.get("bIsIncompleteInstall", False)),
    }


def build_launch_uri(info: dict) -> str:
    ns, cat, app = (info["namespace"], info["catalog_item_id"], info["app_name"])
    if ns and cat:
        return (f"com.epicgames.launcher://apps/{ns}%3A{cat}%3A{app}"
                "?action=launch&silent=true")
    return f"com.epicgames.launcher://apps/{app}?action=launch&silent=true"


class EpicProvider(Provider):
    id = "epic"
    display_name = "Epic Games"

    def __init__(self, manifest_dir=DEFAULT_MANIFEST_DIR, is_dir=os.path.isdir):
        self._manifest_dir = Path(manifest_dir)
        self._is_dir = is_dir

    def detect_installed(self) -> list[DetectedGame]:
        if not self._manifest_dir.is_dir():
            return []  # Epic not installed
        games: list[DetectedGame] = []
        for item in sorted(self._manifest_dir.glob("*.item")):
            try:
                info = parse_manifest(
                    item.read_text(encoding="utf-8", errors="replace"))
            except Exception:
                continue  # one broken manifest must not kill detection
            if not info or info["incomplete"]:
                continue
            games.append(DetectedGame(
                provider_game_id=info["app_name"],
                title=info["display_name"],
                install_dir=info["install_location"],
                launch_uri=build_launch_uri(info),
            ))
        # a manifest outlives a folder deleted by hand or a drive that isn't
        # plugged in — see only_what_is_on_disk
        return only_what_is_on_disk(games, is_dir=self._is_dir)
