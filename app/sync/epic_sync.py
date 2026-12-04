"""Epic Games Store account sync (the fragile one — built to fail soft).

Epic has no stable public "list my account" API; this uses the launcher's
OAuth client (as legendary does): log in at epicgames.com, copy the
`authorizationCode` Epic shows, exchange it for tokens, then read owned assets
and resolve their titles from the catalog. If Epic changes any of this the
connector simply errors on sync (status stays usable, other platforms keep
working) — it never crashes the app. HTTP + clock injected for fixture tests.
"""
from __future__ import annotations

import base64
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, quote, urlparse

import requests

from app.sync import connections_repo
from app.sync.base import (ConnectorError, OwnedGame, SyncConnector, fail_soft,
                           read_json)

# PUBLIC launcher identity, not an orbit secret: these are the Epic Games
# Launcher's own OAuth client id/secret (launcherAppClient2). Every open-source
# Epic client uses the same pair — Legendary (api/egs.py, `_user_basic`,
# https://github.com/derrod/legendary) and Heroic Games Launcher
# (https://github.com/Heroic-Games-Launcher). Anyone can read it out of the
# launcher; nothing here is private to any user.
CLIENT_ID = "34a02cf8f4414e29b15921876da36f9a"
CLIENT_SECRET = "daafbccc737745039dffe53d94fc76cf"
BASIC = base64.b64encode(f"{CLIENT_ID}:{CLIENT_SECRET}".encode()).decode()
OAUTH = ("https://account-public-service-prod03.ol.epicgames.com"
         "/account/api/oauth/token")
REDIRECT = (f"https://www.epicgames.com/id/api/redirect?clientId={CLIENT_ID}"
            "&responseType=code")
LOGIN = "https://www.epicgames.com/id/login?redirectUrl="
ASSETS = ("https://launcher-public-service-prod06.ol.epicgames.com"
          "/launcher/api/public/assets/Windows?label=Live")
CATALOG = ("https://catalog-public-service-prod06.ol.epicgames.com"
           "/catalog/api/shared/namespace/{ns}/bulk/items")


class EpicSyncConnector(SyncConnector):
    id = "epic"
    display_name = "Epic Games"
    auth_kind = "oauth"
    login_redirect = "https://www.epicgames.com/id/api/redirect"
    login_capture = "body"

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
        return LOGIN + quote(REDIRECT, safe="")

    @fail_soft
    def complete_login(self, redirect_url: str) -> None:
        code = self._extract_code(redirect_url)
        if not code:
            blob = redirect_url or ""
            if ("corrective_action_required" in blob
                    or "PRIVACY_POLICY" in blob.upper()):
                raise ConnectorError(
                    "Epic needs you to accept its updated privacy policy before "
                    "it will connect. Open the Epic Games Launcher (or "
                    "epicgames.com) on this PC, sign in, accept the prompt, then "
                    "click Log in here again.")
            raise ConnectorError(
                "Paste the authorizationCode Epic showed after you logged in")
        resp = self._post(OAUTH, headers={"Authorization": f"basic {BASIC}"},
                          data={"grant_type": "authorization_code",
                                "code": code, "token_type": "eg1"}, timeout=30)
        self._store_token(read_json(resp, self.display_name))

    @staticmethod
    def _extract_code(s: str) -> str | None:
        s = (s or "").strip()
        if not s:
            return None
        try:
            obj = json.loads(s)
            if isinstance(obj, dict) and obj.get("authorizationCode"):
                return obj["authorizationCode"]
        except Exception:
            pass
        q = parse_qs(urlparse(s).query)
        if q.get("code"):
            return q["code"][0]
        if q.get("authorizationCode"):
            return q["authorizationCode"][0]
        if len(s) == 32 and all(c in "0123456789abcdefABCDEF" for c in s):
            return s
        return None

    @fail_soft
    def refresh(self) -> None:
        rt = connections_repo.get(self._base, self.id).get("refresh_token")
        if not rt:
            raise ConnectorError("Epic is not connected")
        resp = self._post(OAUTH, headers={"Authorization": f"basic {BASIC}"},
                          data={"grant_type": "refresh_token",
                                "refresh_token": rt, "token_type": "eg1"},
                          timeout=30)
        self._store_token(read_json(resp, self.display_name))

    def _store_token(self, tok: dict) -> None:
        if "access_token" not in tok:
            err = (tok.get("errorCode") or "") + (tok.get("error") or "")
            if "authorization_code" in err or "invalid_grant" in err:
                raise ConnectorError(
                    "That Epic code was already used or has expired — they're "
                    "one-time and only valid for a minute or two. Click Log in "
                    "again and connect with the fresh code right away.")
            msg = tok.get("errorMessage") or tok.get("error_description")
            raise ConnectorError(f"Epic login failed: {msg}" if msg
                                 else "Epic login failed (no token returned)")
        connections_repo.update(self._base, self.id, {
            "access_token": tok["access_token"],
            "refresh_token": tok.get("refresh_token"),
            "account_id": tok.get("account_id"),
            "expires_at": self._now() + int(tok.get("expires_in", 3600))})

    @fail_soft
    def fetch_owned(self) -> list[OwnedGame]:
        def get(url, **kw):
            return self._authed(lambda token: self._get(
                url, headers={"Authorization": f"bearer {token}"}, timeout=30, **kw))
        # the assets list is a JSON ARRAY; anything else (an error object, an
        # HTML page) is Epic having a bad day, not a dead login.
        assets = read_json(get(ASSETS), self.display_name, expect=list)
        by_ns: dict[str, list[str]] = {}
        app_of: dict[tuple[str, str], str] = {}
        for a in assets:
            ns, cat, app = (a.get("namespace"), a.get("catalogItemId"),
                            a.get("appName"))
            if not ns or not cat or not app:
                continue
            by_ns.setdefault(ns, []).append(cat)
            app_of[(ns, cat)] = app
        out: list[OwnedGame] = []
        for ns, cats in by_ns.items():
            resp = get(CATALOG.format(ns=ns), params={
                "id": cats, "country": "US", "locale": "en-US",
                "includeMainGameDetails": "true"})
            catalog = read_json(resp, self.display_name)
            for cat in cats:
                item = catalog.get(cat)
                if not item:
                    continue
                paths = {c.get("path") for c in item.get("categories", [])}
                if "games" not in paths or "addons" in paths:
                    continue  # only base games, not DLC/apps
                app = app_of[(ns, cat)]
                out.append(OwnedGame(
                    provider_game_id=app,
                    title=item.get("title") or app,
                    store_url=("com.epicgames.launcher://apps/"
                               f"{ns}%3A{cat}%3A{app}?action=install")))
        return out
