// Is anybody looking? — the ONE app-wide answer.
//
// orbit is left open all day: behind a game, minimised, on a second monitor.
// Measured on a real library: with the window on screen and nobody
// touching it, the WebView's renderer used a quarter of a core on Home (70% on
// All games) and its GPU process another eighth, because everything that loops
// asks for a new frame sixty times a second whether or not anyone sees it.
// Minimised or in the tray the engine already stops drawing — it is the window
// that is still ON SCREEN, but behind a game or on the other monitor, that
// nobody had told to rest.
//
// "Asleep" holds everything that loops, and "awake" lets it carry on from the
// same frame:
//   · every INFINITE animation — its element gets `.idle-hold`, which pauses
//     it (motion.css). Only the endless ones: a toast sliding in or a page
//     fading up ends by itself, and freezing one at its first frame would
//     hide it from a window that is still on screen;
//   · the orbit marks' SMIL planets, which ignore CSS (`syncMarks`, the same
//     loop theme.js's reduce-motion switch goes through);
//   · whatever subscribed with `onSleepChange` — the ambient trailers
//     (trailer.js) — and whatever asks `isAsleep()` on its own tick: the Home
//     banner's auto-advance and the pollers that only feed the screen.
//
// Asleep when either is true:
//   hidden  the page is hidden (minimised, or the tray hid the window);
//   away    the window has been in the background for AWAY_MS with no
//           pointer on it — behind a game, on the other monitor.
// The first sign of the user wakes it: focus, the page showing, the pointer moving
// over the window, a key, the wheel.
//
// Subscribe from MODULE level only (once, at import). A view that subscribed
// per render would stack a callback per visit — the listener-per-render ban.

export const AWAY_MS = 60_000;
const RESWEEP_MS = 15_000;   // a loop that starts while asleep is held too
const HOLD = "idle-hold";

const why = { hidden: false, away: false };
let asleep = false;
let awayTimer = 0;
let armedAt = 0;
let left = false;             // a blur has happened and no focus since
let resweep = 0;
let watching = false;
const subs = new Set();

/** True while nobody is looking — skip work that only feeds the screen. */
export function isAsleep() { return asleep; }

/** Call `fn(asleep)` on every change. Module-level callers only (see above). */
export function onSleepChange(fn) { subs.add(fn); }

// SMIL's own switch. Paused while asleep OR while motion is reduced; the
// attribute is theme.js's (it folds in the OS pref) — read here, never written.
const MARKS = ".orbit-load, .boot-mark";   // the sidebar mark is CSS (motion.css)
export function syncMarks() {
  const stop = asleep
    || document.documentElement.getAttribute("data-reduce-motion") === "on";
  for (const svg of document.querySelectorAll(MARKS)) {
    if (stop) svg.pauseAnimations?.(); else svg.unpauseAnimations?.();
  }
}

function holdLoops() {
  for (const a of document.getAnimations()) {
    if (a.playState !== "running") continue;
    if (a.effect?.getTiming?.().iterations !== Infinity) continue;
    a.effect.target?.classList.add(HOLD);
  }
}

function apply() {
  const next = why.hidden || why.away;
  if (next === asleep) return;
  asleep = next;
  document.documentElement.toggleAttribute("data-asleep", asleep);
  clearInterval(resweep);
  if (asleep) {
    holdLoops();
    resweep = setInterval(holdLoops, RESWEEP_MS);
  } else {
    for (const el of document.querySelectorAll(`.${HOLD}`)) el.classList.remove(HOLD);
  }
  syncMarks();
  for (const fn of subs) {
    try { fn(asleep); } catch { /* one subscriber must not stop the rest */ }
  }
}

// "Away" starts at a BLUR — the user was here and went to something else — and
// runs AWAY_MS. `hasFocus()` is asked again when the timer fires, because
// focus inside a child frame (the game page's trailer) blurs the window while
// the page is still in use. A page that has never had focus (started behind
// another app; headless Edge under the test suite) is never "away".
function armAway() {
  clearTimeout(awayTimer);
  armedAt = Date.now();
  awayTimer = setTimeout(() => {
    awayTimer = 0;
    if (!document.hasFocus()) { why.away = true; apply(); }
  }, AWAY_MS);
}

function onBlur() {
  left = true;
  armAway();
}

function onFocus() {
  left = false;
  clearTimeout(awayTimer);
  awayTimer = 0;
  why.away = false;
  apply();
}

// A pointer over the background window, a key, the wheel: the user is looking
// again. Awake, and — the window still being in the background — the minute
// starts over; at most once a second, not on every pixel of a mouse move.
function onStir() {
  if (!left) return;
  if (why.away) { why.away = false; apply(); }
  if (Date.now() - armedAt > 1000) armAway();
}

function onVisibility() {
  why.hidden = document.visibilityState === "hidden";
  if (!why.hidden && left) { why.away = false; armAway(); }
  apply();
}

/** Start watching. app.js calls this once at boot; a second call is a no-op. */
export function watchIdle() {
  if (watching) return;
  watching = true;
  document.addEventListener("visibilitychange", onVisibility);
  addEventListener("focus", onFocus);
  addEventListener("blur", onBlur);
  for (const type of ["pointermove", "pointerdown", "keydown", "wheel"]) {
    addEventListener(type, onStir, { capture: true, passive: true });
  }
  onVisibility();
}
