"""Wave 7: orbit:// + shortcuts, autostart value, polite window close,
sidekick apps. Registry/Win32/psutil glue is injected — no system writes."""
import json

from PIL import Image

from app import autostart, shortcuts, window_close
from app import db as _db
from app.server import create_app


# ---- shortcuts / orbit:// ----------------------------------------------------

def test_parse_uri():
    assert shortcuts.parse_uri("orbit://launch/27") == ("launch", 27)
    assert shortcuts.parse_uri("ORBIT://launch/3/") == ("launch", 3)
    assert shortcuts.parse_uri("orbit://nope/3") is None
    assert shortcuts.parse_uri("steam://run/1") is None
    assert shortcuts.parse_uri("") is None


def test_url_file_content():
    txt = shortcuts.url_file_content(27, "C:\\x\\27.ico")
    assert "URL=orbit://launch/27" in txt
    assert "IconFile=C:\\x\\27.ico" in txt
    assert "IconFile" not in shortcuts.url_file_content(27)


def test_create_shortcut_writes_url_and_ico(tmp_path):
    media = tmp_path / "media"
    (media / "covers").mkdir(parents=True)
    Image.new("RGB", (60, 90), "purple").save(media / "covers" / "27.png")
    game = {"id": 27, "title": "Factorio: Space? Age", "cover_path": "covers/27.png"}
    dest = shortcuts.create_shortcut(game, tmp_path / "desk", media_dir=media)
    assert dest.name == "Factorio Space Age.url"       # unsafe chars stripped
    body = dest.read_text(encoding="utf-8")
    assert "URL=orbit://launch/27" in body
    assert (media / "shortcut-icons" / "27.ico").exists()


def test_forward_uri_posts_launch():
    calls = []
    ok = shortcuts.forward_uri_to_running(
        "orbit://launch/7", 8756,
        post=lambda url, json=None, timeout=None: calls.append(url))
    assert ok and calls == ["http://127.0.0.1:8756/api/games/7/launch"]
    assert not shortcuts.forward_uri_to_running("garbage", 8756,
                                                post=lambda *a, **k: None)


def test_autostart_run_command_shape():
    cmd = autostart.run_command()
    assert cmd.endswith(' --minimized') and cmd.startswith('"')


def test_dev_commands_do_not_depend_on_the_working_directory():
    """Windows runs a login entry from system32 and a protocol handler from
    wherever Explorer feels like — `-m app` found nothing there, and pythonw
    swallowed the error, so the shortcut/autostart just did nothing."""
    for cmd in (autostart.run_command(), shortcuts.launcher_command()):
        assert " -m app" not in cmd, cmd
        assert "sys.path.insert" in cmd and "from app.__main__ import main" in cmd


def test_a_dev_run_never_overwrites_the_installed_protocol_handler(monkeypatch):
    """Boot re-registers orbit:// every time. From a source checkout that used
    to point every desktop game shortcut at a python that can't find the app."""
    monkeypatch.setattr(shortcuts.sys, "frozen", False, raising=False)
    assert shortcuts.register_protocol() is False


# ---- polite close --------------------------------------------------------------

class P:
    def __init__(self, pid, exe):
        self.info = {"pid": pid, "exe": exe}


def test_pids_under_matches_install_dir():
    procs = [P(1, "C:\\Games\\Comet\\comet.exe"),
             P(2, "C:\\Games\\CometOther\\x.exe"),
             P(3, None)]
    assert window_close.pids_under("C:\\Games\\Comet",
                                   process_iter=lambda: procs) == [1]
    assert window_close.pids_under("", process_iter=lambda: procs) == []


def test_close_windows_of_uses_injected_closer():
    assert window_close.close_windows_of([1, 2],
                                         post_close=lambda pids: len(pids)) == 2
    assert window_close.close_windows_of([]) == 0


# ---- sidekicks ------------------------------------------------------------------

def test_sidekicks_start_skip_and_close(tmp_path):
    from app import launcher
    exe = tmp_path / "discord.exe"
    exe.write_bytes(b"x")
    running_exe = tmp_path / "already.exe"
    running_exe.write_bytes(b"x")
    game = {"id": 5, "sidekicks": json.dumps([
        {"name": "Discord", "target": str(exe), "close_on_exit": True},
        {"name": "Already", "target": str(running_exe), "close_on_exit": False},
        {"name": "Gone", "target": str(tmp_path / "missing.exe")},
    ])}
    spawned, terminated = [], []

    class Proc:
        def terminate(self):
            terminated.append(1)

    n = launcher.start_sidekicks(
        game,
        process_spawner=lambda argv, cwd=None: spawned.append(argv) or Proc(),
        process_iter=lambda: [P(9, str(running_exe))])
    assert n == 1 and spawned == [[str(exe)]]
    # close: only the close_on_exit one orbit spawned
    assert launcher.close_sidekicks(5) == 1 and terminated == [1]
    assert launcher.close_sidekicks(5) == 0        # idempotent


# ---- routes ----------------------------------------------------------------------

def _app_with_game(tmp_path):
    app = create_app(tmp_path)
    conn = _db.connect(tmp_path / "library.db")
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " added_at, updated_at, install_dir) VALUES ('Mudfrog', 'mudfrog', 'steam',"
        " '9648800', '2026-01-01', '2026-01-01', 'C:\\\\G\\\\Mudfrog')")
    conn.commit()
    gid = conn.execute("SELECT id FROM games").fetchone()[0]
    conn.close()
    return app, gid


def test_shortcut_route(tmp_path, monkeypatch):
    app, gid = _app_with_game(tmp_path)
    monkeypatch.setattr(shortcuts, "register_protocol", lambda: True)
    app.config["SHORTCUT_DEST"] = tmp_path / "desk"
    res = app.test_client().post(f"/api/games/{gid}/shortcut",
                                 json={"where": "desktop"})
    assert res.status_code == 200
    assert (tmp_path / "desk" / "Mudfrog.url").exists()


def test_autostart_route_writes_and_saves(tmp_path):
    app, _ = _app_with_game(tmp_path)
    writes = []
    app.config["AUTOSTART_WRITER"] = lambda enabled: writes.append(enabled) or True
    c = app.test_client()
    res = c.post("/api/autostart", json={"enabled": True,
                                         "boot_to_couch": True}).get_json()
    assert writes == [True]
    assert res == {"enabled": True, "boot_to_couch": True}
    from app import config as cfg
    assert cfg.load_settings(tmp_path)["autostart"]["boot_to_couch"] is True


def test_patch_sidekicks_validated(tmp_path):
    app, gid = _app_with_game(tmp_path)
    c = app.test_client()
    ok = c.patch(f"/api/games/{gid}", json={"sidekicks": [
        {"name": "Discord", "target": "C:\\D\\d.exe", "close_on_exit": True}]})
    assert ok.status_code == 200
    assert json.loads(ok.get_json()["sidekicks"])[0]["name"] == "Discord"
    bad = c.patch(f"/api/games/{gid}", json={"sidekicks": [{"name": "x"}]})
    assert bad.status_code == 400


def test_end_session_route_uses_closer(tmp_path):
    app, gid = _app_with_game(tmp_path)

    class W:
        def active_game_ids(self):
            return [gid]

    app.config["WATCHER"] = W()
    app.config["WINDOW_CLOSER"] = lambda game: 2
    res = app.test_client().post("/api/now-playing/end").get_json()
    assert res == {"closed": 2}
