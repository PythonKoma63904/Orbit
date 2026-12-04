"""The metadata audit (2026-11): what IGDB is asked, how fast, and what a
rejection looks like.

No test here touches the network: every client is handed a fake transport and a
clock that only moves when something sleeps, so a pacing test can say exactly
how long the client waited without waiting.
"""
import pytest
import requests

from app.metadata.igdb import (GAME_FIELDS, IGDBAuthError, IGDBClient, IGDBError,
                               TwitchAuth, parse_game)


class _Clock:
    def __init__(self):
        self.t = 1000.0
        self.slept = []

    def now(self):
        return self.t

    def sleep(self, seconds):
        self.slept.append(round(seconds, 3))
        self.t += seconds


def _resp(status=200, body=None, headers=None):
    class R:
        status_code = status
        text = "x"

        def raise_for_status(self):
            if status >= 400:
                raise requests.HTTPError(f"{status}")

        def json(self):
            return body if body is not None else []
    r = R()
    r.headers = headers or {}
    return r


def _paced_client(post, clock=None, gap=0.26):
    clock = clock or _Clock()
    auth = TwitchAuth("id", "secret", now=clock.now, sleep=clock.sleep, min_gap=gap)
    auth._token, auth._expires_at = "t", 10 ** 12
    return IGDBClient(auth, post=post), clock


def test_the_search_asks_for_game_type_and_parse_game_hands_it_on():
    """Without `game_type` a DLC, a bundle and the game itself are
    indistinguishable in the results — so the matcher cannot tell that a
    "Harbor Kings V" became a bundle."""
    assert "game_type" in GAME_FIELDS
    assert parse_game({"id": 1, "name": "X", "game_type": 3})["game_type"] == 3
    assert parse_game({"id": 1, "name": "X"})["game_type"] is None


def test_a_title_ending_in_a_backslash_cannot_break_the_query():
    """`search "Bad\\";` is an unterminated string: IGDB answers 400, the job
    errors, and the next scan queues it again — for ever."""
    bodies = []

    def fake_post(url, data=None, headers=None, timeout=None):
        bodies.append(data.decode())
        return _resp(body=[])
    client, _ = _paced_client(fake_post, gap=0)
    client.search("Bad\\")
    client.search('Say "Hi"\\')
    client.company_by_name("Evil\\")
    client.game_id_by_gog_id('12\\"')
    for body in bodies:
        assert "\\" not in body, body
    assert bodies[0].startswith('search "Bad";')
    assert bodies[1].startswith('search "Say Hi";')


def test_requests_are_spaced_to_igdbs_four_a_second():
    """A first fetch is up to five requests back to back (the bridge, the game,
    the Steam appid, the time-to-beat) against IGDB's 4 requests a second: the
    surplus came back as 429s that nothing handled. The pace lives on the
    credentials, because the quota does — one TwitchAuth for the process."""
    def fake_post(url, data=None, headers=None, timeout=None):
        return _resp(body=[])
    client, clock = _paced_client(fake_post)
    for _ in range(5):
        client.game_by_id(1)
    assert clock.slept == [0.26] * 4, clock.slept          # the first goes at once


def test_a_429_waits_and_asks_again():
    answers = [_resp(429, headers={"Retry-After": "2"}), _resp(429),
               _resp(body=[{"id": 7, "name": "Portal"}])]

    def fake_post(url, data=None, headers=None, timeout=None):
        return answers.pop(0)
    client, clock = _paced_client(fake_post, gap=0)
    assert client.search("Portal") == [{"id": 7, "name": "Portal"}]
    assert clock.slept[0] == 2.0, "Retry-After is obeyed"
    assert clock.slept[1] >= 1.0, "and without one it backs off, not hammers"
    assert not answers


def test_a_429_that_never_clears_gives_up_with_igdb_error():
    calls = []

    def fake_post(url, data=None, headers=None, timeout=None):
        calls.append(url)
        return _resp(429)
    client, _ = _paced_client(fake_post, gap=0)
    with pytest.raises(IGDBError, match="429"):
        client.game_by_id(1)
    assert 2 <= len(calls) <= 6, "it retries a few times and then stops"


def _token_post(status, calls):
    def fake_post(url, data=None, params=None, timeout=None):
        calls.append(status)
        return _resp(status, body={"access_token": "tok", "expires_in": 3600})
    return fake_post


def test_rejected_keys_are_detected_once_and_not_asked_about_again():
    """Bad IGDB keys used to cost a stack trace per job and a fresh request to
    Twitch per job, for every game in the library, on every scan. Twitch says
    400 ("invalid client") or 403 ("invalid client secret"): the keys are wrong,
    and asking again changes nothing."""
    for status in (400, 401, 403):
        calls = []
        auth = TwitchAuth("id", "bad", post=_token_post(status, calls))
        assert auth.rejected is False
        with pytest.raises(IGDBAuthError):
            auth.token()
        assert auth.rejected is True
        with pytest.raises(IGDBAuthError):
            auth.token()
        assert calls == [status], "the second call must not reach Twitch"
        assert IGDBClient(auth).keys_rejected is True


def test_an_auth_rejection_is_not_swallowed_by_the_soft_lookups():
    """`time_to_beat` and the external-id bridge fail soft on an IGDBError.
    A rejection is not that kind of failure — if they swallowed it, the job
    would carry on to the next call and the one after, and never say why."""
    assert not issubclass(IGDBAuthError, IGDBError)
    auth = TwitchAuth("id", "bad", post=_token_post(400, []))
    client = IGDBClient(auth, post=lambda *a, **k: _resp(body=[]))
    for call in (lambda: client.time_to_beat(1),
                 lambda: client.game_id_by_steam_appid("620"),
                 lambda: client.steam_appid_by_game_id(5)):
        with pytest.raises(IGDBAuthError):
            call()


def test_a_twitch_outage_is_not_a_rejection():
    """"The store is down" and "your login died" are different answers (the
    sync connectors learnt this): a 5xx or a timeout is retried next time and
    never marks the keys bad."""
    calls = []
    auth = TwitchAuth("id", "ok", post=_token_post(503, calls))
    with pytest.raises(requests.HTTPError):
        auth.token()
    assert auth.rejected is False
    with pytest.raises(requests.HTTPError):
        auth.token()
    assert len(calls) == 2, "it asks again — nothing was decided"

    def boom(url, data=None, params=None, timeout=None):
        raise requests.ConnectionError("offline")
    flaky = TwitchAuth("id", "ok", post=boom)
    with pytest.raises(requests.ConnectionError):
        flaky.token()
    assert flaky.rejected is False


def test_a_rejection_is_forgotten_after_an_hour():
    """Twitch having a bad moment must not wedge the queue until the next
    launch: the verdict expires, and the next job asks once more."""
    clock = _Clock()
    calls = []
    auth = TwitchAuth("id", "bad", post=_token_post(400, calls), now=clock.now,
                      sleep=clock.sleep)
    with pytest.raises(IGDBAuthError):
        auth.token()
    clock.t += 3601
    assert auth.rejected is False
    with pytest.raises(IGDBAuthError):
        auth.token()
    assert calls == [400, 400]


def test_the_bridge_prefers_the_game_over_its_bundle_and_its_dlc():
    """A Steam appid is listed under several IGDB records — the game, a bundle,
    an expansion — and the query took `limit 1` of them, unsorted: a real
    "Harbor Kings V" (Steam 9000003) bridged to a bundle (990011) and a
    "Skyward Realms Online" test server to an expansion."""
    bodies = []

    def fake_post(url, data=None, headers=None, timeout=None):
        bodies.append(data.decode())
        return _resp(body=[
            {"id": 1, "game": {"id": 990011, "game_type": 3}},     # bundle
            {"id": 2, "game": {"id": 990012, "game_type": 2}},     # expansion
            {"id": 3, "game": {"id": 990010, "game_type": 0}},     # the game
            {"id": 4, "game": {"id": 990013, "game_type": 8}}])    # a remake
    client, _ = _paced_client(fake_post, gap=0)
    assert client.game_id_by_steam_appid("9000003") == 990010
    assert "game.game_type" in bodies[0] and "limit 10" in bodies[0]


def test_the_bridge_still_answers_when_everything_listed_is_an_add_on():
    def fake_post(url, data=None, headers=None, timeout=None):
        return _resp(body=[{"game": {"id": 9, "game_type": 3}},
                           {"game": {"id": 4, "game_type": 13}}])
    client, _ = _paced_client(fake_post, gap=0)
    assert client.game_id_by_steam_appid("1") == 4, "the oldest id, not nothing"


def test_the_bridge_still_reads_a_bare_id():
    client, _ = _paced_client(lambda *a, **k: _resp(body=[{"game": 99}]), gap=0)
    assert client.game_id_by_gog_id("5") == 99


def test_studios_come_back_in_the_order_of_the_users_most_played_games():
    """The followed list is seeded from the top-played games and then cut to
    eight — but IGDB answers in its own order, so the cut dropped the studio of
    the most-played game as readily as the tenth. Rank by the order asked."""
    rows = [
        {"game": 300, "developer": True, "company": {"id": 3, "name": "Third"}},
        {"game": 100, "developer": True, "company": {"id": 1, "name": "First"}},
        {"game": 200, "developer": True, "company": {"id": 2, "name": "Second"}},
        {"game": 100, "developer": True, "company": {"id": 9, "name": "Co-dev"}},
    ]
    client, _ = _paced_client(lambda *a, **k: _resp(body=rows), gap=0)
    out = client.developers_for([100, 200, 300])
    assert [c["id"] for c in out] == [1, 9, 2, 3]
