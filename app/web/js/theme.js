// User theming applied at the document level (accent colour, sidebar visibility).
import { syncMarks } from "./idle.js";

const ACCENT_VARS = ["--accent", "--accent-hover", "--accent-soft", "--accent-glow"];

export function applyAccent(color) {
  const root = document.documentElement;
  if (!color) {                       // default — fall back to the CSS values
    for (const v of ACCENT_VARS) root.style.removeProperty(v);
    return;
  }
  // derive the supporting shades from the chosen colour (WebView2 = Chromium)
  root.style.setProperty("--accent", color);
  root.style.setProperty("--accent-hover", `color-mix(in srgb, ${color} 76%, white)`);
  root.style.setProperty("--accent-soft", `color-mix(in srgb, ${color} 18%, transparent)`);
  root.style.setProperty("--accent-glow", `color-mix(in srgb, ${color} 40%, transparent)`);
}

let _userAccent = null;
let _artAccentEnabled = true;

// app.js calls this once at boot so art-accent can be cleared back to it.
export function setUserAccent(color) { _userAccent = color || null; applyAccent(color); }

// Appearance setting: when off, the per-game art wash is disabled and the
// user's chosen accent (or the default) is kept everywhere. app.js sets it at
// boot; settings toggles it live. Default on (the art-led look).
export function setArtAccentEnabled(on) { _artAccentEnabled = on !== false; }

// Read it back. Couch mode may wear its own Look for the length of a session
// (display.couch.look) and has to put the desktop's answer back on the way
// out; without a getter it would have to keep a second copy of a setting that
// already lives here, which is how the two drift.
export function artAccentEnabled() { return _artAccentEnabled; }

// Wash the UI in a game's own colour. el = root (whole page, e.g. game view)
// or a scoped element (e.g. the home hero wrap — only that area washes).
export function applyArtAccent({ r, g, b }, el = document.documentElement) {
  if (!_artAccentEnabled) return;       // user chose a fixed manual accent
  const c = `rgb(${r}, ${g}, ${b})`;
  el.style.setProperty("--accent", c);
  el.style.setProperty("--accent-hover", `color-mix(in srgb, ${c} 78%, white)`);
  el.style.setProperty("--accent-soft", `color-mix(in srgb, ${c} 20%, transparent)`);
  el.style.setProperty("--accent-glow", `color-mix(in srgb, ${c} 42%, transparent)`);
  el.style.setProperty("--art-wash", `color-mix(in srgb, ${c} 30%, transparent)`);
}

export function clearArtAccent(el = document.documentElement) {
  if (el === document.documentElement) {
    applyAccent(_userAccent);            // restore the user's chosen accent
    el.style.removeProperty("--art-wash");
  } else {
    for (const v of ["--accent", "--accent-hover", "--accent-soft",
                     "--accent-glow", "--art-wash"]) el.style.removeProperty(v);
  }
}

// Reduce motion: "off" (the shipped default — full motion; app.js, config.py
// and Settings all say so) shows every animation; "on" forces them off;
// "system" follows the OS setting, and only when you pick it.
// Sets data-reduce-motion for CSS, and pauses/resumes the SVG logo timeline
// (animateMotion is immune to CSS animation overrides).
export function applyReduceMotion(mode = "off") {
  const root = document.documentElement;
  const system = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
  const reduced = mode === "on" || (mode !== "off" && system);
  root.setAttribute("data-reduce-motion", reduced ? "on" : "off");
  // EVERY orbit mark in the document, not just the sidebar's: the start-up
  // screen shows the same mark at 168px, and it is on screen at exactly the
  // moment this runs. Selecting by id froze the small one and left the big one
  // turning. (Marks created after this point — `orbitSpinner()` inside a view
  // that renders later — keep their own timeline; SMIL has no global switch.)
  // idle.js owns the loop: a mark is also paused while orbit is asleep, and
  // the two reasons must not undo each other.
  syncMarks();
}

// Read the EFFECTIVE reduced-motion state — the attribute applyReduceMotion set,
// which already folds in the OS pref for "system". Use it to gate motion the CSS
// switch can't stop, e.g. an AUTOPLAYING video trailer (a click-to-play trailer
// is user-initiated and stays allowed).
export function motionReduced() {
  return document.documentElement.getAttribute("data-reduce-motion") === "on";
}

// "Clean covers": one switch that takes every permanent overlay off the
// artwork — the launcher badge, the time-to-beat chip, the controller badge.
// Set on the ROOT, not per surface, so the library wall, Home's shelves and
// every other card obey it from one rule and a new card type gets it free.
// The standing taste rule is that anything permanent sitting on a cover needs
// a reason to be there at rest; this is the escape hatch for when it doesn't.
export function applyCleanCovers(on) {
  document.documentElement.setAttribute("data-clean-covers", on ? "on" : "off");
}

// "Frosted glass on covers" (display.glass_badges): off takes the blur off
// every badge that sits on cover art (store, controller, heart, time-to-beat,
// unlock count, the Play pill) — one attribute on the ROOT, like clean-covers,
// so every surface's badges obey the one rule in poster-grid.css. No attribute
// reads as ON, the shipped look, so nothing flashes before settings arrive.
export function applyGlassBadges(on) {
  document.documentElement.setAttribute("data-glass-badges", on ? "on" : "off");
}

// "Wall-only": the sidebar leaves entirely and the covers get the whole
// window (idea-wall-only). One attribute on the ROOT, like clean-covers,
// because `--sidebar-w` is not only the rail's width — it is also the LEFT
// offset of the fixed game hero, the now-playing dock, the task strip and the
// Backlog's backdrop (the tokens in docs/web-ui.md's CSS section). Collapse
// the token and every one of them closes the gap in the same frame.
//
// The way back is never inside the thing that is gone: Ctrl+B, the tab on the
// left edge that exists only while this is on, and the switch in Settings.
export function applyWallOnly(on) {
  document.documentElement.setAttribute("data-wall-only", on ? "on" : "off");
  // ONE place decides whether the escape hatch is drawn, and it does it with
  // the `hidden` attribute rather than a second CSS rule keyed off the same
  // attribute — `[hidden] { display: none !important }` is stated once in
  // tokens-and-base.css and six components learned the hard way not to patch
  // this for themselves. The button may not exist yet at boot; mount reads
  // wallOnly() below to start in the right state.
  const out = document.getElementById("wall-only-out");
  if (out) out.hidden = !on;
}

export function wallOnly() {
  return document.documentElement.getAttribute("data-wall-only") === "on";
}

// hide the static footer entries the user switched off
export function applyNav(nav = {}) {
  for (const key of ["wishlist", "stats"]) {
    const el = document.querySelector(`#sidebar-footer a[href="#/${key}"]`);
    if (el) el.hidden = nav[key] === false;
  }
  // With Home switched off (idea-no-home) the orbit mark must not still be a
  // door back to it — the one control that is on every screen would be the one
  // way to reach the page you turned off.
  const brand = document.getElementById("brand");
  if (brand) brand.setAttribute("href", nav.home === false ? "#/library" : "#/");
}

export const THEMES = ["midnight", "oled", "nebula", "light", "contrast"];

// Apply a named theme preset (CSS custom-property overrides in app.css,
// html[data-theme="…"]). The art-driven per-screen wash layers on top.
export function applyTheme(name) {
  document.documentElement.setAttribute("data-theme",
    THEMES.includes(name) ? name : "midnight");
}
