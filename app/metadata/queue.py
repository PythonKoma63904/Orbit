"""Background metadata fetching: matching pipeline + worker thread."""
from __future__ import annotations

import collections
import logging
import queue
import threading
import time
from pathlib import Path
from typing import NamedTuple

import requests

from app import db, store_meta
from app.db import games_repo
from app.metadata import media_cache
from app.metadata.igdb import DROP_GAME_TYPES, IGDBAuthError, image_url, parse_game
from app.metadata.matcher import (best_match, search_title, similarity,
                                  spaced_title)

AUTO_THRESHOLD = 0.90
# Below this, the best candidate is not the game at all — write nothing.
MIN_SCORE = 0.72
# The best candidate must beat the runner-up by this much to be called `auto`.
# 0.03 is tight on purpose: it only catches near-ties, which is exactly the
# same-series case (Dark Souls II vs III differ by 0.0043 against "dark souls
# 3"), and leaves a clean single hit — score 1.0, runner-up far below — alone.
MIN_MARGIN = 0.03
logger = logging.getLogger(__name__)


def failure_text(exc: BaseException) -> str:
    """What the Settings fetch queue says about a job that failed.

    Never the exception's own text: that can quote the request's URL, and the
    Twitch secret rode in one straight into this list (audit RT-05). Only a
    refusal of the user's keys is certain enough to name; everything else says what
    happened, not why — the traceback is in app.log."""
    if isinstance(exc, IGDBAuthError):
        return str(exc)                       # orbit's own words, no secret
    if isinstance(exc, requests.Timeout):
        return "The game-info servers took too long to answer."
    if isinstance(exc, requests.ConnectionError):
        return "Couldn't reach the game-info servers."
    if isinstance(exc, requests.HTTPError) and exc.response is not None:
        return (f"The game-info servers answered with an error "
                f"(HTTP {exc.response.status_code}).")
    return "Something went wrong fetching this game — orbit's log has the details."


class Match(NamedTuple):
    igdb_id: int | None
    score: float
    runner_up: float
    status: str | None      # "auto" | "needs_review" | None (nothing clears the floor)


def choose_match(title: str, results: list[dict]) -> Match:
    """Pick one IGDB search result for a library title, and say how sure.

    `results` are IGDB `games` rows (`id`, `name`, `game_type`). Three things
    this decides that `best_match` cannot:

    * a candidate whose `game_type` is an add-on (DLC, expansion, bundle, pack,
      season...) is DEMOTED, not removed. The search returns add-ons next to
      the game, and the one whose name normalises the same used to win on list
      order — 'Sky Quest' became a bundle, 'Grid Racer' a bundle, 'Farm Town'
      a season-pass DLC. An add-on whose own exact name is the title still
      wins ("Celeste: Summit Pack").
    * A floor, because `best_match` ranks but never rejects: with the right game
      simply absent from IGDB's results, 'Mine Crawl' scored 0.676 against 'Mundane Dun'
      and 'Card Stack' 0.809 against 'Balloon World' — and the art, summary and
      genres were written anyway. Below the floor nothing is written; a game
      with no cover is recoverable, a game wearing another game's cover looks
      like data.
    * A MARGIN, because a high score is not confidence — see `best_match`. A
      near-tie is "one of these four", so it gets the needs_review chip rather
      than being silently stamped `auto`.

    An EXACT normalized match is exempt from the margin, and that exemption is
    the whole difference between a fix and a regression: "Dark Souls III"
    matches its own catalogue entry at 1.0 while sitting only 0.0143 clear of
    "Dark Souls II", so a bare margin rule demotes a perfect hit. An identity is
    not a near-tie. But an identity shared by TWO different games is not an
    identity either: "Doom" and "Doom", "Prey" and "Prey" both score 1.0, and
    calling the one IGDB happened to list first `auto` is a coin flip with a
    confident label. Exact AND alone is what is exempt.
    """
    candidates = [(r["id"], r.get("name") or "") for r in results]
    demote = {r["id"] for r in results if r.get("game_type") in DROP_GAME_TYPES}
    igdb_id, score, runner_up = best_match(title, candidates, demote=demote)
    if igdb_id is None or score < MIN_SCORE:
        return Match(igdb_id, score, runner_up, None)
    clear = (score >= 1.0 and runner_up < 1.0) or (score - runner_up) >= MIN_MARGIN
    return Match(igdb_id, score, runner_up,
                 "auto" if score >= AUTO_THRESHOLD and clear else "needs_review")


def _bridge_is_implausible(title: str, igdb_name: str) -> bool:
    """Does the game an id bridge landed on look NOTHING like the library title?

    The Steam/GOG bridge is an exact id, so it is trusted — but it was trusted
    blind: it stamped `auto` without ever looking at the name it had bridged to,
    and an appid that IGDB lists under an expansion produced a confident match
    wearing the expansion's art. Below the same floor the fuzzy search uses, the
    bridge is demoted to a review (the job still saves what it found)."""
    return max(similarity(title, igdb_name),
               similarity(search_title(title), igdb_name)) < MIN_SCORE


def process_game(conn, data_dir: Path, game: dict, igdb, sgdb,
                 media=media_cache.download_media,
                 forced_igdb_id: int | None = None,
                 controller_fetch=store_meta.fetch_controller_support,
                 on_stage=lambda s: None) -> dict:
    """Match one game and persist metadata + artwork.

    A re-fetch reuses what's already on the row so it only pulls what's missing:
    an already-matched game (confirmed/auto) keeps its IGDB id (no re-search or
    appid bridge), its stored SGDB id is reused (no re-lookup), and controller
    support already on the row isn't re-fetched. Facts (game_by_id) and any
    missing art are still refreshed. apply_metadata still honours user locks."""
    on_stage("matching")
    report = {"source": [], "outcome": "unmatched", "art": {},
              "paths": {}, "genres": 0, "screens": 0}
    igdb_id = forced_igdb_id
    status = "confirmed" if forced_igdb_id else None
    reused = False
    bridged = False
    if forced_igdb_id:
        # "Fix match — wrong game?": everything cached about the OLD match has
        # to go, or the corrected game keeps the wrong cover/hero/screenshots
        # (the art step reuses the stored SGDB id and any file already on
        # disk, so only the text facts ever changed) — and the wrong game's
        # time-to-beat and controller level, which are only ever fetched when
        # the column is empty. What the user pinned by hand stays.
        media_cache.forget_game_art(data_dir, game["id"])
        emptied = games_repo.forget_old_match(conn, game["id"])
        game = {**game, **dict.fromkeys(emptied), "sgdb_id": None}
    if (igdb_id is None and game.get("igdb_id")
            and game.get("match_status") in ("confirmed", "auto")):
        # trusted prior match → reuse it, skip every matching network call
        igdb_id = game["igdb_id"]
        status = game["match_status"]
        reused = True
    if igdb_id is None and game["provider_game_id"]:
        # exact id bridges where the provider id matches an IGDB external uid
        if game["provider"] == "steam":
            igdb_id = igdb.game_id_by_steam_appid(game["provider_game_id"])
        elif game["provider"] == "gog":
            igdb_id = igdb.game_id_by_gog_id(game["provider_game_id"])
        if igdb_id:
            status = "auto"
            bridged = True
    if igdb_id is None:
        # search with a CLEANED query (drop ™/®, edition/variant suffixes) so a
        # store-decorated name like "Overwatch®" or "Hollow Knight Public Test Server"
        # still returns the right catalogue hit; score against the raw title below.
        query = search_title(game["title"])
        results = igdb.search(query)
        match = choose_match(game["title"], results)
        if match.status is None:
            # A folder named "MorningTideSaga" is searched as one unbroken word
            # and finds nothing. Ask once more for the words it spells — only
            # when there is something to split and the first answer was empty
            # handed, so a title that matches costs exactly one request.
            spaced = spaced_title(query)
            if spaced != query:
                more = igdb.search(spaced)
                seen = {r["id"] for r in results}
                results = results + [r for r in more if r["id"] not in seen]
                match = choose_match(game["title"], results)
        if match.status is None:
            if game.get("igdb_id"):
                # A row that is already showing a guess (cover, summary,
                # time-to-beat) may not now claim to know nothing: a "Sky Quest" row
                # wore Sky Quest II while its status said `unmatched`. The
                # guess is usually right; it stays, labelled for review.
                games_repo.set_match_status(conn, game["id"], "needs_review")
                report["outcome"] = "review"
            else:
                games_repo.set_match_status(conn, game["id"], "unmatched")
            return report
        igdb_id, status = match.igdb_id, match.status

    report["source"].append("IGDB")
    on_stage("details")
    raw = igdb.game_by_id(igdb_id)
    if raw is None:
        games_repo.set_match_status(conn, game["id"], "unmatched")
        report["outcome"] = "unmatched"
        return report
    meta = parse_game(raw)
    if bridged and meta.get("title") and _bridge_is_implausible(
            game["title"], meta["title"]):
        status = "needs_review"
    report["outcome"] = ("reused" if reused
                         else "matched" if status in ("auto", "confirmed")
                         else "review")

    # A match the user picked by hand also fixes the name — an
    # automatic match never does, and a title the user typed is locked.
    if forced_igdb_id and meta.get("title"):
        if "title" not in games_repo.locked_set(conn, game["id"]):
            games_repo.rename_to_match(conn, game["id"], meta["title"])
            report["renamed"] = meta["title"]

    # controller support: only fetched when the row doesn't already have it
    # (it rarely changes; the dedicated fast backfill forces it). A Steam game
    # has its appid directly; other providers bridge via IGDB external_games.
    if not game.get("controller_support"):
        steam_appid = (game["provider_game_id"] if game["provider"] == "steam"
                       else igdb.steam_appid_by_game_id(igdb_id))
        if steam_appid:
            cs = controller_fetch(steam_appid)
            if cs is not None:
                meta["controller_support"] = cs

    # time-to-beat from IGDB (HowLongToBeat's scrape is dead) — fetch when missing
    if not game.get("hltb_main_secs"):
        tt = igdb.time_to_beat(igdb_id)
        if tt and any(tt.values()):
            games_repo.set_hltb(conn, game["id"], tt.get("main"),
                                tt.get("extra"), tt.get("full"))

    on_stage("artwork")
    if sgdb is None:
        # IGDB alone: its own cover/artwork/screenshots below are the art, and
        # an SGDB id found while a SteamGridDB key was set stays on the row.
        assets = {}
    else:
        sgdb_id = _find_sgdb_id(sgdb, game, meta.get("title") or game["title"])
        if sgdb_id:
            report["source"].append("SteamGridDB")
        assets = sgdb.assets(sgdb_id) if sgdb_id else {}
        meta["sgdb_id"] = sgdb_id

    # IGDB fallbacks where SGDB has nothing
    if not assets.get("cover") and meta["cover_image_id"]:
        assets["cover"] = image_url(meta["cover_image_id"], "cover_big_2x")
    if not assets.get("hero"):
        art = meta["artwork_ids"] or meta["screenshot_ids"]
        if art:
            assets["hero"] = image_url(art[0], "1080p")
    shots = [image_url(s, "screenshot_big") for s in meta["screenshot_ids"]]

    files = media(data_dir, game["id"], assets, shots)
    on_stage("saving")
    games_repo.apply_metadata(conn, game["id"], meta, files, status)
    report["art"] = files.get("art_status", {})
    report["paths"] = {k: v for k, v in (
        ("cover", files.get("cover_path")), ("hero", files.get("background_path")),
        ("logo", files.get("logo_path"))) if v}
    report["genres"] = len(meta.get("genres") or [])
    report["screens"] = len(files.get("screenshots") or [])
    return report


def _find_sgdb_id(sgdb, game: dict, name: str):
    """The game's SteamGridDB id: the stored one, else by Steam/GOG id, else
    the first hit of a name search."""
    sgdb_id = game.get("sgdb_id")   # reuse a stored id → skip the SGDB lookup
    if sgdb_id is None and game["provider_game_id"]:
        if game["provider"] == "steam":
            sgdb_id = sgdb.game_id_by_steam_appid(game["provider_game_id"])
        elif game["provider"] == "gog":
            sgdb_id = sgdb.game_id_by_gog_id(game["provider_game_id"])
    if sgdb_id is None:
        hits = sgdb.search(name)
        sgdb_id = hits[0][0] if hits else None
    return sgdb_id


def process_art_only(conn, data_dir: Path, game: dict, sgdb,
                     media=media_cache.download_media,
                     on_stage=lambda s: None) -> dict:
    """SteamGridDB without IGDB: fetch the art it can find, and nothing else.

    No IGDB means no match, so the game stays `unmatched` and every automatic
    pass queues it again — which is why a game that already has its SGDB id
    and a cover is left alone without a single request (outcome `art_kept`).
    A game SteamGridDB can't find is `no_art`, which the worker counts as a
    strike, so a hopeless title is benched like a failed match."""
    report = {"source": [], "outcome": "no_art", "art": {}, "paths": {},
              "genres": 0, "screens": 0}
    if game.get("sgdb_id") and game.get("cover_path"):
        report["outcome"] = "art_kept"
        return report
    on_stage("artwork")
    sgdb_id = _find_sgdb_id(sgdb, game, game["title"])
    if not sgdb_id:
        return report
    report["source"].append("SteamGridDB")
    files = media(data_dir, game["id"], sgdb.assets(sgdb_id), [])
    on_stage("saving")
    games_repo.apply_metadata(conn, game["id"], {"sgdb_id": sgdb_id}, files,
                              game.get("match_status"))
    report["outcome"] = "art"
    report["art"] = files.get("art_status", {})
    report["paths"] = {k: v for k, v in (
        ("cover", files.get("cover_path")), ("hero", files.get("background_path")),
        ("logo", files.get("logo_path"))) if v}
    return report


class MetadataWorker:
    def __init__(self, db_path, data_dir, igdb_factory, sgdb_factory,
                 media=media_cache.download_media, min_interval=0.30,
                 controller_fetch=store_meta.fetch_controller_support):
        self._db_path = db_path
        self._data_dir = Path(data_dir)
        self._igdb_factory = igdb_factory
        self._sgdb_factory = sgdb_factory
        self._media = media
        self._controller_fetch = controller_fetch
        self._min_interval = min_interval
        self._jobs: queue.Queue = queue.Queue()
        self._lock = threading.Lock()
        self._stats = {"pending": 0, "done": 0, "errors": 0, "current": None}
        # Per-game visibility for the Settings fetch queue (all under _lock):
        self._queued: list[tuple] = []   # ordered (gid, forced_igdb_id, mode) still waiting
        self._active: dict | None = None            # the job being processed now
        self._active_key: tuple | None = None
        # (gid, forced_igdb_id, mode) of every job waiting OR running, so asking
        # twice for the same thing is one job — see enqueue.
        self._wanted: set[tuple] = set()
        self._history: collections.deque = collections.deque(maxlen=40)  # recent finished
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        # start()/stop() and the thread's own exit decide under this lock, so
        # there is never a second worker and never a moment with none (RT-11)
        self._life = threading.Lock()

    def enqueue(self, game_ids, forced_igdb_id=None, mode="full") -> None:
        """Queue a fetch per game. The same job asked for twice is queued once:
        the scan scheduler queues every NEW game twice (`enqueue(new_ids)`, then
        `enqueue_unmatched()` right behind it), and each copy was a complete IGDB
        + SteamGridDB fetch. The key includes the forced id and the mode, so the user's
        Fix match is never swallowed by an ordinary refresh already waiting."""
        with self._lock:
            for gid in game_ids:
                key = (gid, forced_igdb_id, mode)
                if key in self._wanted:
                    continue
                self._wanted.add(key)
                self._jobs.put(key)
                self._stats["pending"] += 1
                self._queued.append(key)

    def discard_queued(self) -> int:
        """Throw away everything still waiting; returns how many. Used before a
        library import: those jobs name game ids that will belong to different
        games after the swap."""
        dropped = 0
        with self._lock:
            while True:
                try:
                    self._jobs.get_nowait()
                except queue.Empty:
                    break
                dropped += 1
            self._queued.clear()
            self._stats["pending"] = 0
            self._wanted = {self._active_key} if self._active_key else set()
        return dropped

    def enqueue_unmatched(self, respect_strikes: bool = False) -> int:
        """Queue every still-unmatched/needs-review game. The background scheduler
        passes respect_strikes=True so benched games (>= STRIKE_LIMIT failed
        auto-attempts) are skipped — that's what stops the same hopeless titles
        being re-fetched on every launch. Manual callers leave it False (bypass:
        a user-pressed Scan/Fetch still attempts benched games)."""
        sql = ("SELECT id FROM games WHERE match_status IN"
               " ('unmatched', 'needs_review') AND hidden = 0")
        params: tuple = ()
        if respect_strikes:
            sql += " AND match_strikes < ?"
            params = (games_repo.STRIKE_LIMIT,)
        conn = db.connect(self._db_path)
        try:
            rows = conn.execute(sql, params).fetchall()
        finally:
            conn.close()
        ids = [r["id"] for r in rows]
        self.enqueue(ids)
        return len(ids)

    def enqueue_all(self) -> int:
        """Re-fetch every visible game — used by 'Refresh all game info' so newly
        added metadata fields (e.g. keywords) backfill onto already-matched games."""
        conn = db.connect(self._db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM games WHERE hidden = 0").fetchall()
        finally:
            conn.close()
        ids = [r["id"] for r in rows]
        self.enqueue(ids)
        return len(ids)

    def enqueue_missing(self) -> int:
        """Queue only games still missing core info — never matched, or matched
        but lacking a cover or genres. Fully-populated games are skipped, so a
        routine refresh fills the gaps instead of re-pulling the whole library."""
        conn = db.connect(self._db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM games WHERE hidden = 0 AND ("
                " match_status IS NULL"
                " OR match_status IN ('unmatched', 'needs_review')"
                " OR cover_path IS NULL"
                " OR genres IS NULL)").fetchall()
        finally:
            conn.close()
        ids = [r["id"] for r in rows]
        self.enqueue(ids)
        return len(ids)

    def enqueue_controller_all(self) -> int:
        """Fast backfill: queue controller-only jobs for Steam games still
        missing a controller value. No IGDB/SGDB/media — just one cached Steam
        call each, so it's far quicker than a full 'fetch all'."""
        conn = db.connect(self._db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM games WHERE provider = 'steam' AND hidden = 0"
                " AND controller_support IS NULL").fetchall()
        finally:
            conn.close()
        ids = [r["id"] for r in rows]
        self.enqueue(ids, mode="controller")
        return len(ids)

    def enqueue_coop_missing(self) -> int:
        """Fill `coop` and the player numbers (0036) for matched games that
        have never been asked. One cheap IGDB read each; a game answered once
        is never queued again. `same_screen` is the 0036 marker: every game
        whose `coop` was answered before that migration is asked once more."""
        conn = db.connect(self._db_path)
        try:
            rows = conn.execute(
                "SELECT id FROM games WHERE hidden = 0"
                " AND (coop IS NULL OR same_screen IS NULL)"
                " AND igdb_id IS NOT NULL").fetchall()
        finally:
            conn.close()
        ids = [r["id"] for r in rows]
        self.enqueue(ids, mode="coop")
        return len(ids)

    def _keys_rejected(self) -> bool:
        """Has Twitch refused the CURRENT IGDB keys? Asked of the client the
        factory builds from today's settings, so pasting new keys clears the
        answer with nothing to reset. Bad keys used to cost a stack trace per job
        and a retry on every scan, with no word anywhere that the keys were the
        problem."""
        try:
            igdb = self._igdb_factory()
        except Exception:
            return False
        return bool(getattr(igdb, "keys_rejected", False))

    def status(self) -> dict:
        with self._lock:
            out = dict(self._stats)
        out["keys_rejected"] = self._keys_rejected()
        return out

    def queue_state(self, queued_limit: int = 80) -> dict:
        """Per-game view for the Settings fetch queue: the active job (with its
        stage), the games still waiting (id + mode), recent finished jobs, and the
        aggregate counts. Titles/art are looked up client-side from /api/games."""
        rejected = self._keys_rejected()
        with self._lock:
            return {
                "pending": self._stats["pending"],
                "done": self._stats["done"],
                "errors": self._stats["errors"],
                "keys_rejected": rejected,
                "active": dict(self._active) if self._active else None,
                "queued": [{"id": gid, "mode": mode}
                           for gid, _forced, mode in self._queued[:queued_limit]],
                "queued_total": len(self._queued),
                "history": list(self._history)[-30:][::-1],   # newest first
            }

    def _dequeue(self, key: tuple) -> None:
        """Drop this job from the waiting list (caller holds _lock). Exact and
        harmless when it is already gone, so it can be asked twice."""
        try:
            self._queued.remove(key)
        except ValueError:
            pass

    def _settle(self, key: tuple) -> None:
        """Take a finished job off the books (caller holds _lock): no longer
        wanted, no longer counted as pending. Only once per queued job — the key
        is what says the job was still on the books — so the loop's net below
        and `_run_one`'s own finally can both call it without counting twice."""
        if key in self._wanted:
            self._wanted.discard(key)
            self._stats["pending"] = max(0, self._stats["pending"] - 1)

    def _run_one(self, gid: int, forced_igdb_id, mode="full") -> bool:
        """Run one job. Returns True when it hit a rate-limited API, so the loop
        throttles after it; dropped jobs (no keys / missing game) return False
        and run back-to-back.

        Controller jobs used to return False on the grounds that the Steam call
        is "cached". The cache is per-appid, so on a backfill every appid is a
        MISS and the mode fires one `store.steampowered.com/api/appdetails`
        request per Steam game with nothing between them — measured at exactly
        1.0 request/game, 20 games in 0.12s of wall clock. Steam's storefront
        budget is ~200 requests per 5 minutes per IP, so on a 234-game library
        roughly the first 200 games filled and the rest silently stayed blank
        (`_safe` swallows the 429 and returns None, which isn't cached, so
        nothing recorded the failure) — and the IP block then broke the game
        page's Steam extras, store deals and price compare for minutes.
        It is a rate-limited API like any other.

        Nothing a job does may escape: the first lines run before the try on
        purpose (they cannot raise), and the database connection is opened
        INSIDE it. `db.connect` used to sit above the try and `_loop` had no
        handler, so one locked database or full disk killed the worker thread
        for the rest of the session — every later fetch queued and never ran.
        """
        hit_api = False
        errored = False
        err_msg = None
        title = None
        report = None
        started = time.time()
        key = (gid, forced_igdb_id, mode)
        with self._lock:
            # The job leaves the waiting list the moment it is picked up, before
            # anything that can raise: it used to be dequeued only after the
            # game was read, so a read that failed left a phantom "waiting" job
            # in the Settings panel for good.
            self._dequeue(key)
            self._active_key = key
            self._active = {"id": gid, "title": None, "mode": mode,
                            "stage": "starting", "started": time.time()}
        conn = None
        try:
            conn = db.connect(self._db_path)
            game = games_repo.get_game(conn, gid)
            title = game["title"] if game else None
            with self._lock:
                if self._active:
                    self._active["title"] = title
                self._stats["current"] = title

            def _stage(s):
                with self._lock:
                    if self._active:
                        self._active["stage"] = s

            if game is None:
                return False
            if mode == "controller":
                # lightweight: Steam appid → controller support only (no keys,
                # no IGDB/SGDB/media). Non-Steam games are skipped here.
                _stage("controller")
                appid = (game["provider_game_id"]
                         if game["provider"] == "steam" else None)
                cs = self._controller_fetch(appid) if appid else None
                if cs is not None:
                    games_repo.set_controller_auto(conn, gid, cs)
                report = {"source": ["Steam"], "outcome": "controller",
                          "art": {}, "paths": {}, "genres": 0, "screens": 0,
                          "controller": cs}
                # True = throttle after this one. Only when a request was
                # actually made: a non-Steam game asked nothing of anybody.
                return appid is not None
            if mode == "coop":
                # lightweight: one IGDB read for a matched game, nothing else
                # (no art, no SteamGridDB). The Backlog's Co-op mood reads
                # `coop`; the player chips and the sofa row read the numbers.
                _stage("coop")
                igdb = self._igdb_factory()
                if igdb is None or not game.get("igdb_id"):
                    return False
                raw = igdb.game_by_id(game["igdb_id"])
                parsed = parse_game(raw) if raw else None
                coop = parsed["coop"] if parsed else None
                if parsed:
                    games_repo.set_coop_auto(conn, gid, coop)
                    games_repo.set_players_auto(conn, gid, parsed)
                report = {"source": ["IGDB"], "outcome": "coop", "art": {},
                          "paths": {}, "genres": 0, "screens": 0, "coop": coop}
                return True
            # Each key works on its own: IGDB alone matches and fills the game
            # with IGDB's art, SteamGridDB alone fetches art. Both used to be
            # required, so one key on its own silently did nothing.
            igdb = self._igdb_factory()
            sgdb = self._sgdb_factory()
            if igdb is None and sgdb is None:
                return False  # keys not configured; dropped, re-queued on demand
            if igdb is None:
                report = process_art_only(conn, self._data_dir, game, sgdb,
                                          self._media, on_stage=_stage)
            else:
                report = process_game(conn, self._data_dir, game, igdb, sgdb,
                                      self._media, forced_igdb_id=forced_igdb_id,
                                      controller_fetch=self._controller_fetch,
                                      on_stage=_stage)
            hit_api = report["outcome"] != "art_kept"
            # Strike bookkeeping (full fetches only — controller/no-keys jobs and
            # exceptions return earlier, so a transient error never benches a game).
            if report["outcome"] in ("unmatched", "review", "no_art"):
                games_repo.add_match_strike(conn, gid)
            elif report["outcome"] in ("matched", "reused", "art"):
                games_repo.reset_match_strikes(conn, gid)
        except IGDBAuthError:
            # Twitch refused the keys. That is one fact about the user's Settings, not
            # a bug in this game's fetch: no stack trace, no strike, and no
            # throttle (nothing was asked of IGDB — the verdict is remembered
            # on the credentials), so the rest of the queue drains at once.
            errored = True
            err_msg = ("IGDB rejected your Client ID / Secret - "
                       "check them in Settings")
            logger.debug("metadata fetch for game %s skipped: %s", gid, err_msg)
            with self._lock:
                self._stats["errors"] += 1
        except Exception as exc:
            if isinstance(exc, IGDBAuthError):
                # a known state, not a crash: one line per game, no traceback
                logger.warning("metadata fetch for game %s: %s", gid, exc)
            else:
                logger.exception("metadata fetch failed for game %s", gid)
            errored = True
            err_msg = failure_text(exc)
            with self._lock:
                self._stats["errors"] += 1
            hit_api = True  # a partial IGDB call may have landed → stay polite
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    logger.exception("closing the metadata connection failed")
            with self._lock:
                self._settle(key)
                self._stats["done"] += 1
                self._stats["current"] = None
                self._history.append({
                    "id": gid, "title": title, "mode": mode,
                    "status": "error" if errored else "done",
                    "error": err_msg, "at": time.time(),
                    "took": round(time.time() - started, 1),
                    "report": report})
                self._active = None
                self._active_key = None
        return hit_api

    def _abandon(self, key: tuple, exc: Exception) -> None:
        """Put the books straight after a job escaped `_run_one` (it should
        never): neither running, nor waiting, nor wanted — and on the record as
        a failure, where the Settings panel can see it."""
        gid, _forced, mode = key
        with self._lock:
            self._dequeue(key)
            self._settle(key)
            if self._active_key == key:
                self._active = None
                self._active_key = None
                self._stats["current"] = None
            self._stats["errors"] += 1
            self._stats["done"] += 1
            self._history.append({
                "id": gid, "title": None, "mode": mode, "status": "error",
                "error": str(exc) or exc.__class__.__name__, "at": time.time(),
                "took": None, "report": None})

    def run_pending_for_tests(self) -> None:
        while not self._jobs.empty():
            gid, forced, mode = self._jobs.get_nowait()
            self._run_one(gid, forced, mode)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                gid, forced, mode = self._jobs.get(timeout=0.5)
            except queue.Empty:
                continue
            try:
                started = time.monotonic()
                hit_api = self._run_one(gid, forced, mode)
                if hit_api:   # only throttle jobs that actually hit IGDB/SGDB
                    elapsed = time.monotonic() - started
                    if elapsed < self._min_interval:
                        time.sleep(self._min_interval - elapsed)
            except Exception as exc:
                # `_run_one` answers for its own failures; this is the net under
                # it. A thread that dies here takes every later fetch with it and
                # says nothing — so the one thing that must not happen is an
                # escape from this loop. And an escape must not leave the job
                # "wanted" either: that would drop the same request, silently,
                # for the rest of the session.
                logger.exception("the metadata worker loop caught an escape "
                                 "while running game %s", gid)
                self._abandon((gid, forced, mode), exc)

    def start(self) -> None:
        """One worker thread, ever. A thread that is still finishing the job a
        stop() left it with IS the worker: it is un-stopped, never joined by a
        second one. The old start() made a new thread whenever stop() had
        given up waiting — and cleared the stop flag both of them read, so the
        old one never left: two workers, double the request rate, and an old
        library's job free to write into a just-restored one (audit RT-11)."""
        with self._life:
            self._stop.clear()
            if self._thread is not None and self._thread.is_alive():
                return
            self._thread = threading.Thread(target=self._run, daemon=True,
                                            name="metadata-worker")
            self._thread.start()

    def _run(self) -> None:
        """The thread: `_loop` until stopped — unless start() un-stopped it in
        the moment between `_loop` returning and the thread leaving, which is
        decided under the same lock start() takes."""
        while True:
            self._loop()
            with self._life:
                if self._stop.is_set():
                    if self._thread is threading.current_thread():
                        self._thread = None
                    return

    def stop(self, timeout: float = 5.0) -> bool:
        """Ask the worker to stop and wait up to `timeout` for the job in
        flight. True means no worker is left — nothing runs, and nothing will
        until start(). False means one is still finishing a job; it leaves by
        itself afterwards, and the caller must not assume the library is quiet
        (the restore refuses rather than swap under it)."""
        with self._life:
            self._stop.set()
            thread = self._thread
        if thread is not None:
            thread.join(timeout)
        return thread is None or not thread.is_alive()
