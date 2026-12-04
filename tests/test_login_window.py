from app.sync.login_window import LoginCapture


def test_capture_url_on_matching_redirect():
    cap = LoginCapture("https://embed.gog.com/on_login_success", "url")
    assert cap.on_navigate("https://auth.gog.com/auth", lambda: "") is False
    assert cap.on_navigate(
        "https://embed.gog.com/on_login_success?code=ABC", lambda: "x") is True
    assert cap.wait(0) == "https://embed.gog.com/on_login_success?code=ABC"


def test_capture_body_for_epic_style_json():
    cap = LoginCapture("https://www.epicgames.com/id/api/redirect", "body")
    body = '{"authorizationCode":"deadbeef"}'
    assert cap.on_navigate("https://www.epicgames.com/id/login", lambda: "") is False
    assert cap.on_navigate(
        "https://www.epicgames.com/id/api/redirect?x=1", lambda: body) is True
    assert cap.wait(0) == body


def test_capture_tolerates_www_mismatch():
    # Epic's redirect can land on the apex domain (no www) even though we
    # configured www. — strip www on both sides so capture still fires.
    cap = LoginCapture("https://www.epicgames.com/id/api/redirect", "body")
    assert cap.on_navigate(
        "https://epicgames.com/id/api/redirect?clientId=x",
        lambda: '{"authorizationCode":"deadbeef"}') is True
    assert cap.wait(0) == '{"authorizationCode":"deadbeef"}'


def test_closed_without_match_returns_none():
    cap = LoginCapture("https://x/on_login_success", "url")
    cap.on_navigate("https://login", lambda: "")
    cap.on_closed()
    assert cap.wait(0) is None


def test_localstorage_mode_waits_until_session_written():
    # Ubisoft: the window lands on /ready a beat before the session is stored;
    # capture must keep polling until the ticket actually appears.
    cap = LoginCapture("https://connect.ubisoft.com/ready", "localstorage")
    assert cap.on_navigate(
        "https://connect.ubisoft.com/ready", lambda: "[]") is False  # not yet
    blob = '[{"ticket":"T","sessionId":"S"},{"rememberMeTicket":"R"}]'
    assert cap.on_navigate(
        "https://connect.ubisoft.com/ready", lambda: blob) is True   # now there
    assert cap.wait(0) == blob


def test_localstorage_login_url_does_not_self_match():
    from pathlib import Path

    from app.sync.ubisoft_sync import UbisoftSyncConnector
    c = UbisoftSyncConnector(Path("unused"))
    cap = LoginCapture(c.login_redirect, c.login_capture)
    # the login page is on connect.ubisoft.com (so it matches the broad redirect),
    # but pre-login storage has no ticket, so the marker gate must NOT fire.
    assert cap.on_navigate(c.login_url(), lambda: "[]") is False


def test_cookies_mode_waits_until_session_cookie_present():
    # Battle.net: account.battle.net loads before sign-in finishes; capture must
    # wait until the website session cookie (BA-tassadar) is in the jar.
    cap = LoginCapture("https://account.battle.net", "cookies", "BA-tassadar")
    assert cap.on_navigate(
        "https://account.battle.net/login", lambda: '{"foo":"bar"}') is False
    jar = '{"BA-tassadar":"abc123","JSESSIONID":"x"}'
    assert cap.on_navigate(
        "https://account.battle.net/overview", lambda: jar) is True
    assert cap.wait(0) == jar


# (landing URL, side-channel read value) each connector ends on after login.
# url-mode connectors ignore the read; epic captures the body; battlenet's in-window
# fetch returns the library JSON (which carries its gameAccounts marker).
REDIRECTS = {
    "gog": ("https://embed.gog.com/on_login_success?origin=client&code=ABC", ""),
    "xbox": ("https://login.live.com/oauth20_desktop.srf?code=ABC", ""),
    "epic": ("https://www.epicgames.com/id/api/redirect?clientId=x&responseType=code",
             '{"authorizationCode":"X"}'),
    "battlenet": ("https://account.battle.net/", '{"games":{"gameAccounts":[]}}'),
}


def _connectors(tmp_path):
    from app.sync.gog_sync import GOGSyncConnector
    from app.sync.xbox_sync import XboxSyncConnector
    from app.sync.epic_sync import EpicSyncConnector
    from app.sync.battlenet_sync import BattleNetSyncConnector
    return [GOGSyncConnector(tmp_path), XboxSyncConnector(tmp_path),
            EpicSyncConnector(tmp_path), BattleNetSyncConnector(tmp_path)]


def test_login_urls_do_not_self_match(tmp_path):
    # regression: the redirect substring is inside the login URL (as
    # redirect_uri), which used to instant-match and close the window. For
    # side-channel modes an empty read (no session yet) must also not match.
    for c in _connectors(tmp_path):
        cap = LoginCapture(c.login_redirect, c.login_capture, c.login_ready_marker)
        assert cap.on_navigate(c.login_url(), lambda: "") is False, c.id


def test_redirect_urls_are_captured(tmp_path):
    for c in _connectors(tmp_path):
        url, body = REDIRECTS[c.id]
        cap = LoginCapture(c.login_redirect, c.login_capture, c.login_ready_marker)
        assert cap.on_navigate(url, lambda b=body: b) is True, c.id
