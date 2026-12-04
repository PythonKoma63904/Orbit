// A drawn cover for a game that has no artwork (r7-no-art-cover).
//
// Games with no cover used to be
// flat grey-blue rectangles with the title dropped in the bottom-left corner —
// where, on a wishlist card, the "Someday" tier chip sat straight on top of it
// and cut the name in half.
//
// So: give each one its own colour and centre the name. The hue is a stable
// hash of the title, so a game keeps the same cover between sessions and two
// neighbours on the shelf don't come out the same shade. Pure string builder,
// no DOM — Node-tested (cover-fallback.test.mjs).
import { esc } from "./text.js";

// FNV-1a. Small, stable, and deterministic across engines — Math.random or a
// Date-based seed would repaint the wall a different colour on every render.
function hashHue(s) {
  let h = 2166136261;
  for (let i = 0; i < s.length; i++) {
    h ^= s.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return (h >>> 0) % 360;
}

/** The two-stop gradient for a title — exported so tests and the CSS agree. */
export function coverGradient(title) {
  const hue = hashHue(String(title || "").toLowerCase().trim());
  // deep, desaturated ends: this sits in a wall of real key art and must not
  // shout louder than the actual covers
  return `linear-gradient(155deg, hsl(${hue} 34% 26%), hsl(${(hue + 28) % 360} 40% 11%))`;
}

/**
 * The inner HTML of a cover-sized placeholder.
 * `kicker` is the source label ("Steam", "Epic", a folder name) — the small
 * line above the title, mirroring what a real cover's logo lockup does.
 */
export function coverFallbackHTML(title, kicker = "") {
  const name = String(title || "Untitled");
  return `<span class="cf-kicker">${esc(kicker || "")}</span>`
    + `<b class="cf-title">${esc(name)}</b>`
    + `<span class="cf-note">no cover yet</span>`;
}

/** A whole placeholder element's markup, ready to drop where an <img> goes. */
export function coverFallback(title, kicker = "", cls = "poster-art") {
  return `<div class="${cls} placeholder cover-fallback"
    style="background-image:${coverGradient(title)}">`
    + coverFallbackHTML(title, kicker) + `</div>`;
}
