"""System tray for orbit — drop-to-tray while gaming + an Open/Scan/Quit menu.

Reliable hide/show (the window is hidden while you game, not destroyed — playtime
keeps tracking on the server thread; full WebView2-RAM freeing via destroy/
recreate is a deliberate later step). The controller logic is **injected** (no
real tray/window needed) so it's unit-tested like `login_window.LoginCapture`;
the pystray glue in `make_tray_icon` runs in a daemon thread and is verified by hand.
"""
from __future__ import annotations


class TrayController:
    """Routes tray-menu actions to injected app callbacks."""

    def __init__(self, *, show_window, hide_window, run_scan, quit_app,
                 now_playing=None):
        self._show = show_window
        self._hide = hide_window
        self._scan = run_scan
        self._quit = quit_app
        self._now_playing = now_playing   # () -> (title, secs) | None

    def open(self):
        self._show()

    def minimize(self):
        self._hide()

    def scan(self):
        self._scan()

    def quit(self):
        self._quit()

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
        return f"● Playing: {title} — {spent}"


def make_tray_icon(controller: TrayController, icon_path: str):
    """Build a pystray Icon wired to the controller. Run it in a daemon thread
    via `icon.run()`. Not unit-tested — needs the real Windows tray."""
    import pystray
    from PIL import Image

    image = Image.open(icon_path)
    menu = pystray.Menu(
        # a live line: pystray re-evaluates callables every time the menu opens
        pystray.MenuItem(lambda item: controller.playing_label(),
                         lambda icon, item: controller.open(),
                         visible=lambda item: bool(controller.playing_label())),
        pystray.MenuItem("Open orbit", lambda icon, item: controller.open(),
                         default=True),
        pystray.MenuItem("Hide orbit", lambda icon, item: controller.minimize()),
        pystray.MenuItem("Scan", lambda icon, item: controller.scan()),
        pystray.MenuItem("Quit", lambda icon, item: controller.quit()),
    )
    return pystray.Icon("orbit", image, "orbit", menu)
