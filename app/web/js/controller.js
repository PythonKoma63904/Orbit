// Controller-support surface: a quiet card badge (like brands.sourceBadge) + a
// label. State is "full" | "partial" | "none" | "unknown" (null/absent => unknown).
import { icon } from "./icons.js";

export const CONTROLLER_STATES = ["full", "partial", "none", "unknown"];

export function controllerState(game) {
  const v = game?.controller_support;
  return CONTROLLER_STATES.includes(v) ? v : "unknown";
}

// Couch mode can hide keyboard-only games (no controller support). Pure filter:
// when `hide` is true, drop games whose controller state is "none". Shared by the
// couch Quick-menu toggle and the desktop Settings checkbox (couch.hideNoController),
// so the two surfaces stay in sync.
export function visibleGames(games, hide) {
  return hide ? games.filter((g) => controllerState(g) !== "none") : games;
}

const LABELS = {
  full: "Full controller support",
  partial: "Partial — some features may need keyboard/mouse",
  none: "No controller support — keyboard/mouse only",
  unknown: "Controller support unknown",
};
export function controllerLabel(state) { return LABELS[state] ?? LABELS.unknown; }

// Short word for compact UIs (the game-page control / chips).
const SHORT = { full: "Full", partial: "Partial", none: "None", unknown: "Unknown" };
export function controllerShort(state) { return SHORT[state] ?? SHORT.unknown; }

/** Quiet bottom-right card badge. `none` shows a keyboard glyph (keyboard-only);
 *  the others a gamepad tinted by state. Dim by default, brightens on card
 *  hover/focus (CSS in app.css). Returns markup for poster/wide/mini cards. */
export function controllerBadge(game) {
  const state = controllerState(game);
  const glyph = state === "none" ? "keyboard" : "gamepad";
  const mark = state === "partial" ? '<span class="ctrl-half">&frac12;</span>'
    : state === "unknown" ? '<span class="ctrl-unk">?</span>' : "";
  return `<span class="ctrl-badge ctrl-${state}" data-tip="${controllerLabel(state)}"`
    + ` aria-label="${controllerLabel(state)}">${icon(glyph, { size: 13 })}${mark}</span>`;
}
