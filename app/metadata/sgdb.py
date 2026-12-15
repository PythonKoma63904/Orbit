"""SteamGridDB artwork source."""
from __future__ import annotations

import requests

API_URL = "https://www.steamgriddb.com/api/v2"


class SGDBUnavailable(Exception):
    """SteamGridDB did not ANSWER: no connection, a timeout, a 429/5xx/401, a
    reply that isn't its JSON. Raised only by the strict calls, whose result is
    remembered (moving covers keep "none available" for a month) — there an
    outage read as "nothing" would be remembered as nothing."""


class SGDBClient:
    def __init__(self, api_key: str, get=requests.get):
        self._key = api_key
        self._get = get

    def _query(self, path: str, params: dict | None = None, *,
               strict: bool = False) -> list | dict:
        # SteamGridDB is the OPTIONAL half of a metadata fetch: it supplies extra
        # art, and it runs after IGDB has already answered. So no failure here may
        # ever abort the job — a raised exception escapes `process_game` before
        # `apply_metadata` and throws away a match that had already succeeded.
        #
        # An earlier fix covered 404 only ("SGDB has no entry for this id",
        # extremely common) and left every other status raising. Measured in
        # a later change, with IGDB answering perfectly: on 429, 500 or 401 the game
        # came back `unmatched` with no igdb_id, no summary and no genres, and
        # `match_strikes` stayed 0 so it retried forever. One rate-limited
        # afternoon could mark a whole library "no catalogue match".
        #
        # Every failure is now simply "no art from SGDB". A wrong API key (401)
        # degrades to IGDB-only art instead of a dead library. And that includes
        # the request never arriving: a DNS failure, a refused connection or a
        # timeout (`requests.RequestException`) escaped the same way a 500 used
        # to, so a first-time game kept nothing and was retried every cycle.
        #
        # `strict` (moving covers) is the other half of that rule: a
        # caller that REMEMBERS the answer needs to tell "SGDB said nothing"
        # (404, an empty list) from "SGDB didn't answer", so every failure
        # raises SGDBUnavailable there instead of reading as [].
        def failed(why):
            if strict:
                raise SGDBUnavailable(why)
            return []
        try:
            res = self._get(f"{API_URL}{path}",
                            headers={"Authorization": f"Bearer {self._key}"},
                            params=params, timeout=20)
        except requests.RequestException as exc:
            return failed(type(exc).__name__)
        if res.status_code == 404:      # "no entry for this id" — an answer
            return []
        if res.status_code >= 400:
            return failed(f"HTTP {res.status_code}")
        try:
            body = res.json()
        except ValueError:              # an HTML error page, a truncated body
            return failed("not JSON")
        if not isinstance(body, dict) or not body.get("success"):
            return failed("unexpected reply")
        return body.get("data") or []

    def game_id_by_steam_appid(self, appid: str) -> int | None:
        data = self._query(f"/games/steam/{appid}")
        return data.get("id") if isinstance(data, dict) else None

    def game_id_by_gog_id(self, gog_id: str) -> int | None:
        data = self._query(f"/games/gog/{gog_id}")
        return data.get("id") if isinstance(data, dict) else None

    def search(self, term: str) -> list[tuple[int, str]]:
        data = self._query(f"/search/autocomplete/{requests.utils.quote(term)}")
        return [(g["id"], g["name"]) for g in data]

    def _art_list(self, path: str, params: dict, limit: int) -> list[dict]:
        data = self._query(path, params)
        return [{"url": g["url"], "thumb": g.get("thumb") or g["url"]}
                for g in data[:limit]]

    def grids(self, sgdb_game_id: int, limit: int = 12) -> list[dict]:
        return self._art_list(f"/grids/game/{sgdb_game_id}",
                              {"dimensions": "600x900", "types": "static"}, limit)

    def animated_grids(self, sgdb_game_id: int) -> list[dict]:
        """The game's MOVING covers, [{url, mime}], best first — strict: raises
        SGDBUnavailable when SteamGridDB did not answer, so `[]` always means
        "it has none". 600x900 is the portrait the still covers are; nothing
        flagged epilepsy (a cover plays under the pointer), nsfw or humor.
        Checked against the live API 2026-12-06: the mimes are image/webp
        (most), image/png (APNG, older uploads) and image/gif; `thumb` is a
        .webm preview, and the reply carries no file size."""
        data = self._query(f"/grids/game/{sgdb_game_id}",
                           {"types": "animated", "dimensions": "600x900",
                            "nsfw": "false", "humor": "false",
                            "epilepsy": "false"}, strict=True)
        if not isinstance(data, list):
            raise SGDBUnavailable("unexpected reply")
        return [{"url": g["url"], "mime": g.get("mime") or ""}
                for g in data if isinstance(g, dict) and g.get("url")]

    def heroes(self, sgdb_game_id: int, limit: int = 12) -> list[dict]:
        return self._art_list(f"/heroes/game/{sgdb_game_id}",
                              {"types": "static"}, limit)

    def assets(self, sgdb_game_id: int) -> dict:
        def first_url(path, params=None):
            data = self._query(path, params)
            return data[0]["url"] if data else None
        return {
            "cover": first_url(f"/grids/game/{sgdb_game_id}",
                               {"dimensions": "600x900", "types": "static"}),
            "hero": first_url(f"/heroes/game/{sgdb_game_id}", {"types": "static"}),
            "logo": first_url(f"/logos/game/{sgdb_game_id}", {"types": "static"}),
            "icon": first_url(f"/icons/game/{sgdb_game_id}"),
        }
