// Orbit — "Your games ride a tilted ring, like the two rings in orbit's logo. The one
// in front is the one you're on, and the whole ring turns." Numbers are the design's
// figures for the ring.
//
// Pure: dims(), layout() and angle() touch no DOM. decor/build/info are the DOM code.
import { esc } from "../../text.js";
import { clamp, coverHTML, logoOrTitle, metaHTML, summaryHTML } from "./shared.js";

const blurb = "Your games ride a tilted ring, like the two rings in orbit's logo. The one in front is the one you're on, and the whole ring turns.";
const rad = (d) => (d * Math.PI) / 180;

function dims(B) {
  const { w, h, top, bot, couch } = B;
  const scrubH = 46;
  const ch = clamp(Math.round((h - top - bot) * 0.42), 160, couch ? 520 : 470);
  const cw = Math.round((ch * 2) / 3);
  const R = Math.round(Math.min(w * 0.36, cw * 3.1));
  const baseY = h - bot - scrubH - 20;
  const step = clamp((Math.asin(Math.min(1, (1.12 * cw) / R)) * 180) / Math.PI, 20, 40);
  return {
    ...B, cx: w / 2, cw, ch, R, tilt: 0.2, infoH: couch ? 300 : 250, lift: Math.round(ch * 0.05), baseY,
    P: 1500, eyeY: baseY - ch * 0.9, step,
    vis: Math.floor(170 / step), stepPx: cw * 0.6, keep: baseY + 8,
  };
}

// The covers' angle on the ring, in degrees, clamped to ±176 so the far side
// never swings past the back of the ring (the design's `th = clamp(th, -176, 176)`).
export function angle(d, D) {
  return clamp(d * D.step, -176, 176);
}

function layout(d, D) {
  const t = Math.min(Math.abs(d), 1);
  const raw = d * D.step;
  const o = clamp((174 - Math.abs(raw)) / 18, 0, 1);
  const th = angle(d, D);
  const c = Math.cos(rad(th)), sn = Math.sin(rad(th));
  return {
    tx: D.cx + D.R * sn - D.cw / 2,
    ty: D.baseY - D.ch - (1 - c) * D.R * D.tilt - D.lift * (1 - t),
    z: D.R * (c - 1), ry: sn * 24, o,
    zi: Math.round(600 + c * 380 - Math.abs(d)),
    shade: ((1 - c) / 2) * 0.72 + t * 0.24, lit: 1 - t,
  };
}

function build(game, D) {
  const el = document.createElement("div");
  el.className = "shelf-item shelf-card";
  el.style.width = D.cw + "px";
  el.style.height = D.ch + "px";
  el.innerHTML = `<div class="shelf-face">${coverHTML(game, D)}<div class="shelf-shade"></div></div>`
    + `<div class="shelf-lit"></div>`;
  return el;
}

// The ring lies on a tilted plane y = y0 + z·tilt, centred on (0, -R): the outer ring
// runs through the covers' feet, the inner one is the logo's second ring.
function decor(D, { ring, floor }) {
  floor.innerHTML = "";
  ring.classList.add("shelf-ring");
  const proj = (x, y, z) => [D.cx + (x * D.P) / (D.P - z), D.eyeY + ((y - D.eyeY) * D.P) / (D.P - z)];
  const y0 = D.baseY + 3;
  const pt = (r, a) => {
    const z = -D.R + r * Math.cos(rad(a));
    return proj(r * Math.sin(rad(a)), y0 + z * D.tilt, z);
  };
  const path = (r, from, to) => {
    let p = "";
    for (let a = from; a <= to; a += 3) {
      const [x, y] = pt(r, a);
      p += `${p ? "L" : "M"}${x.toFixed(1)} ${y.toFixed(1)}`;
    }
    return p;
  };
  const ri = D.R * 0.62, [px, py] = pt(D.R, -118), [qx, qy] = pt(ri, 140);
  ring.innerHTML = `<defs><radialGradient id="shelf-orbit-pool"><stop offset="0" stop-color="#8c6bdf" stop-opacity=".38"/><stop offset="1" stop-color="#8c6bdf" stop-opacity="0"/></radialGradient></defs>
      <ellipse cx="${D.cx}" cy="${D.baseY}" rx="${D.cw * 1.5}" ry="${D.ch * 0.12}" fill="url(#shelf-orbit-pool)"/>
      <path d="${path(D.R, 90, 270)}" fill="none" stroke="#9d7ff0" stroke-width="1.5" opacity=".32"/>
      <path d="${path(ri, 90, 270)}" fill="none" stroke="#9d7ff0" stroke-width="1.2" opacity=".2"/>
      <path d="${path(D.R, -90, 90)}" fill="none" stroke="#b096ff" stroke-width="2" opacity=".6"/>
      <path d="${path(ri, -90, 90)}" fill="none" stroke="#9d7ff0" stroke-width="1.4" opacity=".34"/>
      <circle cx="${px}" cy="${py}" r="4.5" fill="#8c6bdf"/><circle cx="${qx}" cy="${qy}" r="3.2" fill="#e9ddff" opacity=".8"/>`;
}

function info(game, D) {
  const lw = Math.min(480, D.w * 0.4), lh = D.couch ? 130 : 100;
  // The summary only has room on a big window; the design's rule, kept as it was.
  const sum = D.w >= 1100 && D.h - D.top - D.bot >= 640 ? summaryHTML(game) : "";
  const genres = (Array.isArray(game.genres) ? game.genres : []).slice(0, 3)
    .map((x) => `<span class="shelf-genre">${esc(x)}</span>`).join("");
  return `<div class="shelf-info-orbit">${logoOrTitle(game, `width:${lw}px;height:${lh}px;object-position:left center`)}`
    + `${metaHTML(game)}<div class="shelf-genres">${genres}</div>${sum}</div>`;
}

// Top-left of the stage, clamped so the block never leaves it (infoH is its tallest case).
function placeInfo(D) {
  const top = D.top + (D.couch ? 18 : 26);
  return { left: D.couch ? 56 : 36, top: Math.min(top, D.h - D.bot - D.infoH), width: Math.min(560, D.w * 0.44) };
}

export default {
  id: "orbit",
  label: "Orbit",
  blurb,
  dims,
  layout,
  visible: (D) => D.vis,
  build,
  decor,
  info,
  placeInfo,
};
export { dims, layout, build, decor, info, placeInfo };
