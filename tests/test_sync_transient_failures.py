"""A store having a bad day is not a dead sign-in.

Until this net existed, every connector treated "Steam returned an error page"
and "your token was revoked" as the same thing: the Connections card went to
"Needs reconnect" and the user was told to Disconnect and reconnect an account
that was never broken.

The rule, stated once for all of them rather than five times:

  * a timeout, a refused connection, a 5xx, an HTML maintenance page, an empty
    body, or a JSON shape the parse never expected  ->  `TransientError`, the
    saved credentials untouched, and a message that never says "reconnect";
  * a 401/403                                       ->  a plain
    `ConnectorError`, which keeps today's "sign in again" behaviour.

Every connector is driven with an injected fake HTTP callable, so nothing here
touches the network. Battle.net is absent on purpose: its `fetch_owned` makes
no request at all (the library is captured inside the login window), so it has
no transient failure mode — for it, signing in again really is the only fix.
"""
import ast
import pathlib

import pytest
import requests

from app.sync import connections_repo as cr
from app.sync.base import ConnectorError, TransientError
from app.sync.epic_sync import EpicSyncConnector
from app.sync.gog_sync import GOGSyncConnector
from app.sync.steam_sync import SteamSyncConnector
from app.sync.ubisoft_sync import UbisoftSyncConnector
from app.sync.xbox_sync import XboxSyncConnector


class Reply:
    """One canned HTTP reply. `payload` may be an exception, which is what a
    real `requests` response does when the body isn't JSON at all."""

    def __init__(self, payload, status=200):
        self._payload = payload
        self.status_code = status

    def json(self):
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def always(answer):
    """A fake get/post that gives the same answer to every call — raising it if
    it is an exception, returning it if it is a Reply."""
    def call(*args, **kwargs):
        if isinstance(answer, Exception):
            raise answer
        return answer
    return call


# --- one connected connector of each kind, all HTTP injected ------------------

def _steam(tmp_path, answer):
    cr.save(tmp_path, "steam", {"connected": True, "api_key": "KEY",
                                "steam_id": "76561190000000000"})
    return SteamSyncConnector(tmp_path, get=always(answer))


def _gog(tmp_path, answer):
    cr.save(tmp_path, "gog", {"refresh_token": "RT", "access_token": "AT",
                              "expires_at": 9999})
    return GOGSyncConnector(tmp_path, get=always(answer), post=always(answer),
                            now=lambda: 1000)


def _epic(tmp_path, answer):
    cr.save(tmp_path, "epic", {"refresh_token": "RT", "access_token": "AT",
                               "expires_at": 9999})
    return EpicSyncConnector(tmp_path, get=always(answer), post=always(answer),
                             now=lambda: 10)


def _xbox(tmp_path, answer):
    cr.save(tmp_path, "xbox", {"refresh_token": "RT", "access_token": "MS",
                               "expires_at": 9999})
    return XboxSyncConnector(tmp_path, get=always(answer), post=always(answer),
                             now=lambda: 100)


def _ubisoft(tmp_path, answer):
    cr.save(tmp_path, "ubisoft", {"ticket": "T1", "session_id": "S1",
                                  "remember_me": "R1", "user_id": "U1"})
    return UbisoftSyncConnector(tmp_path, get=always(answer),
                                post=always(answer))


CONNECTORS = {"steam": _steam, "gog": _gog, "epic": _epic, "xbox": _xbox,
              "ubisoft": _ubisoft}

# Every way a healthy account can still fail to sync because the STORE is
# struggling. None of these is the user's sign-in.
BAD_DAYS = {
    "timeout": requests.exceptions.Timeout("timed out"),
    "connection refused": requests.exceptions.ConnectionError("no route"),
    "500 error page": Reply(ValueError("Expecting value"), status=500),
    "503 with a json body": Reply({"error": "maintenance"}, status=503),
    "429 rate limited": Reply({"error": "slow down"}, status=429),
    "html served as 200": Reply(ValueError("Expecting value"), status=200),
    "empty body": Reply(None, status=200),
    "a list where an object belongs": Reply(["not", "what", "we", "expected"]),
    "a bare string": Reply("<html>we are down</html>"),
}


@pytest.mark.parametrize("cid", sorted(CONNECTORS))
@pytest.mark.parametrize("bad_day", sorted(BAD_DAYS))
def test_a_bad_day_at_the_store_is_transient(tmp_path, cid, bad_day):
    c = CONNECTORS[cid](tmp_path, BAD_DAYS[bad_day])
    with pytest.raises(TransientError):
        c.fetch_owned()


@pytest.mark.parametrize("cid", sorted(CONNECTORS))
@pytest.mark.parametrize("bad_day", sorted(BAD_DAYS))
def test_a_bad_day_never_tells_the_user_to_reconnect(tmp_path, cid, bad_day):
    c = CONNECTORS[cid](tmp_path, BAD_DAYS[bad_day])
    with pytest.raises(TransientError) as exc:
        c.fetch_owned()
    said = str(exc.value).lower()
    assert "reconnect" not in said
    assert "sign in again" not in said
    assert c.display_name.lower() in said


@pytest.mark.parametrize("cid", sorted(CONNECTORS))
@pytest.mark.parametrize("bad_day", sorted(BAD_DAYS))
def test_a_bad_day_leaves_the_saved_credentials_alone(tmp_path, cid, bad_day):
    c = CONNECTORS[cid](tmp_path, BAD_DAYS[bad_day])
    before = dict(cr.get(tmp_path, cid))
    with pytest.raises(TransientError):
        c.fetch_owned()
    assert cr.get(tmp_path, cid) == before
    assert c.status() == "connected"


@pytest.mark.parametrize("cid", sorted(CONNECTORS))
@pytest.mark.parametrize("code", [401, 403])
def test_a_rejected_token_is_still_an_auth_failure(tmp_path, cid, code):
    """The other half of the rule: a platform that actually refuses the
    credentials must keep saying so, or this change would hide real logouts."""
    c = CONNECTORS[cid](tmp_path, Reply({"error": "unauthorized"}, status=code))
    with pytest.raises(ConnectorError) as exc:
        c.fetch_owned()
    assert not isinstance(exc.value, TransientError)
    assert "sign in again" in str(exc.value).lower()


# --- the judgement lives in ONE place ----------------------------------------

SYNC_DIR = pathlib.Path(__file__).resolve().parents[1] / "app" / "sync"

# `_ticket_rejected` PEEKS at a GraphQL body before the reply is judged, to
# decide whether to mint a fresh ticket and retry; it swallows every parse
# problem and answers False, so it cannot hide a bad day. It is the only
# reply-read in app/sync that is allowed outside `read_json`, and it is
# exempted by function, not by file — exempting the whole file would let a
# future bare `.json()` back into `fetch_owned` unnoticed.
PEEKS_ALLOWED = {("ubisoft_sync.py", "_ticket_rejected")}


def _reply_reads(path):
    """(function name, line) for every `<something>.json()` call in a file."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    for fn in (n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef)):
        for node in ast.walk(fn):
            if (isinstance(node, ast.Call)
                    and isinstance(node.func, ast.Attribute)
                    and node.func.attr == "json"):
                yield fn.name, node.lineno


def test_every_platform_reply_is_judged_in_one_place():
    """One implementation per concept. A bare `resp.json()` in a connector is a
    reply nobody judged — a 500, an HTML page or an empty body walks straight
    into the parse and comes out the far side as "sync failed unexpectedly —
    try Disconnect and reconnect". `read_json` is where that judgement lives,
    and this is what stops it being re-implemented five times and drifting."""
    unjudged = [f"{path.name}:{line} in {fn}()"
                for path in sorted(SYNC_DIR.glob("*_sync.py"))
                for fn, line in _reply_reads(path)
                if (path.name, fn) not in PEEKS_ALLOWED]
    assert not unjudged, (
        "these read a platform's reply without judging it — call "
        f"app.sync.base.read_json instead: {unjudged}")


# ---- the catch-all may not diagnose ------------------------------------------
# An error orbit did not foresee (a KeyError in a parser, a file error while
# connections.json is written) says nothing about the user's login. The three
# `except Exception` branches used to flag `needs_reconnect` and tell the user
# to "Disconnect and reconnect" anyway — breaking the project's own rule ("a
# catch-all that ends in advice is writing a diagnosis"), found by a
# from-the-code review (2026-12-02).

def _odd_app(tmp_path, connected=True):
    from tests.test_api import FakeConnector
    from app.server import create_app
    app = create_app(tmp_path)
    app.config["CONNECTORS"] = [FakeConnector(error=ValueError("odd"), connected=connected)]
    return app.test_client()


def _not_flagged(client):
    row = client.get("/api/connections").get_json()[0]
    return row["status"] != "needs_reconnect"


def test_an_unexpected_error_in_sync_now_is_not_called_a_dead_login(tmp_path):
    client = _odd_app(tmp_path)
    res = client.post("/api/connections/steam/sync")
    assert res.status_code == 409
    assert "reconnect" not in res.get_json()["error"].lower()
    assert _not_flagged(client)


def test_an_unexpected_error_in_the_scheduled_sync_is_not_called_a_dead_login(tmp_path):
    client = _odd_app(tmp_path)
    body = client.post("/api/connections/sync-all").get_json()
    assert "reconnect" not in body["steam"]["error"].lower()
    assert _not_flagged(client)


def test_an_unexpected_error_in_the_first_sync_is_not_called_a_dead_login(tmp_path):
    client = _odd_app(tmp_path, connected=False)
    body = client.post("/api/connections/steam/connect", json={}).get_json()
    assert "reconnect" not in body["sync_error"].lower()
    assert _not_flagged(client)
