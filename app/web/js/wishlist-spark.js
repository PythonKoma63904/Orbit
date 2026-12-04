// The price-history sparkline, drawn once for the whole app.
//
// Two surfaces show it — the wishlist card's hover card and the wishlist
// detail page's panel — so it is built here rather than twice (the house law:
// one implementation per concept; this codebase already grew six hover halos
// and three shelf scrollers by the other route).
//
// **Why SVG and not a CSS bar chart.** The CSS rules ban `aspect-ratio` and
// intrinsic grid tracks because WebView2 mispaints them, and a chart is
// exactly where that gets violated. An `<svg>` given explicit `width`/`height`
// attributes and a matching `viewBox` has no intrinsic sizing to mispaint:
// the caller states the pixel box, `sparkGeometry` maps the prices into it,
// and nothing here computes a track.
import { sparkGeometry } from "./wishlist-price-derive.js";
import { esc } from "./text.js";

/**
 * `series` → an <svg> string, or "" when there is nothing worth drawing.
 *
 * Returning "" rather than an empty frame is the point: "a near-empty section
 * is hidden, not shown empty" (a design rule), and the callers test the string.
 * The decision about whether there IS enough history is `hasEnoughHistory`'s,
 * not this function's — this one only refuses to divide by nothing.
 */
export function sparklineSVG(series, { width = 216, height = 44,
                                       now = Date.now(),
                                       targetCents = null,
                                       lowLabel = "" } = {}) {
  const g = sparkGeometry(series, { width, height, now, targetCents });
  if (!g) return "";
  // The area under the line is what makes a 44px strip readable at a glance;
  // the line alone reads as a scratch.
  const area = `${g.d} L ${width} ${height} L 0 ${height} Z`;
  const target = g.targetY == null ? "" :
    `<line class="wl-spark-target" x1="0" y1="${g.targetY.toFixed(1)}"`
    + ` x2="${width}" y2="${g.targetY.toFixed(1)}"></line>`;
  return `<svg class="wl-spark" width="${width}" height="${height}"`
    + ` viewBox="0 0 ${width} ${height}" aria-hidden="true">`
    + `<path class="wl-spark-area" d="${area}"></path>`
    + `<path class="wl-spark-line" d="${g.d}"></path>`
    + target
    // the all-time low is the one moment on this line worth pointing at
    + `<circle class="wl-spark-low" cx="${g.low.x.toFixed(1)}"`
    + ` cy="${g.low.y.toFixed(1)}" r="3"></circle>`
    + `</svg>`
    + (lowLabel ? `<div class="wl-spark-cap">${esc(lowLabel)}</div>` : "");
}
