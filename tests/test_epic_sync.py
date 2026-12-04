import pytest

from app.sync import connections_repo as cr
from app.sync.base import ConnectorError
from app.sync.epic_sync import EpicSyncConnector


class FakeResp:
    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


TOKEN = {"access_token": "AT", "refresh_token": "RT", "account_id": "ACC",
         "expires_in": 3600}
ASSETS = [
    {"namespace": "sk", "catalogItemId": "cat1", "appName": "Skyward"},
    {"namespace": "sk", "catalogItemId": "cat2", "appName": "SomeDLC"},
]
CATALOG = {
    "cat1": {"title": "Skyward", "categories": [{"path": "games"},
                                                {"path": "applications"}]},
    "cat2": {"title": "Skyward DLC", "categories": [{"path": "games"},
                                                    {"path": "addons"}]},
}


def make_post(calls):
    def _post(url, headers=None, data=None, **kw):
        calls.append((url, headers, data))
        return FakeResp(TOKEN)
    return _post


def make_get():
    def _get(url, headers=None, params=None, **kw):
        if "assets" in url:
            return FakeResp(ASSETS)
        if "catalog" in url:
            return FakeResp(CATALOG)
        raise AssertionError(url)
    return _get


def test_login_url_carries_redirect(tmp_path):
    url = EpicSyncConnector(tmp_path).login_url()
    assert url.startswith("https://www.epicgames.com/id/login?redirectUrl=")
    assert "clientId%3D34a02cf8f4414e29b15921876da36f9a" in url


def test_complete_login_accepts_json_authorization_code(tmp_path):
    calls = []
    c = EpicSyncConnector(tmp_path, post=make_post(calls), now=lambda: 10)
    c.complete_login('{"authorizationCode": "abcdef1234567890abcdef1234567890"}')
    assert cr.get(tmp_path, "epic")["refresh_token"] == "RT"
    assert calls[0][2]["grant_type"] == "authorization_code"
    assert "basic" in calls[0][1]["Authorization"]


def test_complete_login_accepts_raw_hex_code(tmp_path):
    c = EpicSyncConnector(tmp_path, post=make_post([]), now=lambda: 10)
    c.complete_login("abcdef1234567890ABCDEF1234567890")
    assert c.status() == "connected"


def test_complete_login_empty_raises(tmp_path):
    with pytest.raises(ConnectorError):
        EpicSyncConnector(tmp_path).complete_login("   ")


# the three exact shapes a user can copy off Epic's real redirect page
# (full blob, and the localhost redirectUrl). The code below is made up;
# only the SHAPE matches Epic's page.
REAL_CODE = "00000000000000000000000000000000"
REAL_BLOB = ('{"warning":"Do not share this code with any 3rd party service. It '
             'allows full access to your Epic account.","redirectUrl":'
             '"https://localhost/launcher/authorized?code=' + REAL_CODE + '",'
             '"authorizationCode":"' + REAL_CODE + '","exchangeCode":null,'
             '"sid":null}')


@pytest.mark.parametrize("pasted", [
    REAL_CODE,                                                  # just the code
    REAL_BLOB,                                                  # the whole JSON
    f"https://localhost/launcher/authorized?code={REAL_CODE}",  # the URL
])
def test_complete_login_accepts_what_owner_can_paste(tmp_path, pasted):
    calls = []
    c = EpicSyncConnector(tmp_path, post=make_post(calls), now=lambda: 10)
    c.complete_login(pasted)
    assert c.status() == "connected"
    assert calls[0][2]["code"] == REAL_CODE


def test_expired_or_used_code_gives_clear_message(tmp_path):
    # Epic's real response when a code is stale/already exchanged
    def post(url, headers=None, data=None, **kw):
        return FakeResp({
            "errorCode": "errors.com.epicgames.account.oauth."
                         "authorization_code_not_found",
            "error": "invalid_grant"})
    c = EpicSyncConnector(tmp_path, post=post, now=lambda: 0)
    with pytest.raises(ConnectorError) as exc:
        c.complete_login("abcdef1234567890abcdef1234567890")
    msg = str(exc.value).lower()
    assert "expired" in msg or "used" in msg


def test_corrective_action_gives_clear_message(tmp_path):
    body = ('{"errorCode":"errors.com.epicgames.oauth.corrective_action_required",'
            '"metadata":{"correctiveAction":"PRIVACY_POLICY_ACCEPTANCE"}}')
    with pytest.raises(ConnectorError) as exc:
        EpicSyncConnector(tmp_path).complete_login(body)
    assert "privacy policy" in str(exc.value).lower()


def test_fetch_owned_resolves_titles_and_filters_dlc(tmp_path):
    cr.save(tmp_path, "epic", {"refresh_token": "RT", "access_token": "AT",
                               "expires_at": 9999})
    c = EpicSyncConnector(tmp_path, get=make_get(), now=lambda: 10)
    owned = c.fetch_owned()
    assert [g.provider_game_id for g in owned] == ["Skyward"]  # DLC filtered
    g = owned[0]
    assert g.title == "Skyward"
    assert g.store_url == (
        "com.epicgames.launcher://apps/sk%3Acat1%3ASkyward?action=install")


def test_fetch_owned_disconnected_raises(tmp_path):
    with pytest.raises(ConnectorError):
        EpicSyncConnector(tmp_path).fetch_owned()
