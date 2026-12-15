"""Background scheduled scanning.

On app start and/or every N hours, run a local launcher scan and (optionally)
re-sync connected accounts — so newly installed/owned games appear without the
user pressing anything. Settings are re-read at every decision (before each
wait, and again when it ends), so a change takes effect without a restart, and
nothing in the loop — a failed read, a hand-edited interval — can end it.
Mirrors the PlaytimeWatcher thread shape; `run_once()` is public so tests drive
a cycle without the thread, and it is the ONE door every caller uses (schedule,
tray "Scan"): a cycle that starts while another runs is skipped, not stacked.

The schedule's own cycles stay out of a game's way before every step
they ask `quiet()` - the playtime watcher's `chores_may_run`, false while a game
is REALLY played and for a minute after it was last seen - and wait while it
says no. A Scan the user starts by hand (the tray's) never waits.
"""
from __future__ import annotations

import logging
import threading
import time

from app import config, db, galaxy_hours, scan_service

logger = logging.getLogger(__name__)

STARTUP_DELAY_SECS = 3   # let the server settle before the first scan
IDLE_RECHECK_SECS = 60   # how often to re-read settings when the interval is off
HOLD_POLL_SECS = 5       # how often a cycle waiting out a game asks again
# Thirty days. A hand-edited 100000 hours is "rarely", not an error — but Event.wait
# refuses a timeout beyond threading.TIMEOUT_MAX (49.7 days on Windows), and the
# OverflowError that followed was retried every minute for the rest of the session.
MAX_INTERVAL_HOURS = 24 * 30


class _Stopped(Exception):
    """orbit is quitting while a cycle waited out a game."""


class ScanScheduler:
    def __init__(self, db_path, base, providers, connectors, metadata_worker,
                 has_keys, settings_loader=None, sleep=time.sleep,
                 scan_root=None, notices_check=None, galaxy_db=None,
                 quiet=None, hold_poll=HOLD_POLL_SECS,
                 early_access_check=None):
        self._db_path = db_path
        self._base = base
        self._providers = providers
        self._connectors = connectors
        self._worker = metadata_worker
        self._has_keys = has_keys
        self._load = settings_loader or (lambda: config.load_settings(base))
        self._sleep = sleep
        # notices_check(conn, settings) -> counts dict; wired with the real
        # fetchers in server.py — injected like providers/connectors so tests
        # never touch the network
        self._notices_check = notices_check
        # early_access_check(conn, hold) -> counts dict: which
        # owned/played Steam games are still Early Access, and which reached
        # 1.0 — wired with Steam's appdetails in server.py, injected so tests
        # never touch the network
        self._early_access_check = early_access_check
        # quiet() -> may chores run now? (watcher.chores_may_run in the app)
        self._quiet = quiet or (lambda: True)
        self._hold_poll = hold_poll
        if scan_root is None:
            from app import scanner
            scan_root = scanner.scan_root
        self._scan_root = scan_root
        # where GOG Galaxy's library file is (a callable, so the app's one
        # setting is read at each cycle and a test can point it elsewhere)
        self._galaxy_db = galaxy_db or (lambda: galaxy_hours.GALAXY_DB)
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self._running = threading.Lock()    # one cycle at a time (run_once)

    def _auto(self) -> dict:
        block = self._load().get("auto_scan")
        return block if isinstance(block, dict) else {}

    def _interval_hours(self) -> float:
        """The scan interval as a positive number of hours, else 0 (= off).

        Read straight from settings.json, which a person can edit: a typo like
        "twice a day" used to raise TypeError out of the scheduler thread and
        end automatic scanning until the next restart."""
        try:
            hours = float(self._auto().get("interval_hours") or 0)
        except (TypeError, ValueError):
            return 0.0
        return min(hours, MAX_INTERVAL_HOURS) if hours > 0 else 0.0

    def run_once(self, *, wait_for_play: bool = False) -> dict:
        """One scan (+ optional account sync) cycle. Public for tests.

        `wait_for_play` (the schedule's own cycles): every step first waits
        while a game is played, so nothing walks a disk or the network under
        it; {"stopped": True} if orbit quits meanwhile.

        One at a time, for every caller (the schedule, the tray's Scan, a test):
        a cycle that arrives while another runs is folded into it and returns
        {"skipped": ...} at once. Overlapping cycles refreshed one single-use
        refresh token twice (the loser flagged `needs_reconnect` on a login
        that was fine) and inserted one new game twice."""
        if not self._running.acquire(blocking=False):
            logger.info("scheduled scan: a cycle is already running — skipped")
            return {"skipped": "a scan is already running"}
        try:
            return self._cycle(self._hold if wait_for_play else (lambda: None))
        except _Stopped:
            logger.info("scheduled scan: orbit is quitting — the waiting "
                        "cycle was dropped")
            return {"stopped": True}
        finally:
            self._running.release()

    def _hold(self) -> None:
        """Wait while a game is played (and a minute after). Playtime is
        never held — this only delays orbit's own chores."""
        waited = False
        while not self._quiet():
            if not waited:
                logger.info("scheduled scan: a game is running — waiting "
                            "until it is over")
                waited = True
            if self._stop.wait(self._hold_poll):
                raise _Stopped()

    def _cycle(self, hold) -> dict:
        conn = db.connect(self._db_path)
        new_ids: list[int] = []
        try:
            hold()
            results = {"scan": scan_service.scan_installed(conn, self._providers)}
            if self._auto().get("include_account_sync"):
                hold()
                sync, new_ids = scan_service.sync_owned(
                    conn, self._connectors, self._base)
                results["sync"] = sync
            # the pictures the launchers keep on this PC, into every game that
            # has none yet the keyless day-one wall, kept topped up
            # for games that arrive later. Fail-soft; only EMPTY columns.
            from app import local_art
            # a game launched while the sync talked to the network must not get
            # the first run's ~83 MB of copies under it
            hold()
            results["local_art"] = local_art.fill_from_providers(
                conn, self._base, self._providers)
            hold()
            # hours from GOG Galaxy two `stat` calls unless the user has
            # imported before AND Galaxy's file changed since — then a re-read
            try:
                hours = galaxy_hours.refresh_if_changed(conn, self._galaxy_db())
                if hours:
                    results["galaxy_hours"] = {"games": hours["games"],
                                               "added": hours["added"]}
                    new_ids += hours["new_ids"]
            except Exception:
                logger.exception("bringing in GOG Galaxy's hours failed")
            roots = self._load().get("scan_roots", [])
            if roots:
                hold()
                # refresh keeps approved folder games current; new finds are NOT
                # auto-added (they wait for the user's review pop-up)
                results["folders"] = scan_service.refresh_folder_games(
                    conn, roots, scan_root=self._scan_root)
                # ...but a folder the user RENAMED is a question that can't wait
                # for a press of Rescan: no pop-up opens on an automatic scan, so
                # it is left in the bell (once) and asks when clicked
                try:
                    from app import folder_moves
                    folder_moves.leave_notices(conn, [
                        c for r in results["folders"].values()
                        for c in r.get("new", [])])
                except Exception:
                    logger.exception("leaving the renamed-folder notices failed")
            # wishlist price-drop check piggybacks the scan cycle so no
            # new timer exists; fail-soft and skipped without an ITAD key
            itad_key = self._load().get("itad_api_key", "")
            if itad_key:
                hold()
                try:
                    from app import region, wishlist_prices
                    cfg = self._load()
                    wp = wishlist_prices.check_wishlist_prices(
                        conn, key=itad_key,
                        country=region.current(cfg)["country"],
                        official_only=bool(cfg.get("official_stores_only")))
                    results["wishlist_prices"] = {
                        "checked": wp["checked"], "drops": len(wp["drops"])}
                except Exception:
                    logger.exception("wishlist price check failed")
                try:
                    # top up the charted year of prices for rows that are due
                    # — its own try, so a slow history
                    # fetch can't cost the cycle its price snapshots
                    from app import region, wishlist_prices
                    results["wishlist_history"] = \
                        wishlist_prices.sync_price_history(
                            conn, key=itad_key,
                            country=region.current(self._load())["country"])
                except Exception:
                    logger.exception("wishlist price history sync failed")
            # pull the connected Steam/GOG wishlists in with each
            # cycle — run() itself skips sides that aren't connected
            hold()
            try:
                from app import wishlist_import
                results["wishlist_import"] = wishlist_import.run(
                    conn, base=self._base)
            except Exception:
                logger.exception("wishlist import failed")
            # one-shot notices (release day, freebies, free-now,
            # bundle matches) — every feed inside fails soft alone
            if self._notices_check:
                hold()
                try:
                    results["notices"] = self._notices_check(conn, self._load())
                except Exception:
                    logger.exception("notices check failed")
            # "Out of Early Access": asks Steam only about what is
            # due (an Early Access game once a day, a batch of never-answered
            # ones), and waits out a game before every request
            if self._early_access_check:
                hold()
                try:
                    results["early_access"] = self._early_access_check(conn, hold)
                except _Stopped:      # its own hold(): orbit is quitting, not a failure
                    raise
                except Exception:
                    logger.exception("Early Access check failed")
            # measure install sizes for new/stale rows (cheap once
            # warm — only unmeasured games walk their folders)
            hold()
            try:
                from app import storage
                # and before EVERY folder: one game's walk can be 155 GB
                results["storage"] = storage.measure_missing(conn, hold=hold)
            except _Stopped:          # the walk's own hold(): orbit is quitting
                raise
            except Exception:
                logger.exception("storage measure failed")
        finally:
            conn.close()
        if self._has_keys():
            hold()
            if new_ids:
                self._worker.enqueue(new_ids)
            # respect strikes: skip games benched after STRIKE_LIMIT failed
            # auto-attempts, so the same hopeless titles aren't re-fetched every
            # launch. The user retries them by hand from Settings → Fetch queue.
            self._worker.enqueue_unmatched(respect_strikes=True)
            self._worker.enqueue_coop_missing()
        logger.info("scheduled scan: %s", results)
        return results

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(
            target=self._run, daemon=True, name="scan-scheduler")
        self._thread.start()

    def _run(self) -> None:
        """The thread body. Nothing in here may escape: an exception that did
        (a settings read that failed once, a typo'd interval) ended automatic
        scanning for the rest of the session with only a traceback to show."""
        try:
            if self._auto().get("on_start"):
                self._sleep(STARTUP_DELAY_SECS)
                self._safe_run()
        except Exception:
            logger.exception("scheduled scan: the first pass could not start")
        while not self._stop.is_set():
            try:
                hours = self._interval_hours()
                wait = hours * 3600 if hours > 0 else IDLE_RECHECK_SECS
                if self._stop.wait(wait):
                    break
                # settings are re-read AFTER the wait: the user may have switched the
                # interval off (or changed it) during those hours
                if self._interval_hours() > 0:
                    self._safe_run()
            except Exception:
                logger.exception("scheduled scan: the loop hit a snag — "
                                 "trying again shortly")
                if self._stop.wait(IDLE_RECHECK_SECS):
                    break

    def _safe_run(self) -> None:
        try:
            self.run_once(wait_for_play=True)
        except Exception:
            logger.exception("scheduled scan failed")

    def stop(self) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=10)
            self._thread = None
