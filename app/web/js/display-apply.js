// Put a `display` settings object on screen — the one place that knows which
// of its keys are drawn LIVE (theme, accent, artwork tint, motion, clean
// covers, the glass on them, the sidebar's width, wall-only).
//
// Boot did this inline in app.js, and Settings → Appearance's "Put the looks
// back" re-did only half of it: it reset `clean_covers`, `wall_only` and
// `sidebar_w` in the file and left the old ones on screen until a restart
// (settings audit S3). Both call this now.
import { applyCleanCovers, applyGlassBadges, applyReduceMotion, applyTheme,
         applyWallOnly, clearArtAccent, setArtAccentEnabled, setUserAccent } from "./theme.js";
import { applyStoredSidebarWidth } from "./sidebar-resize.js";

export function applyDisplay(display = {}) {
  applyTheme(display.theme ?? "midnight");             // theme preset before paint
  setUserAccent(display.accent);
  setArtAccentEnabled(display.art_accent);             // off = keep my accent everywhere
  clearArtAccent();                                    // and wear it now
  applyReduceMotion(display.reduce_motion ?? "off");   // full motion by default
  applyCleanCovers(display.clean_covers);              // before the first card paints
  applyGlassBadges(display.glass_badges !== false);    // frosted unless switched off
  applyStoredSidebarWidth(display);
  applyWallOnly(display.wall_only);                    // no rail flash at boot
}
