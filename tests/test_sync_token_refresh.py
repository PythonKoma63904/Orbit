"""A token that expires mid-sync, and two syncs that both want to refresh it.

Audit findings PS-08 (second half) and PS-09 (repro `i_refresh_race`):

* GOG, Epic and Xbox refreshed only when `now >= expires_at`, to the second, and
  never retried a 401 — a token that ran out between the check and the call
  turned a healthy login into "Needs reconnect".
* The schedule and a click on Sync now could both see the same expired token and
  both refresh it with the same single-use refresh token. The second got
  `invalid_grant`, and `invalid_grant` is (correctly) judged "sign in again".
"""
import threading
import time

import pytest

from app.sync import connections_repo as cr
from app.sync.base import ConnectorError, TOKEN_MARGIN_SECS, refresh_lock
from app.sync.epic_sync import EpicSyncConnector
from app.sync.gog_sync import GOGSyncConnector
from app.sync.ubisoft_sync import UbisoftSyncConnector
from app.sync.xbox_sync import XboxSyncConnector


class Reply:
    def __init__(self, payload, status=200):
        self._payload, self.status_code = payload, status

    def json(self):
        return self._payload


NEW_TOKEN = {"access_token": "NEW", "refresh_token": "RT2", "expires_in": 3600,
             "user_id": "u", "account_id": "a"}
GOG_PAGE = {"products": [{"id": 1, "title": "Witcher"}], "totalPages": 1}


def bearer(headers):
    return headers["Authorization"].split()[-1]


class Gog:
    """A GOG whose API honours only the NEW token, and whose token endpoint
    accepts each refresh token once."""

    def __init__(self, tmp_path, saved, now=1000):
        cr.save(tmp_path, "gog", saved)
        self.posts, self.used, self._lock = [], set(), threading.Lock()
        self.connector = GOGSyncConnector(tmp_path, get=self.get, post=self.post,
                                          now=lambda: now)

    def get(self, url, params=None, headers=None, **kw):
        if bearer(headers) == "NEW":
            return Reply(GOG_PAGE)
        return Reply({}, 401)

    def post(self, url, data=None, **kw):
        time.sleep(0.15)                          # the window the race needs
        with self._lock:
            self.posts.append(data["refresh_token"])
            if data["refresh_token"] in self.used:
                return Reply({"error": "invalid_grant"}, 400)
            self.used.add(data["refresh_token"])
        return Reply(NEW_TOKEN)


# --- PS-09: the margin and the retry ----------------------------------------------------

def test_a_token_that_is_about_to_expire_is_refreshed_first(tmp_path):
    gog = Gog(tmp_path, {"refresh_token": "RT", "access_token": "OLD",
                         "expires_at": 1000 + TOKEN_MARGIN_SECS - 10})
    assert len(gog.connector.fetch_owned()) == 1
    assert gog.posts == ["RT"]


def test_a_token_with_plenty_of_life_is_left_alone(tmp_path):
    gog = Gog(tmp_path, {"refresh_token": "RT", "access_token": "NEW",
                         "expires_at": 1000 + TOKEN_MARGIN_SECS + 600})
    gog.connector.fetch_owned()
    assert gog.posts == []


def test_a_token_that_dies_mid_sync_is_refreshed_and_the_call_retried(tmp_path):
    """Valid by the clock, dead at the platform (revoked elsewhere, or the clock
    here is wrong): one refresh, one retry, and the sync goes on."""
    gog = Gog(tmp_path, {"refresh_token": "RT", "access_token": "OLD",
                         "expires_at": 99999})
    owned = gog.connector.fetch_owned()
    assert [g.title for g in owned] == ["Witcher"]
    assert gog.posts == ["RT"]
    assert cr.get(tmp_path, "gog")["access_token"] == "NEW"


def test_a_token_the_platform_still_refuses_after_a_refresh_is_a_dead_login(tmp_path):
    cr.save(tmp_path, "gog", {"refresh_token": "RT", "access_token": "OLD",
                              "expires_at": 99999})
    posts = []

    def post(url, data=None, **kw):
        posts.append(1)
        return Reply({"access_token": "ALSO-BAD", "refresh_token": "RT2",
                      "expires_in": 3600})
    c = GOGSyncConnector(tmp_path, get=lambda *a, **k: Reply({}, 401), post=post,
                         now=lambda: 1000)
    with pytest.raises(ConnectorError) as exc:
        c.fetch_owned()
    assert "sign in again" in str(exc.value).lower()
    assert len(posts) == 1                         # one retry, never a loop


def test_epic_refreshes_and_retries_on_a_401(tmp_path):
    cr.save(tmp_path, "epic", {"refresh_token": "RT", "access_token": "OLD",
                               "expires_at": 99999})
    posts, seen = [], []

    def get(url, headers=None, **kw):
        seen.append(bearer(headers))
        return Reply([], 200) if bearer(headers) == "NEW" else Reply({}, 401)

    def post(url, **kw):
        posts.append(1)
        return Reply(NEW_TOKEN)
    c = EpicSyncConnector(tmp_path, get=get, post=post, now=lambda: 10)
    assert c.fetch_owned() == []
    assert posts == [1] and seen == ["OLD", "NEW"]


def test_xbox_refreshes_and_retries_when_the_first_hop_says_401(tmp_path):
    cr.save(tmp_path, "xbox", {"refresh_token": "RT", "access_token": "OLD",
                               "expires_at": 99999})
    posts, rps = [], []

    def post(url, json=None, data=None, **kw):
        if "login.live.com" in url:
            posts.append(1)
            return Reply(NEW_TOKEN)
        if "user.auth" in url:
            ticket = json["Properties"]["RpsTicket"]
            rps.append(ticket)
            return Reply({"Token": "XBL"}) if ticket == "d=NEW" else Reply({}, 401)
        return Reply({"Token": "XSTS", "DisplayClaims": {"xui": [{"uhs": "U", "xid": "X"}]}})
    c = XboxSyncConnector(tmp_path, get=lambda *a, **k: Reply({"titles": []}),
                          post=post, now=lambda: 100)
    assert c.fetch_owned() == []
    assert posts == [1] and rps == ["d=OLD", "d=NEW"]


# --- PS-08: one refresh, however many syncs ask --------------------------------------------

@pytest.mark.parametrize("make", ["gog", "epic", "xbox"])
def test_two_syncs_on_one_expired_token_refresh_it_once(tmp_path, make):
    calls, used, gate = [], set(), threading.Lock()

    def token_endpoint(data):
        time.sleep(0.15)
        with gate:
            calls.append(data["refresh_token"])
            if data["refresh_token"] in used:
                return Reply({"error": "invalid_grant"}, 400)
            used.add(data["refresh_token"])
        return Reply(NEW_TOKEN)

    saved = {"refresh_token": "RT1", "access_token": "OLD", "expires_at": 0}
    if make == "gog":
        cr.save(tmp_path, "gog", saved)
        c = GOGSyncConnector(
            tmp_path, now=lambda: 5000,
            get=lambda url, params=None, headers=None, **k: Reply(GOG_PAGE),
            post=lambda url, data=None, **k: token_endpoint(data))
    elif make == "epic":
        cr.save(tmp_path, "epic", saved)
        c = EpicSyncConnector(
            tmp_path, now=lambda: 5000, get=lambda *a, **k: Reply([]),
            post=lambda url, data=None, **k: token_endpoint(data))
    else:
        cr.save(tmp_path, "xbox", saved)

        def post(url, data=None, json=None, **k):
            if "login.live.com" in url:
                return token_endpoint(data)
            if "user.auth" in url:
                return Reply({"Token": "XBL"})
            return Reply({"Token": "T", "DisplayClaims": {"xui": [{"uhs": "U"}]}})
        c = XboxSyncConnector(tmp_path, now=lambda: 5000, post=post,
                              get=lambda *a, **k: Reply({"titles": []}))

    out = {}

    def run(name):
        try:
            c.fetch_owned()
            out[name] = "ok"
        except Exception as exc:                      # noqa: BLE001 — that IS the test
            out[name] = f"{type(exc).__name__}: {exc}"
    threads = [threading.Thread(target=run, args=(n,)) for n in ("schedule", "click")]
    threads[0].start()
    time.sleep(0.03)
    threads[1].start()
    for t in threads:
        t.join(20)

    assert out == {"schedule": "ok", "click": "ok"}, out
    assert calls == ["RT1"]                           # the single-use token, used once


def test_each_connector_has_its_own_refresh_lock():
    assert refresh_lock("gog") is refresh_lock("gog")
    assert refresh_lock("gog") is not refresh_lock("epic")


def test_two_ubisoft_syncs_mint_one_ticket(tmp_path):
    cr.save(tmp_path, "ubisoft", {"ticket": "T1", "session_id": "S", "remember_me": "R1"})
    minted, gate = [], threading.Lock()

    def post(url, headers=None, json=None, data=None, **kw):
        if "sessions" in url:                         # the remember-me refresh
            time.sleep(0.15)
            with gate:
                minted.append(headers["Authorization"])
            return Reply({"ticket": "T2", "sessionId": "S2", "rememberMeTicket": "R2"})
        stale = "T1" in headers["Authorization"]      # GraphQL with the old ticket
        if stale:
            return Reply({"data": None, "errors": [{"extensions": {"code": "INVALID_TICKET"}}]})
        return Reply({"data": {"viewer": {"ownedGames": {"nodes": []}}}})
    c = UbisoftSyncConnector(tmp_path, post=post)
    out = {}

    def run(name):
        try:
            out[name] = c.fetch_owned()
        except Exception as exc:                      # noqa: BLE001
            out[name] = exc
    threads = [threading.Thread(target=run, args=(n,)) for n in ("a", "b")]
    threads[0].start()
    time.sleep(0.03)
    threads[1].start()
    for t in threads:
        t.join(20)
    assert out == {"a": [], "b": []}, out
    assert len(minted) == 1
