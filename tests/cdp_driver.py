"""Minimal stdlib Chrome-DevTools-Protocol driver for headless Edge.

Used by tests/test_ui_interaction.py (the always-on popup/route regression
net) and by ad-hoc verification probes (docs/testing.md). Edge is the same
Chromium family as the app's WebView2, so what breaks here breaks in the real
window.

No third-party deps: a hand-rolled RFC-6455 WebSocket client is ~60 lines and
keeps the test suite's zero-install promise.
"""
from __future__ import annotations

import base64
import json
import os
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import urllib.request

EDGE_PATHS = [
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
]


def find_edge() -> str | None:
    return next((p for p in EDGE_PATHS if os.path.exists(p)), None)


class WS:
    """A just-enough WebSocket client for talking CDP to one page target."""

    def __init__(self, url: str):
        rest = url.split("://", 1)[1]
        hostport, _, path = rest.partition("/")
        host, _, port = hostport.partition(":")
        self.sock = socket.create_connection((host, int(port)), timeout=30)
        key = base64.b64encode(os.urandom(16)).decode()
        self.sock.sendall((
            f"GET /{path} HTTP/1.1\r\nHost: {hostport}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\n"
            "Sec-WebSocket-Version: 13\r\n\r\n").encode())
        resp = b""
        while b"\r\n\r\n" not in resp:
            resp += self.sock.recv(4096)
        if b"101" not in resp.split(b"\r\n", 1)[0]:
            raise ConnectionError(f"WS handshake failed: {resp[:120]!r}")
        self._id = 0

    def send(self, method: str, params: dict | None = None) -> int:
        self._id += 1
        payload = json.dumps({"id": self._id, "method": method,
                              "params": params or {}}).encode()
        mask = os.urandom(4)
        header = b"\x81"                       # FIN + text frame
        n = len(payload)
        if n < 126:
            header += bytes([0x80 | n])
        elif n < 65536:
            header += bytes([0x80 | 126]) + struct.pack(">H", n)
        else:
            header += bytes([0x80 | 127]) + struct.pack(">Q", n)
        self.sock.sendall(header + mask
                          + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))
        return self._id

    def _recvn(self, n: int) -> bytes:
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise ConnectionError("socket closed")
            buf += chunk
        return buf

    def _read_frame(self):
        b1, b2 = self._recvn(2)
        ln = b2 & 0x7F
        if ln == 126:
            ln = struct.unpack(">H", self._recvn(2))[0]
        elif ln == 127:
            ln = struct.unpack(">Q", self._recvn(8))[0]
        if b2 & 0x80:                          # masked (server never does)
            mask = self._recvn(4)
            data = bytes(c ^ mask[i % 4]
                         for i, c in enumerate(self._recvn(ln)))
        else:
            data = self._recvn(ln)
        return json.loads(data) if (b1 & 0x0F) == 1 else None

    def wait(self, msg_id: int) -> dict:
        """Read frames (dropping events) until the reply to msg_id arrives."""
        while True:
            m = self._read_frame()
            if m and m.get("id") == msg_id:
                return m

    def call(self, method: str, params: dict | None = None) -> dict:
        return self.wait(self.send(method, params))


class Browser:
    """One headless Edge + one CDP page connection, with JS-error capture."""

    def __init__(self, edge_path: str | None = None, extra_args=(),
                 headless: bool = True):
        """`extra_args`: more Edge switches — e.g. tests/test_local_origin_guard.py
        passes `--host-resolver-rules` so a page can live on a foreign hostname
        that still resolves to this machine.

        `headless=False` opens a real window with the GPU on, so glows, blur and
        View Transitions paint for real — tools/record_readme_media.py records
        the README clips that way (and parks the window off-screen itself)."""
        self.edge_path = edge_path or find_edge()
        if not self.edge_path:
            raise FileNotFoundError("headless Edge not found")
        self.profile = tempfile.mkdtemp(prefix="edge-cdp-")
        # port=0 → Edge picks a free port and writes it to DevToolsActivePort
        self.proc = subprocess.Popen(
            [self.edge_path,
             *(("--headless=new", "--disable-gpu") if headless else ()),
             "--remote-debugging-port=0", f"--user-data-dir={self.profile}",
             "--window-size=1400,900", *extra_args, "about:blank"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        # Wait to READ the port, not merely for the file to appear. Edge
        # creates DevToolsActivePort and writes it a moment later, and under a
        # loaded machine that gap is wide enough to hand back an empty line —
        # or, on Windows, a PermissionError while Edge still holds it. Both
        # surfaced as "Edge never started" on a build that was fine.
        port_file = os.path.join(self.profile, "DevToolsActivePort")
        port = None
        for _ in range(100):
            try:
                with open(port_file, encoding="utf-8") as f:
                    line = f.readline().strip()
                if line:
                    port = int(line)
                    break
            except (OSError, ValueError):
                pass
            time.sleep(0.15)
        if port is None:
            self.close()
            raise TimeoutError("Edge never wrote a readable DevToolsActivePort")
        target = None
        for _ in range(50):
            try:
                with urllib.request.urlopen(
                        f"http://127.0.0.1:{port}/json", timeout=5) as r:
                    target = next(p for p in json.load(r)
                                  if p["type"] == "page")
                break
            except Exception:
                time.sleep(0.2)
        if target is None:
            self.close()
            raise TimeoutError("no CDP page target")
        self.ws = WS(target["webSocketDebuggerUrl"])
        self.ws.call("Runtime.enable")
        self.ws.call("Page.enable")
        # `--window-size` above is a REQUEST, and this Edge does not grant it:
        # a freshly launched browser measured `innerWidth/innerHeight` of
        # **500x450** (2026-08-16). Every suite that sizes its own viewport was
        # unaffected and never noticed; `test_ui_couch.py` sizes nothing, so the
        # 10-foot TV UI was being verified in a window smaller than a phone —
        # the achievements wall laid its cards one per row, and a guard that
        # presses Right correctly reported that nothing moved. Pin it here so
        # the flag and the reality cannot disagree again.
        self.resize(1400, 900)
        # collect page JS errors across navigations
        self.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source":
            "window.__errs=[];"
            "window.addEventListener('error',"
            "e=>window.__errs.push(String(e.message)));"
            "window.addEventListener('unhandledrejection',"
            "e=>window.__errs.push('rejection:'+String(e.reason)));"})

    def resize(self, width: int, height: int) -> None:
        """Set the viewport, and remember it.

        Use this rather than `Emulation.clearDeviceMetricsOverride`: clearing
        does not restore the launch size, it hands the page back whatever the
        browser actually is (500x450 here).
        """
        self.size = (width, height)
        self.ws.call("Emulation.setDeviceMetricsOverride",
                     {"width": width, "height": height,
                      "deviceScaleFactor": 1, "mobile": False})

    def goto(self, url: str) -> None:
        self.ws.call("Page.navigate", {"url": url})

    def eval(self, expr: str, await_promise: bool = False):
        """Runtime.evaluate returning the JSON value (raises on JS throw)."""
        res = self.ws.call("Runtime.evaluate", {
            "expression": expr, "awaitPromise": await_promise,
            "returnByValue": True})["result"]
        if res.get("exceptionDetails"):
            raise RuntimeError(res["exceptionDetails"].get("exception", {})
                               .get("description", "JS exception"))
        return res.get("result", {}).get("value")

    def screenshot(self, path: str) -> None:
        data = self.ws.call("Page.captureScreenshot",
                            {"format": "png"})["result"]["data"]
        with open(path, "wb") as f:
            f.write(base64.b64decode(data))

    def close(self) -> None:
        # Killing `self.proc` alone is NOT enough any more (2026-08-18).
        #
        # It was, on 2026-08-16: one kill, and Edge's renderer/GPU/crashpad
        # children followed within a second. Edge has since started handing the
        # session to a relaunched browser process, so `self.proc` is a stub that
        # has already exited and killing it leaves the real browser plus ~15
        # children alive. Measured here: 15 processes before close(), **16
        # after**, and the profile directory still on disk. A suite run opens
        # dozens of browsers, so this leaks in the hundreds — which is exactly
        # the state that reds a healthy build and doubles the runtime
        # (2026-08-14: 214 stale profiles, 8 false failures).
        #
        # So: kill the stub, then kill anything still naming THIS profile. The
        # profile path is unique per Browser(), so this can never touch the
        # user's own browser — the same identification the guard in
        # tests/test_cdp_driver_hygiene.py uses to catch survivors.
        try:
            self.proc.kill()
        except Exception:
            pass
        self._kill_profile_processes()
        # ...and take the profile with it. Every Browser() mints a ~130 MB
        # `edge-cdp-*` directory under TEMP, and killing the process used to
        # leave it there: 214 of them once failed 8 UI tests that were
        # perfectly fine and doubled the suite's runtime (2026-08-14 review),
        # and a round-21 verification session leaked 41 more (5.4 GB) doing
        # exactly what this file is for. Best-effort — Edge releases its
        # handles a moment after dying, so a first pass can lose the race and
        # a leftover directory is not worth failing a test over.
        for _ in range(3):
            try:
                self.proc.wait(timeout=2)
            except Exception:
                pass
            shutil.rmtree(self.profile, ignore_errors=True)
            if not os.path.exists(self.profile):
                return
            time.sleep(0.4)

    def _kill_profile_processes(self) -> None:
        """Kill every msedge process whose command line names this profile.

        Matched on the profile directory, never on the name alone: `msedge.exe`
        would include the user's own browser, and this runs on their machine.
        Best-effort and quiet — a browser that already died is the normal case,
        and failing to reap one must not fail the caller.
        """
        tag = os.path.basename(self.profile)
        if not tag:
            return
        try:
            subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command",
                 "Get-CimInstance Win32_Process | Where-Object { $_.Name -like "
                 f"'msedge*' -and $_.CommandLine -like '*{tag}*' }} | "
                 "ForEach-Object { try { Stop-Process -Id $_.ProcessId -Force "
                 "-ErrorAction Stop } catch {} }"],
                capture_output=True, timeout=30)
        except Exception:
            pass
