"""System tray for orbit — drop-to-tray while gaming, the last five games, and
an Open/Hide/Scan/Quit menu.

Reliable hide/show (the window is hidden while you game, not destroyed — playtime
keeps tracking on the server thread). The controller logic is **injected** (no
real tray/window needed) so it's unit-tested like `login_window.LoginCapture`;
the pystray glue in `make_tray_icon` runs in a daemon thread and is verified by hand.

The menu is built when it OPENS (`menu_items`, on every right-click): pystray's
Windows backend otherwise builds it once and again only after a menu click, so
a live line ("● Playing: X — 2 h 14 min") or a list of recent games would show
whatever was true the last time the user clicked something in it.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

RECENT_LIMIT = 5          # "your last five games", above Open orbit
_LABEL_MAX = 60           # a menu line, not a paragraph
WM_RBUTTONUP = 0x0205     # the right-click that opens the menu


def _menu_text(title: str) -> str:
    """A game's name as a Windows menu shows it: a lone `&` is a keyboard
    mnemonic there (it vanishes and underlines the next letter), so it is
    doubled; and a very long name is cut."""
    title = (title or "").strip() or "Untitled"
    if len(title) > _LABEL_MAX:
        title = title[:_LABEL_MAX - 1].rstrip() + "…"
    return title.replace("&", "&&")


class TrayController:
    """Routes tray-menu actions to injected app callbacks."""

    def __init__(self, *, show_window, hide_window, run_scan, quit_app,
                 now_playing=None, recent_games=None, launch_game=None):
        self._show = show_window
        self._hide = hide_window
        self._scan = run_scan
        self._quit = quit_app
        self._now_playing = now_playing   # () -> (title, secs) | None
        self._recent = recent_games       # () -> [(game id, title)], newest first
        self._launch = launch_game        # (game id) -> None: the app's Play

    def open(self):
        self._show()

    def minimize(self):
        self._hide()

    def scan(self):
        self._scan()

    def quit(self):
        self._quit()

    def launch(self, game_id: int):
        if self._launch is not None:
            self._launch(game_id)

    def recent(self) -> list[tuple[int, str]]:
        """(game id, menu text) of the last RECENT_LIMIT games, newest first.
        Empty when there are none or the library can't be read — a tray menu
        must always open."""
        try:
            rows = list(self._recent() if self._recent else [])
        except Exception:
            logger.debug("the tray's recent games could not be read",
                         exc_info=True)
            return []
        return [(gid, _menu_text(title)) for gid, title in rows[:RECENT_LIMIT]]

    def playing_label(self) -> str:
        """The first tray-menu line: what's running right now, and for how
        long. Empty string when nothing is (the caller hides the row) —
        with the window in the tray there was no way to see this at all."""
        try:
            playing = self._now_playing() if self._now_playing else None
        except Exception:
            playing = None
        if not playing:
            return ""
        title, secs = playing
        secs = int(secs or 0)
        h, m = secs // 3600, (secs % 3600) // 60
        spent = f"{h} h {m} min" if h else (f"{m} min" if m else "just started")
        return f"● Playing: {_menu_text(title)} — {spent}"


def menu_items(controller: TrayController) -> list:
    """The tray menu as it is right now: what's playing, the last five games,
    then the entries it always had. A left-click on the icon opens orbit
    (the default item)."""
    import pystray

    def launcher(gid):
        return lambda: controller.launch(gid)   # pystray counts the arguments

    items = []
    playing = controller.playing_label()
    if playing:
        items.append(pystray.MenuItem(playing, lambda: controller.open()))
    recent = controller.recent()
    for gid, label in recent:
        items.append(pystray.MenuItem(label, launcher(gid)))
    if recent:
        items.append(pystray.Menu.SEPARATOR)
    items += [
        pystray.MenuItem("Open orbit", lambda: controller.open(), default=True),
        pystray.MenuItem("Hide orbit", lambda: controller.minimize()),
        pystray.MenuItem("Scan", lambda: controller.scan()),
        pystray.MenuItem("Quit", lambda: controller.quit()),
    ]
    return items


def launch_through_orbit(game_id: int, port: int, *, post=None) -> bool:
    """Start a game from the tray through the SAME route the app's Play button
    calls (`POST /api/games/<id>/launch`): splash, playtime, sidekicks, Discord
    and minimise-on-launch all come with it. It is the desktop shortcut's
    door, so a game that can't start is told as a tray balloon — the window
    may well be tucked away."""
    from app import shortcuts
    return shortcuts.forward_uri_to_running(
        f"{shortcuts.PROTOCOL}://launch/{int(game_id)}", port, post=post)


def make_tray_icon(controller: TrayController, icon_path: str):
    """Build a pystray Icon wired to the controller. Run it in a daemon thread
    via `icon.run()`. Not unit-tested — needs the real Windows tray."""
    import pystray
    from PIL import Image

    class _FreshMenuIcon(pystray.Icon):
        """Rebuilds the menu on the right-click that opens it (Windows)."""

        def _on_notify(self, wparam, lparam):
            if lparam == WM_RBUTTONUP:
                try:
                    self.update_menu()
                except Exception:
                    logger.debug("tray menu refresh failed", exc_info=True)
            super()._on_notify(wparam, lparam)

    from app.images import open_image
    image = open_image(icon_path)
    menu = pystray.Menu(lambda: menu_items(controller))
    return _FreshMenuIcon("orbit", image, "orbit", menu)
