"""Error-path hardening: user-initiated network routes must answer JSON, never
a raw 500 page, when the upstream (IGDB/SGDB) is unreachable; PUT /settings
must reject a payload whose nested shape doesn't match the defaults (a wrong
type there poisons settings.json and breaks later loads)."""
import pytest

from app.server import create_app


class RaisingIGDB:
    def search(self, q, limit=None):
        raise OSError("network unreachable")


class RaisingSGDB:
    def search(self, title):
        raise OSError("network unreachable")

    def grids(self, sgdb_id):
        raise OSError("network unreachable")

    def heroes(self, sgdb_id):
        raise OSError("network unreachable")


@pytest.fixture()
def client(tmp_path):
    app = create_app(tmp_path)
    app.config["HAS_KEYS"] = lambda: True
    app.config["IGDB_FACTORY"] = lambda: RaisingIGDB()
    app.config["SGDB_FACTORY"] = lambda: RaisingSGDB()
    return app.test_client()


def _add_game(client):
    exe = client.application.config["DATA_DIR"] / "fake.exe"
    exe.write_bytes(b"MZ")
    return client.post("/api/games/manual",
                       json={"title": "Test Game",
                             "exe_path": str(exe)}).get_json()["id"]


def test_metadata_search_offline_is_json_502_not_500(client):
    resp = client.get("/api/metadata/search?q=witcher")
    assert resp.status_code == 502
    assert "error" in resp.get_json()


def test_art_options_offline_is_json_502_not_500(client, tmp_path):
    gid = _add_game(client)
    resp = client.get(f"/api/games/{gid}/art-options?kind=cover")
    assert resp.status_code == 502
    assert "error" in resp.get_json()


def test_wishlist_art_options_offline_is_json_502_not_500(client):
    item = client.post("/api/wishlist", json={
        "title": "Some Game", "url": "https://example.com"}).get_json()
    resp = client.get(f"/api/wishlist/{item['id']}/art-options")
    assert resp.status_code == 502
    assert "error" in resp.get_json()


def test_put_settings_rejects_wrong_nested_shape(client):
    # display must stay a dict — a scalar here would make every later
    # settings["display"]["…"] read blow up (routes AND boot).
    resp = client.put("/api/settings", json={"display": "oops"})
    assert resp.status_code == 400
    assert "display" in resp.get_json()["error"]
    # and the file wasn't poisoned
    good = client.get("/api/settings").get_json()
    assert isinstance(good["display"], dict)


def test_put_settings_rejects_dict_for_scalar(client):
    resp = client.put("/api/settings", json={"port": {"nested": True}})
    assert resp.status_code == 400


def test_put_settings_still_accepts_valid_partial_update(client):
    resp = client.put("/api/settings", json={"display": {"theme": "light"}})
    assert resp.status_code == 200
    assert resp.get_json()["display"]["theme"] == "light"
