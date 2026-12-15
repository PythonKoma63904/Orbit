"""IGDB (via Twitch) metadata source."""
from __future__ import annotations

import logging
import re
import threading
import time
from datetime import datetime, timezone

import requests

logger = logging.getLogger(__name__)

TOKEN_URL = "https://id.twitch.tv/oauth2/token"
API_URL = "https://api.igdb.com/v4"

GAME_FIELDS = (
    "fields name, game_type, summary, first_release_date, total_rating, aggregated_rating,"
    " genres.name, themes.name, keywords.name, game_modes, multiplayer_modes.lancoop,"
    " multiplayer_modes.onlinecoop, multiplayer_modes.onlinemax,"
    " multiplayer_modes.onlinecoopmax, multiplayer_modes.offlinemax,"
    " multiplayer_modes.offlinecoopmax,"
    " multiplayer_modes.offlinecoop, multiplayer_modes.campaigncoop,"
    " multiplayer_modes.splitscreen,"
    " involved_companies.company.name, involved_companies.developer,"
    " involved_companies.publisher, cover.image_id, screenshots.image_id,"
    " artworks.image_id, videos.video_id, franchises.name, collection.name,"
    " dlcs.name, dlcs.cover.image_id, expansions.name, expansions.cover.image_id;"
)


class IGDBError(Exception):
    pass


class IGDBAuthError(Exception):
    """Twitch refused the Client ID / Secret (400, 401 or 403 from the token
    endpoint). Deliberately NOT an IGDBError: `time_to_beat` and the external-id
    bridge fail soft on that one, and a rejection swallowed there would let the
    job carry on to the next call and the one after without ever saying why."""


def _quote(value) -> str:
    """A value safe inside an APIcalypse string literal. IGDB reads a backslash
    as an escape, so a title that ended in one swallowed the closing quote: an
    unterminated string, HTTP 400, and a job the next scan queued again — for
    ever. Neither character can be part of anything worth searching for."""
    text = str(value or "").replace('"', "").replace("\\", " ")
    return re.sub(r"\s+", " ", text).strip()


def image_url(image_id: str, size: str) -> str:
    return f"https://images.igdb.com/igdb/image/upload/t_{size}/{image_id}.jpg"


# IGDB game_type ids that are NOT standalone games — DLC/add-ons (1), expansions
# that need a base game (2), bundles (3), mods (5), episodes (6), seasons (7),
# packs (13), updates (14). Dropped from a "rest of the series" list so it reads
# as real games to go buy, not add-ons/cosmetics. (game_type replaced the old
# `category` field; on this API the legacy `category` comes back null.)
DROP_GAME_TYPES = {1, 2, 3, 5, 6, 7, 13, 14}

# Preferred storefronts by IGDB external_game_source: Steam(1) > GOG(5) > Epic(26).
_STORE_SOURCES = (1, 5, 26)


def best_store_url(externals: list[dict]) -> str | None:
    """The buy link for a game from IGDB external_games (None if no known store)."""
    by_src = {}
    for e in externals or []:
        s = e.get("external_game_source")
        if s in _STORE_SOURCES and s not in by_src:
            by_src[s] = e
    for s in _STORE_SOURCES:
        e = by_src.get(s)
        if not e:
            continue
        if e.get("url"):
            return e["url"]
        if s == 1 and e.get("uid"):
            return f"https://store.steampowered.com/app/{e['uid']}/"
    return None


def _norm_title(s: str) -> str:
    """Lowercase, strip punctuation/®™ to spaces, collapse — for loose name match."""
    return re.sub(r"[^a-z0-9]+", " ", (s or "").lower()).strip()


def standalone_members(rows: list[dict], *, name: str = "",
                       primary_ids: frozenset = frozenset()) -> list[dict]:
    """Normalise IGDB game rows into series members: drop DLC/bundles/packs via
    game_type, de-dupe by name, keep only the display fields. Input is assumed
    already release-sorted (the query sorts); order is preserved.

    When `name` (the collection's display name) is given, also drop entries that
    aren't really part of this series — kept only if the game's title contains the
    collection name OR this franchise/collection is the game's PRIMARY one
    (`primary_ids`, checked against the singular `franchise`/`collection` fields).
    This removes loose tie-ins (e.g. 'Zen Pinball World', tagged into 14 franchises
    incl. South Park) while keeping differently-named entries whose primary
    franchise is this one (e.g. 'Lara Croft GO' in Tomb Raider)."""
    want = _norm_title(name)
    out, seen = [], set()
    for g in rows:
        if g.get("game_type") in DROP_GAME_TYPES:
            continue
        gname = g.get("name")
        key = (gname or "").strip().lower()
        if not gname or key in seen:
            continue
        if want:
            on_series = (want in _norm_title(gname)
                         or g.get("franchise") in primary_ids
                         or g.get("collection") in primary_ids)
            if not on_series:
                continue
        seen.add(key)
        ts = g.get("first_release_date")
        cover = (g.get("cover") or {}).get("image_id")
        # Steam appid (external_game_source 1) — lets the caller confirm the game
        # is actually buyable on Steam, not just present in IGDB's catalogue.
        steam = next((str(e["uid"]) for e in (g.get("external_games") or [])
                      if e.get("external_game_source") == 1 and e.get("uid")), None)
        out.append({
            "igdb_id": g["id"],
            "name": gname,
            "year": (datetime.fromtimestamp(ts, tz=timezone.utc).year
                     if ts else None),
            "cover_url": image_url(cover, "cover_big") if cover else None,
            # IGDB review volume — a notability proxy used to rank/trim big
            # franchises (a sprawling series like LOTR has dozens of obscure
            # entries; the notable games carry the rating counts).
            "rating_count": g.get("total_rating_count") or 0,
            "steam_appid": steam,
            "store_url": best_store_url(g.get("external_games")),
        })
    return out


def derive_multiplayer(game_modes: list[int], multiplayer_modes: list[dict]) -> str:
    SINGLE, MULTI, COOP, SPLITSCREEN, MMO, BATTLE_ROYALE = 1, 2, 3, 4, 5, 6
    lan = any(m.get("lancoop") for m in multiplayer_modes)
    online = (any(m.get("onlinecoop") or (m.get("onlinemax") or 0) > 1
                  for m in multiplayer_modes)
              or bool({MULTI, MMO, BATTLE_ROYALE} & set(game_modes)))
    if lan and online:
        return "lan_online"
    if lan:
        return "lan"
    if online:
        return "online"
    if game_modes and set(game_modes) <= {SINGLE, SPLITSCREEN}:
        return "none"
    return "unknown"


def derive_coop(game_modes: list[int], multiplayer_modes: list[dict]) -> int:
    """1 when IGDB says the game is played WITH someone: a Co-operative or Split
    screen game mode, or a multiplayer-mode row that flags LAN / online /
    couch / campaign co-op or split screen. 0 otherwise — including "IGDB says
    nothing", on purpose: a thin entry is missed rather than re-asked at every
    launch. `derive_multiplayer` cannot answer this: its "online" is any
    multiplayer at all, which is Apex, Counter-Strike and Skirmish Arena too."""
    COOP, SPLITSCREEN = 3, 4
    if {COOP, SPLITSCREEN} & set(game_modes):
        return 1
    flags = ("lancoop", "onlinecoop", "offlinecoop", "campaigncoop", "splitscreen")
    return int(any(m.get(f) for m in multiplayer_modes for f in flags))


def derive_players(game_modes: list[int], multiplayer_modes: list[dict]) -> dict:
    """How many can play, from the same rows `derive_coop` reads (migration 0036).

    `multiplayer_modes` is one row per PLATFORM, so each number is the biggest
    any row gives. Online counts `onlinemax` and `onlinecoopmax`, local counts
    `offlinemax` and `offlinecoopmax`. A "max" under 2 is no number at all (None):
    one player is not a party, and 0 is how IGDB says "nobody filled this in".

    `same_screen` is "two or more can play on ONE screen" — the sofa row's
    question: the Split screen game mode (4), a row flagging split-screen or
    couch co-op, or a local maximum of 2+ (local versus counts: Skirmish Arena on one
    TV is four people on one sofa). Online co-op alone is not one screen."""
    SPLITSCREEN = 4

    def most(*fields):
        n = max((int(m.get(f) or 0) for m in multiplayer_modes for f in fields),
                default=0)
        return n if n >= 2 else None

    online = most("onlinemax", "onlinecoopmax")
    local = most("offlinemax", "offlinecoopmax")
    same = (SPLITSCREEN in set(game_modes) or local is not None
            or any(m.get("splitscreen") or m.get("offlinecoop")
                   for m in multiplayer_modes))
    return {"players_online": online, "players_local": local,
            "same_screen": int(same)}


def parse_game(g: dict) -> dict:
    companies = g.get("involved_companies") or []
    developer = next((c["company"]["name"] for c in companies
                      if c.get("developer")), None)
    publisher = next((c["company"]["name"] for c in companies
                      if c.get("publisher")), None)
    release = None
    if g.get("first_release_date"):
        release = datetime.fromtimestamp(
            g["first_release_date"], tz=timezone.utc).date().isoformat()
    franchises = [{"id": f["id"], "name": f["name"], "kind": "franchise"}
                  for f in g.get("franchises") or []]
    coll = g.get("collection")
    if coll:
        franchises.append({"id": coll["id"], "name": coll["name"],
                           "kind": "collection"})
    dlcs = []
    for d in (g.get("dlcs") or []) + (g.get("expansions") or []):
        cover_id = (d.get("cover") or {}).get("image_id")
        dlcs.append({"igdb_id": d["id"], "name": d.get("name"),
                     "cover_url": image_url(cover_id, "cover_big")
                     if cover_id else None})
    return {
        "igdb_id": g["id"],
        "title": g.get("name"),
        # 0 main game, 1 DLC, 2 expansion, 3 bundle ... (DROP_GAME_TYPES below).
        # Not a column: the matcher reads it to tell a game from its add-ons.
        "game_type": g.get("game_type"),
        "summary": g.get("summary"),
        "genres": [x["name"] for x in g.get("genres") or []],
        "themes": [x["name"] for x in g.get("themes") or []],
        # granular gameplay descriptors (roguelike, tower defense, bullet hell…)
        "keywords": [x["name"] for x in g.get("keywords") or []],
        "developer": developer,
        "publisher": publisher,
        "release_date": release,
        "rating": g.get("total_rating"),
        "critics_rating": g.get("aggregated_rating"),
        "multiplayer": derive_multiplayer(g.get("game_modes") or [],
                                          g.get("multiplayer_modes") or []),
        "coop": derive_coop(g.get("game_modes") or [],
                            g.get("multiplayer_modes") or []),
        # players_online / players_local / same_screen (0036). Never
        # `players_typed`: that one is the user's, and no fetch carries it.
        **derive_players(g.get("game_modes") or [],
                         g.get("multiplayer_modes") or []),
        "videos": [v["video_id"] for v in g.get("videos") or []],
        "franchises": franchises,
        "dlcs": dlcs,
        "cover_image_id": (g.get("cover") or {}).get("image_id"),
        "screenshot_ids": [s["image_id"] for s in g.get("screenshots") or []],
        "artwork_ids": [a["image_id"] for a in g.get("artworks") or []],
    }


# Twitch answers a wrong Client ID with 400 ("invalid client") and a wrong
# secret with 403 ("invalid client secret"); 401 is the same verdict from a
# proxy or a revoked app. A 5xx or a timeout is NOT in this list: that is
# Twitch having a bad moment, and nothing about the keys was decided.
_KEY_VERDICTS = (400, 401, 403)
REJECTED_FOR = 3600          # a verdict is forgotten after an hour
IGDB_GAP = 0.26              # IGDB allows 4 requests a second per Client ID
RATE_LIMIT_TRIES = 4         # a 429 is retried this many times, then it is an error


class TwitchAuth:
    """The Twitch app credentials, their access token — and the pace.

    One of these lives for the whole process per credential pair (server.py
    keys it on the pair), which is exactly the lifetime of IGDB's quota: 4
    requests a second PER CLIENT ID, however many jobs and page views share it.
    So the token, the "these keys were refused" verdict and the shared
    next-request slot are all kept here rather than on the throw-away
    `IGDBClient` the factory builds per job.
    """

    def __init__(self, client_id: str, client_secret: str, post=requests.post,
                 now=time.monotonic, sleep=time.sleep, min_gap: float = IGDB_GAP):
        self.client_id = client_id
        self._secret = client_secret
        self._post = post
        self._now = now
        self._sleep = sleep
        self._gap = min_gap
        self._token: str | None = None
        self._expires_at = 0.0
        self._next_slot = 0.0
        self._slot_lock = threading.Lock()
        self._rejected_until = 0.0

    @property
    def rejected(self) -> bool:
        """Twitch refused these keys, recently. Settings says so instead of a
        queue that silently retries a hundred games against a dead login."""
        return self._now() < self._rejected_until

    def token(self) -> str:
        if self._token and self._now() < self._expires_at:
            return self._token
        if self.rejected:
            # Decided once; do not ask Twitch again for every game in the queue.
            raise IGDBAuthError("IGDB didn't accept the Client ID and secret saved in Settings.")
        # The credentials go in the form BODY — Twitch's documented form. In
        # the URL's query string the secret was part of every error `requests`
        # writes ("400 Client Error … for url: …&client_secret=…"), and that
        # reached app.log once per queued game and the Settings fetch queue
        # (audit RT-05; tests/test_secrets_stay_out_of_logs.py).
        res = self._post(TOKEN_URL, data={
            "client_id": self.client_id, "client_secret": self._secret,
            "grant_type": "client_credentials"}, timeout=15)
        if res.status_code in _KEY_VERDICTS:
            self._rejected_until = self._now() + REJECTED_FOR
            logger.warning("Twitch rejected the IGDB keys (HTTP %s) - the "
                           "metadata queue stops asking until they are changed",
                           res.status_code)
            raise IGDBAuthError("IGDB didn't accept the Client ID and secret saved in Settings.")
        res.raise_for_status()
        data = res.json()
        self._token = data["access_token"]
        self._expires_at = self._now() + data.get("expires_in", 3600) - 60
        return self._token

    def wait_turn(self) -> None:
        """Block until this request's slot: one every `min_gap` seconds, shared
        by every thread that holds this object. The first request goes at once."""
        with self._slot_lock:
            now = self._now()
            at = max(now, self._next_slot)
            self._next_slot = at + self._gap
        if at > now:
            self._sleep(at - now)

    def back_off(self, seconds: float) -> None:
        """A 429: nobody sharing these credentials asks again for `seconds`."""
        with self._slot_lock:
            self._next_slot = max(self._next_slot, self._now() + seconds)


def _retry_after(res, default: float) -> float:
    try:
        return min(max(float((getattr(res, "headers", None) or {})["Retry-After"]),
                       0.0), 30.0)
    except (KeyError, TypeError, ValueError):
        return default


class IGDBClient:
    def __init__(self, auth: TwitchAuth, post=requests.post):
        self._auth = auth
        self._post = post

    @property
    def keys_rejected(self) -> bool:
        return self._auth.rejected

    def _query(self, endpoint: str, body: str) -> list[dict]:
        for attempt in range(RATE_LIMIT_TRIES):
            self._auth.wait_turn()
            res = self._post(f"{API_URL}/{endpoint}", data=body.encode(), headers={
                "Client-ID": self._auth.client_id,
                "Authorization": f"Bearer {self._auth.token()}",
                "Accept": "application/json"}, timeout=20)
            if res.status_code != 429:
                break
            if attempt == RATE_LIMIT_TRIES - 1:
                raise IGDBError(f"IGDB 429 for {endpoint}: rate limited, gave up "
                                f"after {RATE_LIMIT_TRIES} tries")
            # Obey Retry-After; without one, 1 s, 2 s, 4 s. The back-off is on
            # the shared credentials so the next job waits too.
            self._auth.back_off(_retry_after(res, float(1 << attempt)))
        if res.status_code == 400:
            raise IGDBError(f"IGDB 400 for {endpoint}: {res.text[:200]}")
        res.raise_for_status()
        return res.json()

    def search(self, name: str, limit: int = 10) -> list[dict]:
        return self._query(
            "games", f'search "{_quote(name)}"; {GAME_FIELDS} limit {limit};')

    def game_by_id(self, igdb_id: int) -> dict | None:
        rows = self._query("games", f"{GAME_FIELDS} where id = {igdb_id};")
        return rows[0] if rows else None

    def time_to_beat(self, igdb_id: int) -> dict:
        """Time-to-beat in SECONDS from IGDB's game_time_to_beats endpoint — a
        robust replacement for HowLongToBeat's now-dead scrape. Returns
        {main, extra, full}; IGDB exposes hastily/normally/completely, so `main` =
        normally, `full` = completely, and `extra` (main+extras) has no IGDB
        equivalent (None). Fail-soft: {} on any error."""
        try:
            rows = self._query(
                "game_time_to_beats",
                f"fields normally, hastily, completely;"
                f" where game_id = {int(igdb_id)}; limit 1;")
        except IGDBError:
            return {}
        if not rows:
            return {}
        r = rows[0]
        return {"main": r.get("normally") or None, "extra": None,
                "full": r.get("completely") or None}

    MEMBER_FIELDS = ("fields name, first_release_date, game_type, franchise,"
                     " franchises, collection, total_rating_count, cover.image_id,"
                     " external_games.external_game_source, external_games.uid,"
                     " external_games.url;")

    def _members(self, where: str, *, name: str = "",
                 primary_ids: frozenset = frozenset()) -> list[dict]:
        # sort by NOTABILITY and pull a big slice: a franchise like LEGO has 100+
        # entries, so a small/oldest-first limit would miss the recognisable modern
        # games. The caller curates (review-count floor) + orders for display.
        rows = self._query(
            "games",
            f"{self.MEMBER_FIELDS} {where} sort total_rating_count desc; limit 150;")
        return standalone_members(rows, name=name, primary_ids=primary_ids)

    def games_in_franchise(self, franchise_id: int, name: str = "") -> list[dict]:
        fid = int(franchise_id)
        return self._members(f"where franchises = ({fid});",
                             name=name, primary_ids=frozenset({fid}))

    def games_in_collection(self, collection_id: int, name: str = "") -> list[dict]:
        cid = int(collection_id)
        return self._members(f"where collection = ({cid});",
                             name=name, primary_ids=frozenset({cid}))

    # ---- studios (studios) -----------------------------

    def developers_for(self, game_ids) -> list[dict]:
        """Unique developer companies of the given IGDB games, in the order the
        games were given: [{"id", "name"}]. Seeds the followed-studios list."""
        ids = [int(i) for i in game_ids]
        if not ids:
            return []
        rows = self._query(
            "involved_companies",
            "fields company.id, company.name, developer, game;"
            f" where game = ({','.join(map(str, ids))}) & developer = true;"
            " limit 100;")
        # IGDB answers in its own order; the caller keeps only the first few, so
        # rank by the order ASKED (the most-played game first) or the cut drops
        # the studio of the favourite as readily as the tenth.
        rank = {gid: n for n, gid in enumerate(ids)}
        rows = sorted(rows, key=lambda r: rank.get(r.get("game"), len(ids)))
        out, seen = [], set()
        for r in rows:
            c = r.get("company") or {}
            if c.get("id") and c["id"] not in seen and c.get("name"):
                seen.add(c["id"])
                out.append({"id": c["id"], "name": c["name"]})
        return out

    def upcoming_by_companies(self, company_ids, *, now_ts) -> list[dict]:
        """Future releases from the followed studios, soonest first:
        [{"name", "date", "cover_url", "company", "igdb_id"}]."""
        ids = [int(i) for i in company_ids]
        if not ids:
            return []
        rows = self._query(
            "games",
            "fields name, first_release_date, cover.image_id,"
            " involved_companies.company.id, involved_companies.company.name;"
            f" where involved_companies.company = ({','.join(map(str, ids))})"
            f" & first_release_date > {int(now_ts)};"
            " sort first_release_date asc; limit 30;")
        out = []
        for r in rows:
            ts = r.get("first_release_date")
            if not ts:
                continue
            comp = ""
            for ic in r.get("involved_companies") or []:
                c = ic.get("company") or {}
                if c.get("id") in ids and c.get("name"):
                    comp = c["name"]
                    break
            cover = (r.get("cover") or {}).get("image_id")
            out.append({
                "igdb_id": r["id"], "name": r.get("name"),
                "date": datetime.fromtimestamp(
                    ts, tz=timezone.utc).date().isoformat(),
                "cover_url": image_url(cover, "cover_big") if cover else None,
                "company": comp})
        return out

    def games_by_company(self, company_id: int) -> list[dict]:
        """A studio's best-known games (the studio page):
        [{"igdb_id", "name", "year", "cover_url", "rating"}]."""
        rows = self._query(
            "games",
            "fields name, first_release_date, cover.image_id, total_rating;"
            f" where involved_companies.company = ({int(company_id)});"
            " sort total_rating desc; limit 36;")
        out = []
        for r in rows:
            ts = r.get("first_release_date")
            cover = (r.get("cover") or {}).get("image_id")
            rating = r.get("total_rating")
            out.append({
                "igdb_id": r["id"], "name": r.get("name"),
                "year": (datetime.fromtimestamp(ts, tz=timezone.utc).year
                         if ts else None),
                "cover_url": image_url(cover, "cover_big") if cover else None,
                "rating": round(rating) if rating is not None else None})
        return out

    def company_by_name(self, name: str):
        """Company id for a display name (game-page developer link).
        NOTE: `search` on the companies endpoint empty-succeeds on the live
        API (verified 2026-07-07) — a `where name ~` filter is what works:
        `~ "x"` is a case-insensitive exact match, `~ *"x"*` contains."""
        safe = _quote(name)
        if not safe:
            return None
        rows = self._query("companies",
                           f'fields name; where name ~ "{safe}"; limit 5;')
        if not rows:
            rows = self._query(
                "companies", f'fields name; where name ~ *"{safe}"*; limit 5;')
        want = safe.casefold()
        for r in rows:
            if (r.get("name") or "").strip().casefold() == want:
                return r["id"]
        return rows[0]["id"] if rows else None

    def game_id_by_steam_appid(self, appid: str) -> int | None:
        return self._game_id_by_external(appid, 1)  # Steam source = 1

    def game_id_by_gog_id(self, gog_id: str) -> int | None:
        return self._game_id_by_external(gog_id, 5)  # GOG source = 5

    def steam_appid_by_game_id(self, game_id: int) -> str | None:
        """Reverse of game_id_by_steam_appid: the Steam appid for an IGDB game,
        used to look up controller support for non-Steam library entries."""
        row = self._external_games_row(
            f"fields uid; where game = {int(game_id)}", 1)
        return row["uid"] if row else None

    def _game_id_by_external(self, uid: str, source: int) -> int | None:
        """The IGDB game a store id belongs to.

        One Steam appid is listed under several IGDB records — the game, a
        bundle that contains it, an expansion — and this used to take `limit 1`
        of them, unsorted: one Steam game bridged to a bundle that contains it, and
        another to an expansion. Ask for
        a handful with their `game_type`, and take a real game over an add-on
        (then the oldest record, which is the base game).
        """
        rows = self._external_games_rows(
            f'fields game, game.game_type; where uid = "{_quote(uid)}"',
            source, limit=10)
        best = None
        for row in rows:
            g = row.get("game")
            gid, gtype = ((g.get("id"), g.get("game_type")) if isinstance(g, dict)
                          else (g, None))
            if not gid:
                continue
            key = (gtype in DROP_GAME_TYPES, gid)
            if best is None or key < best[0]:
                best = (key, gid)
        return best[1] if best else None

    def _external_games_row(self, prefix: str, source: int) -> dict | None:
        rows = self._external_games_rows(prefix, source, limit=1)
        return rows[0] if rows else None

    def _external_games_rows(self, prefix: str, source: int,
                             limit: int) -> list[dict]:
        # The source field was renamed category -> external_game_source. The new
        # name goes FIRST, and an empty result falls through to the legacy name:
        # on the live API a `category` filter empty-succeeds (200 + []) instead
        # of erroring, so returning early on the first empty answer silently
        # killed every bridge (verified live 2026-07-02).
        for source_field in ("external_game_source", "category"):
            try:
                rows = self._query(
                    "external_games",
                    f"{prefix} & {source_field} = {source}; limit {limit};")
            except IGDBError:
                continue
            if rows:
                return rows
        return []
