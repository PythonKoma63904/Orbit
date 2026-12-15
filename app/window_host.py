"""THE main window — whichever pywebview window that is right now — and letting
go of it while a game is played (Settings → Automation → "Close the
hidden window while I play").

With orbit in the tray during a game, its hidden WebView2 window still held
about 1 GB (measured on a test PC: 179 MB Python, 1,029 MB the hidden window).
With the switch on, once a game is REALLY played (seen for HANDOFF_MAX_SECS,
the hand-off rule) and the window is hidden, the window is destroyed: every
WebView2 process exits within two seconds. It is made again
  * when the game's session is filed — hidden, as it was; `on_game_ended`
    leaves the game for the new page to ask about once
    (`POST /api/window/just-ended`), so it still says "2 h added to …";
  * at once when anything asks for it: the tray, a second launch, the couch
    hotkey, the pad, a file dialog — `show()`, or any attribute this class
    doesn't answer itself (`__getattr__`).
It comes back on the page it was on, at its size and place, maximised or in
couch mode as it was. Asking whether it is in front (`native`) or running a
script in it (`evaluate_js`) never rebuilds it — the pad watcher polls those.

Why a keep-alive: pywebview ends its GUI loop (and so orbit) when its last
window closes, and builds a window made while none is open as a second
"master" — off the main thread, which raises. `WinFormsKeepAlive` holds the
loop with an invisible plain form in pywebview's instance table (no WebView2
in it) and a placeholder in `webview.windows`, only while the window is gone.
That is pywebview's private inside: `available()` checks it, the switch does
nothing without it, and tests/test_window_host.py reads the installed
pywebview's source so an upgrade that changes it fails the suite. The
experiment that proved it: "Letting go of
the window".

Idle costs nothing: the checking thread exists only while the window is
hidden with the switch on, and asks the watcher two in-memory questions every
POLL_SECS.
"""
from __future__ import annotations

import logging
import threading

logger = logging.getLogger(__name__)

POLL_SECS = 5


class _HandleRef:
    """A window handle read on the host's terms, shaped like `form.native`
    for the one caller that wants it (`.Handle`)."""
    __slots__ = ("Handle",)

    def __init__(self, handle):
        self.Handle = handle


def _spawn_daemon(fn) -> None:
    threading.Thread(target=fn, daemon=True, name="window-host").start()


class WindowHost:
    def __init__(self, window, *, make_window, gui, switched_on, playing,
                 couch_geometry=lambda: None, on_error=None,
                 on_game_ended=None, spawn=None, poll=POLL_SECS, hidden=False):
        self._win = window              # the live window; None while let go
        self._make = make_window        # (url, **create_window kwargs) -> window
        self._gui = gui                 # WinFormsKeepAlive, or None: hide only
        self._switched_on = switched_on
        self._playing = playing         # () -> game id REALLY played now, or None
        self._couch = couch_geometry    # () -> pre-couch geometry in couch mode
        self._on_error = on_error       # (message) -> None: a tray balloon
        self._on_game_ended = on_game_ended  # (game id): the new page's notice
        self._spawn = spawn or _spawn_daemon
        self._poll = poll
        self._lock = threading.RLock()
        self._hidden = False
        self._maximized = False
        self._quitting = False
        self._saved: dict | None = None  # what to rebuild it from
        self._played = None              # the game played when it was let go
        self._watching = False
        self._stop = threading.Event()
        self._adopt(window)
        if hidden:          # made hidden (autostart): webview.start() hasn't
            self._hidden = True     # run yet, so it can't be asked to hide()
            self._watch()

    # ---- what it is ----

    @property
    def released(self) -> bool:
        return self._win is None

    @property
    def native(self):
        """The live window's HANDLE (as `.Handle`), or None while it is let go
        — read under the host's lock, never while it closes or is made.

        The pad watcher asks "is orbit's window in front?" 12.5 times a second
        from its own thread (`__main__._main_window_is_foreground`). A WinForms
        `Handle` read from another thread while the form is closing makes the
        handle AGAIN, on that thread — and the GUI thread's Close() then waits
        forever for a thread that never pumps messages. Proven in the real
        window: the second let-go hung orbit; hammering this read during a
        release hung the first. Serialised with release/recall here, the read
        can never meet a Close."""
        with self._lock:
            win = self._win
            if win is None:
                return None
            return _HandleRef(win.native.Handle)

    def evaluate_js(self, script):
        win = self._win
        return None if win is None else win.evaluate_js(script)

    def __getattr__(self, name):
        # only reached for what this class does not define itself
        if name.startswith("_"):
            raise AttributeError(name)
        return getattr(self._ensure(), name)

    def on_maximized(self):
        self._maximized = True

    def on_restored(self):
        self._maximized = False

    # ---- what the app asks of it ----

    def show(self):
        with self._lock:
            if self._quitting:
                return
            self._hidden = False
            if self._win is None:
                self._recall(visible=True)
            else:
                self._win.show()

    def hide(self):
        with self._lock:
            self._hidden = True
            if self._win is not None:
                self._win.hide()
            self._watch()

    def destroy(self):
        """Quit orbit (the tray's Quit, the installer's quit door)."""
        with self._lock:
            self._quitting = True
            self._stop.set()
            if self._win is not None:
                self._win.destroy()
            elif self._gui is not None:
                self._gui.exit_loop()     # drops the keep-alive and ends the loop

    def check(self) -> None:
        """One decision: let the hidden window go while a game is really
        played; make it again (hidden) once the game is over."""
        with self._lock:
            if self._quitting:
                return
            playing = self._playing()
            if self._win is not None:
                if (self._hidden and playing is not None
                        and self._gui is not None and self._switched_on()
                        and self._gui.available()):
                    self._release(playing)
            elif playing is None:
                self._recall(visible=False, ended=self._played)

    # ---- the work ----

    def _adopt(self, win) -> None:
        try:
            win.events.maximized += self.on_maximized
            win.events.restored += self.on_restored
        except Exception:
            pass                          # a fake, or a backend without them

    def _watch(self) -> None:
        if (self._watching or self._gui is None or self._quitting
                or not self._switched_on()):
            return
        self._watching = True
        self._spawn(self._loop)

    def _loop(self) -> None:
        try:
            while not self._stop.wait(self._poll):
                with self._lock:
                    if self._quitting or (self._win is not None
                                          and not self._hidden):
                        return            # the user is looking: nothing to decide
                try:
                    self.check()
                except Exception:
                    logger.exception("letting go of the window failed")
        finally:
            with self._lock:
                self._watching = False

    def _ensure(self):
        with self._lock:
            if self._win is None and not self._quitting:
                self._recall(visible=not self._hidden)
            if self._win is None:
                raise AttributeError("orbit's window is not open")
            return self._win

    def _release(self, game_id) -> None:
        win = self._win
        saved = {"url": win.get_current_url(),
                 "geometry": (win.x, win.y, win.width, win.height),
                 "maximized": self._maximized, "couch": self._couch()}
        self._gui.hold()                  # BEFORE the last window goes
        try:
            win.destroy()
        except Exception:
            logger.exception("closing the hidden window failed")
            self._gui.let_go()
            return
        self._win, self._saved, self._played = None, saved, game_id
        logger.info("let go of the hidden window while game %s is played",
                    game_id)

    def _recall(self, *, visible: bool, ended=None) -> None:
        saved = self._saved or {}
        url = saved.get("url") or ""
        if ended is not None and self._on_game_ended is not None:
            # BEFORE the page exists: the first thing it asks is "did a
            # game end while I was gone?"
            try:
                self._on_game_ended(ended)
            except Exception:
                logger.debug("leaving the ended game for the page failed",
                             exc_info=True)
        x, y, width, height = saved.get("geometry") or (None, None, 1280, 800)
        kw = {"hidden": not visible, "x": x, "y": y, "width": width,
              "height": height, "maximized": bool(saved.get("maximized")),
              "fullscreen": False}
        couch = saved.get("couch")
        if couch:
            # couch mode hands this size back when the user leaves it
            kw.update(x=couch.get("x"), y=couch.get("y"),
                      width=couch.get("w") or width,
                      height=couch.get("h") or height,
                      maximized=False, fullscreen=True)
        try:
            win = self._make(url, **kw)
        except Exception:
            logger.exception("making orbit's window again failed")
            if self._on_error is not None:
                try:
                    self._on_error("orbit couldn't open its window again. "
                                   "Playtime is still being recorded — "
                                   "choose Quit in the tray and start orbit "
                                   "again.")
                except Exception:
                    pass
            return
        self._win, self._saved, self._played = win, None, None
        self._hidden = not visible
        self._adopt(win)
        self._gui.let_go()                # only once a window exists again
        logger.info("made the window again (%s)",
                    "shown" if visible else "hidden, the game ended")


class _Placeholder:
    """Stands in `webview.windows` while orbit's window is let go, so a window
    made meanwhile (the splash, a hotkey popup, the window itself) is built
    as a child on the GUI thread, never as a second master."""
    uid = "orbit-keepalive"

    def get_current_url(self):
        return None


class WinFormsKeepAlive:
    """Keeps pywebview's WinForms GUI loop alive with no WebView2 window."""
    KEY = "orbit-keepalive"

    def __init__(self):
        self._form = None
        self._placeholder = _Placeholder()

    @staticmethod
    def available() -> bool:
        try:
            import webview
            from webview.platforms import winforms as wf
            return (isinstance(wf.BrowserView.instances, dict)
                    and isinstance(webview.windows, list)
                    and hasattr(wf, "Func") and hasattr(wf, "Type")
                    and hasattr(wf.WinForms, "Form"))
        except Exception:
            return False

    def hold(self) -> None:
        import webview
        from webview.platforms import winforms as wf
        box = {}

        def make():
            form = wf.WinForms.Form()
            form.ShowInTaskbar = False
            form.Opacity = 0
            _ = form.Handle               # a handle, so Invoke works on it
            box["form"] = form

        any_form = next(iter(wf.BrowserView.instances.values()))
        any_form.Invoke(wf.Func[wf.Type](make))
        self._form = box["form"]
        wf.BrowserView.instances[self.KEY] = self._form
        if self._placeholder not in webview.windows:
            webview.windows.append(self._placeholder)

    def _drop(self):
        import webview
        from webview.platforms import winforms as wf
        if self._placeholder in webview.windows:
            webview.windows.remove(self._placeholder)
        wf.BrowserView.instances.pop(self.KEY, None)
        form, self._form = self._form, None
        return form

    def let_go(self) -> None:
        from webview.platforms import winforms as wf
        form = self._drop()
        if form is not None:
            form.Invoke(wf.Func[wf.Type](lambda: form.Close()))

    def exit_loop(self) -> None:
        """Quit while the window is let go: end the GUI loop, so
        webview.start() returns and orbit's shutdown runs."""
        from webview.platforms import winforms as wf
        form = self._drop()
        if form is not None:
            form.Invoke(wf.Func[wf.Type](
                lambda: wf.WinForms.Application.Exit()))
