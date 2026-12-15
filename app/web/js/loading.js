// Shared loading primitives — a spinner + skeleton ghost tiles, so every
// "loading" moment in the app looks intentional instead of bare grey text.
// Pure HTML-string builders (no DOM), so they're Node-testable and usable via
// innerHTML / insertAdjacentHTML. Reduce-motion safe: the global motion switch
// (motion.css) parks the spinner's planets and stills the shimmer.

// An inline spinner ring. Pass "spin-lg" for a big one in an empty pane.
import { esc } from "./text.js";
import { orbitMark } from "./orbit-mark.js";

export function spinner(extra = "") {
  return `<span class="spin${extra ? " " + extra : ""}" aria-hidden="true"></span>`;
}

// The orbit mark, idling ("anything that loads should show
// the app icon animating"). The ONE drawing (orbit-mark.js), as a loading mark:
// it keeps moving when "orbit logo: Still" parks the logos, and motion.css
// runs `.orbit-load` six times faster.
export function orbitSpinner(size = 64) {
  return orbitMark({ size, cls: "orbit-load", busy: true });
}

// A centered loading pane (the idling orbit mark + a line of text) for a
// whole view/tab.
export function loadingPane(text = "Loading…") {
  return `<div class="load-pane">${orbitSpinner()}<p class="hint">${esc(text)}</p></div>`;
}

// What replaces a loading pane when the load FAILED. The router swallows a
// view's rejected promise, so a view that awaits its data without a catch leaves
// its "Loading…" on screen for good (the Wishlist and Free-up-space pages did).
// One line of what happened, plus a `data-retry` button for the view to wire.
export function errorPane(text = "Couldn't load this.", retry = "Try again") {
  return `<div class="load-pane"><p class="hint">${esc(text)}</p>
    <button class="ghost" data-retry>${esc(retry)}</button></div>`;
}

// N skeleton ghost tiles of a variant (skel-deal | skel-poster | skel-mini |
// skel-wide), as one HTML string — append into a grid/strip to preview layout.
export function skeletonCards(n, variant = "skel-deal") {
  let s = "";
  for (let i = 0; i < Math.max(0, n | 0); i++) {
    s += `<div class="skel ${variant}" aria-hidden="true"></div>`;
  }
  return s;
}

// The "Free to grab" band's placeholder. Home used to hold
// its seat with four 220px-tall deal tiles and then drop a 560px-tall bordered
// grid into the gap — the placeholder promised one shape and delivered another,
// and the page grew ~340px underneath. This wears the band's OWN classes, so
// the footprint comes from the same CSS the real thing uses instead of a
// hardcoded guess that would drift the next time the band is restyled.
export function freeBandSkeleton(headline = 3, next = 3) {
  const card = (cls) => `<article class="${cls} skel-card" aria-hidden="true">
      <div class="${cls === "free-card" ? "free-art" : "next-art"} skel"></div>
      <div class="${cls === "free-card" ? "free-body" : "next-body"}">
        <div class="skel skel-line"></div><div class="skel skel-line short"></div>
      </div>
    </article>`;
  return `<section class="home-row free-row">
    <h2>Free to grab</h2>
    <div class="free-wrap">
      <div class="free-grid">${Array.from({ length: headline },
        () => card("free-card")).join("")}</div>
      <p class="next-label">Free next week</p>
      <div class="next-strip">${Array.from({ length: next },
        () => card("next-card")).join("")}</div>
    </div>
  </section>`;
}

