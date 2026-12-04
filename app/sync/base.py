"""Shared types for account-sync connectors.

A connector is the cloud counterpart to a Provider: it logs into a platform
account and returns the whole OWNED library + lifetime playtime, where the
Provider only finds INSTALLED games on disk. They meet on the same game row
(UNIQUE(provider, provider_game_id)).
"""
import functools
import logging
import threading
from dataclasses import dataclass

import requests

from app.sync import connections_repo


@dataclass
class OwnedGame:
    provider_game_id: str
    title: str
    playtime_secs: int | None = None    # account lifetime; None if unknown
    last_played_at: str | None = None   # ISO-8601; None if unknown
    icon_url: str | None = None         # optional remote art hint
    store_url: str | None = None        # install/store deep link (downloader)


class ConnectorError(Exception):
    """Sync could not complete, and the SIGN-IN is the suspect.

    Raising this flags `needs_reconnect` and puts "Needs reconnect" on the
    Connections card. Only raise it when the platform actually rejected the
    credentials — for anything that is the platform's own bad day, raise
    `TransientError` below.
    """


class TransientError(ConnectorError):
    """The PLATFORM had a bad moment — the saved sign-in is untouched.

    A subclass on purpose, so every existing `except ConnectorError` still
    catches it and nothing can escape as a 500; but the three places that flag
    `needs_reconnect` (`scan_service.sync_owned`, `routes.sync_account`,
    `routes._autosync`) catch this FIRST and skip the flag. Sending the user
    to re-authenticate an account that was never broken is the bug this class
    exists to prevent, and its message must never say "reconnect".
    """


# A rejected sign-in always comes back as an HTTP *response* (401/403), never
# as an exception, because no connector calls raise_for_status(). So anything
# `requests` raises is transport — a dead router, a timeout, a broken TLS
# handshake, a truncated body — and never the credentials' fault.
TRANSIENT_ERRORS = (TransientError, requests.exceptions.RequestException)
# The data-shape family: what a platform's own reply does to us when it is not
# the shape it has always been. `fail_soft` turns these into TransientError.
_SHAPE_ERRORS = (TypeError, KeyError, IndexError, AttributeError, ValueError)


def unavailable(display_name: str) -> str:
    """The ONE wording for "the store is having a bad day".

    It must not contain the word "reconnect" at all — not even to say there is
    nothing to reconnect. `test_an_outage_does_not_tell_the_user_to_reconnect` and
    the transient net both read the message for that word, deliberately: a
    guard that asks "does it instruct the user?" can be worded around, and this one
    cannot.
    """
    return (f"{display_name} isn't answering properly right now — orbit will "
            "try again. Your sign-in is fine and still saved.")


def connect_unavailable(display_name: str) -> str:
    """The ONE wording for "the store had a bad moment during sign-in".

    `unavailable()` is wrong here: it says "orbit will try again. Your sign-in
    is fine and still saved" — at connect time nothing was saved and nothing
    will retry. Like every transient wording it must not contain "reconnect"."""
    return (f"Couldn't reach {display_name} to finish signing in — nothing was "
            "saved. Try again in a minute.")


def hidden_library(display_name: str) -> str:
    """Steam answered, but with no game list at all — which is what a profile
    whose "Game details" are private looks like. Not a bad moment and not a dead
    login: it is a setting, and the wording says which one. (No "reconnect", no
    "sign in": a key connector has nothing to sign in to.)"""
    return (f"{display_name} answered, but shows no games — check that your "
            "profile's Game details are set to Public.")


def empty_library(display_name: str, auth_kind: str) -> str:
    """An empty list from a platform the user owns games on. A login that died is
    fixed by signing in again; a key connector has no sign-in, so it must not
    be told to."""
    if auth_kind == "key":
        return (f"{display_name} returned an empty library — check that your game "
                "list is public and that your API key still works.")
    return f"{display_name} returned an empty library — sign in again."


def rejected(display_name: str) -> str:
    """The ONE wording for "the platform refused these credentials" — the only
    case that earns "Needs reconnect" on the card. It must say "sign in again",
    which is what the transient net checks it never says by accident."""
    return (f"{display_name} wouldn't accept your sign-in — open it and sign "
            "in again.")


def transient_message(exc: BaseException, display_name: str) -> str:
    """What to SHOW for a transient failure: the connector's own wording when
    it judged the reply itself, the shared one when `requests` threw."""
    return (str(exc) if isinstance(exc, TransientError)
            else unavailable(display_name))


# An access token that runs out within this many seconds is refreshed BEFORE it
# is used. "now >= expires_at, to the second" let a token expire between the
# check and the call, which then failed as a dead login.
TOKEN_MARGIN_SECS = 120

_refresh_locks: dict[str, threading.Lock] = {}
_refresh_locks_guard = threading.Lock()


def refresh_lock(connector_id: str) -> threading.Lock:
    """One lock per connector for refreshing its token. The refresh tokens are
    single-use: two syncs (the schedule and a click) that both refreshed the same
    expired token made the second one fail with `invalid_grant` — judged, quite
    rightly, "sign in again" — on a login that was fine."""
    with _refresh_locks_guard:
        lock = _refresh_locks.get(connector_id)
        if lock is None:
            lock = _refresh_locks[connector_id] = threading.Lock()
        return lock


def _oauth_rejection(resp) -> bool:
    """True when a 400 from a token endpoint is the platform saying the saved
    grant is dead — the one non-401 status that really is the user's sign-in. A
    struggling server answers a 5xx or an HTML page; it never speaks OAuth."""
    try:
        body = resp.json()
    except ValueError:
        return False
    if not isinstance(body, dict):
        return False
    said = f"{body.get('error') or ''} {body.get('errorCode') or ''}".lower()
    return any(w in said for w in ("invalid_grant", "invalid_token", "expired"))


def read_json(resp, display_name: str, expect: type | tuple = dict):
    """Turn one platform reply into data — the ONE place a reply is judged.

    Only a 401/403 means the saved sign-in is dead; that raises ConnectorError
    and the caller flags `needs_reconnect`. Everything else a struggling store
    does — a 500, a rate limit, an HTML maintenance page, an empty body, a JSON
    array where an object belongs — raises TransientError and leaves the saved
    credentials alone.
    """
    code = getattr(resp, "status_code", None)
    if code is None:
        code = 200
    if code in (401, 403):
        raise ConnectorError(rejected(display_name))
    if not 200 <= code < 300:
        if code == 400 and _oauth_rejection(resp):
            raise ConnectorError(rejected(display_name))
        raise TransientError(unavailable(display_name))
    try:
        data = resp.json()
    except ValueError:
        raise TransientError(unavailable(display_name)) from None
    if data is None or (expect and not isinstance(data, expect)):
        raise TransientError(unavailable(display_name))
    return data


def fail_soft(fetch):
    """Wrap a connector method so a bad day can never read as a dead login.

    `read_json` judges the replies a connector looks at deliberately; this
    catches what is left — the transport blowing up mid-call, and every shape
    the platform's data can take that our parse never expected (the KeyError,
    the AttributeError on a dict where a list belongs). All of it used to
    escape as "sync failed unexpectedly — try Disconnect and reconnect".

    The traceback is logged for a shape failure (that is a parse worth fixing)
    and deliberately NOT for a transport one: a Steam URL carries the user's
    Web API key in the query string, and round 12 put exactly that into app.log.
    """
    @functools.wraps(fetch)
    def wrapped(self, *args, **kwargs):
        name = getattr(self, "display_name", None) or getattr(self, "id", "")
        try:
            return fetch(self, *args, **kwargs)
        except ConnectorError:
            raise                       # already judged, in either direction
        except requests.exceptions.RequestException as exc:
            logging.getLogger(fetch.__module__).info(
                "%s unreachable: %s", name, type(exc).__name__)
            raise TransientError(unavailable(name)) from exc
        except _SHAPE_ERRORS as exc:
            logging.getLogger(fetch.__module__).exception(
                "%s sent a shape we couldn't read", name)
            raise TransientError(unavailable(name)) from exc
    return wrapped


class SyncConnector:
    id: str = ""               # matches the Provider id ("steam", ...)
    display_name: str = ""
    auth_kind: str = "oauth"   # "key" | "oauth"
    # False when fetch_owned() re-reads a snapshot instead of contacting the
    # platform (Battle.net hands its library over only inside the login
    # window). Such a connector must never advance `last_synced` — it would
    # read as "refreshed just now" for data captured months ago.
    syncs_live: bool = True
    # in-app login window: the redirect URL substring that ends the flow, and
    # whether complete_login() wants the URL, the page body (Epic = JSON body),
    # the localStorage blob (Ubisoft) or the website cookies (Battle.net).
    login_redirect: str = ""
    login_capture: str = "url"  # "url" | "body" | "localstorage" | "cookies" | "json"
    # for side-channel captures, the substring that proves the session is ready
    # (so capture waits for it). None -> the capture mode's default marker.
    login_ready_marker: str | None = None
    # optional JS the login window runs on each landing to produce the captured
    # value (Battle.net fetches its library in-window so the browser supplies the
    # session). When set it overrides the mode's default reader.
    login_read_js: str | None = None

    def status(self) -> str:
        """'connected' | 'disconnected' | 'needs_reconnect'."""
        return "disconnected"

    def fetch_owned(self) -> list["OwnedGame"]:
        raise NotImplementedError

    # --- oauth connectors implement these (key connectors implement connect) -
    def login_url(self) -> str:
        """The platform login URL to open in a browser/login window."""
        raise NotImplementedError

    def complete_login(self, redirect_url: str) -> None:
        """Finish login from the post-login redirect URL (carries the code)."""
        raise NotImplementedError

    def refresh(self) -> None:
        """Refresh the access token before a sync. No-op by default."""
        return None

    # --- shared token handling: the OAuth connectors that keep an access token
    # and a single-use refresh token (GOG, Epic, Xbox). They provide `_base`,
    # `_now` and `refresh()`; Ubisoft mints tickets instead and has its own.
    def _access_token(self, failed: str | None = None) -> str:
        """The access token to send, good for at least TOKEN_MARGIN_SECS more.

        A token that is not is refreshed under THIS connector's lock, and the
        saved token is read again once the lock is held: another sync may have
        refreshed it while this one waited, and refreshing twice with one
        single-use refresh token is how a healthy login got flagged. `failed`
        is a token the platform just answered 401 to — it counts as expired
        unless somebody has since replaced it."""
        data = connections_repo.get(self._base, self.id)
        if not data.get("refresh_token"):
            raise ConnectorError(f"{self.display_name} is not connected")

        def usable(d: dict) -> bool:
            return (bool(d.get("access_token")) and d["access_token"] != failed
                    and self._now() < d.get("expires_at", 0) - TOKEN_MARGIN_SECS)
        if not usable(data):
            with refresh_lock(self.id):
                data = connections_repo.get(self._base, self.id)
                if not usable(data):
                    self.refresh()
                    data = connections_repo.get(self._base, self.id)
        return data["access_token"]

    def _authed(self, request):
        """`request(access_token) -> response`, sent with a good token, and sent
        ONCE more with a fresh one if the platform answers 401 (the token ran
        out in the middle of a sync). A second 401 is left for the caller's
        `read_json` to judge — that one really is a dead login."""
        token = self._access_token()
        resp = request(token)
        if getattr(resp, "status_code", None) == 401:
            resp = request(self._access_token(failed=token))
        return resp
