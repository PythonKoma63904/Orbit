"""Ubisoft Connect (Uplay) account sync — the owned library via the club API.

Mirrors the maintained Lutris Ubisoft Connect service. The user signs in through
an in-app login window at connect.ubisoft.com; on success Ubisoft writes the
session into the page's localStorage — so we never see or store a password. The
login window lifts that blob (capture mode "localstorage") and hands it to
`complete_login`, which keeps the `ticket` / `sessionId` / `rememberMeTicket`.
Owned games come from the public club GraphQL endpoint.

It's the fragile, reverse-engineered kind (like Epic) so everything is
fail-soft: if Ubisoft changes the flow this errors on sync with a clear message,
never crashing the app. HTTP is injected so the parses are fixture-tested.
"""
from __future__ import annotations

import json
from pathlib import Path

import requests

from app.sync import connections_repo
from app.sync.base import (ConnectorError, OwnedGame, SyncConnector,
                           TransientError, fail_soft, read_json, refresh_lock,
                           unavailable)

# The public Ubisoft Connect web client identity (same ids the Connect website
# and Lutris use — https://github.com/lutris/lutris). Required on every call
# via the Ubi-AppId header. Public, not an orbit secret.
CLUB_APPID = "82b650c0-6cb3-40c0-9f41-25a53b62b206"
GENOME_ID = "42d07c95-9914-4450-8b38-267c4e462b21"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36")

UBISERVICES = "https://public-ubiservices.ubi.com"
GRAPHQL = f"{UBISERVICES}/v1/profiles/me/uplay/graphql"
SESSIONS = f"{UBISERVICES}/v3/profiles/sessions"
LOGIN = (f"https://connect.ubisoft.com/login?appId={CLUB_APPID}"
         f"&genomeId={GENOME_ID}&lang=en-US"
         "&nextUrl=https%3A%2F%2Fconnect.ubisoft.com%2Fchange_domain%2F")
# Match ANY connect.ubisoft.com page: after sign-in the session token lands in
# web storage while we're on this host (the login page itself, or whatever page
# Ubisoft redirects to — even a 404 is served from this origin, so storage is
# still readable). Capture waits for the `ticket` marker, so the pre-login login
# page doesn't fire it.
READY = "https://connect.ubisoft.com"

# The owned-library query (Lutris' AllGames). Only fields the live schema is
# known to accept are selected, so the request can't be rejected for an unknown
# field; the PC filter reads viewer.meta.ownedPlatformGroups.
OWNED_QUERY = (
    "query AllGames { viewer { id "
    "ownedGames: games(filterBy: {isOwned: true}) { totalCount nodes { "
    "id spaceId name coverUrl "
    "viewer { meta { id ownedPlatformGroups { id name type } } } } } } }"
)


class UbisoftSyncConnector(SyncConnector):
    id = "ubisoft"
    display_name = "Ubisoft Connect"
    auth_kind = "oauth"
    login_redirect = READY
    login_capture = "localstorage"

    def __init__(self, base: Path, get=requests.get, post=requests.post):
        self._base = base
        self._get = get
        self._post = post

    def status(self) -> str:
        data = connections_repo.get(self._base, self.id)
        return "connected" if data.get("ticket") else "disconnected"

    def login_url(self) -> str:
        return LOGIN

    # --- login (localStorage capture) ----------------------------------------
    def complete_login(self, blob) -> None:
        creds = self._parse_storage(blob)
        if not creds.get("ticket"):
            raise ConnectorError(
                "Couldn't read your Ubisoft sign-in from the login window — "
                "open it and sign in again.")
        connections_repo.save(self._base, self.id, {
            "ticket": creds["ticket"],
            "session_id": creds.get("sessionId"),
            "remember_me": creds.get("rememberMeTicket"),
            "user_id": creds.get("userId"),
            "last_synced": None})

    @staticmethod
    def _parse_storage(blob) -> dict:
        """Pull the credential fields out of the captured localStorage. `blob` is
        the JSON array the login window lifted (a JSON string, or already a list
        if pywebview deserialised it). Ubisoft spreads the session across several
        stored objects, so scan them all for the fields we want."""
        if isinstance(blob, str):
            text = blob.strip()
            try:
                blob = json.loads(text) if text else []
            except ValueError:
                raise ConnectorError(
                    "Ubisoft sign-in data was unreadable — please try again.")
        if isinstance(blob, dict):
            blob = [blob]
        wanted = ("ticket", "sessionId", "rememberMeTicket", "userId",
                  "nameOnPlatform")
        out: dict = {}
        for obj in blob or []:
            if isinstance(obj, dict):
                for key in wanted:
                    if obj.get(key):
                        out[key] = obj[key]
        return out

    @fail_soft
    def refresh(self) -> None:
        """Mint a fresh ticket from the remember-me ticket (no re-login)."""
        data = connections_repo.get(self._base, self.id)
        remember = data.get("remember_me")
        if not remember:
            raise ConnectorError(
                "Ubisoft session expired — open it and sign in again.")
        resp = self._post(SESSIONS, headers={
            "Ubi-AppId": CLUB_APPID, "User-Agent": UA,
            "Content-Type": "application/json",
            "Authorization": f"rm_v1 t={remember}"}, json={"rememberMe": True},
            timeout=30)
        tok = read_json(resp, self.display_name)
        if not tok.get("ticket"):
            raise ConnectorError(
                "Ubisoft wouldn't refresh your session — please sign in again.")
        connections_repo.update(self._base, self.id, {
            "ticket": tok["ticket"],
            "session_id": tok.get("sessionId") or data.get("session_id"),
            "remember_me": tok.get("rememberMeTicket") or remember})

    # --- owned library --------------------------------------------------------
    def _headers(self) -> dict:
        data = connections_repo.get(self._base, self.id)
        if not data.get("ticket"):
            raise ConnectorError("Ubisoft is not connected")
        return {"Ubi-AppId": CLUB_APPID, "User-Agent": UA,
                "Content-Type": "application/json",
                "Ubi-SessionId": data.get("session_id") or "",
                "Authorization": f"Ubi_v1 t={data['ticket']}"}

    def _graphql(self):
        return self._post(GRAPHQL, headers=self._headers(),
                          data=json.dumps({"query": OWNED_QUERY}), timeout=30)

    @staticmethod
    def _ticket_rejected(resp) -> bool:
        """True when the GraphQL body says the ticket is stale. Ubisoft stopped
        401ing on an expired ticket (observed live 2026-07-02): it now answers
        HTTP 200 with data null and an INVALID_TICKET error — which must trigger
        the same remember-me refresh as the old 401."""
        try:
            body = resp.json()
        except ValueError:
            return False
        if not isinstance(body, dict) or body.get("data") is not None:
            return False
        for err in body.get("errors") or []:
            code = ((err or {}).get("extensions") or {}).get("code") or ""
            if "TICKET" in code.upper():
                return True
        return False

    def _refresh_unless_done(self, stale_ticket: str | None) -> None:
        """Mint a new ticket — unless another sync already has. Two syncs that
        both saw the old ticket rejected both refreshed from one remember-me
        ticket; under the lock the saved ticket is compared with the one that
        failed, and a different one means the work is done."""
        with refresh_lock(self.id):
            if connections_repo.get(self._base, self.id).get("ticket") != stale_ticket:
                return
            self.refresh()

    @fail_soft
    def fetch_owned(self) -> list[OwnedGame]:
        ticket = connections_repo.get(self._base, self.id).get("ticket")
        if not ticket:
            raise ConnectorError("Ubisoft is not connected")
        resp = self._graphql()
        if (getattr(resp, "status_code", 200) in (401, 403)
                or self._ticket_rejected(resp)):
            self._refresh_unless_done(ticket)   # ticket likely stale — mint a new one
            resp = self._graphql()
        data = read_json(resp, self.display_name)
        payload = data.get("data")
        if payload is None:
            # 200 with no data and no ticket error: Ubisoft answered, but not
            # with a library. Their end, not the user's sign-in — nothing to
            # reconnect.
            raise TransientError(unavailable(self.display_name))
        nodes = (((payload.get("viewer") or {}).get("ownedGames") or {})
                 .get("nodes") or [])
        out: list[OwnedGame] = []
        seen: set[str] = set()
        for node in nodes:
            if not isinstance(node, dict) or not self._is_pc(node):
                continue
            gid = str(node.get("spaceId") or node.get("id") or "").strip()
            title = (node.get("name") or "").strip()
            if not gid or not title or gid in seen:
                continue
            seen.add(gid)
            out.append(OwnedGame(provider_game_id=gid, title=title,
                                 icon_url=node.get("coverUrl")))
        return out

    @staticmethod
    def _is_pc(node: dict) -> bool:
        """Keep PC entries; drop console-only ones. If a game carries no platform
        info at all, keep it (don't silently lose owned games)."""
        groups = node.get("ownedPlatformGroups")
        if groups is None:
            groups = (((node.get("viewer") or {}).get("meta") or {})
                      .get("ownedPlatformGroups"))
        if not groups:
            return True
        types: list = []
        for group in groups:
            if isinstance(group, dict):
                types.append(group.get("type"))
            elif isinstance(group, list):
                types += [p.get("type") for p in group if isinstance(p, dict)]
        return any((t or "").upper() == "PC" for t in types) if types else True
