"""Steam achievements, unlocked while you play — orbit's stand-in for the
storefront overlay it doesn't have.

There is no push channel: Steam will not tell orbit that something unlocked.
What it will do is answer `GetPlayerAchievements` with an `unlocktime` per
achievement, and orbit already knows which game is running (the playtime
watcher). So: while a game is running, ask; diff against the snapshot from last
time; anything newly true is an event.

Constraints worth being honest about in the UI, because they are real:
  * it needs the internet and a PUBLIC Steam profile;
  * a toast lands within the poll interval, not the instant you unlock;
  * it does nothing at all for a DRM-free build — that is what `manual` is for.

Everything here is injected (the connection, the active set, the fetcher, the
credentials), so the tests never touch a thread or the network.
"""
from __future__ import annotations

import logging
import threading
import time
from datetime import datetime

from app import achievements, notices

logger = logging.getLogger(__name__)

POLL_SECS = 90          # a toast lands within this, not instantly
BACKOFF_POLLS = 4       # skipped cycles after a failure (~6 min at 90 s)
SEED_PATIENCE = 3       # failed list fetches in a row before the sweep stops asking


def _unix(value):
    """An unlock time as unix seconds, whichever shape it arrived in (Steam's
    snapshot: an int; a stored row: an ISO string), or None when it has none."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value) if value > 0 else None
    if isinstance(value, str) and value:
        try:
            return datetime.fromisoformat(value).timestamp()
        except ValueError:
            return None
    return None


class AchievementPoller:
    def __init__(self, conn_factory, active_ids, fetcher, creds, *,
                 local_reader=None, appid_for=None, sleep=time.sleep,
                 poll_secs=POLL_SECS, backoff_polls=BACKOFF_POLLS,
                 clock=time.time, icon_opener=None):
        self._conn_factory = conn_factory
        self._active_ids = active_ids
        self._fetcher = fetcher
        self._creds = creds
        # Steam's own cache on disk, tried BEFORE the Web API. A second
        # source for this poller, not a second poller — everything downstream
        # is reused. `(appid) -> {api_name: unix seconds}`.
        self._local_reader = local_reader
        self._appid_for = appid_for or _default_appid_for
        self._sleep = sleep
        self._poll_secs = poll_secs
        self._backoff_polls = backoff_polls
        self._skip = 0                       # cycles still to skip after a fail
        self._seen: set[int] = set()         # games polled since they started
        self._clock = clock
        # When orbit first saw each running game, backed off by one poll
        # interval (the game started up to that long before the poller looked).
        # An unlock is NEWS only if it happened after this - judged by its own
        # time, not by whether the game happened to have any rows already.
        self._since: dict[int, float] = {}
        self._grace = poll_secs + 30
        # Icons the game-page request asked for; fetched here, on this thread,
        # so no request ever waits on a CDN. Public so a test can hand it a fake.
        self.icon_opener = icon_opener or achievements._default_opener
        self._icons: dict[tuple, dict] = {}
        self._icons_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def poll_once(self) -> dict:
        """One pass. Returns {game_id: [newly unlocked api_names]}.

        Never raises: a poller that can throw would take the thread with it and
        the user would never know achievements had stopped working.
        """
        if self._skip > 0:
            self._skip -= 1
            return {}
        try:
            active = list(self._active_ids() or [])
        except Exception:
            logger.exception("reading the active game set failed")
            return {}
        now = self._clock()
        for g in active:
            self._since.setdefault(g, now - self._grace)
        # A game that has just STOPPED gets one final poll - the unlock earned
        # in the last minute of a session is the one most worth catching, and
        # it lands after the process is already gone.
        leaving = [g for g in self._seen if g not in active]
        targets = active + leaving
        if not targets:
            self._seen = set()
            return {}

        creds = self._creds() or {}
        # No key is only a dead end for the WEB source. Reading Steam's own
        # cache off the disk needs no key and doesn't care whether the profile
        # is private, which is the whole reason the disk is preferred.
        if not self._local_reader and not (creds.get("api_key")
                                           and creds.get("steam_id")):
            self._seen = set(active)
            return {}                        # no key / not connected: not an error

        conn = self._conn_factory()
        fired: dict[int, list[str]] = {}
        done: set[int] = set()
        try:
            for game_id in targets:
                try:
                    names = self._poll_game(conn, game_id, creds)
                except achievements.AchievementFetchError as exc:
                    # Steam could not be asked: an outage, not a bug. One line.
                    logger.warning("achievement poll for game %s: %s - backing "
                                   "off", game_id, exc)
                    self._skip = self._backoff_polls
                    break
                except Exception:
                    logger.exception("achievement poll failed for game %s", game_id)
                    self._skip = self._backoff_polls
                    break
                done.add(game_id)
                if names:
                    fired[game_id] = names
        finally:
            conn.close()                      # one per poll, for as long as a game runs
        # A game that stopped stays OWED its final poll until it has had one:
        # `_seen` used to be reset before polling, so when an earlier target
        # raised the loop broke and the game that had just quit was forgotten.
        self._seen = set(active) | {g for g in leaving if g not in done}
        for g in list(self._since):
            if g not in self._seen:
                del self._since[g]
        return fired

    def _poll_game(self, conn, game_id, creds) -> list[str]:
        appid = self._appid_for(conn, game_id)
        if not appid:
            return []
        local = self._poll_local(conn, game_id, appid)
        if local is not None:
            return local                     # the disk answered
        if not (creds.get("api_key") and creds.get("steam_id")):
            return []
        current = self._fetcher(appid, creds["api_key"], creds["steam_id"])
        if not (current or {}).get("items"):
            # A private profile or a hiccup answers empty. That is NOT "the
            # user locked everything again" — leave the stored unlocks alone.
            return []
        previous = achievements.get_cached(conn, game_id, max_age_hours=24 * 365)
        fresh = set(achievements.newly_unlocked(previous, current))
        achievements.set_cached(conn, game_id, current)
        by_name = {i["api_name"]: i for i in current["items"] if i.get("api_name")}
        unlocked = [n for n, i in by_name.items() if i.get("unlocked")]
        # Record EVERY unlocked achievement, first sight included, so the
        # checklist is complete - dated by STEAM's clock where the snapshot has
        # one (it was stamped "now", dating a 2021 unlock to tonight).
        achievements.record_unlocks(
            conn, game_id, unlocked, "steam",
            {n: by_name[n].get("unlocked_at") for n in unlocked
             if _unix(by_name[n].get("unlocked_at"))})
        since = self._since.get(game_id)
        announced = []
        for name in unlocked:
            item = by_name[name]
            when = _unix(item.get("unlocked_at"))
            # A real time beats the snapshot diff in both directions: an old
            # unlock that merely appeared (another PC) is not news, and the
            # first unlock of a game seen for the first time is. With no time
            # to read, the diff decides, and no previous snapshot means no
            # events.
            news = (since is not None and when >= since) if when else name in fresh
            if not news:
                continue
            if notices.add(conn, "achievement", f"{game_id}:{name}",
                           title=f"Achievement unlocked — "
                                 f"{item.get('name') or name}",
                           body=item.get("desc") or ""):
                announced.append(name)
        return announced

    def _poll_local(self, conn, game_id, appid) -> list[str] | None:
        """Steam's own cache on disk. `None` means "the disk said
        nothing" — a missing, truncated or unparseable file is NO NEWS, never
        "the user re-locked everything", so the caller falls through to the Web API
        and the stored unlocks are left exactly as they are.

        Announcing follows the same rule as the Web path: **if orbit had no
        unlocks recorded for this game before this pass, it learns them and
        says nothing.** First contact with a long-used disk can be hundreds of
        unlocks earned over years; that is a back catalogue, not hundreds of
        toasts.
        """
        if not self._local_reader:
            return None
        try:
            times = self._local_reader(appid) or {}
        except Exception:
            logger.exception("reading Steam's local stats failed for %s", appid)
            return None
        if not times:
            return None
        fresh = achievements.record_unlocks(conn, game_id, sorted(times),
                                            "steam_local", times)
        # News = new to orbit AND it happened this session, by the unlock's own
        # time. The test used to be "did this game have ANY rows before" - so
        # the first achievement earned in a new game was learnt in silence,
        # and an old one that synced in from another PC was announced.
        since = self._since.get(game_id)
        fresh = [n for n in fresh
                 if since is not None and (_unix(times.get(n)) or 0) >= since]
        if not fresh:
            return []                        # learnt, deliberately unannounced
        # The display name lives in the cached list; the api name is the
        # fallback, because a toast that says ACH_TERRARIA_HARDMODE is still
        # better than no toast.
        # `joinable=False`: this read only wants a DISPLAY NAME for the toast,
        # and every snapshot orbit has ever written carries `name`. Applying
        # the shape gate here would cost the toast its title on a game whose
        # cached list predates the current fields — "Achievement unlocked —
        # ACH_TERRARIA_HARDMODE" for no reason.
        #
        # The `previous` read above deliberately keeps the gate: an old-shaped
        # snapshot has no api_names, so diffing against it would treat every
        # unlock already earned as new and fire a toast storm. There, "I don't
        # recognise this" must mean "no events".
        cached = achievements.get_cached(conn, game_id,
                                         max_age_hours=24 * 365 * 20,
                                         joinable=False) or {}
        by_name = {i.get("api_name"): i for i in cached.get("items") or []}
        announced = []
        for name in fresh:
            item = by_name.get(name) or {}
            if notices.add(conn, "achievement", f"{game_id}:{name}",
                           title=f"Achievement unlocked — "
                                 f"{item.get('name') or name}",
                           body=item.get("desc") or ""):
                announced.append(name)
        return announced

    def sweep_local(self) -> int:
        """Learn every unlock Steam has ALREADY written to disk, for every
        Steam game — not just the one that happens to be running.

        `_poll_local` only ever sees `active + leaving` games, so the disk
        source paid off for a game the moment it was played and never for the
        rest. Measured on a real machine: hundreds of unlocks sat in Steam's
        own cache across dozens of games, and orbit had read a handful of them,
        for 2 games.

        Silent by design — this is a back catalogue earned over years, not
        news, so nothing is announced. `record_unlocks` is INSERT OR IGNORE, so
        the second boot learns nothing and costs one file read per game.
        """
        if not self._local_reader:
            return 0
        conn = self._conn_factory()
        learnt = 0
        unlisted: list[tuple[int, str]] = []
        try:
            rows = conn.execute(
                "SELECT id, provider_game_id FROM games"
                " WHERE provider = 'steam' AND provider_game_id IS NOT NULL"
            ).fetchall()
            listed = {r["game_id"] for r in conn.execute(
                "SELECT game_id FROM achievements_cache")}
            for row in rows:
                try:
                    times = self._local_reader(row["provider_game_id"]) or {}
                except Exception:
                    logger.exception("reading Steam's local stats failed for %s",
                                     row["provider_game_id"])
                    continue
                if times:
                    learnt += len(achievements.record_unlocks(
                        conn, row["id"], sorted(times), "steam_local", times))
                    if row["id"] not in listed:
                        unlisted.append((row["id"], row["provider_game_id"]))
            self._seed_lists(conn, unlisted)
        finally:
            conn.close()
        if learnt:
            logger.info("learnt %s achievement unlocks from Steam's own cache",
                        learnt)
        return learnt

    def _seed_lists(self, conn, wanted) -> int:
        """Give every game orbit has learnt unlocks for, but holds no list of,
        its list. `progress_by_game` walks the cached LISTS, so a game known only
        from Steam's own cache (hundreds of unlock rows against a few dozen
        lists on a real library) never reached the Achievements wall or Stats.

        Through the injected fetcher, so tests never touch a network. Fail-soft:
        three misses in a row means offline or a private profile, and it stops
        until the next launch. Silent - nothing here announces anything."""
        creds = self._creds() or {}
        key, steam_id = creds.get("api_key"), creds.get("steam_id")
        if not (wanted and key and steam_id):
            return 0
        seeded = misses = 0
        for game_id, appid in wanted:
            try:
                data = self._fetcher(appid, key, steam_id)
            except Exception as exc:
                misses += 1
                logger.warning("could not fetch the achievement list for app "
                               "%s: %s", appid, exc)
                if misses >= SEED_PATIENCE:
                    break
                continue
            misses = 0
            if (data or {}).get("items"):
                achievements.set_cached(conn, game_id, data)
                seeded += 1
        return seeded

    # ---- icons: asked for by a request, fetched here ----

    def want_icons(self, media_dir, game_id, pairs) -> None:
        """Remember [(api_name, url)] to fetch for a game. Cheap and
        non-blocking: this is called from a page request."""
        with self._icons_lock:
            slot = self._icons.setdefault((str(media_dir), game_id), {})
            for api_name, url in pairs:
                slot[(api_name, url)] = None

    def drain_icons(self) -> int:
        """Fetch what `want_icons` collected. Never raises. Returns how many
        pictures were saved."""
        with self._icons_lock:
            work, self._icons = self._icons, {}
        saved = 0
        for (media_dir, game_id), pairs in work.items():
            try:
                saved += achievements.cache_icons(media_dir, game_id, list(pairs),
                                                  opener=self.icon_opener)
            except Exception:
                logger.exception("caching achievement icons failed for %s", game_id)
        return saved

    # ---- the thread, same shape as the watcher and the scan scheduler ----

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True,
                                        name="achievement-poll")
        self._thread.start()

    def _run(self) -> None:
        try:
            self.sweep_local()      # once per launch, before the first poll
        except Exception:
            logger.exception("the Steam achievement sweep failed")
        while not self._stop.wait(self._poll_secs):
            try:
                self.poll_once()
            except Exception:
                logger.exception("achievement poll cycle failed")
            self.drain_icons()

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None


def _default_appid_for(conn, game_id):
    """Only a genuinely Steam-owned row polls.

    The IGDB bridge that gets a GOG copy its achievement LIST must NOT be used
    here: asking Steam about a game owned on GOG returns the user's STEAM
    progress on it, which is zero, and orbit would then quietly report that the
    CD copy has nothing unlocked. The list is public; the progress is not transferable.
    Manual ticks are the answer for those.
    """
    from app.db import games_repo
    game = games_repo.get_game(conn, game_id)
    if not game:
        return None
    return (game["provider_game_id"] if game["provider"] == "steam" else None)
