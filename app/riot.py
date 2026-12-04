"""Riot games launch through the Riot Client, never their game exe directly.

League of Legends / VALORANT cannot be started by running their game binary
(e.g. `League of Legends.exe`) — Riot's anti-cheat/bootstrap pops an error if
you do. They must be launched by the Riot Client:

    RiotClientServices.exe --launch-product=league_of_legends --launch-patchline=live

A game added by hand (or detected) that points straight at the game exe would
otherwise error on Play. `launch_game` calls `riot_product_for` to recognise
such an exe and `find_riot_client` to locate the bootstrapper beside it.
"""
from __future__ import annotations

import os
from pathlib import Path

# game-exe basename (lowercased) -> Riot Client product id + patchline
_PRODUCTS = {
    "league of legends.exe": "league_of_legends",
    "leagueclient.exe": "league_of_legends",
    "leagueclientux.exe": "league_of_legends",
    "valorant.exe": "valorant",
    "valorant-win64-shipping.exe": "valorant",
    "riotclientux.exe": None,        # the client itself — handled by caller
    "lor.exe": "bacon",              # Legends of Runeterra
}

_CLIENT_EXE = "RiotClientServices.exe"
PATCHLINE = "live"


def riot_product_for(exe_path: str | None) -> str | None:
    """The Riot product id for a game exe, or None if it isn't a Riot game."""
    if not exe_path:
        return None
    return _PRODUCTS.get(Path(exe_path).name.lower())


def find_riot_client(exe_path: str | None, *, exists=os.path.exists) -> str | None:
    """Locate RiotClientServices.exe for a Riot game.

    The client sits beside the game under the shared `Riot Games` root, e.g.
    ...\\Riot Games\\League of Legends\\Game\\<exe> -> ...\\Riot Games\\Riot
    Client\\RiotClientServices.exe. Walk up from the exe looking for that, then
    fall back to the standard install locations. `exists` is injected for tests.
    """
    candidates: list[Path] = []
    if exe_path:
        for ancestor in Path(exe_path).parents:
            candidates.append(ancestor / "Riot Client" / _CLIENT_EXE)
    for root in _default_client_roots():
        candidates.append(Path(root) / "Riot Client" / _CLIENT_EXE)
    for cand in candidates:
        if exists(str(cand)):
            return str(cand)
    return None


def _default_client_roots() -> list[str]:
    roots = [r"C:\Riot Games"]
    for env in ("ProgramData", "ProgramFiles(x86)", "ProgramFiles"):
        val = os.environ.get(env)
        if val:
            roots.append(str(Path(val) / "Riot Games"))
    return roots


# A game whose lobby is a program of its own, apart from its match program:
# product -> the client exe that marks the folder the client runs from.
# League's layout (Riot's own antivirus-exception list): LeagueClient.exe,
# LeagueClientUx.exe and LeagueClientUxRender.exe in `...\League of Legends`,
# the match in `...\League of Legends\Game\League of Legends.exe`. The Riot
# Client (the launcher) lives in `...\Riot Games\Riot Client` - outside both,
# so its sign-in and patching are never League time. VALORANT has no separate
# lobby program.
_CLIENT_MARKERS = {"league_of_legends": "LeagueClient.exe"}
_MATCH_SUBDIR = "Game"


def has_client(exe_path: str | None) -> bool:
    """Is this a game whose client time orbit records (League of Legends)?"""
    return riot_product_for(exe_path) in _CLIENT_MARKERS


def watch_folders(exe_path: str | None, install_dir: str, *,
                  exists=os.path.exists) -> tuple[str, str | None]:
    """(where the game's own sessions run, where its client runs or None).

    Every game but League: (install_dir, None), exactly as before. League:
    (`<League>\\Game`, `<League>`) - its matches, and the whole time League is
    open (the client folder holds the Game folder, so a match is client time
    too). A League added by its client exe gets the Game folder for its
    matches, never the lobby."""
    marker = _CLIENT_MARKERS.get(riot_product_for(exe_path))
    if marker:
        for folder in Path(exe_path).parents:
            if exists(str(folder / marker)):
                return str(folder / _MATCH_SUBDIR), str(folder)
    return install_dir, None


def riot_launch_command(exe_path: str | None, *, exists=os.path.exists):
    """Return (argv, cwd) to launch a Riot game via its client, or None when the
    exe isn't a Riot game. Raises FileNotFoundError when it is a Riot game but
    the client can't be found (so the caller can surface a clear message)."""
    product = riot_product_for(exe_path)
    if not product:
        return None
    client = find_riot_client(exe_path, exists=exists)
    if not client:
        raise FileNotFoundError(_CLIENT_EXE)
    argv = [client, f"--launch-product={product}", f"--launch-patchline={PATCHLINE}"]
    return argv, str(Path(client).parent)
