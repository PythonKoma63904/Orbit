"""POST /api/games/<id>/uninstall — the right-click "Uninstall…" (FE-2).

The menu used to hand `steam://uninstall/…`, the Epic launcher's uninstall link
and `ms-settings:appsfeatures` to `/api/open-url`, which has opened http(s)
only since the day it was written — so "Uninstall…" answered every game with an
error dialog and had never once worked. The link is now built HERE, from the
row's own provider and provider id, and the page can only choose between two
fixed routes: the launcher, or Windows' Installed apps. Nothing in a request
body is ever opened. Every case injects the opener; nothing real is launched.
"""
import re
from pathlib import Path

import pytest

from app import db
from app.api import routes
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app

MENU_JS = (Path(__file__).resolve().parents[1]
           / "app" / "web" / "js" / "context-menu.js")


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path)
    app.config["URI_OPENER"] = lambda target: app.config["OPENED"].append(target)
    app.config["OPENED"] = []
    conn = db.connect(tmp_path / "library.db")
    games_repo.add_detected_games(conn, "steam", [
        DetectedGame("620", "Portal 2", "C:\\Games\\Portal 2"),
        DetectedGame("620&silent=1", "Odd Steam Id", "C:\\Games\\Odd")])
    games_repo.add_detected_games(conn, "epic", [
        DetectedGame("Skylark", "Pocket Comet", "C:\\Games\\Pocket Comet"),
        DetectedGame("a/b?action=launch", "Odd Epic Id", "C:\\Games\\Odd2")])
    games_repo.add_detected_games(conn, "gog", [
        DetectedGame("1900000001", "Lantern Drift", "C:\\Games\\Lantern Drift")])
    conn.close()
    return app


def _id(client, title):
    return next(g["id"] for g in client.get("/api/games").get_json()
                if g["title"] == title)


def test_steam_and_epic_hand_the_uninstall_to_their_launcher(app):
    client = app.test_client()
    r = client.post(f"/api/games/{_id(client, 'Portal 2')}/uninstall", json={})
    assert r.status_code == 200, r.get_json()
    r = client.post(f"/api/games/{_id(client, 'Pocket Comet')}/uninstall",
                    json={"via": "launcher"})
    assert r.status_code == 200, r.get_json()
    assert app.config["OPENED"] == [
        "steam://uninstall/620",
        "com.epicgames.launcher://apps/Skylark?action=uninstall"]


def test_a_launcher_with_no_link_says_so_and_opens_nothing(app):
    client = app.test_client()
    r = client.post(f"/api/games/{_id(client, 'Lantern Drift')}/uninstall", json={})
    assert r.status_code == 409
    assert "Installed apps" in r.get_json()["error"]
    assert app.config["OPENED"] == []


def test_installed_apps_is_one_fixed_target_whatever_the_game(app):
    client = app.test_client()
    for title in ("Lantern Drift", "Portal 2"):
        r = client.post(f"/api/games/{_id(client, title)}/uninstall",
                        json={"via": "apps"})
        assert r.status_code == 200
    assert app.config["OPENED"] == ["ms-settings:appsfeatures"] * 2


def test_the_page_cannot_choose_what_gets_opened(app):
    """A body can only pick one of the two named routes: a URI in it is never
    opened, an unknown route is a 400, and a provider id that is not the shape
    its launcher uses is refused rather than spliced into a link."""
    client = app.test_client()
    steam = _id(client, "Portal 2")
    r = client.post(f"/api/games/{steam}/uninstall",
                    json={"via": "launcher", "url": "file:///C:/Windows/x.exe"})
    assert r.status_code == 200
    for via in ("ms-settings:privacy", "file:///C:/x", "steam://uninstall/1"):
        assert client.post(f"/api/games/{steam}/uninstall",
                           json={"via": via}).status_code == 400
    for title in ("Odd Steam Id", "Odd Epic Id"):
        assert client.post(f"/api/games/{_id(client, title)}/uninstall",
                           json={}).status_code == 409
    assert app.config["OPENED"] == ["steam://uninstall/620"]


def test_unknown_game_is_404_and_an_empty_body_is_fine(app):
    client = app.test_client()
    assert client.post("/api/games/999/uninstall", json={}).status_code == 404
    # api.js always sends a body, but a bare POST must not be a 400 either
    r = client.post(f"/api/games/{_id(client, 'Portal 2')}/uninstall")
    assert r.status_code == 200


def test_open_url_still_opens_web_links_only(app, monkeypatch):
    """The fix is a new route, not a wider `/api/open-url`."""
    opened = []
    monkeypatch.setattr("app.api.routes.webbrowser.open", opened.append)
    client = app.test_client()
    for uri in ("steam://uninstall/620", "ms-settings:appsfeatures",
                "com.epicgames.launcher://apps/Skylark?action=uninstall"):
        assert client.post("/api/open-url", json={"url": uri}).status_code == 400
    assert opened == []


def test_the_default_opener_is_open_external(tmp_path, monkeypatch):
    app = create_app(tmp_path)
    app.config.pop("URI_OPENER", None)
    conn = db.connect(tmp_path / "library.db")
    games_repo.add_detected_games(conn, "steam", [
        DetectedGame("620", "Portal 2", "C:\\Games\\Portal 2")])
    conn.close()
    seen = []
    monkeypatch.setattr("app.api.routes.open_external", seen.append)
    client = app.test_client()
    gid = client.get("/api/games").get_json()[0]["id"]
    assert client.post(f"/api/games/{gid}/uninstall", json={}).status_code == 200
    assert seen == ["steam://uninstall/620"]


def test_the_menu_offers_the_launcher_route_for_exactly_the_launchers_that_have_one():
    """The menu decides which dialog to show (a confirm, or the honest "do it
    in the launcher / Installed apps" choice) before it asks the server, so its
    list and the server's table must name the same launchers."""
    src = MENU_JS.read_text(encoding="utf-8")
    m = re.search(r"UNINSTALL_BY_LAUNCHER\s*=\s*new Set\(\[([^\]]*)\]\)", src)
    assert m, "context-menu.js lost its UNINSTALL_BY_LAUNCHER list"
    menu = set(re.findall(r"\"([a-z]+)\"", m.group(1)))
    assert menu == set(routes.UNINSTALL_LINKS)
