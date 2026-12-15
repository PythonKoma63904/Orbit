// Put a `display` settings object on screen — the one place that knows which
// of its keys are drawn LIVE (theme, accent, artwork tint, motion, clean
// covers, the glass on them, the sidebar's width, wall-only, the logo's motion).
//
// Boot did this inline in app.js, and Settings → Appearance's "Put the looks
// back" re-did only half of it: it reset `clean_covers`, `wall_only` and
// `sidebar_w` in the file and left the old ones on screen until a restart
// Both call this now.
import { applyCleanCovers, applyGlassBadges, applyReduceMotion, applyTheme,
         applyWallOnly, clearArtAccent, setArtAccentEnabled, setUserAccent } from "./theme.js";
import { applyStoredSidebarWidth } from "./sidebar-resize.js";
import { setMovingCovers } from "./moving-covers.js";
import { applyNavStyle } from "./topbar.js";

// "orbit logo: Moving / Still" (display.logo_motion). One attribute on the
// root; motion.css parks every orbit mark that is only a logo — the loading
// marks (`om-busy`) keep moving. Anything but "still" is today's moving mark.
export function applyLogoMotion(mode) {
  document.documentElement.setAttribute("data-logo", mode === "still" ? "still" : "moving");
}

export function applyDisplay(display = {}) {
  applyTheme(display.theme ?? "midnight");             // theme preset before paint
  setUserAccent(display.accent);
  setArtAccentEnabled(display.art_accent);             // off = keep my accent everywhere
  clearArtAccent();                                    // and wear it now
  applyReduceMotion(display.reduce_motion ?? "off");   // full motion by default
  applyLogoMotion(display.logo_motion);                // the logo turns unless the user chose Still
  applyCleanCovers(display.clean_covers);              // before the first card paints
  applyGlassBadges(display.glass_badges !== false);    // frosted unless the user said no
  setMovingCovers(display.moving_covers === true);     // still unless the user said yes
  applyStoredSidebarWidth(display);
  applyWallOnly(display.wall_only);                    // no rail flash at boot
  applyNavStyle(display.nav_style);                    // the rail or the top bar
}
