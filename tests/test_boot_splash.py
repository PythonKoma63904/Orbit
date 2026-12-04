"""The start-up screen: the window must never sit there saying nothing.

The complaint (2026-08-26): loading itself is fine, but the window does not
say that anything is loading. A cold start spends seconds fetching ~70 JS
modules, then the library, then its artwork, and until this landed the window
showed an empty sidebar and a blank `#view` for the whole of it.

Four things have to hold, and each one failed in a way a screenshot would have
called fine:

  * the screen is in the SHELL, not built by a view — anything JS-built is
    downstream of the wait it covers, so it would first appear once the
    waiting was over,
  * it is really on screen before the app boots (computed `display`, never the
    `hidden` attribute),
  * it really leaves afterwards; an invisible layer left over `#view` would
    swallow every click,
  * it names the step in progress rather than showing one frozen word.
"""
import json
import pathlib
import re
import threading
import time

import pytest

from tests.cdp_driver import Browser, find_edge

WEB = pathlib.Path(__file__).resolve().parents[1] / "app" / "web"
EDGE = find_edge()

pytestmark = pytest.mark.skipif(EDGE is None, reason=(
    "headless Edge not found — the start-up screen DID NOT RUN here. Check by "
    "hand: launch orbit and watch the window from the moment it opens. The "
    "orbit mark should be turning with a line under it naming what is loading, "
    "and it must be GONE once your games are on screen."))


# ---------------------------------------------------------------- static ----

def test_the_startup_screen_lives_in_the_shell_not_in_a_view():
    """It has to be in index.html.

    Every view module arrives at the END of the wait this screen exists to
    cover — `app.js` pulls in ~70 files before its first line runs. A start-up
    screen rendered by JS would therefore flash up exactly when it is no longer
    needed, which is the same as not having one.
    """
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="boot"' in html, (
        "index.html has no start-up screen. If it moved into a view module, "
        "it now appears only after the wait it is supposed to cover.")
    assert 'id="boot-step"' in html, "the step line is missing from the shell"
    # the mark must be the real one, not a fourth drawing of it
    assert "ol-planet" in html.split('id="boot"')[1][:1200], (
        "the start-up mark should wear the same ol-* classes as the sidebar "
        "brand and orbitSpinner() — one mark, not a new one")


def test_the_startup_screen_is_styled_by_a_real_surface():
    """Its CSS goes through the manifest like every other surface.

    `app.css` is an ordered list of imports and IS the cascade; a stylesheet
    that nothing imports ships to nobody, and `css_sources.resolve()` refuses
    to skip it silently either way.
    """
    manifest = (WEB / "css" / "app.css").read_text(encoding="utf-8")
    assert "surfaces/boot.css" in manifest, (
        "surfaces/boot.css is not imported by app.css — the start-up screen "
        "would render unstyled")


# ------------------------------------------------------------- in engine ----

@pytest.fixture(scope="module")
def app_url(tmp_path_factory):
    """The real app on a throwaway data dir, every fetcher stubbed."""
    from waitress.server import create_server

    from app.server import create_app

    app = create_app(tmp_path_factory.mktemp("bootdata"))
    for key in list(app.config):
        if key.endswith("_FETCHER"):
            app.config[key] = lambda *a, **k: []
    server = create_server(app, host="127.0.0.1", port=0)
    threading.Thread(target=server.run, daemon=True).start()
    yield f"http://127.0.0.1:{server.effective_port}"
    server.close()


@pytest.fixture(scope="module")
def booted(app_url):
    """One boot, watched from before the first byte of script runs.

    The recorder is installed with `addScriptToEvaluateOnNewDocument` so it is
    in place for the whole boot — polling from the test side would only ever
    catch whatever state the page happened to be in when Python got a turn.
    """
    b = Browser(EDGE)
    b.ws.call("Page.addScriptToEvaluateOnNewDocument", {"source": """
      window.__bootSteps = [];
      window.__bootAtStart = null;
      document.addEventListener('DOMContentLoaded', () => {
        const box = document.getElementById('boot');
        const line = document.getElementById('boot-step');
        window.__bootAtStart = box ? {
          display: getComputedStyle(box).display,
          opacity: +getComputedStyle(box).opacity,
          w: Math.round(box.getBoundingClientRect().width),
          h: Math.round(box.getBoundingClientRect().height),
          spinning: !!box.querySelector('animateMotion'),
        } : null;
        if (!line) return;
        window.__bootSteps.push(line.textContent.trim());
        new MutationObserver(() => {
          const t = line.textContent.trim();
          if (t !== window.__bootSteps[window.__bootSteps.length - 1])
            window.__bootSteps.push(t);
        }).observe(line, {childList: true, characterData: true, subtree: true});
      });
    """})
    b.resize(1280, 800)
    b.goto(f"{app_url}/#/")
    # wait for the library to actually be on screen, the way the app does
    deadline = time.time() + 20
    while time.time() < deadline:
        if b.eval("!!document.getElementById('view') && "
                  "document.getElementById('view').innerHTML.length > 0"):
            break
        time.sleep(0.25)
    time.sleep(1.2)                    # let the fade finish and `hidden` land
    yield b
    b.close()


def test_the_startup_screen_covers_the_window_before_the_app_boots(booted):
    """Present, opaque, full-window and animated — at DOMContentLoaded.

    Full-window matters as much as visible: a start-up screen that covers only
    part of the shell still shows the blank half it was added to hide.
    """
    at_start = json.loads(booted.eval("JSON.stringify(window.__bootAtStart)"))
    assert at_start is not None, "no #boot in the document when the shell parsed"
    assert at_start["display"] != "none", (
        f"the start-up screen was not displayed at boot: {at_start}")
    assert at_start["opacity"] > 0.9, f"it booted transparent: {at_start}"
    assert (at_start["w"], at_start["h"]) == (1280, 800), (
        f"it does not cover the window: {at_start} (viewport 1280x800)")
    assert at_start["spinning"], "the orbit mark is not animating"


def test_the_startup_screen_really_goes_when_the_library_is_up(booted):
    """Computed display, not the attribute.

    Six components in this app have shipped 'hidden' things that were still
    painted, which is why the rule is to assert what the engine computes. Here
    the cost of getting it wrong is total: `#boot` is `position: fixed` at
    z-index 9999, so a merely-transparent one eats every click in the app.
    """
    # "it is not there now" is only worth asserting if it WAS there — without
    # this line the test passes on a build that has no start-up screen at all.
    assert booted.eval("!!window.__bootAtStart"), (
        "there was no start-up screen at boot, so 'it goes away' proves "
        "nothing")
    state = json.loads(booted.eval("""JSON.stringify((() => {
      const box = document.getElementById('boot');
      if (!box) return {gone: true};
      const cs = getComputedStyle(box);
      const mid = document.elementFromPoint(640, 400);
      return {gone: false, display: cs.display, opacity: +cs.opacity,
              hitTaken: !!(mid && mid.closest('#boot'))};
    })())"""))
    assert state["gone"] or state["display"] == "none", (
        f"the start-up screen is still displayed after boot: {state}")
    assert not state.get("hitTaken"), (
        "the start-up screen is still swallowing clicks in the middle of "
        "the window")


def test_the_startup_screen_does_not_shadow_the_sidebar_brand(booted):
    """`#boot` is the FIRST element in the body, so any class it borrows from
    another surface, it also steals.

    It shipped wearing `brand-mark` for exactly one test run: every
    `querySelector('.brand-mark')` in the app then found the start-up screen's
    copy instead of the sidebar logo — and since this screen is hidden by the
    time anything asks, they all measured 0px. Same drawing, its own name.
    """
    where = booted.eval(
        "(document.querySelector('.brand-mark') || {}).closest ? "
        "(document.querySelector('.brand-mark').closest('#boot') ? 'boot' "
        ": 'elsewhere') : 'missing'")
    assert where == "elsewhere", (
        f"'.brand-mark' resolves inside the start-up screen ({where}) — it is "
        "shadowing the sidebar logo for every lookup in the app")


def test_the_step_line_names_what_is_loading(booted):
    """It must actually report progress, not show one frozen word.

    The requirement is "Loading and then whatever it loads", so this fails if
    the line never changes — which is exactly what a hardcoded caption, or a
    `bootStep()` nobody calls, would look like on screen.
    """
    steps = json.loads(booted.eval("JSON.stringify(window.__bootSteps)"))
    assert len(steps) >= 2, (
        f"the step line never changed during boot: {steps}. It is supposed to "
        "name each step as it happens.")
    assert all(s for s in steps), f"a step was blank: {steps}"
    # plain language, the rule for anything the user reads
    assert not any(("(" in s and ")" in s) or "_" in s or "js" in s.lower()
                   for s in steps), f"a step leaked internals: {steps}"


def test_the_startup_screen_never_outlives_a_broken_boot():
    """The failsafe must live OUTSIDE the module graph.

    The screen is visible by default and removed by JS, which hands the app a
    new way to fail: if `app.js` or any of its ~70 imports fails to load, then
    nothing on the page can take the screen away, and the user is left with a
    spinning logo over an app they cannot click — strictly worse than the blank
    window this feature replaces.

    So the escape hatch cannot itself be a module. This asserts the shape of
    the fix rather than its timing (a 30s wait has no place in the suite): an
    inline, non-module script in the shell that hides `#boot`.
    """
    html = (WEB / "index.html").read_text(encoding="utf-8")
    blocks = [b.split("</script>")[0] for b in html.split("<script")[1:]]
    hatch = [b for b in blocks
             if "boot" in b and "setTimeout" in b and "type=" not in b.split(">")[0]]
    assert hatch, (
        "index.html has no inline non-module failsafe for #boot. A module "
        "cannot rescue a page whose modules did not load — that is the one "
        "case this timer exists for.")
    assert "hidden = true" in hatch[0], (
        "the failsafe must actually hide #boot; anything less leaves a "
        "fixed, z-index 9999 layer over the whole app")


def test_the_flavour_line_is_a_second_line_and_starts_before_any_module():
    """The request (2026-09-08), after watching a cold start: write to the
    window what is currently being loaded — and where that is not possible,
    instead of a boring 'Loading...', some playful text such as 'Currently
    cooking as fast as possible', the way an AI chat says Cooking...,
    Thinking..., Deliberating... while you wait.

    Both, not either: `#boot-step` keeps naming the step whenever orbit really
    knows it, and `#boot-flavour` carries the stretch where it honestly does
    not — the app's own ~70 modules arriving, before any of them can report
    anything. Which is exactly why the rotator cannot BE a module: it would
    first speak once the silence it covers was over.
    """
    html = (WEB / "index.html").read_text(encoding="utf-8")
    assert 'id="boot-flavour"' in html, (
        "the start-up screen lost its flavour line — the long stretch before "
        "any module runs goes back to one frozen word")
    assert 'id="boot-step"' in html, (
        "the flavour line must be a SECOND line: the real step is what the user "
        "reads, the flavour only says the window is alive")
    flavour = html.split('id="boot-flavour"')[1][:120]
    assert "aria-hidden" in html.split('id="boot-flavour"')[0][-160:] \
        or "aria-hidden" in flavour, (
        "#boot is aria-live, so a line that changes every couple of seconds "
        "has to be aria-hidden or it talks over the real step")
    blocks = [b.split("</script>")[0] for b in html.split("<script")[1:]]
    rotator = [b for b in blocks
               if "boot-flavour" in b and "type=" not in b.split(">")[0]]
    assert rotator, (
        "the flavour rotator is missing or is a module. The wait it covers IS "
        "the module graph arriving, so a module cannot drive it.")


def test_no_flavour_word_pretends_to_be_a_step():
    """The one hard rule about this line: it may not invent work.

    A message may not name a cause it cannot know, and this line
    runs at the one moment orbit knows nothing at all — the browser is still
    fetching JavaScript. "Cooking…" is honest because nobody reads it as a
    claim; "Loading your library…" in the same slot would be a lie the app
    cannot check, and it is the easy edit for someone later who thinks the
    words are too vague. So the vagueness is the feature, and this pins it.
    """
    html = (WEB / "index.html").read_text(encoding="utf-8")
    block = re.search(r"var words\s*=\s*\[(.*?)\]", html, re.S)
    assert block, ("the flavour rotator has no `var words = [...]` list — if "
                   "it moved, move this guard with it rather than deleting it")
    words = re.findall(r'"([^"]+)"', block.group(1))
    assert len(words) >= 4, (
        f"the flavour line barely rotates ({words}) — one or two words is the "
        "frozen caption this replaced")
    # nouns from the app's own work: naming one turns flavour into a claim
    claims = ("librar", "game", "setting", "cover", "artwork", "achievement",
              "steam", "sync", "databas", "playtime", "collection")
    named = [w for w in words if any(c in w.lower() for c in claims)]
    assert not named, (
        f"a flavour word names real work orbit is not reporting: {named}. "
        "This line plays while the page is still downloading its own code — "
        "it cannot know what is loading, so it may not say.")


def test_the_boot_module_does_not_grow_its_own_second_failsafe():
    """One escape hatch, not two.

    A module-level timer looks like belt and braces but covers only the case
    the inline one already covers, and the recurring bug in this codebase is
    the same idea implemented twice and drifting.
    """
    src = (WEB / "js" / "boot-splash.js").read_text(encoding="utf-8")
    assert "setTimeout" not in src.split("export function bootDone")[0], (
        "boot-splash.js grew a timer of its own — the failsafe belongs in "
        "index.html, outside the module graph it has to survive")
