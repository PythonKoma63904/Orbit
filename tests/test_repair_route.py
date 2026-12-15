"""POST /api/games/<id>/repair — "Repair files…", the twin of Uninstall.

Steam takes a repair by link: `steam://validate/<appid>` is in Valve's Steam
browser protocol ("Validates the local files of an app"). GOG Galaxy can be
opened at the game's own page (`goggalaxy://openGameView/<id>`, the link orbit
already installs through). The other launchers document only a LAUNCH link,
which would start the very game that is broken, so they get no link at all —
the page names the button to press instead (repair.js).

Like Uninstall, the link is built here from the row's own provider id; nothing
in a request body is ever opened, and an id that is not its launcher's shape
is refused. Every case injects the opener: no test opens a real steam:// link.
"""
import re
from pathlib import Path

import pytest

from app import db
from app.api import routes
from app.db import games_repo
from app.providers.base import DetectedGame
from app.server import create_app

JS = Path(__file__).resolve().parents[1] / "app" / "web" / "js"


@pytest.fixture
def app(tmp_path):
    app = create_app(tmp_path)
    app.config["OPENED"] = []
    app.config["URI_OPENER"] = lambda target: app.config["OPENED"].append(target)
    conn = db.connect(tmp_path / "library.db")
    games_repo.add_detected_games(conn, "steam", [
        DetectedGame("620", "Portal 2", "C:\\Games\\Portal 2",
                     launch_uri="steam://rungameid/620"),
        DetectedGame("620/../x", "Odd Steam Id", "C:\\Games\\Odd")])
    games_repo.add_detected_games(conn, "gog", [
        DetectedGame("1358204713", "Gwent", "C:\\Games\\Gwent")])
    games_repo.add_detected_games(conn, "epic", [
        DetectedGame("Lanternfall", "Lanternfall", "C:\\Games\\Lanternfall")])
    games_repo.add_detected_games(conn, "manual", [
        DetectedGame("m1", "My Exe", "C:\\Games\\Mine")])
    conn.close()
    return app


def _id(client, title):
    return next(g["id"] for g in client.get("/api/games").get_json()
                if g["title"] == title)


def test_steam_validates_and_gog_opens_the_game_page(app):
    client = app.test_client()
    for title in ("Portal 2", "Gwent"):
        r = client.post(f"/api/games/{_id(client, title)}/repair", json={})
        assert r.status_code == 200, r.get_json()
    assert app.config["OPENED"] == ["steam://validate/620",
                                    "goggalaxy://openGameView/1358204713"]


def test_a_launcher_with_only_a_launch_link_opens_nothing(app):
    """Epic's link scheme documents `action=launch` — opening it would start
    the game the user is trying to repair."""
    client = app.test_client()
    for title in ("Lanternfall", "My Exe"):
        r = client.post(f"/api/games/{_id(client, title)}/repair", json={})
        assert r.status_code == 409
    assert app.config["OPENED"] == []


def test_the_page_cannot_choose_what_gets_opened(app):
    client = app.test_client()
    r = client.post(f"/api/games/{_id(client, 'Portal 2')}/repair",
                    json={"url": "file:///C:/Windows/x.exe", "via": "steam://exit"})
    assert r.status_code == 200
    assert client.post(f"/api/games/{_id(client, 'Odd Steam Id')}/repair",
                       json={}).status_code == 409
    assert client.post("/api/games/999/repair", json={}).status_code == 404
    assert app.config["OPENED"] == ["steam://validate/620"]


def test_the_page_and_the_server_agree_on_which_launchers_open_a_link():
    """repair.js decides whether to ask "Repair in Steam?" or to name a
    button; it must offer a link exactly where the server builds one."""
    src = (JS / "repair.js").read_text(encoding="utf-8")
    m = re.search(r"REPAIR_BY_LINK\s*=\s*new Set\(\[([^\]]*)\]\)", src)
    assert m, "repair.js must name the launchers that take a repair link"
    assert set(re.findall(r'"(\w+)"', m.group(1))) == set(routes.REPAIR_LINKS)


def test_every_launcher_orbit_can_install_from_has_repair_steps():
    src = (JS / "repair.js").read_text(encoding="utf-8")
    for provider in ("steam", "gog", "epic", "ubisoft", "battlenet", "xbox"):
        assert re.search(rf"\b{provider}\s*:", src), provider


def test_launch_failure_says_when_a_repair_could_help(app, monkeypatch):
    """A game started from its own exe (GOG, Battle.net…) that won't start can
    be a damaged install: the 409 carries `repair: true` so the message can
    offer it. A launcher LINK that won't open is the launcher missing — a
    repair link would fail the same way, so it is not offered."""
    from app.launcher import GameLaunchError

    def boom(game, **kw):
        raise GameLaunchError("Executable not found: C:\\Games\\Gwent\\gwent.exe")
    monkeypatch.setattr(routes, "launch_game", boom)
    client = app.test_client()
    gwent, portal = _id(client, "Gwent"), _id(client, "Portal 2")
    r = client.post(f"/api/games/{gwent}/launch", json={})
    assert r.status_code == 409 and r.get_json().get("repair") is True
    r = client.post(f"/api/games/{portal}/launch", json={})
    assert r.status_code == 409 and not r.get_json().get("repair")
    r = client.post(f"/api/games/{_id(client, 'My Exe')}/launch", json={})
    assert r.status_code == 409 and not r.get_json().get("repair")
