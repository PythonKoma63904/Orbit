"""The launch route, end to end: never a 500, a shortcut that says so, one start.

PS-06 (route half), PS-14 and PS-22 (the double click, through the route).
A desktop shortcut (`orbit://launch/<id>`) is forwarded to the running orbit as
a plain POST and the second process exits; when the launch failed (a 409) the
status was ignored and NOTHING was shown — a game double-clicked on the
desktop just did not start, with no word about why.
"""
import pytest

from app import db, shortcuts
from app.server import create_app


@pytest.fixture
def orbit(tmp_path):
    app = create_app(tmp_path)
    conn = db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " install_dir, launch_uri, installed, added_at, updated_at)"
        " VALUES ('Pocket Comet', 'pocket comet', 'battlenet', 'pcmt', 'C:\\\\x',"
        " 'battlenet://PCMT', 1, '2026-01-01', '2026-01-01')")
    exe = tmp_path / "indie.exe"
    exe.write_bytes(b"MZ")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " install_dir, exe_path, installed, added_at, updated_at)"
        " VALUES ('Indie', 'indie', 'manual', NULL, ?, ?, 1, '2026-01-01', '2026-01-01')",
        (str(tmp_path), str(exe)))
    conn.commit()
    conn.close()
    app.config["WEBVIEW_WINDOW"] = None
    return app


def test_no_handler_for_a_launcher_link_is_a_409_with_words_not_a_500(orbit, monkeypatch):
    def refuse(uri):
        raise OSError(1155, "No application is associated with the specified file")
    monkeypatch.setattr("app.launcher.open_external", refuse)

    res = orbit.test_client().post("/api/games/1/launch")

    assert res.status_code == 409
    assert "Battle.net" in res.get_json()["error"]


def test_an_os_error_that_slips_past_the_launcher_is_still_not_a_500(orbit, monkeypatch):
    """Defence in depth: `launch_game` explains the failures it knows; the route
    must not turn the ones it doesn't into 'INTERNAL SERVER ERROR'."""
    def explode(game, **kw):
        raise OSError(1234, "something nobody planned for")
    monkeypatch.setattr("app.api.routes.launch_game", explode)

    res = orbit.test_client().post("/api/games/1/launch")

    assert res.status_code == 409
    assert "error" in res.get_json()


def test_an_elevation_request_is_retried_through_the_shell(orbit, monkeypatch):
    shell = []

    def spawner(argv, cwd):
        raise OSError(740, "The requested operation requires elevation")
    monkeypatch.setattr("app.launcher.subprocess.Popen", spawner)
    monkeypatch.setattr("app.launcher.open_external",
                        lambda target, **kw: shell.append((target, kw)))

    res = orbit.test_client().post("/api/games/2/launch")

    assert res.status_code == 200 and len(shell) == 1


def test_two_quick_clicks_on_play_start_a_direct_exe_game_once(orbit, monkeypatch):
    spawned = []
    monkeypatch.setattr("app.launcher.subprocess.Popen",
                        lambda argv, cwd: spawned.append(argv))
    client = orbit.test_client()

    first = client.post("/api/games/2/launch")
    second = client.post("/api/games/2/launch")

    assert first.status_code == 200 and second.status_code == 200
    assert second.get_json().get("already_starting") is True
    assert len(spawned) == 1


# --- PS-14: the shortcut says when it could not start the game -------------------------

def test_a_failed_shortcut_launch_raises_a_tray_balloon(orbit, monkeypatch):
    balloons = []
    orbit.config["TRAY_NOTIFY"] = lambda title, body: balloons.append((title, body))

    def refuse(uri):
        raise OSError(1155, "No application is associated")
    monkeypatch.setattr("app.launcher.open_external", refuse)

    res = orbit.test_client().post("/api/games/1/launch", json={"via": "shortcut"})

    assert res.status_code == 409
    assert len(balloons) == 1
    title, body = balloons[0]
    assert "Pocket Comet" in title and "Battle.net" in body


def test_a_launch_from_the_ui_does_not_also_raise_a_balloon(orbit, monkeypatch):
    """The UI shows its own toast for a 409; a balloon on top would be two."""
    balloons = []
    orbit.config["TRAY_NOTIFY"] = lambda title, body: balloons.append(1)
    monkeypatch.setattr("app.launcher.open_external",
                        lambda uri: (_ for _ in ()).throw(OSError(1155, "x")))
    orbit.test_client().post("/api/games/1/launch", json={})
    assert balloons == []


def test_a_balloon_that_fails_does_not_change_the_answer(orbit, monkeypatch):
    def broken(title, body):
        raise RuntimeError("tray gone")
    orbit.config["TRAY_NOTIFY"] = broken
    monkeypatch.setattr("app.launcher.open_external",
                        lambda uri: (_ for _ in ()).throw(OSError(1155, "x")))
    res = orbit.test_client().post("/api/games/1/launch", json={"via": "shortcut"})
    assert res.status_code == 409


def test_a_shortcut_launch_that_works_raises_nothing(orbit, monkeypatch):
    balloons = []
    orbit.config["TRAY_NOTIFY"] = lambda title, body: balloons.append(1)
    monkeypatch.setattr("app.launcher.open_external", lambda uri: None)
    res = orbit.test_client().post("/api/games/1/launch", json={"via": "shortcut"})
    assert res.status_code == 200 and balloons == []


def test_the_forwarded_request_says_it_came_from_a_shortcut():
    sent = {}

    def post(url, json=None, timeout=None):
        sent.update(url=url, json=json)
    assert shortcuts.forward_uri_to_running("orbit://launch/9", 8756, post=post) is True
    assert sent == {"url": "http://127.0.0.1:8756/api/games/9/launch",
                    "json": {"via": "shortcut"}}


def test_forwarding_is_still_handled_when_the_launch_was_refused():
    """The URI reached the running orbit, which owns the answer: the second
    process must exit either way (starting a second window is worse)."""
    class Refused:
        status_code = 409

        def json(self):
            return {"error": "Executable not found: X — re-link the game"}
    assert shortcuts.forward_uri_to_running(
        "orbit://launch/9", 8756, post=lambda *a, **k: Refused()) is True


def test_forwarding_to_nobody_home_is_not_handled():
    def down(*a, **k):
        raise ConnectionError("refused")
    assert shortcuts.forward_uri_to_running("orbit://launch/9", 8756, post=down) is False
