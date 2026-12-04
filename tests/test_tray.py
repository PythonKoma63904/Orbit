from app.tray import TrayController


def test_tray_controller_routes_actions():
    calls = []
    c = TrayController(
        show_window=lambda: calls.append("show"),
        hide_window=lambda: calls.append("hide"),
        run_scan=lambda: calls.append("scan"),
        quit_app=lambda: calls.append("quit"))
    c.open()
    c.minimize()
    c.scan()
    c.quit()
    assert calls == ["show", "hide", "scan", "quit"]


def _tray(now_playing):
    return TrayController(show_window=lambda: None, hide_window=lambda: None,
                          run_scan=lambda: None, quit_app=lambda: None,
                          now_playing=now_playing)


def test_tray_shows_what_is_playing_and_for_how_long():
    """With the window in the tray there was no way to see what orbit thinks
    is running."""
    assert _tray(lambda: ("Terraria", 8040)).playing_label() \
        == "● Playing: Terraria — 2 h 14 min"
    assert _tray(lambda: ("Factorio", 900)).playing_label() \
        == "● Playing: Factorio — 15 min"
    assert _tray(lambda: ("Mudfrog", 12)).playing_label() \
        == "● Playing: Mudfrog — just started"


def test_tray_playing_label_is_empty_when_nothing_runs_or_it_throws():
    assert _tray(lambda: None).playing_label() == ""
    assert _tray(None).playing_label() == ""

    def boom():
        raise RuntimeError("watcher gone")

    assert _tray(boom).playing_label() == ""     # never breaks the menu
