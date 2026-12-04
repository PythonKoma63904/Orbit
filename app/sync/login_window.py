"""Capture an OAuth redirect from inside an in-app login window.

Browsers (and Microsoft especially) strip or hide the auth code on the final
redirect; an embedded WebView2 window sees the real URL. This module holds the
window-agnostic capture logic (unit-tested with simulated navigations); the
pywebview glue that drives a real window lives in `make_webview_opener`.
"""
from __future__ import annotations

import json
import threading
from typing import Callable

# JS the login window runs in "localstorage" mode: Ubisoft Connect stows the
# signed-in session in web storage (Lutris reads `PRODloginData` etc., but the key
# names drift), so rather than hardcode key names we lift EVERY JSON object out of
# both localStorage and sessionStorage and let the connector scan them for the
# ticket. No password is ever exposed — only the issued session tokens.
LOCALSTORAGE_JS = (
    "JSON.stringify(['localStorage','sessionStorage'].reduce(function(acc,n){"
    "try{var s=window[n];for(var i=0;i<s.length;i++){try{var v=JSON.parse("
    "s.getItem(s.key(i)));if(v&&typeof v==='object')acc.push(v);}catch(e){}}}"
    "catch(e){}return acc;},[]))"
)

# For modes that read a side-channel (localStorage / cookies) the redirect URL is
# reached a beat BEFORE the session is actually written, so capture waits until a
# marker string is present in the read value. Per-mode default; a connector can
# override it (Battle.net's cookie marker, say) via `login_ready_marker`.
_DEFAULT_MARKER = {"localstorage": "ticket"}


def _after_scheme(u: str) -> str:
    """Host+path with the scheme and a leading `www.` removed, so a redirect
    configured as www.epicgames.com still matches when the provider lands on
    the apex epicgames.com (Epic does this) and vice-versa."""
    s = (u or "").split("://", 1)[-1]
    return s[4:] if s.startswith("www.") else s


def _as_text(value) -> str:
    return value if isinstance(value, str) else json.dumps(value or "")


def _read_cookies(win) -> str:
    """Serialise the login window's cookies to a {name: value} JSON object.

    pywebview's `get_cookies()` returns the cookie store for the current page
    (so httpOnly session cookies are included, which JS could never read). The
    exact element type differs across versions — `http.cookiejar.Cookie` or a
    `SimpleCookie` mapping — so pull name/value out of either shape defensively."""
    try:
        cookies = win.get_cookies()
    except Exception:
        return ""
    jar: dict[str, str] = {}
    for item in cookies or []:
        try:
            if hasattr(item, "name") and hasattr(item, "value"):   # cookiejar.Cookie
                jar[item.name] = item.value
            elif hasattr(item, "items"):                            # SimpleCookie
                for name, morsel in item.items():
                    jar[name] = getattr(morsel, "value", morsel)
        except Exception:
            continue
    return json.dumps(jar)


class LoginCapture:
    """Records the first navigation that LANDS ON the redirect URL.

    `login_redirect` is the redirect URL prefix (host+path), e.g.
    "https://embed.gog.com/on_login_success". We match by scheme-agnostic
    *startswith* — NOT a substring search — because the redirect appears inside
    the login URL too (as the redirect_uri query param), and a substring match
    would fire on the very first page load and close the window instantly.

    mode "url"          -> captured value is the redirect URL (code in the query)
    mode "body"         -> captured value is the page body text (Epic JSON)
    mode "localstorage" -> captured value is the page's localStorage blob (Ubisoft
                           writes the session there; `read_body` returns that blob)
    mode "cookies"      -> captured value is the page's cookies as JSON
    mode "json"/read_js -> captured value is whatever `read_js` returns (Battle.net
                           fetches its library in-window so the browser supplies
                           the session)

    `ready_marker`: for the side-channel modes, only capture once this substring
    appears in the read value (the session is actually there). Defaults per mode.
    `read_js`: JS the window runs to produce the value; overrides the mode reader.
    """

    def __init__(self, login_redirect: str, mode: str = "url",
                 ready_marker: str | None = None, read_js: str | None = None):
        self._redirect = _after_scheme(login_redirect)
        self._mode = mode
        self._marker = ready_marker or _DEFAULT_MARKER.get(mode)
        self._read_js = read_js
        self._result: str | None = None
        self._done = threading.Event()

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def read_js(self) -> str | None:
        return self._read_js

    def on_navigate(self, url: str, read_body: Callable[[], str]) -> bool:
        """Feed each navigation. Returns True once the redirect is captured
        (the caller should then close the window). `read_body` is lazy so we
        only pull the DOM text / localStorage / cookies when we actually need it."""
        if not (self._redirect and _after_scheme(url).startswith(self._redirect)):
            return False
        if self._mode == "url":
            self._result = url
        else:
            value = read_body() or ""
            # Side-channel modes land on the redirect a beat BEFORE the session is
            # written — keep polling until the marker is actually there rather than
            # capturing an empty blob and reporting a failed login.
            if self._marker and self._marker not in _as_text(value):
                return False
            self._result = value
        self._done.set()
        return True

    def on_closed(self) -> None:
        self._done.set()

    def wait(self, timeout: float = 180.0) -> str | None:
        self._done.wait(timeout)
        return self._result


def make_webview_opener():
    """Real opener: opens a pywebview child window and drives a LoginCapture.

    Returns opener(login_url, capture) -> str | None. App-mode only (needs
    `webview`); set into app.config["LOGIN_WINDOW_OPENER"] by __main__.

    We check the URL both on the `loaded` event AND by polling, because the
    `loaded` event does NOT fire reliably for raw-JSON response pages — which is
    exactly what Epic's redirect is. Without the poll the window would land on
    the auth code and just sit there, capturing nothing.
    """
    import time as _time

    import webview

    def opener(login_url: str, capture: LoginCapture,
               timeout: float = 180.0) -> str | None:
        win = webview.create_window("Sign in", login_url,
                                    width=520, height=720)
        closed = threading.Event()

        def _read() -> str:
            # a connector-supplied read_js wins (Battle.net fetches its library
            # in-window). Else: cookies mode lifts the website session; localStorage
            # mode lifts Ubisoft's stored session; everything else reads the page
            # body (Epic's JSON code page).
            if capture.read_js:
                return win.evaluate_js(capture.read_js) or ""
            if capture.mode == "cookies":
                return _read_cookies(win)
            js = (LOCALSTORAGE_JS if capture.mode == "localstorage"
                  else "document.body.innerText")
            return win.evaluate_js(js) or ""

        def check():
            try:
                url = win.get_current_url()
            except Exception:
                return
            if not url:
                return
            if capture.on_navigate(url, _read):
                try:
                    win.destroy()
                except Exception:
                    pass

        win.events.loaded += check
        win.events.closed += lambda: (closed.set(), capture.on_closed())

        deadline = _time.time() + timeout
        while _time.time() < deadline and not closed.is_set():
            if capture.wait(0) is not None:        # already captured
                break
            check()                                 # poll (covers JSON pages)
            _time.sleep(0.4)
        try:
            win.destroy()
        except Exception:
            pass
        return capture.wait(0)

    return opener
