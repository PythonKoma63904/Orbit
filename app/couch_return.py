"""Couch comes back to the front when a game started FROM couch ends. That is
what a TV or handheld player expects: the couch screen is the next thing seen.

  * Armed by the launch route only when the body says `via: "couch"`;
    disarmed by leaving couch (`POST /api/window/fullscreen {on:false}`), by
    any other launch, and once it has fired.
  * The watcher notices the end (`server.end_session`, a game session only).
    A session shorter than HANDOFF_MAX_SECS is a launcher stub being filed
    after it never got its game — never an ending (the hand-off rule).
  * After GRACE_SECS, and only if no game is running then (a game that
    restarts itself, or a second game, keeps orbit away), the switch
    `display.couch.returnAfterGame` is on and orbit is not quitting.
  * A Play from couch that did not start (app/launch_outcome.py) brings couch
    forward too, so the answer is on the screen the user is looking at.

`bring_couch_forward` is THE way couch comes to the front: the Ctrl+Alt+C
hotkey calls it with nudge=False (a key press already grants the foreground —
its behaviour is unchanged), the return with nudge=True (app/foreground.py).
"""
from __future__ import annotations

import logging
import threading

from app.playtime.watcher import HANDOFF_MAX_SECS

logger = logging.getLogger(__name__)

GRACE_SECS = 8
GO_COUCH = ("if (!location.hash.startsWith('#/fullscreen'))"
            " location.hash = '#/fullscreen'")
# couch listens for this once, at module level, and then asks
# POST /api/launch-outcome/take for the answer
TELL_OUTCOME = ("window.dispatchEvent(new CustomEvent('orbit:launch-outcome'))")


def bring_couch_forward(host, nudge: bool = False, foreground=None,
                        then_js: str | None = None) -> None:
    """Show orbit's window (a let-go one is made again, in couch geometry when
    it was in couch — window_host.py), put it in front when `nudge`, and make
    sure the page is couch. Never raises."""
    if host is None:
        return
    try:
        host.show()            # Show()+Activate(), like the pad wake
    except Exception:
        logger.debug("window.show() failed", exc_info=True)
    if nudge and foreground is not None:
        try:
            ref = host.native
        except Exception:
            ref = None
        if ref is not None:
            foreground.bring(getattr(ref, "Handle", None))
    for script in (GO_COUCH, then_js):
        if not script:
            continue
        try:
            host.evaluate_js(script)
        except Exception:
            logger.debug("couch evaluate failed", exc_info=True)


def _timer(delay, fn) -> None:
    t = threading.Timer(delay, fn)
    t.daemon = True
    t.start()


class CouchReturn:
    def __init__(self, *, bring, active_game_ids, enabled, quitting,
                 schedule=_timer, grace=GRACE_SECS):
        self._bring = bring                  # (then_js=None) -> None, nudged
        self._active = active_game_ids
        self._enabled = enabled              # () -> the returnAfterGame switch
        self._quitting = quitting
        self._schedule = schedule
        self._grace = grace
        self._lock = threading.Lock()
        self._armed: set[int] = set()

    def arm(self, game_id: int) -> None:
        with self._lock:
            self._armed.add(int(game_id))

    def disarm(self) -> None:
        with self._lock:
            self._armed.clear()

    def armed(self, game_id: int | None = None) -> bool:
        with self._lock:
            return (bool(self._armed) if game_id is None
                    else int(game_id) in self._armed)

    def _may(self) -> bool:
        try:
            return (not self._quitting() and bool(self._enabled())
                    and not self._active())
        except Exception:
            logger.debug("couch return check failed", exc_info=True)
            return False

    def on_session_end(self, game_id: int, duration_secs) -> None:
        """The watcher filed a game session (server.end_session)."""
        if (duration_secs or 0) < HANDOFF_MAX_SECS or not self.armed(game_id):
            return
        self._schedule(self._grace, lambda: self._fire(game_id))

    def _fire(self, game_id: int) -> None:
        if not self.armed(game_id) or not self._may():
            return
        self.disarm()
        logger.info("game %s ended: couch comes back to the front", game_id)
        self._bring()

    def on_launch_outcome(self, game_id: int, outcome: dict) -> None:
        """A couch Play that did not start: bring couch back with the answer.
        Stays armed — Steam may still start it after its update."""
        if outcome.get("failed") and self.armed(game_id) and self._may():
            logger.info("game %s didn't start (%s): couch comes back",
                        game_id, outcome.get("state"))
            self._bring(then_js=TELL_OUTCOME)
