"""Shared types for launcher providers."""
import os
from dataclasses import dataclass


@dataclass
class DetectedGame:
    provider_game_id: str
    title: str
    install_dir: str | None
    exe_path: str | None = None
    launch_uri: str | None = None
    # optional capability: when the launcher records patch times (Steam
    # does), providers fill this ISO timestamp — feeds the Home
    # "Freshly updated" row; None for launchers that can't know
    updated_at: str | None = None


class ProviderError(Exception):
    """The launcher is present but its data could not be read."""


def only_what_is_on_disk(games: list[DetectedGame], *,
                         is_dir=os.path.isdir) -> list[DetectedGame]:
    """Drop the entries whose install folder is gone.

    A registry key or a manifest can outlive the files it describes — an
    uninstall that left its key behind, a folder deleted by hand, a drive that
    isn't plugged in. GOG kept listing one uninstalled game and Battle.net
    another with no folder on the PC at all, each wearing a Play button that
    could only error. Leaving them out of the detector's answer is how they
    get `installed = 0`: `games_repo.upsert_detected` sweeps whatever the
    detector stopped reporting, and never deletes it, so the row
    keeps its playtime and comes back by itself when the folder does.

    An entry that names no folder at all is kept — there is nothing to check.
    `is_dir` is injected so tests need no real folders.
    """
    return [g for g in games if not g.install_dir or is_dir(g.install_dir)]


class Provider:
    id: str = ""
    display_name: str = ""

    def detect_installed(self) -> list[DetectedGame]:
        """Return all installed games. [] when the launcher isn't installed.

        Raises ProviderError when the launcher exists but is unreadable.
        """
        raise NotImplementedError
