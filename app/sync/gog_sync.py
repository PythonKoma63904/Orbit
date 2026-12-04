"""GOG account sync via the GOG embed/auth API (the flow GOG Galaxy uses).

OAuth: open auth.gog.com/auth in a browser, log in, and GOG redirects to
embed.gog.com/on_login_success?code=… — we exchange that code at
auth.gog.com/token, then list owned games from embed.gog.com. HTTP + clock are
injected so token exchange and parsing are unit-tested with fixtures.
"""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import requests

from app.sync import connections_repo
from app.sync.base import (ConnectorError, OwnedGame, SyncConnector, fail_soft,
                           read_json)

# PUBLIC launcher identity, not an orbit secret: GOG Galaxy's own OAuth client
# id/secret, the same pair the open-source clients use — Heroic's gogdl
# (https://github.com/Heroic-Games-Launcher/heroic-gogdl), Minigalaxy
# (https://github.com/sharkwouter/minigalaxy) and lgogdownloader. Anyone can
# read it out of GOG Galaxy; nothing here is private to any user.
CLIENT_ID = "46899977096215655"
CLIENT_SECRET = "9d85c43b1482497dbbce61f6e4aa173a433796eeae2ca8c5f6129f2dc4de46d9"
REDIRECT = "https://embed.gog.com/on_login_success?origin=client"
AUTH = "https://auth.gog.com"
EMBED = "https://embed.gog.com"


class GOGSyncConnector(SyncConnector):
    id = "gog"
    display_name = "GOG"
    auth_kind = "oauth"
    login_redirect = "https://embed.gog.com/on_login_success"
    login_capture = "url"

    def __init__(self, base: Path, get=requests.get, post=requests.post,
                 now=time.time):
        self._base = base
        self._get = get
        self._post = post
        self._now = now

    def status(self) -> str:
        return ("connected"
                if connections_repo.get(self._base, self.id).get("refresh_token")
                else "disconnected")

    def login_url(self) -> str:
        return (f"{AUTH}/auth?client_id={CLIENT_ID}"
                f"&redirect_uri={quote(REDIRECT, safe='')}"
                "&response_type=code&layout=client2")

    @fail_soft
    def complete_login(self, redirect_url: str) -> None:
        code = (parse_qs(urlparse(redirect_url).query).get("code") or [None])[0]
        if not code:
            raise ConnectorError("No login code found in that URL")
        resp = self._post(f"{AUTH}/token", data={
            "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
            "grant_type": "authorization_code", "code": code,
            "redirect_uri": REDIRECT}, timeout=30)
        self._store_token(read_json(resp, self.display_name))

    @fail_soft
    def refresh(self) -> None:
        data = connections_repo.get(self._base, self.id)
        rt = data.get("refresh_token")
        if not rt:
            raise ConnectorError("GOG is not connected")
        resp = self._post(f"{AUTH}/token", data={
            "client_id": CLIENT_ID, "client_secret": CLIENT_SECRET,
            "grant_type": "refresh_token", "refresh_token": rt}, timeout=30)
        self._store_token(read_json(resp, self.display_name))

    def _store_token(self, tok: dict) -> None:
        if "access_token" not in tok:
            raise ConnectorError("GOG login failed (no token returned)")
        connections_repo.update(self._base, self.id, {
            "access_token": tok["access_token"],
            "refresh_token": tok.get("refresh_token"),
            "user_id": tok.get("user_id"),
            "expires_at": self._now() + int(tok.get("expires_in", 3600))})

    @fail_soft
    def fetch_owned(self) -> list[OwnedGame]:
        out: list[OwnedGame] = []
        page = 1
        while True:
            resp = self._authed(lambda token: self._get(
                f"{EMBED}/account/getFilteredProducts",
                params={"mediaType": 1, "page": page},
                headers={"Authorization": f"Bearer {token}"}, timeout=30))
            data = read_json(resp, self.display_name)
            for p in data.get("products") or []:
                pid = str(p["id"])
                out.append(OwnedGame(
                    provider_game_id=pid,
                    title=p.get("title") or f"GOG {pid}",
                    store_url=f"goggalaxy://openGameView/{pid}"))
            if page >= int(data.get("totalPages", 1)):
                break
            page += 1
        return out
