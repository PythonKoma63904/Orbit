// The undo bar — "20 games hidden · Undo", bottom of the screen, a few seconds.
//
// One implementation, two callers. It was written for the library's bulk edit
// (round 6: twenty games change at once and the only way back was finding each
// one again) and the Backlog's amnesty needs exactly the same affordance for
// exactly the same reason — one press, many rows, no undo. Copying it into a
// second view is how this codebase ended up with six hover halos and four
// playtime formatters, so it moved here whole; guarded by
// tests/test_js_hygiene.py.
//
// It paints as `.bulk-bar.undo-bar` (surfaces/command-palette.css) and parks on
// <body>, because it must sit above whatever the view is doing. The router
// dismisses it on every route change — a fixed bar with a live Undo button
// following you to Settings is what that cleanup exists to prevent.
import { icon } from "./icons.js";
import { esc } from "./text.js";

let timer = null;

/**
 * Offer to put something back.
 *
 * `restore` is an async callback that undoes the write. A falsy one means
 * there IS no way back (the library's bulk delete), and then NOTHING is
 * shown — an Undo button that cannot undo is worse than no button at all,
 * and the flows that can't be undone say so in their confirm instead.
 *
 * `onError` is called if the restore itself fails; without it a failed undo
 * would be silent, which is the worst possible moment to be silent.
 */
export function offerUndo(label, restore, { seconds = 9, onError } = {}) {
  if (!restore) return null;
  dismissUndo();                       // never two bars, never two timers
  const bar = document.createElement("div");
  bar.id = "bulk-undo";
  bar.className = "bulk-bar undo-bar";
  bar.innerHTML = `<span class="bulk-count">${esc(label)}</span>
    <button data-undo>${icon("back", { size: 14 })} Undo</button>`;
  document.body.append(bar);
  bar.querySelector("[data-undo]").addEventListener("click", async () => {
    clearTimeout(timer);
    bar.remove();
    try { await restore(); }
    catch (err) { if (onError) onError(err); }
  });
  timer = setTimeout(() => bar.remove(), seconds * 1000);
  return bar;
}

/** Take it off the screen now (leaving the view, starting another edit). */
export function dismissUndo() {
  clearTimeout(timer);
  document.getElementById("bulk-undo")?.remove();
}
