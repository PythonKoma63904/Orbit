"""Battle.net account sync via the in-window library fetch.

The login window runs games-and-subs + classic-games inside the logged-in browser
and hands back the JSON; the connector stores it and `fetch_owned` re-parses it.
So these are pure parse tests — no network — plus the fail-soft guards.
"""
import json

import pytest

from app.sync import connections_repo as cr
from app.sync.base import ConnectorError
from app.sync.battlenet_sync import BattleNetSyncConnector

# what the in-window FETCH_JS hands back: the two endpoints' JSON, already parsed.
CAPTURED = json.dumps({
    "games": {"gameAccounts": [
        {"titleId": 5272175, "gameAccountStatus": "Good"},   # Overwatch
        {"titleId": 5730135, "gameAccountStatus": "Good"},   # WoW
        {"titleId": 999999, "gameAccountStatus": "Good"}]},  # unknown
    "classic": {"classicGames": [{"localizedGameName": "Diablo\xa0II"}]},
})


def test_login_url_opens_account_battle_net(tmp_path):
    assert BattleNetSyncConnector(tmp_path).login_url() == "https://account.battle.net/"


def test_connector_advertises_in_window_fetch(tmp_path):
    c = BattleNetSyncConnector(tmp_path)
    assert c.login_capture == "json"
    assert c.login_ready_marker == "gameAccounts"
    assert "games-and-subs" in c.login_read_js


def test_complete_login_stores_captured_library(tmp_path):
    c = BattleNetSyncConnector(tmp_path)
    c.complete_login(CAPTURED)
    assert cr.get(tmp_path, "battlenet")["data"]["games"]["gameAccounts"]
    assert c.status() == "connected"


def test_complete_login_accepts_already_parsed_dict(tmp_path):
    c = BattleNetSyncConnector(tmp_path)
    c.complete_login(json.loads(CAPTURED))   # pywebview may hand back a dict
    assert c.status() == "connected"


def test_complete_login_without_games_raises(tmp_path):
    with pytest.raises(ConnectorError):
        BattleNetSyncConnector(tmp_path).complete_login(json.dumps({"games": {}}))


def test_complete_login_on_garbage_raises(tmp_path):
    with pytest.raises(ConnectorError):
        BattleNetSyncConnector(tmp_path).complete_login("not json {")


def test_fetch_owned_maps_titleids_and_classic(tmp_path):
    c = BattleNetSyncConnector(tmp_path)
    c.complete_login(CAPTURED)
    owned = c.fetch_owned()
    by_id = {g.provider_game_id: g for g in owned}
    assert by_id["pro"].title == "Overwatch"          # 5272175 -> Pro -> pro
    assert by_id["pro"].store_url == "battlenet://Pro"
    assert by_id["wow"].title == "World of Warcraft"  # merges with local "wow"
    # an id with no name is skipped — a card literally titled
    # "Battle.net title 1300000042" was sitting in a real library
    assert "999999" not in by_id
    assert any(g.title == "Diablo II" for g in owned)  # classic, nbsp cleaned


def test_fetch_owned_not_connected_raises(tmp_path):
    with pytest.raises(ConnectorError):
        BattleNetSyncConnector(tmp_path).fetch_owned()


def test_fetch_owned_tolerates_missing_classic(tmp_path):
    c = BattleNetSyncConnector(tmp_path)
    c.complete_login(json.dumps({"games": {"gameAccounts": [
        {"titleId": 17459}]}, "classic": None}))     # Diablo III, no classic
    owned = c.fetch_owned()
    assert [g.title for g in owned] == ["Diablo III"]


def test_refresh_is_noop(tmp_path):
    c = BattleNetSyncConnector(tmp_path)
    c.complete_login(CAPTURED)
    assert c.refresh() is None
