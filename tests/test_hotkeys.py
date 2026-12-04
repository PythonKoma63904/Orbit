"""Global hotkeys (wave 6): combo parsing + registration/dispatch with fake
Win32 — no real RegisterHotKey in tests."""
from app import hotkeys
from app.hotkeys import MOD_ALT, MOD_CONTROL, WM_HOTKEY, HotkeyListener


def test_parse_hotkey():
    assert hotkeys.parse_hotkey("ctrl+alt+j") == (MOD_CONTROL | MOD_ALT,
                                                  ord("J"))
    assert hotkeys.parse_hotkey("Ctrl + Alt + O") == (MOD_CONTROL | MOD_ALT,
                                                      ord("O"))
    assert hotkeys.parse_hotkey("shift+5") == (0x4, ord("5"))
    assert hotkeys.parse_hotkey("j") is None            # no modifier
    assert hotkeys.parse_hotkey("ctrl+enter") is None   # not a single key
    assert hotkeys.parse_hotkey("bogus+j") is None
    assert hotkeys.parse_hotkey("") is None


def test_function_keys_and_space_end_a_combo_but_never_stand_alone():
    """S5: `ctrl+alt+f5` and `ctrl+alt+space` saved "✓" and were silently
    skipped by the listener; a bare `f9` would steal the key from every game."""
    assert hotkeys.parse_hotkey("ctrl+alt+f5") == (MOD_CONTROL | MOD_ALT, 0x74)
    assert hotkeys.parse_hotkey("ctrl+alt+F24") == (MOD_CONTROL | MOD_ALT, 0x87)
    assert hotkeys.parse_hotkey("ctrl+alt+space") == (MOD_CONTROL | MOD_ALT, 0x20)
    assert hotkeys.parse_hotkey("f9") is None
    assert hotkeys.parse_hotkey("ctrl+alt+f25") is None
    assert hotkeys.parse_hotkey("ctrl+alt+é") is None      # no Windows key code
    for bad in ("f9", "ctrl+alt+enter", "bogus+j", ""):
        assert hotkeys.hotkey_problem(bad), bad
    assert hotkeys.hotkey_problem("ctrl+alt+j") is None


def test_a_key_no_keyboard_has_may_stand_alone():
    """r35: a handheld's back button (MSI Claw M1/M2, ROG Ally M1/M2, Legion Go
    Y1-Y3) reaches Windows only as whatever key the maker's app maps it to,
    and some of those apps send ONE key, not a combo. F13-F24 are on no
    ordinary keyboard, so a bare one takes nothing from a game or a text box —
    unlike a bare F9, which still may not stand alone."""
    assert hotkeys.parse_hotkey("f13") == (0, 0x7C)
    assert hotkeys.parse_hotkey("F18") == (0, 0x81)
    assert hotkeys.parse_hotkey("f24") == (0, 0x87)
    assert hotkeys.hotkey_problem("f18") is None
    for bad in ("f12", "f1", "j", "space", "f25"):
        assert hotkeys.parse_hotkey(bad) is None, bad
        assert hotkeys.hotkey_problem(bad), bad
    assert "f13" in hotkeys.hotkey_problem("f12").lower()   # says what WOULD work


def test_listener_registers_and_dispatches():
    fired = []
    registered = []

    listener = HotkeyListener(
        {"journal": ("ctrl+alt+j", lambda: fired.append("journal")),
         "summon": ("ctrl+alt+o", lambda: fired.append("summon")),
         "broken": ("nope", lambda: fired.append("broken"))},
        register=lambda hid, mods, vk: registered.append((hid, mods, vk)) or True,
        next_message=lambda: None)
    ok = listener.run_once_setup()
    assert ok == ["journal", "summon"]                 # invalid combo skipped
    assert len(registered) == 2
    assert listener.dispatch(1) and fired == ["journal"]
    assert listener.dispatch(2) and fired == ["journal", "summon"]
    assert not listener.dispatch(99)


def test_listener_loop_dispatches_until_quit():
    fired = []
    msgs = [(WM_HOTKEY, 1), (0x0111, 5), (WM_HOTKEY, 1), None]

    listener = HotkeyListener(
        {"journal": ("ctrl+alt+j", lambda: fired.append("x"))},
        register=lambda *a: True,
        next_message=lambda: msgs.pop(0))
    listener._loop()
    assert fired == ["x", "x"]


def test_failed_registration_is_soft():
    listener = HotkeyListener(
        {"journal": ("ctrl+alt+j", lambda: None)},
        register=lambda *a: False, next_message=lambda: None)
    assert listener.run_once_setup() == []


# ---- popup pages + support routes -------------------------------------------

def _app_with_game(tmp_path):
    from app import db as _db
    from app.server import create_app
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at, last_played_at) VALUES ('Lantern Drift', 'lantern drift',"
        " 'steam', '9000001', '2026-01-01', '2026-01-01', '2026-07-01')")
    conn.commit()
    gid = conn.execute("SELECT id FROM games").fetchone()[0]
    conn.close()
    return app, gid


class FakeWatcher:
    def __init__(self, ids):
        self._ids = ids

    def active_game_ids(self):
        return self._ids


def test_now_playing_route(tmp_path):
    app, gid = _app_with_game(tmp_path)
    app.config["WATCHER"] = FakeWatcher([gid])
    c = app.test_client()
    assert c.get("/api/now-playing").get_json()["game"]["title"] == "Lantern Drift"
    app.config["WATCHER"] = FakeWatcher([])
    assert c.get("/api/now-playing").get_json() == {"game": None}


def test_journal_page_prefers_running_else_last_played(tmp_path):
    app, gid = _app_with_game(tmp_path)
    app.config["WATCHER"] = FakeWatcher([])
    page = app.test_client().get("/hotkey/journal").get_data(as_text=True)
    assert "Lantern Drift" in page        # falls back to last played
    assert f"/api/games/{gid}/journal" in page


def test_summon_page_serves(tmp_path):
    app, _ = _app_with_game(tmp_path)
    page = app.test_client().get("/hotkey/summon").get_data(as_text=True)
    assert "Type a game" in page


def test_screenshot_route_saves_title_prefixed(tmp_path):
    app, gid = _app_with_game(tmp_path)
    caps = tmp_path / "caps"
    app.config["CAPTURES_DIR"] = lambda: caps

    class FakeImg:
        def save(self, dest):
            dest.write_bytes(b"png")

    app.config["SCREEN_GRABBER"] = lambda: FakeImg()
    c = app.test_client()
    res = c.post("/api/captures/screenshot", json={"game_id": gid})
    assert res.status_code == 200
    saved = res.get_json()["saved"]
    assert saved.startswith("Lantern Drift orbit ") and saved.endswith(".png")
    assert (caps / saved).exists()
    # the title prefix means find_captures auto-imports it
    from app import captures as caps_mod
    found = caps_mod.find_captures({"title": "Lantern Drift", "provider": "manual"},
                                   captures_dir=caps)
    assert [f["name"] for f in found] == [saved]
    assert c.post("/api/captures/screenshot",
                  json={"game_id": 999}).status_code == 404
