"""Game-launch splash (additions round).

Click Play and a frameless, always-on-top, fullscreen window shows the game's
hero art + logo while the store client does its hand-off — covering Steam's
"preparing to launch" popups (an explicit requirement). It closes the
moment the playtime watcher first sees the game's process, when the page
asks (Esc / click), or after a failsafe timeout so it can never trap anyone.

Window mode only (``--browser`` has no webview); everything is injected so
tests run without pywebview: ``window_factory(url, api) -> window`` with a
``.destroy()``, plus the watcher, a settings loader and ``sleep``.
"""
from __future__ import annotations

import html
import logging
import threading
import time

logger = logging.getLogger(__name__)

DEFAULT_TIMEOUT = 25.0      # failsafe: the game never appeared -> get out of the way
LINGER_SECS = 1.2           # tiny grace after the process is seen (window fade-in)
POLL_SECS = 0.4

PROVIDER_LABELS = {
    "steam": "Steam", "epic": "Epic Games", "gog": "GOG",
    "battlenet": "Battle.net", "xbox": "Xbox", "ubisoft": "Ubisoft Connect",
    "manual": "the game",
}


class _CloseApi:
    """js_api for the splash page: Esc / click -> pywebview.api.close()."""

    def __init__(self):
        self.closed = threading.Event()

    def close(self):
        self.closed.set()


class SplashController:
    def __init__(self, window_factory, watcher, settings_loader, base_url,
                 sleep=time.sleep):
        self._factory = window_factory
        self._watcher = watcher
        self._load = settings_loader
        self._base_url = base_url.rstrip("/")
        self._sleep = sleep

    def enabled(self, game: dict) -> bool:
        if self._factory is None or game.get("no_splash"):
            return False
        try:
            display = self._load().get("display", {})
        except Exception:
            display = {}
        return display.get("launch_splash", True) is not False

    def show_for(self, game: dict, timeout: float = DEFAULT_TIMEOUT,
                 wait: bool = False, before_wait=None) -> bool:
        """Open the splash for a just-launched game. Returns False when the
        splash is off (setting / per-game / no window). ``wait=True`` runs
        synchronously (tests); production leaves it False (daemon thread)."""
        if not self.enabled(game):
            return False
        api = _CloseApi()
        try:
            window = self._factory(f"{self._base_url}/splash/{game['id']}", api)
        except Exception:
            logger.exception("splash window failed to open")
            return False
        if before_wait is not None:
            before_wait()
        if wait:
            self._watch(window, api, game["id"], timeout)
        else:
            threading.Thread(target=self._watch, daemon=True, name="splash",
                             args=(window, api, game["id"], timeout)).start()
        return True

    def _watch(self, window, api, game_id: int, timeout: float) -> None:
        deadline = time.monotonic() + timeout
        try:
            while time.monotonic() < deadline and not api.closed.is_set():
                try:
                    if game_id in (self._watcher.active_game_ids() or []):
                        self._sleep(LINGER_SECS)   # let the game window settle
                        break
                except Exception:
                    break
                self._sleep(POLL_SECS)
        finally:
            try:
                window.destroy()
            except Exception:
                logger.debug("splash destroy failed", exc_info=True)


def splash_html(game: dict) -> str:
    """The splash page (served at /splash/<id>): hero art + logo + a launching
    line. Self-contained inline CSS/JS; Esc or click closes via the js api."""
    esc = html.escape
    art = game.get("background_path") or game.get("cover_path")
    art_url = f"/media/{art}" if art else None
    logo = game.get("logo_path")
    label = PROVIDER_LABELS.get(game.get("provider") or "", "the launcher")
    provider = game.get("provider") or ""
    via = "Launching…" if provider in ("manual",) or provider.startswith("folder-") \
        else f"Launching via {label}…"
    name = esc(game.get("title") or "")
    return f"""<!doctype html>
<html><head><meta charset="utf-8"><title>{name}</title><style>
  html, body {{ margin: 0; height: 100%; background: #0b0c10; overflow: hidden;
    font-family: Segoe UI, system-ui, sans-serif; cursor: none; }}
  .art {{ position: absolute; inset: 0; background: url('{art_url or ""}')
    center 25%/cover no-repeat; transform: scale(1.06);
    animation: drift 14s ease-out forwards; }}
  .shade {{ position: absolute; inset: 0; background:
    radial-gradient(85% 90% at 50% 100%, rgba(0,0,0,.72), transparent 72%); }}
  .stack {{ position: absolute; left: 50%; bottom: 12vh;
    transform: translateX(-50%); text-align: center; }}
  .logo {{ max-width: 44vw; max-height: 22vh;
    filter: drop-shadow(0 10px 30px #000); }}
  h1 {{ color: #fff; font-size: 5vh; margin: 0; text-shadow: 0 3px 22px #000; }}
  .line {{ margin-top: 3vh; color: #cdd2dc; font-size: 2.1vh;
    display: flex; gap: 1.2vh; align-items: center; justify-content: center; }}
  .spin {{ width: 2vh; height: 2vh; border: 2px solid #cdd2dc;
    border-right-color: transparent; border-radius: 50%;
    animation: rot .8s linear infinite; }}
  @keyframes rot {{ to {{ transform: rotate(360deg); }} }}
  @keyframes drift {{ from {{ transform: scale(1.06) translate(0, 0); }}
    to {{ transform: scale(1.13) translate(-1%, 1%); }} }}
</style></head><body>
  {f'<div class="art"></div>' if art_url else ""}
  <div class="shade"></div>
  <div class="stack">
    {f'<img class="logo" src="/media/{esc(logo)}" alt="">' if logo else f"<h1>{name}</h1>"}
    <div class="line"><span class="spin"></span> {esc(via)}</div>
  </div>
  <script>
    function bail() {{
      if (window.pywebview && pywebview.api && pywebview.api.close) pywebview.api.close();
    }}
    addEventListener("keydown", (e) => {{ if (e.key === "Escape") bail(); }});
    addEventListener("click", bail);
  </script>
</body></html>"""
