"""orbit:// protocol + per-game shortcuts (wave 7, additions round 2).

A shortcut is a plain `.url` (InternetShortcut) file pointing at
`orbit://launch/<id>` — launching through orbit keeps the splash, playtime
tracking and Discord presence. The protocol handler is a per-user registry
entry (HKCU, no admin). Icons: the game's cover converted once to a real
multi-size .ico via Pillow (already a dep).

Pure parts (URI parsing, .url content) are unit-tested; winreg glue is thin.
"""
from __future__ import annotations

import logging
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

PROTOCOL = "orbit"


def parse_uri(uri: str):
    """'orbit://launch/27' -> ('launch', 27); junk -> None."""
    if not (uri or "").lower().startswith(f"{PROTOCOL}://"):
        return None
    parts = uri.split("://", 1)[1].strip("/").split("/")
    if len(parts) == 2 and parts[0] == "launch" and parts[1].isdigit():
        return ("launch", int(parts[1]))
    return None


def url_file_content(game_id: int, icon_path: str | None = None) -> str:
    """The .url (InternetShortcut) text for a game shortcut."""
    lines = ["[InternetShortcut]", f"URL={PROTOCOL}://launch/{game_id}"]
    if icon_path:
        lines += [f"IconFile={icon_path}", "IconIndex=0"]
    return "\n".join(lines) + "\n"


def make_game_ico(cover_file: Path, dest: Path) -> Path | None:
    """Cover art -> a real multi-size .ico (a .url IconFile must be an ico).
    Fail-soft None (the shortcut then uses orbit's own icon)."""
    try:
        from PIL import Image
        img = Image.open(cover_file).convert("RGBA")
        # centre-crop the square — the old top-left crop cut covers off
        # mid-artwork (feedback S14)
        w, h = img.size
        side = min(w, h)
        left, top = (w - side) // 2, (h - side) // 2
        img = img.crop((left, top, left + side, top + side)).resize((256, 256))
        dest.parent.mkdir(parents=True, exist_ok=True)
        img.save(dest, sizes=[(16, 16), (32, 32), (48, 48), (256, 256)])
        return dest
    except Exception:
        logger.exception("shortcut icon failed")
        return None


def create_shortcut(game: dict, dest_dir: Path, *, media_dir: Path,
                    fallback_icon: Path | None = None) -> Path:
    """Write `<title>.url` into dest_dir; returns the file path."""
    safe = "".join(c for c in (game.get("title") or f"game-{game['id']}")
                   if c not in '\\/:*?"<>|').strip() or f"game-{game['id']}"
    icon = None
    if game.get("cover_path"):
        icon = make_game_ico(media_dir / game["cover_path"],
                             media_dir / "shortcut-icons" / f"{game['id']}.ico")
    if icon is None and fallback_icon and Path(fallback_icon).exists():
        icon = fallback_icon
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / f"{safe}.url"
    dest.write_text(url_file_content(game["id"],
                                     str(icon) if icon else None),
                    encoding="utf-8")
    return dest


def _dev_python_command() -> str:
    """`pythonw` + this checkout on sys.path. Plain `-m app` only works when
    the working directory happens to be the repo root — Explorer runs a
    protocol handler from system32, so the handler silently did nothing
    (pythonw has no console to show the ModuleNotFoundError)."""
    py = Path(sys.executable)
    pythonw = py.with_name("pythonw.exe")
    exe = pythonw if pythonw.exists() else py
    root = Path(__file__).resolve().parent.parent
    return (f'"{exe}" -c "import sys;sys.path.insert(0,r\'{root}\');'
            'from app.__main__ import main;main()"')


def launcher_command() -> str:
    """The command the protocol handler runs. Frozen exe when packaged,
    else this checkout's python."""
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" "%1"'
    return f'{_dev_python_command()} "%1"'


def register_protocol(command: str | None = None) -> bool:
    """HKCU orbit:// handler (per-user, no admin). Idempotent; fail-soft.

    A dev run does NOT re-register: boot calls this every time, so running
    the source checkout used to hijack the installed app's handler — every
    game shortcut on the desktop then pointed at a python that isn't there
    any more (or at the wrong build). Pass `command` explicitly to override.
    """
    if command is None and not getattr(sys, "frozen", False):
        logger.debug("dev run: leaving the installed orbit:// handler alone")
        return False
    try:
        import winreg
        cmd = command or launcher_command()
        root = winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                                rf"Software\Classes\{PROTOCOL}")
        winreg.SetValueEx(root, None, 0, winreg.REG_SZ, "URL:orbit")
        winreg.SetValueEx(root, "URL Protocol", 0, winreg.REG_SZ, "")
        cmdkey = winreg.CreateKey(
            winreg.HKEY_CURRENT_USER,
            rf"Software\Classes\{PROTOCOL}\shell\open\command")
        winreg.SetValueEx(cmdkey, None, 0, winreg.REG_SZ, cmd)
        return True
    except Exception:
        logger.exception("protocol registration failed")
        return False


def forward_uri_to_running(uri: str, port: int, *, post=None) -> bool:
    """When orbit already runs, hand the URI to it and exit. True = handled.

    "Handled" means the running orbit RECEIVED it — it owns the answer. The body
    says `via: shortcut`, which is how that orbit knows there is no screen of
    ours to report a failed launch on and raises a tray balloon instead (this
    process is about to exit). A refusal is logged here as well."""
    parsed = parse_uri(uri)
    if not parsed:
        return False
    try:
        if post is None:
            import requests
            post = requests.post
        resp = post(f"http://127.0.0.1:{port}/api/games/{parsed[1]}/launch",
                    json={"via": "shortcut"}, timeout=10)
    except Exception:
        return False
    status = getattr(resp, "status_code", None)
    if isinstance(status, int) and status >= 400:
        try:
            why = (resp.json() or {}).get("error")
        except Exception:
            why = None
        logger.warning("orbit refused the shortcut launch of game %s (%s): %s",
                       parsed[1], status, why)
    return True
