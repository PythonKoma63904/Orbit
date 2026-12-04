"""A credential must never reach app.log or a string on screen (audit RT-05).

The Twitch client secret rode in the token request's URL QUERY. `requests`
puts the full URL into every error it builds — "400 Client Error: Bad Request
for url: https://id.twitch.tv/oauth2/token?client_id=…&client_secret=…" — so a
rotated or mistyped secret wrote itself into app.log once per queued game, and
into the Settings fetch queue, which showed `str(exc)` as the failure reason.

No network here: the fake transport builds the REAL request the way `requests`
would (a PreparedRequest from exactly the arguments orbit passed) and answers
like Twitch does, so the URL in the error is the URL orbit would have sent.
"""
import logging

import pytest
import requests

from app import db
from app.metadata.igdb import IGDBClient, TwitchAuth
from app.metadata.queue import MetadataWorker

SECRET = "SUPER-SECRET-VALUE-9f2c"


def _twitch(status, *, body=b'{"status":400,"message":"invalid client secret"}',
            sent=None):
    """A stand-in for requests.post that prepares the real request."""
    def post(url, params=None, data=None, timeout=None, **kw):
        prep = requests.Request("POST", url, params=params, data=data).prepare()
        if sent is not None:
            sent.append(prep)
        resp = requests.Response()
        resp.status_code, resp.url = status, prep.url
        resp.reason = "Bad Request" if status >= 400 else "OK"
        resp._content = (body if status >= 400 else
                         b'{"access_token": "tok", "expires_in": 3600}')
        return resp
    return post


def test_the_secret_travels_in_the_form_body_not_the_url():
    sent = []
    auth = TwitchAuth("my-client-id", SECRET, post=_twitch(200, sent=sent))
    assert auth.token() == "tok"
    prep = sent[0]
    assert SECRET not in prep.url, "the client secret is in the token URL"
    assert SECRET in (prep.body or ""), "the secret must still be sent — in the body"
    assert prep.headers["Content-Type"] == "application/x-www-form-urlencoded"


def test_a_refused_secret_says_so_in_plain_words_and_nothing_else():
    from app.metadata.igdb import IGDBAuthError
    auth = TwitchAuth("my-client-id", SECRET, post=_twitch(403))
    with pytest.raises(IGDBAuthError) as info:
        auth.token()
    assert SECRET not in str(info.value)
    assert "Settings" in str(info.value)


def _worker_with_one_game(tmp_path, post):
    path = tmp_path / "library.db"
    conn = db.connect(path)
    db.migrate(conn)
    conn.execute(
        "INSERT INTO games (title, sort_title, provider, provider_game_id,"
        " installed, added_at, updated_at)"
        " VALUES ('Hades', 'hades', 'manual', NULL, 1, 'x', 'x')")
    conn.commit()
    gid = conn.execute("SELECT id FROM games").fetchone()[0]
    conn.close()
    auth = TwitchAuth("my-client-id", SECRET, post=post)
    worker = MetadataWorker(path, tmp_path, igdb_factory=lambda: IGDBClient(auth),
                            sgdb_factory=lambda: object(),
                            media=lambda *a, **k: {})
    worker.enqueue([gid])
    return worker


@pytest.mark.parametrize("status", [400, 403, 500])
def test_a_failed_token_request_leaves_no_secret_in_the_log_or_the_queue(
        tmp_path, caplog, status):
    """The audit's exact case, driven through the real worker."""
    worker = _worker_with_one_game(tmp_path, _twitch(status))
    with caplog.at_level(logging.DEBUG):
        worker.run_pending_for_tests()
    entry = worker.queue_state()["history"][0]
    assert entry["status"] == "error"
    assert SECRET not in (entry["error"] or ""), entry["error"]
    assert SECRET not in caplog.text, "the client secret reached app.log"


def test_a_transport_failure_cannot_carry_the_url_into_the_queue(tmp_path, caplog):
    """requests' ConnectionError text quotes the request's path AND query
    ("Max retries exceeded with url: /oauth2/token?client_id=…"). Whatever a
    future transport error says, the Settings queue shows orbit's words."""
    def unreachable(url, params=None, data=None, timeout=None, **kw):
        prep = requests.Request("POST", url, params=params, data=data).prepare()
        raise requests.ConnectionError(
            f"HTTPSConnectionPool(host='id.twitch.tv', port=443): Max retries "
            f"exceeded with url: {prep.path_url} (Caused by NameResolutionError)")

    worker = _worker_with_one_game(tmp_path, unreachable)
    with caplog.at_level(logging.DEBUG):
        worker.run_pending_for_tests()
    entry = worker.queue_state()["history"][0]
    assert entry["status"] == "error"
    assert "HTTPSConnectionPool" not in entry["error"], (
        "the queue shows the exception's own text again")
    assert SECRET not in entry["error"] and SECRET not in caplog.text
