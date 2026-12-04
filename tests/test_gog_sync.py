import pytest

from app.sync import connections_repo as cr
from app.sync.base import ConnectorError
from app.sync.gog_sync import GOGSyncConnector


class FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


TOKEN = {"access_token": "AT", "refresh_token": "RT", "user_id": "U",
         "expires_in": 3600}

PAGE1 = {"page": 1, "totalPages": 2, "products": [
    {"id": 1900000004, "title": "The Witcher 3"}]}
PAGE2 = {"page": 2, "totalPages": 2, "products": [
    {"id": 1430740458, "title": "Cyberpunk 2077"}]}


def make_post(payload, calls):
    def _post(url, data=None, **kw):
        calls.append((url, data))
        return FakeResp(payload)
    return _post


def make_paged_get():
    def _get(url, params=None, headers=None, **kw):
        return FakeResp(PAGE1 if params["page"] == 1 else PAGE2)
    return _get


def test_login_url_has_client_and_redirect(tmp_path):
    c = GOGSyncConnector(tmp_path)
    url = c.login_url()
    assert "client_id=46899977096215655" in url
    assert "embed.gog.com%2Fon_login_success" in url


def test_complete_login_exchanges_code_and_stores_token(tmp_path):
    calls = []
    c = GOGSyncConnector(tmp_path, post=make_post(TOKEN, calls), now=lambda: 1000)
    c.complete_login("https://embed.gog.com/on_login_success?code=ABC")
    saved = cr.get(tmp_path, "gog")
    assert saved["access_token"] == "AT"
    assert saved["refresh_token"] == "RT"
    assert saved["expires_at"] == 1000 + 3600
    assert calls[0][1]["grant_type"] == "authorization_code"
    assert calls[0][1]["code"] == "ABC"
    assert c.status() == "connected"


def test_complete_login_without_code_raises(tmp_path):
    c = GOGSyncConnector(tmp_path)
    with pytest.raises(ConnectorError):
        c.complete_login("https://embed.gog.com/on_login_success")


def test_fetch_owned_paginates_and_maps(tmp_path):
    cr.save(tmp_path, "gog", {"refresh_token": "RT", "access_token": "AT",
                              "expires_at": 9999})
    c = GOGSyncConnector(tmp_path, get=make_paged_get(), now=lambda: 1000)
    owned = c.fetch_owned()
    assert [g.provider_game_id for g in owned] == ["1900000004", "1430740458"]
    assert owned[0].title == "The Witcher 3"
    assert owned[0].store_url == "goggalaxy://openGameView/1900000004"


def test_fetch_owned_refreshes_expired_token(tmp_path):
    cr.save(tmp_path, "gog", {"refresh_token": "RT", "access_token": "OLD",
                              "expires_at": 0})
    calls = []
    c = GOGSyncConnector(tmp_path, get=make_paged_get(),
                         post=make_post(TOKEN, calls), now=lambda: 5000)
    c.fetch_owned()
    assert calls and calls[0][1]["grant_type"] == "refresh_token"
    assert cr.get(tmp_path, "gog")["access_token"] == "AT"


def test_fetch_owned_disconnected_raises(tmp_path):
    c = GOGSyncConnector(tmp_path)
    with pytest.raises(ConnectorError):
        c.fetch_owned()
