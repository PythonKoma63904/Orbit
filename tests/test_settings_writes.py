"""Settings writes can't lose each other (FE-4 / PERS-12) and say what's wrong.

`PUT /api/settings` used to be an unlocked load-modify-save that REPLACED whole
top-level keys, while every screen sent the whole `display` object it had read
earlier. Resize the sidebar, then tick a box in Settings, and the box's PUT
carried the old width straight back. Now a screen sends only what it changed,
the server merges it into the file as it is NOW, and one process-wide lock
(`config.update_settings`) covers the read and the write.
"""
import threading
import time

from app import atomic, config
from app.server import create_app
from app.sync.base import SyncConnector
from app.sync import connections_repo


def _client(tmp_path):
    return create_app(tmp_path).test_client()


def test_a_put_changes_only_what_it_sends(tmp_path):
    c = _client(tmp_path)
    assert c.put("/api/settings", json={"display": {"sidebar_w": 300}}).status_code == 200
    assert c.put("/api/settings", json={"display": {"wall_only": True}}).status_code == 200
    d = c.get("/api/settings").get_json()["display"]
    assert d["sidebar_w"] == 300, "the second write put the old width back"
    assert d["wall_only"] is True


def test_two_puts_in_flight_at_once_both_land(tmp_path, monkeypatch):
    """The lock half: even sent as patches, two writes that each read the file
    before the other saved would each save without the other's change."""
    app = create_app(tmp_path)
    real = atomic.write_text

    def slow(*a, **k):
        time.sleep(0.25)
        return real(*a, **k)
    monkeypatch.setattr(atomic, "write_text", slow)
    results = []

    def put(body):
        results.append(app.test_client().put("/api/settings", json=body).status_code)
    a = threading.Thread(target=put, args=({"display": {"sidebar_w": 333}},))
    b = threading.Thread(target=put, args=({"display": {"home_rows": {"deals": False}}},))
    a.start(); time.sleep(0.05); b.start()
    a.join(); b.join()
    assert results == [200, 200]
    d = config.load_settings(tmp_path)["display"]
    assert d["sidebar_w"] == 333 and d["home_rows"]["deals"] is False, d
    assert d["home_rows"]["free"] is True, "a sibling row toggle was lost"


def test_a_refused_put_names_the_setting_and_changes_nothing(tmp_path):
    c = _client(tmp_path)
    before = c.get("/api/settings").get_json()
    res = c.put("/api/settings", json={"display": {"theme": "oled"}, "port": "abc"})
    assert res.status_code == 400 and "port" in res.get_json()["error"]
    assert c.get("/api/settings").get_json() == before


def test_a_bad_hotkey_is_refused_with_the_field_it_belongs_to(tmp_path):
    c = _client(tmp_path)
    res = c.put("/api/settings", json={"hotkeys": {"journal": "f9"}})
    assert res.status_code == 400
    assert res.get_json()["field"] == "hotkeys.journal"
    res = c.put("/api/settings", json={"hotkeys": {"summon": "ctrl+alt+j"}})
    assert res.status_code == 400 and res.get_json()["field"] == "hotkeys.summon"
    # a cleared field goes back to the default, and the answer says which it is
    c.put("/api/settings", json={"hotkeys": {"journal": "ctrl+alt+f5"}})
    res = c.put("/api/settings", json={"hotkeys": {"journal": None}})
    assert res.get_json()["hotkeys"]["journal"] == "ctrl+alt+j"


def test_the_snapshot_folder_must_be_one_orbit_can_write_to(tmp_path):
    """S12: "New snapshots land there from now on" was said for any typo."""
    c = _client(tmp_path / "data")
    a_file = tmp_path / "not-a-folder.txt"
    a_file.write_text("x")
    for bad in ("relative\\folder", str(a_file)):
        res = c.put("/api/settings", json={"save_backup": {"dest": bad}})
        assert res.status_code == 400, bad
        assert res.get_json()["field"] == "save_backup.dest"
    good = tmp_path / "Save backups" / "orbit"
    res = c.put("/api/settings", json={"save_backup": {"dest": str(good)}})
    assert res.status_code == 200 and good.is_dir()
    # empty = back to the data folder, always allowed
    assert c.put("/api/settings", json={"save_backup": {"dest": ""}}).status_code == 200


def test_every_settings_writing_route_keeps_the_others_changes(tmp_path):
    """The routes that write ONE thing (autostart, a folder, keep-this-game)
    used to load, change and save on their own — outside any lock."""
    app = create_app(tmp_path)
    app.config["AUTOSTART_WRITER"] = lambda _on: True
    c = app.test_client()
    c.put("/api/settings", json={"display": {"sidebar_w": 290}})
    folder = tmp_path / "Games"
    folder.mkdir()
    assert c.post("/api/autostart", json={"enabled": True,
                                          "boot_to_couch": True}).status_code == 200
    assert c.post("/api/folders", json={"path": str(folder)}).status_code == 201
    s = config.load_settings(tmp_path)
    assert s["display"]["sidebar_w"] == 290
    assert s["autostart"] == {"enabled": True, "boot_to_couch": True}
    assert [r["path"] for r in s["scan_roots"]] == [str(folder)]
    fid = s["scan_roots"][0]["id"]
    assert c.patch(f"/api/folders/{fid}", json={"name": "Mine"}).get_json()["name"] == "Mine"
    assert c.patch("/api/folders/nope", json={"name": "x"}).status_code == 404
    assert c.delete(f"/api/folders/{fid}").status_code == 200
    assert c.delete(f"/api/folders/{fid}").status_code == 404
    assert config.load_settings(tmp_path)["scan_roots"] == []


# --- a fault on THIS PC is not the user's login (S9) --------------------------

class _Steam(SyncConnector):
    id = "steam"
    display_name = "Steam"
    auth_kind = "key"

    def __init__(self, error=None):
        self._error = error

    def status(self):
        return "connected"

    def fetch_owned(self):
        if self._error:
            raise self._error
        return []


def test_a_locked_library_during_a_sync_does_not_flag_the_users_sign_in(tmp_path, monkeypatch):
    """The manual Sync's catch-all wrapped the DATABASE write too, so a locked
    library flagged `needs_reconnect` and told the user to Disconnect and reconnect
    an account that was fine."""
    import sqlite3
    from app.db import games_repo
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [_Steam()]

    def locked(*_a, **_k):
        raise sqlite3.OperationalError("database is locked")
    monkeypatch.setattr(games_repo, "upsert_owned", locked)
    res = app.test_client().post("/api/connections/steam/sync")
    assert res.status_code == 409
    msg = res.get_json()["error"]
    assert "reconnect" not in msg.lower() and "not touched" in msg
    assert connections_repo.get(tmp_path, "steam").get("needs_reconnect") is not True


def test_a_card_that_needs_reconnecting_says_why(tmp_path):
    """S11: the card said "Needs reconnect" and nothing about the reason."""
    from app.sync.base import ConnectorError
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [_Steam(error=ConnectorError("Steam rejected the key"))]
    c = app.test_client()
    c.post("/api/connections/steam/sync")
    card = c.get("/api/connections").get_json()[0]
    assert card["status"] == "needs_reconnect"
    assert card["reason"] == "Steam rejected the key"


# --- the client side: nothing sends a stale whole object again --------------

def test_every_settings_write_in_the_ui_goes_through_the_one_queue():
    """`putSettings(whole display)` is gone. Every writer sends a patch through
    api.js's patchSettings/saveDisplay, which queues them in order. A spread
    of a `display` someone read earlier (`{display: {...s.display, x}}`) is
    the exact shape that lost the sidebar width, the Home toggles and the
    splash checkbox — it may not come back."""
    import re
    from pathlib import Path
    js = Path(__file__).resolve().parent.parent / "app" / "web" / "js"
    stale, raw, old = [], [], []
    for p in js.rglob("*.js"):
        src = p.read_text(encoding="utf-8")
        if re.search(r"display:\s*\{\s*\.\.\.", src):
            stale.append(p.name)
        if "putSettings" in src:
            old.append(p.name)
        if re.search(r"""["']/api/settings["']""", src) and p.name != "api.js":
            raw.append(p.name)
    api = (js / "api.js").read_text(encoding="utf-8")
    assert len(re.findall(r'"PUT", "/api/settings"', api)) == 1
    assert not stale, f"these send back a whole display read earlier: {stale}"
    assert not old, f"putSettings is gone — use patchSettings/saveDisplay: {old}"
    assert not raw, f"these talk to /api/settings around the queue: {raw}"
