// The start-up screen's two verbs: name the step, and go away.
//
// The screen itself is markup in index.html (see the comment there) — this
// module only drives it, so the app has ONE place that decides when the
// waiting is over. Every function is a no-op when `#boot` is absent, which is
// the case for the hotkey popups and the splash window: they share the
// stylesheet but not the shell.
//
// The wording is the requirement (below the mark: "Loading" and then whatever
// it loads), so each step names real work that is actually happening at that
// moment — never a timed sequence pretending to be progress.

const el = () => document.getElementById("boot");

// Highest step reached, so a late/out-of-order call can never make the line
// walk backwards (settings resolve while the first view is already rendering).
let rank = 0;

/**
 * Show the step now in progress.
 * @param text what is happening, in the user's language ("Reading your
 *             settings…"), not the module's ("getSettings")
 * @param order monotonic step number; a lower one than we have shown is ignored
 */
export function bootStep(text, order = 0) {
  const box = el();
  if (!box || order < rank) return;
  rank = order;
  const line = document.getElementById("boot-step");
  if (line) line.textContent = text;
}

/**
 * Take the screen away: fade, then `hidden` so it leaves the layout for good
 * (`[hidden] { display: none !important }` is global — tokens-and-base.css).
 *
 * Safe to call twice; the second call finds nothing to do.
 */
export function bootDone() {
  const box = el();
  if (!box || box.classList.contains("boot-out")) return;
  box.classList.add("boot-out");
  const drop = () => { box.hidden = true; };
  // `transitionend` is the clean signal, but it never fires when the element
  // is already transparent or motion is off — so a timer backs it up rather
  // than leaving an invisible layer over the app swallowing clicks.
  box.addEventListener("transitionend", drop, { once: true });
  setTimeout(drop, 600);
}

// There is no failsafe here on purpose. The case that needs one is "the module
// graph failed to load", and a module cannot rescue that — so the timer lives
// in an inline <script> in index.html, outside the graph that would be broken.
// A boot that throws *after* the modules landed is caught by app.js, which
// calls bootDone() before re-raising.
