"""Entry point: python -m app [--browser | --headless] [--minimized] [orbit://…]"""
import argparse
import inspect
import logging
import socket
import sys
import threading
import webbrowser
from datetime import datetime, timezone
from pathlib import Path

import waitress

from app import config, single_instance
from app.branding import APP_ID, APP_NAME
from app.controller_watch import ControllerWatcher, read_controllers
from app.log import setup_logging
from app.server import create_app

log = logging.getLogger(__name__)

# waitress defaults to FOUR threads, and this app opens a screen by asking for a
# hundred-odd pictures at once — so the log filled with "Task queue depth is N"
# and the JS modules the page needs to render at all queued behind artwork (a
# 4 KB module measured 5.6s on a cold start). One local user, so the only cost
# of more threads is idle memory, and the work they overlap (Pillow resizes,
# file reads) releases the GIL.
SERVE_THREADS = 16


def _main_window_is_foreground(window, foreground=None) -> bool:
    """True only when orbit's MAIN window is the OS foreground window.

    The pad watcher is gated on this so it can re-activate the WebView after a
    couch exit (the main window IS foreground, only its WebView lost focus)
    without ever stealing focus from a game or another app the controller is
    driving. It used to accept ANY window of this process — the launch splash,
    a hotkey popup, a login window — so a pad press during the splash showed
    the main window that minimise-on-launch had just hidden (audit RT-21)."""
    try:
        if foreground is None:
            import ctypes
            user32 = ctypes.windll.user32
            user32.GetForegroundWindow.restype = ctypes.c_void_p
            foreground = user32.GetForegroundWindow
        hwnd = foreground()
        return bool(hwnd) and int(hwnd) == int(window.native.Handle)
    except Exception:
        return False            # fail closed: never grab focus on an unknown state


def _set_windows_app_id() -> None:
    """Taskbar identity: make Windows treat orbit as its own app (own icon +
    grouping/pin) rather than the generic python.exe host. No-op off Windows."""
    if sys.platform != "win32":
        return
    try:
        import ctypes
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)
    except Exception:
        pass


def _close_leftover_sessions(base: Path) -> None:
    """File the sessions a killed orbit or a Windows shutdown left open (the
    watcher's once-a-minute heartbeat). main() calls this only once it holds
    the library: closing a RUNNING orbit's evening at the minute a second
    launch happened by would truncate it."""
    from app import db as _db
    from app.db import games_repo as _games_repo
    try:
        conn = _db.connect(base / "library.db")
        try:
            closed = _games_repo.close_open_sessions(conn)
        finally:
            conn.close()
        if closed:
            log.info("filed %d play session(s) the last run left open", closed)
    except Exception:
        log.exception("closing leftover sessions failed")


def _sweep_deleted_games(base: Path) -> None:
    """Clear what deleted games left under their ids and raise the id floor
    past every id still named on disk (`game_files.sweep_orphans`, PERS-05).
    Only THE orbit does it, like the sessions above. Fail-soft."""
    from app import db as _db
    from app import game_files
    try:
        conn = _db.connect(base / "library.db")
        try:
            game_files.sweep_orphans(base, conn)
        finally:
            conn.close()
    except Exception:
        log.exception("clearing what deleted games left behind failed")


def _listen(port: int) -> socket.socket:
    """127.0.0.1:`port`, bound in THIS thread so a failure surfaces here, and
    bound EXCLUSIVELY: waitress's own bind sets SO_REUSEADDR, which on Windows
    lets a second server bind a port the first already serves on — two orbits
    on one port, answering in turn (audit RT-09, dualbind_probe.py)."""
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if hasattr(socket, "SO_EXCLUSIVEADDRUSE"):
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        sock.bind(("127.0.0.1", port))
    except OSError:
        sock.close()
        raise
    return sock


def _bind(port: int) -> socket.socket:
    """The configured port, or a free one when something else holds it (a
    foreign app, a hung old build) — never a shared one, and never a window on
    a dead URL: if not even a free port binds, the error is raised here and
    lands in app.log."""
    try:
        return _listen(port)
    except OSError as exc:
        log.warning("port %s is taken (%s) — serving on a free port instead",
                    port, exc)
    return _listen(0)


def _stop_serving(server) -> None:
    """Stop answering: the listener and every open connection, closed on the
    server's own thread (its trigger), so the loop ends cleanly instead of
    tripping over a socket closed under it."""
    def close_all():
        for dispatcher in list(server._map.values()):
            try:
                dispatcher.close()
            except Exception:
                pass
    try:
        server.trigger.pull_trigger(close_all)
    except Exception:
        log.debug("stopping the server failed", exc_info=True)


def _webview_start_kwargs(start, base: Path, icon: Path) -> dict:
    """What webview.start() gets.

    pywebview's default is a PRIVATE profile — a temp folder wiped at exit —
    so localStorage started empty every launch ("Not tonight" for 14 days,
    the couch tab you were on, the sidebar's open folders) and every picture was
    fetched again (audit RT-12). The profile lives in the data folder instead.
    The shell is still served no-store, so a new build's JS/CSS is never
    stale; /media may cache, which is the point.

    The icon MUST be a real .ico (the Windows backend rejects a .png via
    System.Drawing.Icon) — favicon.ico wraps the PNG logo."""
    params = inspect.signature(start).parameters
    kwargs = {}
    if icon.exists() and "icon" in params:
        kwargs["icon"] = str(icon)
    if "private_mode" in params:
        kwargs["private_mode"] = False
        kwargs["storage_path"] = str(base / "webview")
    return kwargs


def _parse_args(argv=None):
    parser = argparse.ArgumentParser(prog="universal-library")
    parser.add_argument(
        "--browser", action="store_true",
        help="open the UI in the default browser instead of an app window")
    parser.add_argument(
        "--headless", action="store_true",
        help="serve only — no window, browser tab, tray, hotkeys or orbit:// "
             "registration (the packaged build's smoke test)")
    parser.add_argument(
        "--minimized", action="store_true",
        help="start hidden in the tray (Windows autostart uses this)")
    parser.add_argument("uri", nargs="?", default=None,
                        help="an orbit:// link (protocol handler)")
    return parser.parse_args(argv)


def main() -> None:
    _set_windows_app_id()
    args = _parse_args()
    base = config.get_data_dir()
    config.ensure_data_layout(base)
    # One orbit per library, decided FIRST — before this process opens app.log
    # (a second one rotating it dropped the first one's records, RT-16),
    # touches the library or starts a thread (RT-09). A second launch hands
    # itself to the running orbit and returns here.
    claim = single_instance.claim(
        base, lambda: config.load_settings(base)["port"], uri=args.uri)
    if claim is None:
        return
    try:
        _run(args, base, claim)
    finally:
        claim.release()


def _run(args, base: Path, claim) -> None:
    setup_logging(base / "logs")
    if claim.hung_holder:
        log.warning("another orbit holds this library but has not answered for "
                    "%.0f s — starting anyway", claim.waited)
    elif claim.waited > 1:
        log.info("waited %.1f s for the previous orbit to close", claim.waited)
    settings = config.load_settings(base)
    config.save_settings(base, settings)  # write defaults on first run

    sock = _bind(settings["port"])
    port = sock.getsockname()[1]
    single_instance.write_port(base, port)   # where a second launch knocks
    try:
        _serve(args, base, sock, port)
    finally:
        single_instance.clear_port(base, port)


def _serve(args, base: Path, sock: socket.socket, port: int) -> None:
    try:
        app = create_app(base)
        _close_leftover_sessions(base)        # only THE orbit files them (RT-03)
        _sweep_deleted_games(base)
        server = waitress.create_server(app, sockets=[sock],
                                        threads=SERVE_THREADS)
    except BaseException:
        sock.close()                          # waitress never got to own it
        raise
    url = f"http://127.0.0.1:{port}/"
    log.info("%s on %s", APP_NAME, url)

    watcher = app.config["WATCHER"]
    watcher.start()
    metadata_worker = app.config["METADATA_WORKER"]
    metadata_worker.start()
    scan_scheduler = app.config["SCAN_SCHEDULER"]
    scan_scheduler.start()
    achievement_poller = app.config["ACHIEVEMENT_POLLER"]
    achievement_poller.start()
    # the desktop wallpaper by itself — inert while both switches are off (default)
    wallpaper_auto = app.config["WALLPAPER_AUTO"]
    wallpaper_auto.start()
    # orbit's own updates from GitHub — asks nothing while the switch
    # is off, and its first look is minutes after the window is up
    updater = app.config["UPDATER"]
    updater.start()
    # close a launcher orbit had to start, a minute after the game —
    # built unarmed by create_app; the packaged build's smoke test acts on nothing
    if not args.headless:
        app.config["LAUNCHER_CLOSER"].arm()
        # couch coming back after a game may put orbit in front (foreground.py)
        app.config["FOREGROUND"].arm()
    # what became of each Play (launch_outcome.py): asleep until a Play
    launch_outcomes = app.config["LAUNCH_OUTCOMES"]
    launch_outcomes.start()

    # Discord "Now Playing": mirrors the watcher's active game to the
    # local Discord app. Off by default (settings.discord.enabled); silently
    # inert when Discord isn't running. Works in window AND --browser mode.
    from app import db as _db
    from app.db import games_repo as _games_repo
    from app.discord_presence import DiscordPresence, PresenceUpdater

    def _game_title(game_id):
        conn = _db.connect(base / "library.db")
        try:
            game = _games_repo.get_game(conn, game_id)
            return game["title"] if game else None
        finally:
            conn.close()

    def _session_start(game_id):
        started = watcher.session_started_at(game_id)
        return started.timestamp() if started else None

    presence_updater = PresenceUpdater(
        read_active=watcher.active_game_ids,
        get_title=_game_title,
        presence=DiscordPresence(
            lambda: config.load_settings(base).get("discord", {}).get("app_id", "")),
        enabled=lambda: bool(
            config.load_settings(base).get("discord", {}).get("enabled")),
        started_at=_session_start)
    presence_updater.start()

    pad_watcher = None
    tray_icon = tray_thread = None
    try:
        if args.browser or args.headless:
            # the quit door (the installer) ends the serve loop below
            app.config["QUIT_APP"] = lambda: _stop_serving(server)
            if not args.headless:
                threading.Timer(1.0, webbrowser.open, args=[url]).start()
            server.run()                     # returns on Ctrl+C or quit
        else:
            threading.Thread(target=server.run, daemon=True,
                             name="http-server").start()
            import webview
            from app.sync.login_window import make_webview_opener
            from app.window_host import WindowHost, WinFormsKeepAlive

            def _make_main_window(page_url, *, hidden=False, x=None, y=None,
                                  width=1280, height=800, maximized=False,
                                  fullscreen=False):
                return webview.create_window(
                    APP_NAME, page_url, x=x, y=y,
                    width=width, height=height, min_size=(960, 600),
                    # The window exists before WebView2 has painted anything,
                    # and its default fill is WHITE — a flash of blank white
                    # before the start-up screen appears, on a black-themed
                    # app. This is the app's own --bg, so the frame is already
                    # orbit-coloured when the first pixel of the page lands.
                    background_color="#131417",
                    maximized=maximized, fullscreen=fullscreen,
                    hidden=hidden)

            def _really_playing():
                """The game REALLY played now (the hand-off rule), or None."""
                if watcher.secs_since_play() != 0:
                    return None
                return (watcher.active_game_ids() or [None])[0]

            def _couch_geometry():
                return (app.config.get("_WIN_GEOM") or {"w": 1280, "h": 800}
                        if app.config.get("_FULLSCREEN") else None)

            def _window_error(message):
                notify = app.config.get("TRAY_NOTIFY")
                if notify is not None:
                    notify("orbit", message)

            # THE main window, whichever pywebview window that is right now:
            # with "Close the hidden window while I play" on, it is let go
            # while a game is played and made again after (window_host.py).
            # Everything below talks to the host, never to one window.
            # a handheld opens straight in couch — on the
            # URL itself, so there is no desktop flash and no extra request.
            # Autostart (hidden in the tray) instead enters couch on the
            # first Show: a hidden window is never put in OS fullscreen.
            from app import handheld
            from app.couch_return import bring_couch_forward
            couch_start = handheld.starts_in_couch(
                config.load_settings(base), handheld.detect())
            start_url = (url + "#/fullscreen"
                         if couch_start and not args.minimized else url)
            host = WindowHost(
                # autostart waits in the tray
                _make_main_window(start_url, hidden=bool(args.minimized)),
                make_window=_make_main_window,
                gui=WinFormsKeepAlive(),   # asks available() before each use
                switched_on=lambda: bool(config.load_settings(base).get(
                    "tray", {}).get("release_while_playing")),
                playing=_really_playing, couch_geometry=_couch_geometry,
                on_error=_window_error, hidden=bool(args.minimized),
                # the remade page asks once (POST /api/window/just-ended)
                on_game_ended=lambda gid: app.config.__setitem__(
                    "JUST_ENDED", gid))
            window = host
            app.config["WEBVIEW_WINDOW"] = host  # native file dialogs
            app.config["LOGIN_WINDOW_OPENER"] = make_webview_opener()
            app.config["QUIT_APP"] = host.destroy   # the tray's Quit, too

            # Launch splash: a frameless, on-top art window that covers
            # the store client's "preparing to launch" popups; closes when the
            # watcher sees the game / Esc / a failsafe timeout.
            from app.splash import SplashController

            def _make_splash_window(splash_url, api):
                return webview.create_window(
                    "", splash_url, frameless=True, fullscreen=True,
                    on_top=True, background_color="#0b0c10", js_api=api)

            app.config["SPLASH"] = SplashController(
                window_factory=_make_splash_window, watcher=watcher,
                settings_loader=lambda: config.load_settings(base),
                base_url=url)
            icon = Path(__file__).parent / "web" / "favicon.ico"
            start_kwargs = _webview_start_kwargs(webview.start, base, icon)
            # System tray — drop to tray while gaming (reliable hide/show).
            from app.tray import (RECENT_LIMIT, TrayController,
                                  launch_through_orbit, make_tray_icon)

            def _tray_now_playing():
                """(title, seconds so far) for the tray's live first line."""
                active = watcher.active_game_ids() or []
                if not active:
                    return None
                started = watcher.session_started_at(active[0])
                title = _game_title(active[0])
                if not title:
                    return None
                secs = ((datetime.now(timezone.utc) - started).total_seconds()
                        if started else 0)
                return (title, secs)

            def _tray_recent():
                """The last five games for the tray (read when it opens)."""
                conn = _db.connect(base / "library.db")
                try:
                    return [(g["id"], g["title"]) for g in
                            _games_repo.recently_played(conn, RECENT_LIMIT)]
                finally:
                    conn.close()

            first_show = [bool(couch_start and args.minimized)]

            def _tray_show():
                if first_show[0]:
                    first_show[0] = False
                    bring_couch_forward(host)
                else:
                    host.show()

            tray = TrayController(
                show_window=_tray_show, hide_window=host.hide,
                run_scan=lambda: threading.Thread(
                    target=scan_scheduler.run_once, daemon=True).start(),
                quit_app=host.destroy,
                now_playing=_tray_now_playing,
                recent_games=_tray_recent,
                # the app's own Play route, off the tray's thread
                launch_game=lambda gid: threading.Thread(
                    target=launch_through_orbit, args=(gid, port),
                    daemon=True, name="tray-launch").start())
            if icon.exists():
                try:
                    tray_icon = make_tray_icon(tray, str(icon))
                    tray_thread = threading.Thread(target=tray_icon.run,
                                                   daemon=True, name="tray")
                    tray_thread.start()
                    # wave 2: tray balloons for brand-new notices (freebies,
                    # release days). Fail-soft — the in-app toast is the
                    # primary surface; pystray notify is Windows-native.
                    app.config["TRAY_NOTIFY"] = (
                        lambda title, body: tray_icon.notify(body, title))
                except Exception:
                    log.exception("tray failed to start")

            # OS-level controller watcher: the browser Gamepad API only delivers
            # input to a FOCUSED document, so after exiting couch (which toggles
            # OS fullscreen off and drops WebView focus) the pad goes "dead" on
            # the desktop. This reads the pad via XInput regardless of focus and,
            # on any desktop press, re-activates the window (restoring gamepad
            # focus) and pokes the frontend to re-offer couch. Gated so it only
            # acts when the main window is foreground and not already in couch.
            def _wake_for_couch(mask: int) -> None:
                try:
                    window.show()          # Show()+Activate() → WebView regains focus
                except Exception:
                    log.debug("window.show() failed", exc_info=True)
                try:
                    window.evaluate_js(
                        f"window.__orbitPad && window.__orbitPad({int(mask)})")
                except Exception:
                    log.debug("__orbitPad evaluate failed", exc_info=True)

            pad_watcher = ControllerWatcher(
                read_state=read_controllers,   # XInput (Xbox) + winmm (PlayStation)
                on_input=_wake_for_couch,
                is_enabled=lambda: _main_window_is_foreground(window)
                and not app.config.get("_FULLSCREEN", False))
            pad_watcher.start()

            # Global hotkeys (wave 6): Ctrl+Alt+J quick-note, Ctrl+Alt+O
            # summon — combos live in settings.hotkeys (unique, clash-free,
            # by rule). Popups are small frameless on-top windows
            # like the splash; each press opens a fresh one.
            hk_settings = config.load_settings(base).get("hotkeys") or {}
            if hk_settings.get("enabled", True):
                from app.hotkeys import HotkeyListener

                def _force_foreground(win):
                    # Windows refuses SetForegroundWindow from a background
                    # process, so the popup opened without keyboard focus
                    # (Esc/typing only worked after a click). The
                    # documented workaround — a no-op Alt press — lives in
                    # app/foreground.py now.
                    try:
                        app.config["FOREGROUND"].bring(win.native.Handle)
                    except Exception:
                        log.debug("popup focus nudge failed", exc_info=True)

                def _popup(path, w, h):
                    def open_it():
                        win = webview.create_window(
                            "orbit", f"{url}hotkey/{path}", width=w, height=h,
                            frameless=True, on_top=True, js_api=_PopupApi())
                        win.events.shown += lambda: _force_foreground(win)
                    return open_it

                class _PopupApi:
                    @staticmethod
                    def _each_popup(action):
                        for win in list(webview.windows):
                            try:
                                if "/hotkey/" in (win.get_current_url() or ""):
                                    action(win)
                            except Exception:
                                pass

                    def close(self):
                        # each popup window destroys itself via its js api
                        self._each_popup(lambda w: w.destroy())

                    # the journal popup steps out of the frame while the
                    # screen is captured, then comes back
                    def hide(self):
                        self._each_popup(lambda w: w.hide())

                    def show(self):
                        self._each_popup(lambda w: w.show())

                def _open_couch():
                    # "open couch mode" from anywhere — over a game, from
                    # the tray. The key a handheld's back button is mapped to
                    # in its maker's app.
                    # Already in couch, it only brings the window forward.
                    # THE same function couch's return after a game uses;
                    # no nudge: the key press already grants the foreground.
                    bring_couch_forward(window)

                HotkeyListener({
                    "journal": (hk_settings.get("journal", "ctrl+alt+j"),
                                _popup("journal", 480, 320)),
                    "summon": (hk_settings.get("summon", "ctrl+alt+o"),
                               _popup("summon", 560, 460)),
                    "couch": (hk_settings.get("couch", "ctrl+alt+c"),
                              _open_couch),
                }).start()

            # wave 7: keep the orbit:// handler current (per-user, idempotent)
            try:
                from app import shortcuts as shortcuts_mod
                shortcuts_mod.register_protocol()
            except Exception:
                log.debug("protocol reg failed", exc_info=True)

            # wave 7: orbit://launch/<id> passed to a COLD start — launch it
            # once the server is up (a running orbit was handed it in claim())
            if args.uri:
                from app import shortcuts as shortcuts_mod

                def _launch_uri():
                    shortcuts_mod.forward_uri_to_running(args.uri, port)
                threading.Timer(2.0, _launch_uri).start()

            # wave 7: boot straight into couch when a pad is already on
            auto = config.load_settings(base).get("autostart") or {}
            if auto.get("boot_to_couch"):
                def _couch_if_pad():
                    try:
                        if read_controllers():
                            window.evaluate_js(
                                "location.hash = '#/fullscreen'")
                    except Exception:
                        pass
                threading.Timer(3.0, _couch_if_pad).start()

            webview.start(**start_kwargs)
    finally:
        # Window closed / Ctrl+C / logoff / the installer's quit. From this
        # moment a second launch must not hand itself to us (RT-09).
        app.config["QUITTING"] = True
        # The running session FIRST — it used to wait behind the other
        # workers' joins, and a Windows logoff can end the process before
        # those return.
        watcher.flush_all()
        # quit while couch mode was open (the tray's Quit, a Windows logoff):
        # the sound goes back to the previous device if the user asked for that —
        # the window it had moved is gone with orbit, so only the sound
        app.config["COUCH_DEVICES"].leave(None)
        _stop_serving(server)
        if tray_icon is not None:          # no ghost icon in the tray (RT-22)
            try:
                tray_icon.stop()
                tray_thread.join(timeout=2)
            except Exception:
                log.debug("tray stop failed", exc_info=True)
        if pad_watcher is not None:
            pad_watcher.stop()
        presence_updater.stop()
        launch_outcomes.stop()
        watcher.stop()
        metadata_worker.stop()
        scan_scheduler.stop()
        achievement_poller.stop()
        wallpaper_auto.stop()               # the last pictures stay up
        updater.stop()
        # LAST, once the session is filed and every worker has stopped: a
        # downloaded, checked update installs now that the user has closed orbit
        # (switch on, not a Windows shutdown). The installer waits for this
        # process to be gone before it touches a file (`/afterquit=1`).
        updater.install_on_exit()


if __name__ == "__main__":
    main()
