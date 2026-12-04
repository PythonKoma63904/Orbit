"""The Ctrl+Alt+J quick-note popup, driven in a real engine (audit RT-25).

It said "saved ✓" and closed itself without ever looking at the answer: a
failed save (the server busy restoring, a game row gone, the request refused)
lost the note just typed, and said it was safe. These run the page
the popup window loads, with `window.pywebview` stood in for so a close is
observable, and `fetch` failing only where the case needs it.
"""
import json

import pytest

from tests.cdp_driver import find_edge
from tests.test_ui_shell_infra import _go, _js, app_url, browser  # noqa: F401

EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the quick-note popup net DID NOT RUN. Check by "
    "hand: stop orbit's server mid-session (or unplug the network to a remote "
    "one), press Ctrl+Alt+J, type a note, press Enter — it must say it could "
    "not save and keep the note, not say 'saved' and close."))

STUB = """
  window.__closed = 0;
  window.pywebview = {api: {close: () => { window.__closed++; },
                            hide: async () => {}, show: async () => {}}};
"""


def _type_and_save(browser, app_url, fail_with=None):
    browser.resize(480, 320)
    try:
        _go(browser, f"{app_url}/hotkey/journal", "document.getElementById('t')")
        failing = (
            f"""const realFetch = window.fetch.bind(window);
            window.fetch = async (url, opts) =>
              String(url).includes('/journal') && opts && opts.method === 'POST'
                ? {fail_with}
                : realFetch(url, opts);""" if fail_with else "")
        return _js(browser, STUB + failing + """
          const t = document.getElementById('t');
          t.value = 'remember the boss at the bridge';
          document.getElementById('save').click();
          await new Promise((x) => setTimeout(x, 900));
          return {status: document.getElementById('st').textContent,
                  closed: window.__closed, kept: t.value};""")
    finally:
        browser.resize(1600, 1000)


@pytest.mark.parametrize("failure", [
    "new Response(JSON.stringify({error: 'busy'}), {status: 500,"
    " headers: {'Content-Type': 'application/json'}})",
    "Promise.reject(new TypeError('Failed to fetch'))",
])
def test_a_failed_save_keeps_the_note_and_says_so(browser, app_url, failure):  # noqa: F811
    got = _type_and_save(browser, app_url, fail_with=failure)
    assert "couldn't save" in got["status"], f"no word of the failure: {got}"
    assert "✓" not in got["status"], got
    assert got["closed"] == 0, f"the popup closed on a failed save: {got}"
    assert got["kept"] == "remember the boss at the bridge", got


def test_a_good_save_still_says_saved_and_closes(browser, app_url):  # noqa: F811
    got = _type_and_save(browser, app_url)
    assert got["status"].startswith("saved"), got
    assert got["closed"] == 1, got
    # and it really landed
    notes = _js(browser, """
      const games = await (await fetch('/api/games')).json();
      const latest = games.filter((g) => g.last_played_at)
        .sort((a, b) => b.last_played_at.localeCompare(a.last_played_at))[0];
      const j = await (await fetch(`/api/games/${latest.id}/journal`)).json();
      return JSON.stringify(j);""")
    assert "remember the boss at the bridge" in json.loads(json.dumps(notes))
