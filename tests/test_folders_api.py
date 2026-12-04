import pytest

from app.providers.base import DetectedGame
from app.server import create_app


@pytest.fixture
def app(tmp_path):
    return create_app(tmp_path)


def _client_with_games(app, games):
    # make the route's scanner return a fixed game set, no real disk
    app.config["SCAN_ROOT"] = lambda path, *, skip_under=(): list(games)
    return app.test_client()


def _real_exe(tmp_path, rel):
    p = tmp_path / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(b"x" * 100)
    return str(p)


def test_add_folder_returns_candidates_without_adding(app, tmp_path):
    exe = _real_exe(tmp_path, "Hades/Hades.exe")
    game = DetectedGame("c:\\games\\hades", "Hades", "C:\\Games\\Hades",
                        exe_path=exe)
    client = _client_with_games(app, [game])
    res = client.post("/api/folders", json={"path": str(tmp_path)})
    assert res.status_code == 201
    body = res.get_json()
    fid = body["folder"]["id"]
    assert body["folder"]["name"] == tmp_path.name
    # nothing added yet — the games are candidates awaiting review
    assert [c["title"] for c in body["candidates"]] == ["Hades"]
    assert client.get("/api/games").get_json() == []
    assert client.get("/api/folders").get_json()[0]["count"] == 0


def test_confirm_adds_only_approved_games(app, tmp_path):
    exe = _real_exe(tmp_path, "Hades/Hades.exe")
    game = DetectedGame("c:\\games\\hades", "Hades", "C:\\Games\\Hades",
                        exe_path=exe)
    client = _client_with_games(app, [game])
    fid = client.post("/api/folders", json={"path": str(tmp_path)}
                      ).get_json()["folder"]["id"]
    res = client.post("/api/folders/confirm", json={"games": [
        {"provider": fid, "provider_game_id": "c:\\games\\hades",
         "title": "Hades", "exe_path": exe, "install_dir": str(tmp_path / "Hades")}]})
    assert res.status_code == 201 and res.get_json()["added"] == 1
    games = client.get("/api/games").get_json()
    assert games[0]["provider"] == fid and games[0]["title"] == "Hades"


def test_confirm_rejects_unknown_provider(app, tmp_path):
    exe = _real_exe(tmp_path, "X/x.exe")
    client = _client_with_games(app, [])
    res = client.post("/api/folders/confirm", json={"games": [
        {"provider": "folder-bogus", "provider_game_id": "c:\\x",
         "title": "X", "exe_path": exe}]})
    assert res.get_json()["added"] == 0
    assert client.get("/api/games").get_json() == []


def test_rename_folder(app, tmp_path):
    client = _client_with_games(app, [])
    fid = client.post("/api/folders", json={"path": str(tmp_path)}
                      ).get_json()["folder"]["id"]
    assert client.patch(f"/api/folders/{fid}", json={"name": "My Games"}
                        ).status_code == 200
    assert client.get("/api/folders").get_json()[0]["name"] == "My Games"


def test_remove_folder_deletes_it_and_its_games(app, tmp_path):
    exe = _real_exe(tmp_path, "Hades/Hades.exe")
    game = DetectedGame("c:\\games\\hades", "Hades", "C:\\Games\\Hades",
                        exe_path=exe)
    client = _client_with_games(app, [game])
    fid = client.post("/api/folders", json={"path": str(tmp_path)}
                      ).get_json()["folder"]["id"]
    client.post("/api/folders/confirm", json={"games": [
        {"provider": fid, "provider_game_id": "c:\\games\\hades",
         "title": "Hades", "exe_path": exe, "install_dir": str(tmp_path / "Hades")}]})
    res = client.delete(f"/api/folders/{fid}")
    assert res.status_code == 200 and res.get_json()["deleted"] == 1
    assert client.get("/api/games").get_json() == []     # its games are gone
    assert client.get("/api/folders").get_json() == []   # folder removed entirely


def test_add_existing_path_reenables(app, tmp_path):
    client = _client_with_games(app, [])
    fid = client.post("/api/folders", json={"path": str(tmp_path)}
                      ).get_json()["folder"]["id"]
    client.delete(f"/api/folders/{fid}")
    again = client.post("/api/folders", json={"path": str(tmp_path)}).get_json()
    assert again["folder"]["id"] == fid
    assert client.get("/api/folders").get_json()[0]["enabled"] is True


def test_add_folder_rejects_missing_path(app):
    client = _client_with_games(app, [])
    assert client.post("/api/folders", json={"path": "Z:\\nope"}
                       ).status_code == 400
