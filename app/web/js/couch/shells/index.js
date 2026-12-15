// The couch's shells — one per layout (`display.couch.layout`). A shell only
// decides WHERE the way around lives; the pages and the engine are shared.
// All three layouts have shipped: Guide (the approved TV couch), Rail (the
// default) and Bands. `READY` lists them; a layout outside it, or one with no
// shell, still falls back to Guide.
import { makeGuide } from "./guide.js";
import { makeRail } from "./rail.js";
import { makeBands } from "./bands.js";

export const SHELLS = { guide: makeGuide, rail: makeRail, bands: makeBands };
export const READY = new Set(["guide", "rail", "bands"]);

/** The shell id couch draws for a stored layout. */
export function shellFor(layout) {
  return READY.has(layout) && SHELLS[layout] ? layout : "guide";
}
