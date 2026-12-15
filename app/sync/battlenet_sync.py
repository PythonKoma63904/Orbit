"""Battle.net account sync — owned library via the logged-in browser.

Blizzard exposes no usable owned-games API: `account.battle.net/api/games-and-subs`
(the list GOG Galaxy's Blizzard plugin reads) is a WEBSITE endpoint that only
trusts the logged-in browser session — an OAuth bearer 401s, the old
`friendsofgalaxy.com` redirect is dead, and replaying captured cookies server-side
gets bot-blocked.

So the in-app login window does the work: the user signs in, and once the session
is live we run the games-and-subs + classic-games requests FROM INSIDE the window
(`login_read_js`), where the browser attaches the session automatically (httpOnly
cookies and all). The window hands back the JSON, which we keep. titleIds are
looked up in the ONE product table in `app/providers/battlenet.py` — the same
table the local detector reads — so an installed game and an owned game are one
row, whatever Blizzard calls its launch code.

Because the data is fetched in the window at login, `fetch_owned` just re-parses
the captured payload (no server-side request is possible without the browser
session, and Blizzard libraries are tiny + static). To refresh, reconnect. Parsing
is pure, so it's fully fixture-tested.
"""
from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from app.providers.battlenet import (code_for, launch_uri_for,
                                     product_for_id, product_for_title_id,
                                     products_on_account)
from app.sync import connections_repo
from app.sync.base import ConnectorError, OwnedGame, SyncConnector

logger = logging.getLogger(__name__)

ACCOUNT = "https://account.battle.net"
LOGIN = "https://account.battle.net/"

# Runs inside the login window on each landing: once the user is signed in, hit
# the real website endpoints (the browser attaches the session + httpOnly cookies
# automatically) and hand back the JSON. Synchronous XHR so evaluate_js gets the
# resolved value. Returns "" until games-and-subs actually answers — i.e. sign-in
# (including any 2FA) is complete — so capture can't fire too early.
FETCH_JS = (
    "(function(){function g(u){try{var x=new XMLHttpRequest();x.open('GET',u,false);"
    "x.withCredentials=true;x.send();return x.status===200?x.responseText:'';}"
    "catch(e){return '';}}"
    "var a=g('https://account.battle.net/api/games-and-subs');"
    "if(a.indexOf('gameAccounts')===-1)return '';"
    "var c=g('https://account.battle.net/api/classic-games');"
    "try{return JSON.stringify({games:JSON.parse(a),classic:c?JSON.parse(c):null});}"
    "catch(e){return '';}})()"
)


class BattleNetSyncConnector(SyncConnector):
    id = "battlenet"
    display_name = "Battle.net"
    auth_kind = "oauth"
    login_redirect = ACCOUNT          # any account.battle.net page, once signed in
    login_capture = "json"
    login_ready_marker = "gameAccounts"
    login_read_js = FETCH_JS
    syncs_live = False        # fetch_owned re-parses the login-time capture

    def __init__(self, base: Path):
        self._base = base

    def status(self) -> str:
        return ("connected"
                if connections_repo.get(self._base, self.id).get("data")
                else "disconnected")

    def login_url(self) -> str:
        return LOGIN

    def complete_login(self, blob) -> None:
        data = self._parse(blob)
        if "gameAccounts" not in json.dumps(data.get("games") or {}):
            raise ConnectorError(
                "Couldn't read your Battle.net library — open it and make sure "
                "you're fully signed in (including any verification), then retry.")
        # The login window just fetched this list from Blizzard, so THIS is the
        # moment the library was captured — and the only one, because nothing
        # after it contacts Blizzard again.
        connections_repo.save(self._base, self.id, {
            "data": data,
            "last_synced": datetime.now(timezone.utc).isoformat(timespec="seconds")})

    @staticmethod
    def _parse(blob) -> dict:
        if isinstance(blob, str):
            text = blob.strip()
            try:
                blob = json.loads(text) if text else {}
            except ValueError:
                raise ConnectorError(
                    "Battle.net sign-in data was unreadable — please try again.")
        return blob if isinstance(blob, dict) else {}

    def refresh(self) -> None:
        return None  # the data is captured at login; reconnect to refresh

    def fetch_owned(self) -> list[OwnedGame]:
        data = connections_repo.get(self._base, self.id).get("data")
        if not data:
            raise ConnectorError("Battle.net is not connected")
        out: list[OwnedGame] = []
        for acc in (data.get("games") or {}).get("gameAccounts", []):
            # one table for installed AND owned (providers/battlenet.py) — the
            # id an owned game gets here is the id the detector gives it
            product = product_for_title_id(acc.get("titleId"))
            if product is None:
                # An id we have no name for isn't worth a library card called
                # "Battle.net title 1300000042" (seen on a real account).
                logger.debug("unknown Battle.net titleId %s — skipped",
                             acc.get("titleId"))
                continue
            for p in products_on_account(product):
                if all(g.provider_game_id != p.id for g in out):
                    out.append(OwnedGame(provider_game_id=p.id, title=p.name,
                                         store_url=launch_uri_for(p)))
        classic = data.get("classic") or {}
        for g in (classic.get("classicGames", []) if isinstance(classic, dict) else []):
            name = (g.get("localizedGameName") or "").replace("\xa0", " ").strip()
            if not name:
                continue
            product = product_for_id(code_for(name))
            out.append(OwnedGame(
                provider_game_id=product.id if product else name,
                title=product.name if product else name,
                store_url=launch_uri_for(product)))
        return out
