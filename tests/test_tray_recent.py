"""The tray lists the last five games and starts them like Play — and the menu is
built when it OPENS, not once at start.

pystray's Windows backend builds the menu once and rebuilds it only after a
menu item is clicked, so the "● Playing: X — 2 h 14 min" line (whose comment
promised a re-evaluation "every time the menu opens") never appeared while a
game ran unless the user had clicked something in the menu since, and then froze at
that minute. The menu is now rebuilt on every right-click.
"""
from pathlib import Path

import pytest

from app import db, shortcuts
from app.db import games_repo
from app.tray import (RECENT_LIMIT, TrayController, launch_through_orbit,
                      make_tray_icon, menu_items)

ROOT = Path(__file__).resolve().parent.parent
ICON = ROOT / "app" / "web" / "favicon.ico"
WM_RBUTTONUP = 0x0205


def _tray(**kw):
    base = dict(show_window=lambda: None, hide_window=lambda: None,
                run_scan=lambda: None, quit_app=lambda: None)
    base.update(kw)
    return TrayController(**base)


def _texts(items):
    import pystray
    return ["---" if i is pystray.Menu.SEPARATOR else i.text for i in items]


# --- the controller -------------------------------------------------------------

def test_recent_games_are_the_last_five_with_menu_safe_names():
    rows = [(i, f"Game {i}") for i in range(1, 9)]
    rows[0] = (1, "Ratchet & Clank")
    tray = _tray(recent_games=lambda: rows)
    recent = tray.recent()
    assert len(recent) == RECENT_LIMIT == 5
    # a lone & is a keyboard mnemonic in a Windows menu: it would vanish and
    # underline the space after it
    assert recent[0] == (1, "Ratchet && Clank")
    assert [gid for gid, _ in recent] == [1, 2, 3, 4, 5]


def test_recent_games_never_break_the_menu():
    def boom():
        raise RuntimeError("database is locked")
    assert _tray(recent_games=boom).recent() == []
    assert _tray().recent() == []


def test_clicking_a_recent_game_launches_it():
    launched = []
    tray = _tray(recent_games=lambda: [(7, "Hades")],
                 launch_game=launched.append)
    items = menu_items(tray)
    hades = next(i for i in items if getattr(i, "text", "") == "Hades")
    hades(None)                       # what pystray does on a click
    assert launched == [7]


# --- the menu ---------------------------------------------------------------------

def test_the_menu_puts_recent_games_above_the_old_entries():
    tray = _tray(recent_games=lambda: [(1, "Hades"), (2, "Terraria")],
                 now_playing=lambda: ("Hades", 600))
    assert _texts(menu_items(tray)) == [
        "● Playing: Hades — 10 min", "Hades", "Terraria", "---",
        "Open orbit", "Hide orbit", "Scan", "Quit"]


def test_with_no_history_the_menu_is_what_it_always_was():
    assert _texts(menu_items(_tray())) == ["Open orbit", "Hide orbit", "Scan",
                                           "Quit"]
    open_item = menu_items(_tray())[0]
    assert open_item.default, "a left-click on the icon must still open orbit"


def test_the_menu_is_rebuilt_every_time_it_opens(monkeypatch):
    """The live line and the five games are read when the user right-clicks — a
    session that ended a minute ago is already in the list."""
    pystray = pytest.importorskip("pystray")
    if not hasattr(pystray.Icon, "_on_notify"):
        pytest.fail("pystray's Windows backend changed: the menu refresh "
                    "hooks _on_notify — revisit app/tray.py")
    shown, rebuilt = [], []
    monkeypatch.setattr(pystray.Icon, "_on_notify",
                        lambda self, w, l: shown.append(l))
    recent = [(1, "Hades")]
    icon = make_tray_icon(_tray(recent_games=lambda: list(recent)), str(ICON))
    monkeypatch.setattr(icon, "update_menu",
                        lambda: rebuilt.append(_texts(icon.menu.items)))
    recent.insert(0, (2, "Terraria"))            # a session just ended
    icon._on_notify(0, WM_RBUTTONUP)
    assert rebuilt == [["Terraria", "Hades", "---", "Open orbit", "Hide orbit",
                        "Scan", "Quit"]]
    assert shown == [WM_RBUTTONUP], "the menu was not shown after the rebuild"


# --- the same door as Play ----------------------------------------------------------

def test_a_tray_launch_goes_through_the_launch_route_play_uses():
    posted = []

    class Resp:
        status_code = 200

    launch_through_orbit(42, 8756, post=lambda url, **kw: posted.append(
        (url, kw)) or Resp())
    url, kw = posted[0]
    assert url == "http://127.0.0.1:8756/api/games/42/launch"
    # the window may be tucked away: a failure is told as a tray balloon
    assert kw["json"] == {"via": "shortcut"}
    api_js = (ROOT / "app" / "web" / "js" / "api.js").read_text(encoding="utf-8")
    assert "`/api/games/${id}/launch`" in api_js, "Play no longer uses this route"


def test_the_app_wires_the_tray_to_the_shared_launch(monkeypatch):
    main = (ROOT / "app" / "__main__.py").read_text(encoding="utf-8")
    assert "recent_games=" in main and "launch_through_orbit" in main


# --- which games ---------------------------------------------------------------------

def _conn(tmp_path):
    conn = db.connect(tmp_path / "t.db")
    db.migrate(conn)
    return conn


def _add(conn, gid, title, *, local=None, account=None, installed=1, hidden=0,
         uri="steam://rungameid/1"):
    conn.execute(
        "INSERT INTO games (id, title, sort_title, provider, provider_game_id,"
        " added_at, updated_at, installed, hidden, launch_uri, last_played_at,"
        " account_last_played_at) VALUES (?, ?, ?, 'steam', ?, '2026-01-01',"
        " '2026-01-01', ?, ?, ?, ?, ?)",
        (gid, title, title.lower(), str(gid), installed, hidden, uri, local,
         account))
    conn.commit()


def test_recently_played_is_newest_first_by_the_one_last_played_rule(tmp_path):
    conn = _conn(tmp_path)
    _add(conn, 1, "Local old", local="2026-11-01T10:00:00+00:00")
    # played on Steam itself after orbit last saw it: the account date wins
    _add(conn, 2, "Account newer", local="2026-10-01T10:00:00+00:00",
         account="2026-12-01T10:00:00+00:00")
    _add(conn, 3, "Local newest", local="2026-12-05T10:00:00+00:00")
    _add(conn, 4, "Never played")
    _add(conn, 5, "Uninstalled", local="2026-12-06T10:00:00+00:00", installed=0)
    _add(conn, 6, "Hidden", local="2026-12-06T10:00:00+00:00", hidden=1)
    _add(conn, 7, "Nothing to start", local="2026-12-06T10:00:00+00:00", uri=None)
    got = games_repo.recently_played(conn, 5)
    assert [g["title"] for g in got] == ["Local newest", "Account newer",
                                         "Local old"]
    assert games_repo.recently_played(conn, 1)[0]["id"] == 3


def test_recently_played_uses_effective_last_played(tmp_path):
    """One definition of "when last": games_repo.effective_last_played."""
    src = (ROOT / "app" / "db" / "games_repo.py").read_text(encoding="utf-8")
    body = src.split("def recently_played", 1)[1].split("\ndef ", 1)[0]
    assert "effective_last_played" in body


def test_shortcut_uri_is_still_the_one_forwarder(monkeypatch):
    seen = []
    monkeypatch.setattr(shortcuts, "forward_uri_to_running",
                        lambda uri, port, post=None: seen.append((uri, port)))
    launch_through_orbit(9, 1234)
    assert seen == [("orbit://launch/9", 1234)]
