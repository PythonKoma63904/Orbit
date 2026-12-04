"""Xbox / Game Pass account sync.

The classic Xbox Live chain (what xbox-webapi and GOG Galaxy's Xbox plugin do):
Microsoft OAuth (login.live.com) -> an XBL user token (user.auth.xboxlive.com)
-> an XSTS token (xsts.auth.xboxlive.com) -> the title-history service
(titlehub.xboxlive.com). Only the Microsoft refresh token is stored; the
XBL/XSTS tokens are short-lived and re-derived each sync. HTTP + clock are
injected so the whole chain is unit-tested with fixtures.
"""
from __future__ import annotations

import time
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse

import requests

from app.sync import connections_repo
from app.sync.base import (ConnectorError, OwnedGame, SyncConnector, fail_soft,
                           read_json)

# PUBLIC client id of the Xbox app's Microsoft-account sign-in (no secret, a
# public/native client), the one community Xbox libraries use too, e.g.
# xbox-webapi-python (https://github.com/OpenXbox/xbox-webapi-python).
CLIENT_ID = "0000000048093EE3"
REDIRECT = "https://login.live.com/oauth20_desktop.srf"
SCOPE = "service::user.auth.xboxlive.com::MBI_SSL"
LIVE_AUTH = "https://login.live.com/oauth20_authorize.srf"
LIVE_TOKEN = "https://login.live.com/oauth20_token.srf"
XBL = "https://user.auth.xboxlive.com/user/authenticate"
XSTS = "https://xsts.auth.xboxlive.com/xsts/authorize"
TITLEHUB = "https://titlehub.xboxlive.com"


class XboxSyncConnector(SyncConnector):
    id = "xbox"
    display_name = "Xbox"
    auth_kind = "oauth"
    login_redirect = "https://login.live.com/oauth20_desktop.srf"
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
        return LIVE_AUTH + "?" + urlencode({
            "client_id": CLIENT_ID, "response_type": "code",
            "approval_prompt": "auto", "scope": SCOPE, "redirect_uri": REDIRECT})

    @fail_soft
    def complete_login(self, redirect_url: str) -> None:
        code = (parse_qs(urlparse(redirect_url).query).get("code") or [None])[0]
        if not code:
            raise ConnectorError("No login code found in that URL")
        resp = self._post(LIVE_TOKEN, data={
            "client_id": CLIENT_ID, "code": code,
            "grant_type": "authorization_code", "redirect_uri": REDIRECT,
            "scope": SCOPE}, timeout=30)
        self._store_token(read_json(resp, self.display_name))

    @fail_soft
    def refresh(self) -> None:
        rt = connections_repo.get(self._base, self.id).get("refresh_token")
        if not rt:
            raise ConnectorError("Xbox is not connected")
        resp = self._post(LIVE_TOKEN, data={
            "client_id": CLIENT_ID, "grant_type": "refresh_token",
            "refresh_token": rt, "scope": SCOPE}, timeout=30)
        self._store_token(read_json(resp, self.display_name))

    def _store_token(self, tok: dict) -> None:
        if "access_token" not in tok:
            raise ConnectorError("Xbox login failed (no token returned)")
        connections_repo.update(self._base, self.id, {
            "access_token": tok["access_token"],
            "refresh_token": tok.get("refresh_token"),
            "expires_at": self._now() + int(tok.get("expires_in", 3600))})

    def _xsts(self) -> tuple[str, str, str]:
        # Three hops, any of which Xbox Live can 503 on. read_json keeps the
        # 401 ("your Microsoft sign-in is dead") apart from the rest, and the
        # KeyErrors below — the shape of a token reply — are turned into a
        # transient failure by @fail_soft on the caller.
        xbl = read_json(self._authed(lambda access: self._post(XBL, json={
            "RelyingParty": "http://auth.xboxlive.com", "TokenType": "JWT",
            "Properties": {"AuthMethod": "RPS",
                           "SiteName": "user.auth.xboxlive.com",
                           "RpsTicket": f"d={access}"}}, timeout=30)),
            self.display_name)
        xsts = read_json(self._post(XSTS, json={
            "RelyingParty": "http://xboxlive.com", "TokenType": "JWT",
            "Properties": {"SandboxId": "RETAIL",
                           "UserTokens": [xbl["Token"]]}}, timeout=30),
            self.display_name)
        claims = xsts["DisplayClaims"]["xui"][0]
        return xsts["Token"], claims["uhs"], claims.get("xid", "")

    @fail_soft
    def fetch_owned(self) -> list[OwnedGame]:
        token, uhs, xuid = self._xsts()
        headers = {"Authorization": f"XBL3.0 x={uhs};{token}",
                   "x-xbl-contract-version": "2", "Accept-Language": "en-US"}
        resp = self._get(
            f"{TITLEHUB}/users/xuid({xuid})/titles/titlehistory/decoration/detail",
            headers=headers, timeout=30)
        out: list[OwnedGame] = []
        for t in read_json(resp, self.display_name).get("titles") or []:
            if t.get("type") not in (None, "Game", "game"):
                continue  # apps, not games
            tid = str(t.get("titleId") or "")
            name = t.get("name")
            if not tid or not name:
                continue
            detail = t.get("detail") or {}
            product = detail.get("productId") or (t.get("productIds") or [None])[0]
            out.append(OwnedGame(
                provider_game_id=tid,
                title=name,
                last_played_at=(t.get("titleHistory") or {}).get("lastTimePlayed"),
                store_url=(f"ms-windows-store://pdp/?productid={product}"
                           if product else None)))
        return out
