// Couch's ☰ (Start) menu, as data: today's lines in today's words and order,
// the three held power lines, and the Layout line. Pure:
// the page that draws it (couch/pages/menu.js) owns what each `id`
// does. Node suite: tests/js/couch-menu-derive.test.mjs.
//
// A line: { id, label, kind, ... }
//   kind  go     — opens something (a screen, a sub-list, a sheet)
//         cycle  — A steps `pref` to `next` and the line repaints in place
//         close  — closes the menu
//         hold   — HELD for HOLD_MS, never pressed (fs-input holdStep);
//                  `blocked` while a game runs (the server re-checks)
import { CARD_SIZE_LABEL } from "./couch-prefs.js";
import { nextParty, partyWords } from "./players-derive.js";

// Plain words, not numbers with units — this is read from a sofa.
export const IDLE_LABEL = { "0": "Off", "4": "After 4 min", "10": "After 10 min",
                            "30": "After 30 min" };
export const IDLE_ORDER = [4, 10, 30, 0];
export const POOL_LABEL = { all: "Everything", favorites: "Favorites only",
                            backlog: "My backlog" };
export const POOL_ORDER = ["all", "favorites", "backlog"];
export const CARD_ORDER = ["s", "m", "l"];

// The layouts (display.couch.layout); Rail is the default.
// The one list of layouts: the ☰ Layout sheet, the desktop chooser and Settings
// all read it. `tagline` is what the sheet and the chooser say beside the name.
export const LAYOUTS = [
  { id: "rail", label: "Rail", tagline: "a panel of places down the left" },
  { id: "bands", label: "Bands", tagline: "five groups across the top and a map of every page" },
  { id: "guide", label: "Guide", tagline: "the TV couch you know, with drawers" }];
export const layoutLabel = (id) => (LAYOUTS.find((l) => l.id === id) || LAYOUTS[0]).label;

export const POWER = [
  { hold: "sleep", label: "Sleep", doing: "Going to sleep…", failed: "Couldn't put the PC to sleep" },
  { hold: "restart", label: "Restart", doing: "Restarting…", failed: "Couldn't restart" },
  { hold: "shutdown", label: "Shut down", doing: "Shutting down…", failed: "Couldn't shut down" },
];
export const HOLD_HINT = { sleep: "Hold to sleep", restart: "Hold to restart",
                           shutdown: "Hold to shut down" };
export const runningLine = (title) => `${title} is still running — quit it first.`;

const after = (order, cur) => order[(order.indexOf(cur) + 1) % order.length];

/**
 * The menu's lines.
 * @param {object} s
 *   game     the focused game when the menu opened (or null)
 *   genres   how many genres can be browsed
 *   party    tonightCount() — how many are playing tonight (0 = just me)
 *   prefs    { hideNoController, cardSize, sounds, openOn, attractIdleMins,
 *              attractPool, layout } — couch-prefs values
 *   running  a game is running (GET /api/power), so power lines are blocked
 *   nowPlaying  orbit is timing a game (taskbar nowPlayingId) — "Now playing" shows
 */
export function menuItems({ game = null, genres = 0, party = 0, prefs = {},
                            running = false, nowPlaying = false } = {}) {
  const p = prefs;
  const idle = Number(p.attractIdleMins ?? 4);
  const lines = [
    { id: "exit", kind: "go", label: "Back to library (desktop)" },
    { id: "achievements", kind: "go", label: "Achievements" },
  ];
  if (nowPlaying) lines.push({ id: "nowplaying", kind: "go", label: "Now playing…" });
  if (game && (game.background_path || game.cover_path))
    lines.push({ id: "wallpaper", kind: "go", label: `Set ${game.title} as wallpaper…` });
  if (genres > 0) lines.push({ id: "genres", kind: "go", label: "Browse all genres…" });
  lines.push(
    { id: "tonight", kind: "cycle", label: `Tonight we're: ${party ? partyWords(party) : "Just me"}`,
      next: nextParty(party) },
    { id: "hideNoController", kind: "cycle", pref: "hideNoController", next: !p.hideNoController,
      label: `Hide keyboard-only games: ${p.hideNoController ? "On" : "Off"}` },
    { id: "cardSize", kind: "cycle", pref: "cardSize", next: after(CARD_ORDER, p.cardSize ?? "m"),
      label: `Card size: ${CARD_SIZE_LABEL[p.cardSize] || "Medium"}` },
    { id: "sounds", kind: "cycle", pref: "sounds", next: !p.sounds,
      label: `Navigation sounds: ${p.sounds ? "On" : "Off"}` },
    { id: "openOn", kind: "cycle", pref: "openOn",
      next: (p.openOn ?? "resume") === "resume" ? "lasttab" : "resume",
      label: `Open couch on: ${(p.openOn ?? "resume") === "resume"
        ? "The last thing I played" : "The tab I left"}` },
    // opens the layout sheet; moving in it swaps the shell live (§4)
    { id: "layout", kind: "go", label: `Layout: ${layoutLabel(p.layout)}` },
    // every setting, on the pad (settings-model.js)
    { id: "settings", kind: "go", label: "Settings…" },
    { id: "attractIdleMins", kind: "cycle", pref: "attractIdleMins", next: after(IDLE_ORDER, idle),
      label: `Idle slideshow: ${IDLE_LABEL[String(idle)] || `After ${idle} min`}` },
  );
  if (idle > 0)
    lines.push({ id: "attractPool", kind: "cycle", pref: "attractPool",
      next: after(POOL_ORDER, p.attractPool ?? "all"),
      label: `Slideshow shows: ${POOL_LABEL[p.attractPool] || "Everything"}` });
  lines.push({ id: "close", kind: "close", label: "Close menu" });
  for (const w of POWER) lines.push({ id: w.hold, kind: "hold", ...w, blocked: !!running });
  return lines;
}
