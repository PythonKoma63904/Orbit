"""Steam account sync — the user's whole owned library via the Web API.

Auth is a free Web API key (steamcommunity.com/dev/apikey) plus the user's
profile (a raw SteamID64, a profile URL, or a vanity name we resolve). HTTP
is injected so the parser is unit-tested with fixtures and no network.
"""
from __future__ import annotations

from datetime import datetime, timezone
from pathlib import Path

import requests

from app.sync import connections_repo
from app.sync.base import (ConnectorError, OwnedGame, SyncConnector,
                           TransientError, fail_soft, hidden_library, read_json)

API = "https://api.steampowered.com"


class SteamSyncConnector(SyncConnector):
    id = "steam"
    display_name = "Steam"
    auth_kind = "key"

    def __init__(self, base: Path, get=requests.get):
        self._base = base
        self._get = get

    def status(self) -> str:
        return ("connected"
                if connections_repo.get(self._base, self.id).get("connected")
                else "disconnected")

    def connect(self, creds: dict) -> None:
        api_key = (creds.get("api_key") or "").strip()
        profile = (creds.get("profile") or "").strip()
        if not api_key or not profile:
            raise ConnectorError("Steam API key and profile are both required")
        steam_id = self._resolve_steam_id(api_key, profile)
        if steam_id is None:
            raise ConnectorError(
                "Could not find that Steam profile — check the custom URL name")
        connections_repo.save(self._base, self.id, {
            "connected": True, "api_key": api_key, "steam_id": steam_id,
            "last_synced": None})

    @fail_soft
    def _resolve_steam_id(self, api_key: str, profile: str) -> str | None:
        token = profile.rstrip("/").split("/")[-1]
        if token.isdigit() and len(token) == 17:
            return token
        resp = self._get(f"{API}/ISteamUser/ResolveVanityURL/v1/",
                         params={"key": api_key, "vanityurl": token},
                         timeout=30)
        data = read_json(resp, self.display_name).get("response") or {}
        return data.get("steamid") if data.get("success") == 1 else None

    @fail_soft
    def fetch_owned(self) -> list[OwnedGame]:
        data = connections_repo.get(self._base, self.id)
        if not data.get("connected"):
            raise ConnectorError("Steam is not connected")
        resp = self._get(f"{API}/IPlayerService/GetOwnedGames/v1/", params={
            "key": data["api_key"], "steamid": data["steam_id"],
            "include_appinfo": 1, "include_played_free_games": 1,
            "format": "json"}, timeout=30)
        response = read_json(resp, self.display_name).get("response") or {}
        if "games" not in response and response.get("game_count") != 0:
            # No list AT ALL is not "a library of nothing" (that says
            # game_count: 0): it is what a profile with private Game details
            # answers, `{"response": {}}`. It used to sync as "0 games, healthy"
            # and, once rows existed, flip to "sign in again" — advice a key
            # connector cannot follow. Raised as transient so no caller flags
            # needs_reconnect or stamps last_synced.
            raise TransientError(hidden_library(self.display_name))
        games = response.get("games") or []
        out: list[OwnedGame] = []
        for g in games:
            appid = str(g["appid"])
            last = g.get("rtime_last_played") or 0
            out.append(OwnedGame(
                provider_game_id=appid,
                title=g.get("name") or f"Steam app {appid}",
                playtime_secs=int(g.get("playtime_forever", 0)) * 60,
                last_played_at=(datetime.fromtimestamp(last, tz=timezone.utc)
                                .isoformat(timespec="seconds") if last else None),
                store_url=f"steam://install/{appid}"))
        return out
